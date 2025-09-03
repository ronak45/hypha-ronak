from __future__ import annotations

import os
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta

from fastapi import FastAPI, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from .config import get_settings
from .db import create_engine_and_session, ensure_vector_extension, init_db, register_vector_type, create_indexes
from .embedding import EmbeddingProvider
from .ingest import find_markdown_files, ingest_file
from .retrieval import search_similar_chunks, expand_neighbors_by_base
import json
import logging
import os
import time
from uuid import uuid4, UUID
from math import ceil


settings = get_settings()
engine, SessionLocal = create_engine_and_session(settings.database_url)
ensure_vector_extension(engine)
register_vector_type(engine)

embedder = EmbeddingProvider(settings.embedding_model)
init_db(engine, embedder.dimension)
create_indexes(engine)


app = FastAPI(title="10-K RAG Service")


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class IngestResponse(BaseModel):
    files_indexed: int
    chunks_indexed: int


@app.post("/ingest", response_model=IngestResponse)
def ingest(docs_root: Optional[str] = None, db: Session = Depends(get_db)):
    logger = _get_ingest_logger()
    trace_id = str(uuid4())
    t0 = time.time()

    root = docs_root or settings.docs_root
    if not os.path.isdir(root):
        # Log failure and return error
        try:
            logger.info(
                json.dumps(
                    {
                        "event": "ingest_failed",
                        "trace_id": trace_id,
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "reason": "docs_root_not_found",
                        "docs_root": root,
                    }
                )
            )
        except Exception:
            pass
        raise HTTPException(status_code=400, detail=f"Docs root not found: {root}")

    # Start log
    try:
        logger.info(
            json.dumps(
                {
                    "event": "ingest_started",
                    "trace_id": trace_id,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "docs_root": root,
                }
            )
        )
    except Exception:
        pass

    files = find_markdown_files(root)
    try:
        logger.info(
            json.dumps(
                {
                    "event": "ingest_files_discovered",
                    "trace_id": trace_id,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "count": len(files),
                    "files": files,
                }
            )
        )
    except Exception:
        pass

    total_chunks = 0
    for f in files:
        f_t0 = time.time()
        try:
            logger.info(
                json.dumps(
                    {
                        "event": "file_ingest_started",
                        "trace_id": trace_id,
                        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                        "file": f,
                    }
                )
            )
        except Exception:
            pass

        try:
            inserted = ingest_file(db, f, root, embedder)
            db.commit()
            total_chunks += inserted
            try:
                logger.info(
                    json.dumps(
                        {
                            "event": "file_ingest_completed",
                            "trace_id": trace_id,
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "file": f,
                            "chunks_indexed": inserted,
                            "latency_ms": int((time.time() - f_t0) * 1000),
                        }
                    )
                )
            except Exception:
                pass
        except Exception as e:
            # Log and re-raise to preserve original behavior
            try:
                logger.info(
                    json.dumps(
                        {
                            "event": "file_ingest_failed",
                            "trace_id": trace_id,
                            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                            "file": f,
                            "error": str(e),
                        }
                    )
                )
            except Exception:
                pass
            raise

    try:
        logger.info(
            json.dumps(
                {
                    "event": "ingest_completed",
                    "trace_id": trace_id,
                    "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "files_indexed": len(files),
                    "chunks_indexed": total_chunks,
                    "latency_ms": int((time.time() - t0) * 1000),
                }
            )
        )
    except Exception:
        pass

    return IngestResponse(files_indexed=len(files), chunks_indexed=total_chunks)


class DocSelection(BaseModel):
    ticker: str
    year: int
    formType: Optional[str] = None


class QueryRequest(BaseModel):
    query: str
    top_k: int = 8
    neighbor_window: int = 1
    ticker: Optional[str] = None
    year: Optional[int] = None
    form_type: Optional[str] = None
    # new flexible fields
    docs: Optional[List[DocSelection]] = None
    mode: Optional[str] = None  # "all" | "selected"
    max_docs: Optional[int] = None


