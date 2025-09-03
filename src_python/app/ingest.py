from __future__ import annotations

import os
import re
from typing import Iterable, List, Tuple
import json
import logging

from sqlalchemy.orm import Session

from .chunking import hierarchical_chunk
from .db import Document, Chunk as ChunkRow


FILENAME_RE = re.compile(r"(?P<ticker>[A-Z]{1,6})/(?P<year>\d{4})-(?P<form>10K|10-K)\.md$")


def _get_chunk_logger():
    log_path = os.getenv("CHUNK_LOG_FILE", os.path.join(os.getcwd(), "logs", "chunks.log"))
    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    logger = logging.getLogger("chunks")
    if not logger.handlers:
        handler = logging.FileHandler(log_path)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger


def parse_metadata_from_path(root_docs: str, file_path: str) -> Tuple[str, str, int, str, str]:
    # Filename pattern: docs/TICKER/YYYY-10K.md
    rel = os.path.relpath(file_path, root_docs)
    m = FILENAME_RE.search(rel)
    if not m:
        raise ValueError(f"Unsupported filename pattern for {file_path}")
    ticker = m.group("ticker").upper()
    year = int(m.group("year"))
    form = "10-K"
    company = ticker  # If company name is not provided, set to ticker
    language = "en"
    return ticker, company, year, form, language


def load_text(path: str) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def ingest_file(session: Session, file_path: str, docs_root: str, embedder, base_chunk_index: int = 0) -> int:
    ticker, company, year, form, language = parse_metadata_from_path(docs_root, file_path)

    # Upsert document (by source_path)
    existing = session.query(Document).filter(Document.source_path == file_path).one_or_none()
    if existing:
        document = existing
        # Clear old chunks if re-ingesting
        session.query(ChunkRow).filter(ChunkRow.document_id == document.id).delete()
        session.flush()
    else:
        document = Document(
            ticker=ticker,
            company_name=company,
            form_type=form,
            year=year,
            source_path=file_path,
            language=language,
        )
        session.add(document)
        session.flush()

    text = load_text(file_path)
    chunks = hierarchical_chunk(text)

    # Log summary and each extracted chunk (JSONL)
    try:
        logger = _get_chunk_logger()
        total_chunks = len(chunks)
        total_tables = sum(1 for c in chunks if c.is_table)
        total_text = total_chunks - total_tables
        total_tokens = sum(int(c.tokens or 0) for c in chunks)
        avg_tokens = (total_tokens / total_chunks) if total_chunks > 0 else 0
        logger.info(
            json.dumps(
                {
                    "event": "chunks_extracted_summary",
                    "file": file_path,
                    "ticker": ticker,
                    "year": year,
                    "form_type": form,
                    "language": language,
                    "total_chunks": total_chunks,
                    "text_chunks": total_text,
                    "table_chunks": total_tables,
                    "total_tokens": total_tokens,
                    "avg_tokens": round(avg_tokens, 2),
                },
                ensure_ascii=False,
            )
        )
        for idx, c in enumerate(chunks):
            logger.info(
                json.dumps(
                    {
                        "event": "chunk_extracted",
                        "file": file_path,
                        "chunk_index": base_chunk_index + idx,
                        "section_path": c.section_path,
                        "section_seq": c.section_seq,
                        "item": c.item,
                        "is_table": c.is_table,
                        "tokens": c.tokens,
                        "preview": (c.content[:280] + ("…" if len(c.content) > 280 else "")),
                    },
                    ensure_ascii=False,
                )
            )
    except Exception:
        # Do not fail ingestion due to logging issues
        pass

    contents = [c.content for c in chunks]
    embeddings = embedder.embed_texts(contents)

    inserted = 0
    for idx, (c, emb) in enumerate(zip(chunks, embeddings)):
        meta = {
            "section_path": c.section_path,
            "section_seq": c.section_seq,
            "item": c.item,
            "is_table": c.is_table,
            "tokens": c.tokens,
            "ticker": ticker,
            "company_name": company,
            "form_type": form,
            "year": year,
            "source_path": file_path,
            "language": language,
        }
        row = ChunkRow(
            document_id=document.id,
            chunk_index=base_chunk_index + idx,
            section_path=c.section_path,
            section_seq=c.section_seq,
            item=c.item,
            is_table=c.is_table,
            content=c.content,
            tokens=c.tokens,
            metadata=meta,
            embedding=emb.tolist(),
        )
        session.add(row)
        inserted += 1

    return inserted


def find_markdown_files(docs_root: str) -> List[str]:
    result: List[str] = []
    for root, _, files in os.walk(docs_root):
        for f in files:
            if f.lower().endswith(".md"):
                result.append(os.path.join(root, f))
    return sorted(result)


