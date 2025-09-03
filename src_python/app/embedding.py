from __future__ import annotations

from typing import List
import os
import numpy as np

try:
    from openai import OpenAI  # SDK v1+
except Exception:  # pragma: no cover
    OpenAI = None  # type: ignore


class EmbeddingProvider:
    def __init__(self, model_name: str) -> None:
        """Embedding provider using OpenAI embeddings.

        Defaults to text-embedding-3-large (3072 dims). Requires OPENAI_API_KEY.
        """
        self.model_name = model_name or "text-embedding-3-large"
        if OpenAI is None:
            raise RuntimeError("openai package not installed. Run: pip install openai")
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY is not set in environment")
        self.client = OpenAI(api_key=api_key)
        # Known dimensions for common OpenAI models
        self._dimension = 3072 if "text-embedding-3-large" in self.model_name else 1536

    @property
    def dimension(self) -> int:
        return self._dimension

    def embed_texts(self, texts: List[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self._dimension), dtype=np.float32)
        batch_size = int(os.getenv("EMBED_BATCH_SIZE", "32"))
        # Safety: truncate very long inputs to stay under ~8k tokens (~32k chars heuristic)
        # We use a conservative 24k chars to include JSON/payload overhead
        max_chars = int(os.getenv("EMBED_MAX_CHARS", "24000"))
        safe_texts = [(t if len(t) <= max_chars else t[:max_chars]) for t in texts]
        all_vecs: List[List[float]] = []
        for start in range(0, len(safe_texts), batch_size):
            batch = safe_texts[start:start + batch_size]
            resp = self.client.embeddings.create(model=self.model_name, input=batch)
            all_vecs.extend([d.embedding for d in resp.data])
        arr = np.asarray(all_vecs, dtype=np.float32)
        # Normalize for cosine distance
        norms = np.linalg.norm(arr, axis=1, keepdims=True) + 1e-12
        arr = arr / norms
        return arr


