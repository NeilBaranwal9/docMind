"""Pluggable embedding providers defaulting to local FastEmbed BAAI/bge-small-en-v1.5 (384d)."""

from __future__ import annotations

import logging
import time
from typing import Protocol

import httpx
import numpy as np
from numpy.typing import NDArray

from docmind_worker.config import Settings

logger = logging.getLogger(__name__)

Float32Array = NDArray[np.float32]


def _l2_normalize(vectors: Float32Array) -> Float32Array:
    if vectors.ndim == 1:
        norm = float(np.linalg.norm(vectors))
        return vectors / norm if norm > 1e-12 else vectors
    norms = np.linalg.norm(vectors, axis=1, keepdims=True)
    norms = np.where(norms > 1e-12, norms, 1.0)
    result: Float32Array = (vectors / norms).astype(np.float32, copy=False)
    return result


class Embedder(Protocol):
    """Protocol implemented by all DocMind embedding backends."""

    @property
    def model_name(self) -> str: ...

    @property
    def dimension(self) -> int: ...

    def embed_documents(self, texts: list[str]) -> list[Float32Array]: ...

    def embed_query(self, text: str) -> tuple[Float32Array, float]: ...


class FastEmbedEmbedder:
    """CPU-fast ONNX FastEmbed backend (default: BAAI/bge-small-en-v1.5, 384-dim)."""

    def __init__(self, model_name: str, expected_dim: int = 384) -> None:
        from fastembed import TextEmbedding

        self._model_name = model_name
        self._expected_dim = expected_dim
        logger.info("Loading FastEmbed model '%s'...", model_name)
        self._model = TextEmbedding(model_name=model_name)

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._expected_dim

    def embed_documents(self, texts: list[str]) -> list[Float32Array]:
        if not texts:
            return []
        raw = list(self._model.embed(texts, batch_size=32))
        mat = np.vstack([np.asarray(v, dtype=np.float32) for v in raw])
        if mat.shape[1] != self._expected_dim:
            raise ValueError(f"Model {self._model_name} produced dim {mat.shape[1]}, expected {self._expected_dim}.")
        normed = _l2_normalize(mat)
        return [normed[i] for i in range(normed.shape[0])]

    def embed_query(self, text: str) -> tuple[Float32Array, float]:
        t0 = time.perf_counter()
        vecs = self.embed_documents([text.strip()])
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return vecs[0], elapsed_ms


class OpenAIEmbedder:
    """OpenAI embeddings backend configured to return fixed 384-dim vectors."""

    def __init__(self, api_key: str, model_name: str = "text-embedding-3-small", expected_dim: int = 384) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required when EMBEDDING_PROVIDER=openai.")
        self._api_key = api_key
        self._model_name = model_name
        self._expected_dim = expected_dim

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._expected_dim

    def embed_documents(self, texts: list[str]) -> list[Float32Array]:
        if not texts:
            return []
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                "https://api.openai.com/v1/embeddings",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={"model": self._model_name, "input": texts, "dimensions": self._expected_dim},
            )
            resp.raise_for_status()
            payload = resp.json()
        items = sorted(payload["data"], key=lambda d: int(d["index"]))
        mat = np.vstack([np.asarray(it["embedding"], dtype=np.float32) for it in items])
        if mat.shape[1] != self._expected_dim:
            raise ValueError(f"OpenAI returned dim {mat.shape[1]}, expected {self._expected_dim}.")
        normed = _l2_normalize(mat)
        return [normed[i] for i in range(normed.shape[0])]

    def embed_query(self, text: str) -> tuple[Float32Array, float]:
        t0 = time.perf_counter()
        vecs = self.embed_documents([text.strip()])
        return vecs[0], (time.perf_counter() - t0) * 1000.0


class GeminiEmbedder:
    """Google Gemini embeddings backend outputting 384-dim L2-normalized vectors."""

    def __init__(self, api_key: str, model_name: str = "text-embedding-004", expected_dim: int = 384) -> None:
        if not api_key:
            raise ValueError("GEMINI_API_KEY is required when EMBEDDING_PROVIDER=gemini.")
        self._api_key = api_key
        self._model_name = model_name
        self._expected_dim = expected_dim

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def dimension(self) -> int:
        return self._expected_dim

    def embed_documents(self, texts: list[str]) -> list[Float32Array]:
        if not texts:
            return []
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self._model_name}:batchEmbedContents"
        requests_payload = [
            {
                "model": f"models/{self._model_name}",
                "content": {"parts": [{"text": t}]},
                "outputDimensionality": self._expected_dim,
            }
            for t in texts
        ]
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(url, params={"key": self._api_key}, json={"requests": requests_payload})
            resp.raise_for_status()
            payload = resp.json()
        mat = np.vstack([np.asarray(e["values"], dtype=np.float32) for e in payload["embeddings"]])
        if mat.shape[1] != self._expected_dim:
            raise ValueError(f"Gemini returned dim {mat.shape[1]}, expected {self._expected_dim}.")
        normed = _l2_normalize(mat)
        return [normed[i] for i in range(normed.shape[0])]

    def embed_query(self, text: str) -> tuple[Float32Array, float]:
        t0 = time.perf_counter()
        vecs = self.embed_documents([text.strip()])
        return vecs[0], (time.perf_counter() - t0) * 1000.0


def create_embedder(settings: Settings) -> Embedder:
    """Instantiate the configured embedding backend."""
    provider = settings.embedding_provider.strip().lower()
    if provider == "fastembed":
        return FastEmbedEmbedder(model_name=settings.embedding_model, expected_dim=settings.embedding_dim)
    if provider == "openai":
        return OpenAIEmbedder(
            api_key=settings.openai_api_key,
            model_name=settings.embedding_model,
            expected_dim=settings.embedding_dim,
        )
    if provider == "gemini":
        return GeminiEmbedder(
            api_key=settings.gemini_api_key,
            model_name=settings.embedding_model,
            expected_dim=settings.embedding_dim,
        )
    raise ValueError(f"Unsupported EMBEDDING_PROVIDER '{settings.embedding_provider}'.")
