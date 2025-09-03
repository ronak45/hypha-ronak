from __future__ import annotations

from datetime import datetime
from typing import Optional
from sqlalchemy import (
    Column,
    String,
    Integer,
    Boolean,
    Text,
    DateTime,
    ForeignKey,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from pgvector.sqlalchemy import Vector
from pgvector.psycopg import register_vector
import uuid


Base = declarative_base()


class Document(Base):
    __tablename__ = "documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    ticker = Column(String, index=True, nullable=False)
    company_name = Column(String, nullable=True)
    form_type = Column(String, index=True, nullable=False)
    year = Column(Integer, index=True, nullable=False)
    source_path = Column(String, unique=True, nullable=False)
    language = Column(String, default="en", nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    chunks = relationship("Chunk", back_populates="document", cascade="all, delete-orphan")


class Chunk(Base):
    __tablename__ = "chunks"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), index=True, nullable=False)
    chunk_index = Column(Integer, index=True, nullable=False)  # sequence across document
    section_path = Column(String, index=True, nullable=True)
    section_seq = Column(Integer, nullable=True)  # sequence within section
    item = Column(String, index=True, nullable=True)
    is_table = Column(Boolean, default=False, nullable=False)
    content = Column(Text, nullable=False)
    tokens = Column(Integer, nullable=True)
    # Use column name 'metadata' in DB but avoid reserved attribute name in SQLAlchemy
    extra_metadata = Column("metadata", JSONB, nullable=True)
    # Do NOT fix the dimension at the ORM level so we can switch models (1536/3072) without
    # SQLAlchemy's pgvector adapter rejecting arrays. The actual dimension is enforced by
    # the database schema created in init_db(...).
    embedding = Column(Vector())  # dimension enforced by DB (vector(N))
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    document = relationship("Document", back_populates="chunks")

    __table_args__ = (
        UniqueConstraint("document_id", "chunk_index", name="uq_document_chunk_idx"),
    )


def create_engine_and_session(database_url: str):
    engine = create_engine(database_url)
    SessionLocal = sessionmaker(bind=engine)
    return engine, SessionLocal


def ensure_vector_extension(engine) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector;")


def register_vector_type(engine) -> None:
    # Ensure pgvector adapters are registered for psycopg (per-connection)
    def on_connect(dbapi_connection, connection_record):
        register_vector(dbapi_connection)

    event.listen(engine, "connect", on_connect)


def init_db(engine, embedding_dimension: int) -> None:
    # Create tables with the desired vector dimension if they don't exist yet
    with engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE IF NOT EXISTS documents (
              id UUID PRIMARY KEY,
              ticker VARCHAR NOT NULL,
              company_name VARCHAR,
              form_type VARCHAR NOT NULL,
              year INTEGER NOT NULL,
              source_path VARCHAR NOT NULL UNIQUE,
              language VARCHAR NOT NULL DEFAULT 'en',
              created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW()
            );
            """
        )
        conn.exec_driver_sql(
            f"""
            CREATE TABLE IF NOT EXISTS chunks (
              id UUID PRIMARY KEY,
              document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
              chunk_index INTEGER NOT NULL,
              section_path VARCHAR,
              section_seq INTEGER,
              item VARCHAR,
              is_table BOOLEAN NOT NULL DEFAULT FALSE,
              content TEXT NOT NULL,
              tokens INTEGER,
              metadata JSONB,
              embedding vector({embedding_dimension}),
              created_at TIMESTAMP WITHOUT TIME ZONE NOT NULL DEFAULT NOW(),
              CONSTRAINT uq_document_chunk_idx UNIQUE(document_id, chunk_index)
            );
            """
        )

    # Ensure ORM metadata is present (no-op if tables already exist)
    Base.metadata.create_all(engine)


def create_indexes(engine, lists: int = 100) -> None:
    with engine.begin() as conn:
        # Vector IVFFlat index for cosine distance (on normalized embeddings)
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS idx_chunks_embedding_ivfflat ON chunks USING ivfflat (embedding vector_cosine_ops) WITH (lists = %s);" % lists
        )
        # Lookup and range scans for neighbor expansion
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS idx_chunks_document_chunk_index ON chunks (document_id, chunk_index);"
        )
        # JSONB metadata index for flexible filters
        conn.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS idx_chunks_metadata_gin ON chunks USING gin (metadata);"
        )
        conn.exec_driver_sql("ANALYZE chunks;")