class ChunkOut(BaseModel):
    id: str
    document_id: str
    chunk_index: int
    section_path: Optional[str]
    section_seq: Optional[int]
    item: Optional[str]
    is_table: bool
    content: str
    tokens: Optional[int]
    distance: Optional[float] = None
    ticker: Optional[str] = None
    company_name: Optional[str] = None
    form_type: Optional[str] = None
    year: Optional[int] = None
    source_path: Optional[str] = None
    language: Optional[str] = None


class QueryResponse(BaseModel):
    results: List[ChunkOut]


@app.post("/query", response_model=QueryResponse)
def query(req: QueryRequest, db: Session = Depends(get_db)):
    # Resolve scope: allow legacy single ticker/year, or new docs/mode
    scope_mode = req.mode or ("selected" if (req.ticker or req.year or req.form_type) else "all")
    selected_first = None
    allowed_docs = None
    if scope_mode == "selected" and req.docs:
        docs = req.docs[: max(req.max_docs or 3, 0)]
        allowed_docs = [
            {"ticker": d.ticker, "year": d.year, "form_type": (d.formType or "10-K")}
            for d in docs
        ]
        selected_first = docs[0] if len(docs) > 0 else None

    ticker = req.ticker
    year = req.year
    form_type = req.form_type
    if scope_mode == "selected" and selected_first is not None:
        ticker = selected_first.ticker or ticker
        year = selected_first.year or year
        form_type = (selected_first.formType or form_type)

    q_emb = embedder.embed_texts([req.query])

    # Balanced per-document retrieval when multiple docs are selected
    base: List[Dict[str, Any]] = []
    if allowed_docs and len(allowed_docs) > 1:
        per_doc_k = max(1, ceil(req.top_k / len(allowed_docs)))
        per_lists: List[List[Dict[str, Any]]] = []
        for doc in allowed_docs:
            per = search_similar_chunks(
                db,
                query_embedding=q_emb[0].tolist(),
                top_k=per_doc_k,
                ticker=None,
                year=None,
                form_type=None,
                allowed_docs=[doc],
            )
            per_lists.append(per)
        # Round-robin interleave to ensure coverage across docs
        seen_ids = set()
        i = 0
        while len(base) < req.top_k:
            appended_in_round = False
            for per in per_lists:
                if i < len(per):
                    rid = per[i]["id"]
                    if rid not in seen_ids:
                        base.append(per[i])
                        seen_ids.add(rid)
                        appended_in_round = True
                # continue to next list
            if not appended_in_round:
                break
            i += 1
    else:
        base = search_similar_chunks(
            db,
            query_embedding=q_emb[0].tolist(),
            top_k=req.top_k,
            ticker=ticker,
            year=year,
            form_type=form_type,
            allowed_docs=allowed_docs,
        )
    expanded = expand_neighbors_by_base(db, base, neighbor_window=req.neighbor_window)

    # Merge base and expanded, keeping base distances and adding metadata
    base_by_id = {r["id"]: r for r in base}
    merged: List[Dict[str, Any]] = []
    seen = set()
    for r in base + expanded:
        rid = r["id"]
        if rid in seen:
            continue
        seen.add(rid)
        out = dict(r)
        if rid in base_by_id:
            out["distance"] = base_by_id[rid].get("distance")
            # add doc metadata if missing
            for k in ["ticker", "company_name", "form_type", "year", "source_path", "language"]:
                if k not in out and k in base_by_id[rid]:
                    out[k] = base_by_id[rid][k]
        merged.append(out)

    # Coerce UUIDs to strings for JSON serialization
    from uuid import UUID
    normalized = []
    for m in merged:
        mm = dict(m)
        if isinstance(mm.get("id"), UUID):
            mm["id"] = str(mm["id"])
        if isinstance(mm.get("document_id"), UUID):
            mm["document_id"] = str(mm["document_id"])
        normalized.append(mm)

    serialized = [ChunkOut(**mm) for mm in normalized]
    return QueryResponse(results=serialized)


class ChatMessage(BaseModel):
    role: str  # "user" or "assistant"
    content: str
    timestamp: datetime
    sources: Optional[List[Dict[str, Any]]] = None

