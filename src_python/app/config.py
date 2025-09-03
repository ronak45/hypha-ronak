import os
from pydantic import BaseModel
from dotenv import load_dotenv


class Settings(BaseModel):
    postgres_host: str = os.getenv("POSTGRES_HOST", "localhost")
    postgres_port: int = int(os.getenv("POSTGRES_PORT", "5432"))
    postgres_db: str = os.getenv("POSTGRES_DB", "rag")
    postgres_user: str = os.getenv("POSTGRES_USER", "rag_user")
    postgres_password: str = os.getenv("POSTGRES_PASSWORD", "rag_password")

    embedding_model: str = os.getenv(
        "EMBEDDING_MODEL", "text-embedding-3-large"
    )

    docs_root: str = os.getenv("DOCS_ROOT", "docs")

    @property
    def database_url(self) -> str:
        return (
            f"postgresql+psycopg://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
        )


def get_settings() -> Settings:
    # Load .env if present
    load_dotenv(override=False)
    return Settings()


