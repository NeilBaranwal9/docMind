"""Pydantic configuration and RBAC role-tag mapping for the DocMind RAG worker."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROLE_ACCESS_MAP: dict[str, list[str]] = {
    "executive": ["public_employee", "engineering", "legal", "executive"],
    "legal": ["public_employee", "legal"],
    "engineering": ["public_employee", "engineering"],
    "public_employee": ["public_employee"],
}


def allowed_access_tags(role_name: str) -> list[str]:
    """Return explicit allowed access tags matching PostgreSQL allowed_access_tags()."""
    return list(ROLE_ACCESS_MAP.get(role_name.strip().lower(), ["public_employee"]))


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Tenant & Security
    tenant_id: str = "meridian"

    # Separate DB DSNs (admin ONLY for ingestion/writes; app strictly for RLS query reads)
    database_admin_url: str = "postgresql://postgres:docmind_admin_local_dev@localhost:5432/docmind"
    database_app_url: str = "postgresql://docmind_app:docmind_app_local_dev@localhost:5432/docmind"
    db_admin_pool_max: int = 4
    db_app_pool_max: int = 10

    # Server Ports
    rag_worker_grpc_port: int = 50051
    rag_worker_http_port: int = 8001

    # Corpus Storage
    corpus_dir: Path = Path("./corpus/pdfs")
    corpus_manifest_path: Path = Path("./corpus/manifest.json")
    use_docling: bool = True

    # Embeddings
    embedding_provider: str = "fastembed"  # fastembed | openai | gemini
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384

    # Retrieval & Reranking
    reranker_backend: str = "onnx"  # onnx | torch
    reranker_onnx_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    reranker_model: str = "BAAI/bge-reranker-base"
    reranker_lora_path: str = ""
    reranker_max_candidates: int = Field(default=15, ge=1, le=50)
    onnx_threads: int = Field(default=2, ge=1, le=32)
    reranker_max_concurrency: int = Field(default=2, ge=1, le=16)
    embed_lru_maxsize: int = Field(default=512, ge=0, le=10000)
    abstention_threshold: float = Field(default=0.25, ge=0.0, le=1.0)
    hybrid_vector_limit: int = Field(default=40, ge=1)
    hybrid_bm25_limit: int = Field(default=40, ge=1)
    hybrid_rrf_k: int = Field(default=60, ge=1)
    hybrid_candidate_limit: int = Field(default=30, ge=1)
    rerank_top_k: int = Field(default=5, ge=1)
    supersession_min_sim: float = Field(default=0.55, ge=0.0, le=1.0)

    # LLM Synthesis Provider (groq | gemini | openai | ollama)
    llm_provider: str = "groq"
    llm_model: str = "llama-3.3-70b-versatile"
    llm_temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    llm_max_tokens: int = Field(default=900, ge=64, le=4096)
    llm_timeout_seconds: float = Field(default=90.0, gt=1.0)
    groq_api_key: str = ""
    gemini_api_key: str = ""
    openai_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"

    # Logging
    log_level: str = "INFO"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached process-wide Settings instance."""
    return Settings()
