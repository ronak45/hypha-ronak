# 10-K RAG Service (FastAPI + pgvector)

## Setup

1. Create and start Postgres with vector extension (example via docker):

```bash
docker run --name rag-pg -e POSTGRES_PASSWORD=rag_password -e POSTGRES_USER=rag_user -e POSTGRES_DB=rag \
  -p 5432:5432 -d ankane/pgvector:pgsql15
```

2. Create a Python environment and install dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r src_python/requirements.txt
```

3. Set environment variables (or create `.env` at repo root) like:

```bash
export POSTGRES_HOST=localhost
export POSTGRES_PORT=5432
export POSTGRES_DB=rag
export POSTGRES_USER=rag_user
export POSTGRES_PASSWORD=rag_password
export EMBEDDING_MODEL=sentence-transformers/all-MiniLM-L6-v2
export DOCS_ROOT=docs
```

## Run the API

```bash
uvicorn src_python.app.main:app --reload
```

- POST /ingest to index docs from `DOCS_ROOT`
- POST /query to search with neighbor expansion

## Notes
- Heading-aware hierarchical chunking; tables preserved as single chunks.
- Embeddings stored normalized for cosine similarity using pgvector.
- Filename expected like `docs/TICKER/2024-10K.md`.