class ChatRequest(BaseModel):
    query: str
    conversation_id: Optional[str] = None
    top_k: int = 12
    neighbor_window: int = 2
    ticker: Optional[str] = None
    year: Optional[int] = None
    form_type: Optional[str] = None
    # new flexible fields
    docs: Optional[List[DocSelection]] = None
    mode: Optional[str] = None
    max_docs: Optional[int] = None

class ChatResponse(BaseModel):
    answer: str
    sources: List[ChunkOut]
    trace_id: str | None = None
    conversation_id: str
    message_id: str


def _get_chat_logger():
    log_path = os.getenv("CHAT_LOG_FILE", os.path.join(os.getcwd(), "logs", "chat.log"))
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logger = logging.getLogger("chat")
    if not logger.handlers:
        handler = logging.FileHandler(log_path)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def _get_ingest_logger():
    log_path = os.getenv("INGEST_LOG_FILE", os.path.join(os.getcwd(), "logs", "ingest.log"))
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logger = logging.getLogger("ingest")
    if not logger.handlers:
        handler = logging.FileHandler(log_path)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


# In-memory conversation storage (in production, use Redis or database)
conversations: Dict[str, Dict[str, Any]] = {}

def _get_conversation_context(conversation_id: str, max_messages: int = 10) -> str:
    """Build conversation context from recent messages"""
    if conversation_id not in conversations:
        return ""
    
    conv = conversations[conversation_id]
    messages = conv.get("messages", [])
    
    # Get last few messages for context
    recent_messages = messages[-max_messages:] if len(messages) > max_messages else messages
    
    context_parts = []
    for msg in recent_messages:
        if msg["role"] == "user":
            context_parts.append(f"User: {msg['content']}")
        elif msg["role"] == "assistant":
            context_parts.append(f"Assistant: {msg['content']}")
    
    return "\n".join(context_parts)

def _add_message_to_conversation(conversation_id: str, role: str, content: str, sources: Optional[List[Dict[str, Any]]] = None):
    """Add a message to the conversation history"""
    if conversation_id not in conversations:
        conversations[conversation_id] = {"messages": [], "created_at": datetime.now()}
    
    message = {
        "role": role,
        "content": content,
        "timestamp": datetime.now(),
        "sources": sources
    }
    
    conversations[conversation_id]["messages"].append(message)
    
    # Clean up old conversations (older than 24 hours)
    cutoff = datetime.now() - timedelta(hours=24)
    conversations_to_remove = []
    for conv_id, conv_data in conversations.items():
        if conv_data["created_at"] < cutoff:
            conversations_to_remove.append(conv_id)
    
    for conv_id in conversations_to_remove:
        del conversations[conv_id]

