from __future__ import annotations

from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import text

from .db import Chunk as ChunkRow, Document


def search_similar_chunks(
    session: Session,
    query_embedding: list[float],
    top_k: int = 8,
    ticker: Optional[str] = None,
    year: Optional[int] = None,
    form_type: Optional[str] = None,
    allowed_docs: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    # pgvector cosine distance: <-> operator on normalized vectors. We store normalized embeddings.
    filters = []
    params: Dict[str, Any] = {"emb": query_embedding, "k": top_k}
    if ticker:
        filters.append("d.ticker = :ticker")
        params["ticker"] = ticker
    if year:
        filters.append("d.year = :year")
        params["year"] = year
    if form_type:
        filters.append("d.form_type = :form_type")
        params["form_type"] = form_type

    if allowed_docs:
        or_conditions = []
        for i, doc in enumerate(allowed_docs):
            t = doc.get("ticker")
            y = doc.get("year")
            f = doc.get("form_type") or doc.get("formType")
            # default to 10-K if provided but falsy
            if f is None:
                f = None
            if not t or not y:
                continue
            pieces = [f"d.ticker = :t{i}", f"d.year = :y{i}"]
            params[f"t{i}"] = t
            params[f"y{i}"] = y
            if f:
                pieces.append(f"d.form_type = :f{i}")
                params[f"f{i}"] = f
            or_conditions.append("(" + " AND ".join(pieces) + ")")
        if or_conditions:
            filters.append("(" + " OR ".join(or_conditions) + ")")

    where_clause = " AND ".join(filters)
    if where_clause:
        where_clause = "WHERE " + where_clause

    sql = f"""
        SELECT c.id, c.document_id, c.chunk_index, c.section_path, c.section_seq,
               c.item, c.is_table, c.content, c.tokens, c.metadata,
               d.ticker, d.company_name, d.form_type, d.year, d.source_path, d.language,
               (c.embedding <-> CAST(:emb AS vector)) AS distance
        FROM chunks c
        JOIN documents d ON c.document_id = d.id
        {where_clause}
        ORDER BY c.embedding <-> CAST(:emb AS vector)
        LIMIT :k
    """

    print(f"[DEBUG] Search SQL query:")
    print(f"  - SQL: {sql}")
    print(f"  - Params: {params}")
    print(f"  - Filters: {filters}")

    rows = session.execute(text(sql), params).mappings().all()
    results = [dict(r) for r in rows]
    
    print(f"[DEBUG] Search results:")
    print(f"  - Total rows returned: {len(results)}")
    for i, result in enumerate(results):
        print(f"  - Result {i+1}: {result.get('ticker', '?')} {result.get('year', '?')} - {result.get('section_path', '?')} (dist: {result.get('distance', '?')})")
    
    return results


def expand_neighbors_by_base(
    session: Session,
    base_rows: List[Dict[str, Any]],
    neighbor_window: int = 1,
) -> List[Dict[str, Any]]:
    if not base_rows:
        return []
    expansions: List[Dict[str, Any]] = []
    for r in base_rows:
        doc_id = r["document_id"]
        idx = r["chunk_index"]
        start = max(0, idx - neighbor_window)
        end = idx + neighbor_window
        sql2 = """
            SELECT c.id, c.document_id, c.chunk_index, c.section_path, c.section_seq,
                   c.item, c.is_table, c.content, c.tokens
            FROM chunks c
            WHERE c.document_id = :doc AND c.chunk_index BETWEEN :start AND :end
            ORDER BY c.chunk_index
        """
        neighbors = session.execute(text(sql2), {"doc": doc_id, "start": start, "end": end}).mappings().all()
        for n in neighbors:
            expansions.append(dict(n))
    # Deduplicate by id preserving order
    seen = set()
    unique_expansions = []
    for e in expansions:
        if e["id"] in seen:
            continue
        seen.add(e["id"])
        unique_expansions.append(e)
    return unique_expansions