@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, db: Session = Depends(get_db)):
    trace_id = str(uuid4())
    message_id = str(uuid4())
    t0 = time.time()

    # Create or get conversation ID
    conversation_id = req.conversation_id or str(uuid4())
    
    # Get conversation context for follow-up questions
    conversation_context = _get_conversation_context(conversation_id)
    
    # Enhance query with conversation context if available
    enhanced_query = req.query
    if conversation_context:
        enhanced_query = f"Previous conversation:\n{conversation_context}\n\nCurrent question: {req.query}"

    # Log incoming request details
    print(f"[DEBUG] Chat request received:")
    print(f"  - Query: {req.query}")
    print(f"  - Mode: {req.mode}")
    print(f"  - Docs: {req.docs}")
    print(f"  - Ticker: {req.ticker}")
    print(f"  - Year: {req.year}")
    print(f"  - Form type: {req.form_type}")
    print(f"  - Top k: {req.top_k}")
    print(f"  - Neighbor window: {req.neighbor_window}")

    scope_mode = req.mode or ("selected" if (req.ticker or req.year or req.form_type) else "all")
    selected_first = None
    allowed_docs = None
    if scope_mode == "selected" and req.docs:
        docs = req.docs[: max(req.max_docs or 3, 0)]
        allowed_docs = [
            {"ticker": d.ticker, "year": d.year, "form_type": (d.formType or "10-K")}
            for d in docs
        ]
        selected_first = docs[0] if len(docs) > 0 else None

    ticker = req.ticker
    year = req.year
    form_type = req.form_type
    if scope_mode == "selected" and selected_first is not None:
        ticker = selected_first.ticker or ticker
        year = selected_first.year or year
        form_type = (selected_first.formType or form_type)

    print(f"[DEBUG] Resolved scope:")
    print(f"  - Scope mode: {scope_mode}")
    print(f"  - Final ticker: {ticker}")
    print(f"  - Final year: {year}")
    print(f"  - Final form type: {form_type}")
    print(f"  - Allowed docs: {allowed_docs}")

    q_emb = embedder.embed_texts([enhanced_query])
    print(f"[DEBUG] Query embedding generated, length: {len(q_emb[0])}")
    
    # Balanced per-document retrieval when multiple docs are selected
    base: List[Dict[str, Any]] = []
    if allowed_docs and len(allowed_docs) > 1:
        per_doc_k = max(1, ceil(req.top_k / len(allowed_docs)))
        per_lists: List[List[Dict[str, Any]]] = []
        for doc in allowed_docs:
            per = search_similar_chunks(
                db,
                query_embedding=q_emb[0].tolist(),
                top_k=per_doc_k,
                ticker=None,
                year=None,
                form_type=None,
                allowed_docs=[doc],
            )
            per_lists.append(per)
        # Round-robin interleave to ensure coverage across docs
        seen_ids = set()
        i = 0
        while len(base) < req.top_k:
            appended_in_round = False
            for per in per_lists:
                if i < len(per):
                    rid = per[i]["id"]
                    if rid not in seen_ids:
                        base.append(per[i])
                        seen_ids.add(rid)
                        appended_in_round = True
                # continue to next list
            if not appended_in_round:
                break
            i += 1
    else:
        base = search_similar_chunks(
            db,
            query_embedding=q_emb[0].tolist(),
            top_k=req.top_k,
            ticker=ticker,
            year=year,
            form_type=form_type,
            allowed_docs=allowed_docs,
        )
    
    print(f"[DEBUG] Base chunks retrieved: {len(base)}")
    for i, chunk in enumerate(base):
        print(f"  - Chunk {i+1}: {chunk.get('ticker', '?')} {chunk.get('year', '?')} - {chunk.get('section_path', '?')} (dist: {chunk.get('distance', '?')})")
        print(f"    Preview: {chunk.get('content', '')[:100]}...")
    
    ctx_rows = expand_neighbors_by_base(db, base, neighbor_window=req.neighbor_window)
    print(f"[DEBUG] Neighbor chunks expanded: {len(ctx_rows)}")
    
    # Keep base order and de-dup
    base_ids = {r["id"] for r in base}
    merged = []
    seen = set()
    for r in base + ctx_rows:
        rid = r["id"]
        if rid in seen:
            continue
        seen.add(rid)
        merged.append(r)

    print(f"[DEBUG] Total chunks after merge: {len(merged)}")

    # Prepare prompt
    def fmt(c: dict) -> str:
        header = f"[{c.get('ticker','?')} {c.get('year','?')}] {c.get('section_path','')} (dist {c.get('distance')})"
        return header + "\n" + c.get("content", "")

    # Limit context to prevent token limit issues
    # Estimate tokens: roughly 4 chars per token, with some buffer
    max_context_chars = 24000  # ~6000 tokens
    context_chunks = []
    current_length = 0
    
    # Prioritize base chunks (most relevant) first
    for r in base:
        chunk_text = fmt(r)
        if current_length + len(chunk_text) <= max_context_chars:
            context_chunks.append(chunk_text)
            current_length += len(chunk_text)
        else:
            break
    
    # Only add neighbors if we have room and neighbor_window > 0
    if req.neighbor_window > 0 and current_length < max_context_chars:
        for r in ctx_rows:
            if r["id"] not in base_ids:  # Don't duplicate base chunks
                chunk_text = fmt(r)
                if current_length + len(chunk_text) <= max_context_chars:
                    context_chunks.append(chunk_text)
                    current_length += len(chunk_text)
                else:
                    break

    context = "\n\n".join(context_chunks)
    
    print(f"[DEBUG] Final context prepared:")
    print(f"  - Context chunks: {len(context_chunks)}")
    print(f"  - Total context length: {len(context)} characters")
    print(f"  - Context preview:")
    print("=" * 80)
    print(context[:500] + "..." if len(context) > 500 else context)
    print("=" * 80)

    # Call OpenAI Chat Completions
    from openai import OpenAI
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    system = (
        "You are an expert financial analyst. Answer using only the provided context from the contextual chunks provided"
        "Cite ticker and year inline when relevant. If the answer is not in context, say you don't know. Please make sure to answer in full sentences and paragraphs."
        "Use space and bullet points to make the answer more readable."
        "If this is a follow-up question, reference the previous conversation context when relevant."
    )
    conversation_preamble = (
        f"Previous conversation:\n{conversation_context}\n\n" if conversation_context else ""
    )
    user = f"{conversation_preamble}Question: {req.query}\n\nContext:\n{context}"
    
    print(f"[DEBUG] LLM prompt prepared:")
    print(f"  - System prompt length: {len(system)}")
    print(f"  - User prompt length: {len(user)}")
    print(f"  - Total prompt length: {len(system) + len(user)}")
    
    chat_model = os.getenv("OPENAI_CHAT_MODEL", "gpt-5-mini")
    comp = client.chat.completions.create(
        model=chat_model,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    answer = comp.choices[0].message.content or ""
    usage = getattr(comp, "usage", None)
    
    print(f"[DEBUG] LLM response received:")
    print(f"  - Answer length: {len(answer)}")
    print(f"  - Usage: {usage}")

    # Coerce UUIDs to strings
    norm = []
    for m in base:
        mm = dict(m)
        if isinstance(mm.get("id"), UUID):
            mm["id"] = str(mm["id"]) 
        if isinstance(mm.get("document_id"), UUID):
            mm["document_id"] = str(mm["document_id"]) 
        norm.append(mm)
    sources = [ChunkOut(**x) for x in norm]

    # Add messages to conversation history
    _add_message_to_conversation(conversation_id, "user", req.query)
    _add_message_to_conversation(conversation_id, "assistant", answer, [{"id": str(s.id), "ticker": s.ticker, "year": s.year, "section_path": s.section_path} for s in sources])

    # Structured JSON log (one line per chat)
    try:
        logger = _get_chat_logger()
        latency_ms = int((time.time() - t0) * 1000)
        log = {
            "trace_id": trace_id,
            "conversation_id": conversation_id,
            "message_id": message_id,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "request": req.model_dump(),
            "retrieval": {
                "base": [
                    {
                        "id": str(x.get("id")),
                        "document_id": str(x.get("document_id")),
                        "distance": x.get("distance"),
                        "ticker": x.get("ticker"),
                        "year": x.get("year"),
                        "section_path": x.get("section_path"),
                        "preview": (x.get("content", "")[:280] + ("…" if len(x.get("content",""))>280 else "")),
                    }
                    for x in base
                ]
            },
            "prompt": {
                "model": chat_model,
                "system": system,
                "user": user,
            },
            "response": {
                "text": answer,
                "usage": getattr(usage, "model_dump", lambda: None)() if usage else None,
            },
            "latency_ms": latency_ms,
        }
        logger.info(json.dumps(log, ensure_ascii=False))
    except Exception:
        pass

    return ChatResponse(answer=answer, sources=sources, trace_id=trace_id, conversation_id=conversation_id, message_id=message_id)

@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str):
    """Get conversation history"""
    if conversation_id not in conversations:
        raise HTTPException(status_code=404, detail="Conversation not found")
    
    conv = conversations[conversation_id]
    return {
        "conversation_id": conversation_id,
        "created_at": conv["created_at"],
        "messages": conv["messages"]
    }

@app.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str):
    """Delete a conversation"""
    if conversation_id in conversations:
        del conversations[conversation_id]
    return {"status": "deleted"}


