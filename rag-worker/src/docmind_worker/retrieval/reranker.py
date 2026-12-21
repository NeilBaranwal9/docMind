"""Cross-encoder reranker with bounded-concurrency ONNX CPU and PyTorch + PEFT LoRA paths."""

from __future__ import annotations

import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from docmind_worker.config import Settings
from docmind_worker.retrieval.hybrid_search import RetrievedChunk

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RankedCandidate:
    """Candidate chunk annotated with calibrated [0, 1] rerank score and disposition."""

    chunk: RetrievedChunk
    rerank_score: float
    status: str  # "KEPT" | "DROPPED_RERANK"


def _sigmoid(logit: float) -> float:
    if logit >= 0.0:
        return 1.0 / (1.0 + math.exp(-min(logit, 60.0)))
    z = math.exp(max(logit, -60.0))
    return z / (1.0 + z)


def _extract_logits_list(logits: Any) -> list[float]:
    if logits.ndim == 2 and logits.shape[1] == 1:
        raw = logits.squeeze(1).detach().cpu().tolist()
    elif logits.ndim == 2 and logits.shape[1] >= 2:
        raw = logits[:, -1].detach().cpu().tolist()
    else:
        raw = logits.reshape(-1).detach().cpu().tolist()
    return [raw] if isinstance(raw, float) else [float(v) for v in raw]


def _load_onnx_model(model_name: str, threads: int) -> Any:
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    logger.info("Loading ONNX cross-encoder reranker '%s' (threads=%d)...", model_name, threads)
    model = TextCrossEncoder(model_name=model_name, threads=threads)
    _ = list(model.rerank("warmup query", ["warmup policy passage"]))
    return model


def _load_torch_model(model_name: str, lora_path: str) -> tuple[Any, Any, Any]:
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    logger.info("Loading PyTorch cross-encoder reranker '%s' on device=%s...", model_name, device)
    tokenizer: Any = AutoTokenizer.from_pretrained(model_name)  # type: ignore[no-untyped-call]
    model: Any = AutoModelForSequenceClassification.from_pretrained(model_name, low_cpu_mem_usage=True)
    if lora_path and Path(lora_path).exists():
        from peft import PeftModel

        logger.info("Attaching PEFT LoRA reranker adapter from '%s'.", lora_path)
        model = PeftModel.from_pretrained(model, lora_path)
        if hasattr(model, "merge_and_unload"):
            model = model.merge_and_unload()
    model = model.to(device)
    model.eval()
    return tokenizer, model, device


class CrossEncoderReranker:
    """Scores (query, chunk) pairs via bounded ONNX TextCrossEncoder or Torch + optional LoRA."""

    def __init__(
        self,
        model_name: str,
        *,
        backend: str = "onnx",
        onnx_model_name: str = "Xenova/ms-marco-MiniLM-L-6-v2",
        lora_path: str = "",
        max_candidates: int = 15,
        onnx_threads: int = 2,
        max_concurrency: int = 2,
    ) -> None:
        self._lora_path = lora_path.strip()
        self._max_candidates = max(1, int(max_candidates))
        self._onnx_threads = max(1, int(onnx_threads))
        self._max_concurrency = max(1, int(max_concurrency))
        # Bound concurrent CPU-heavy rerank invocations to prevent scheduler thrashing
        self._executor = ThreadPoolExecutor(max_workers=self._max_concurrency, thread_name_prefix="docmind-rerank")

        requested = backend.strip().lower()
        if self._lora_path and Path(self._lora_path).exists():
            self._backend = "torch"
        elif requested in {"onnx", "torch"}:
            self._backend = requested
        else:
            raise ValueError(f"Unsupported RERANKER_BACKEND '{backend}'; expected 'onnx' or 'torch'.")

        self._onnx_model: Any | None = None
        self._tokenizer: Any | None = None
        self._torch_model: Any | None = None
        self._device: Any | None = None
        if self._backend == "onnx":
            self._model_name = onnx_model_name
            self._onnx_model = _load_onnx_model(onnx_model_name, self._onnx_threads)
        else:
            self._model_name = model_name
            self._tokenizer, self._torch_model, self._device = _load_torch_model(model_name, self._lora_path)

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def backend(self) -> str:
        return self._backend

    def score_pairs(self, query: str, passages: list[str], batch_size: int = 4) -> list[float]:
        if not passages:
            return []
        if self._backend == "onnx":
            assert self._onnx_model is not None
            return [_sigmoid(float(v)) for v in self._onnx_model.rerank(query, passages, batch_size=batch_size)]
        return self._score_torch_batches(query, passages, batch_size)

    def _score_torch_batches(self, query: str, passages: list[str], batch_size: int) -> list[float]:
        import torch

        assert self._tokenizer is not None and self._torch_model is not None and self._device is not None
        scores: list[float] = []
        with torch.inference_mode():
            for start in range(0, len(passages), batch_size):
                batch = passages[start : start + batch_size]
                encoded = self._tokenizer([query] * len(batch), batch, padding=True, truncation=True, max_length=512, return_tensors="pt")
                encoded = {k: v.to(self._device) for k, v in encoded.items()}
                scores.extend(_sigmoid(v) for v in _extract_logits_list(self._torch_model(**encoded).logits))
        return scores

    def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: int,
        ablation_mode: str = "full",
    ) -> tuple[list[RankedCandidate], float]:
        t0 = time.perf_counter()
        if not candidates:
            return [], 0.0
        mode = (ablation_mode or "full").strip().lower()
        if mode in {"hybrid_only", "naive_vector"}:
            ordered = sorted(candidates, key=lambda c: c.rrf_score if mode == "hybrid_only" else c.vector_sim, reverse=True)
            ranked = [
                RankedCandidate(c, float(c.vector_sim if mode == "naive_vector" else min(1.0, c.rrf_score * 30.0)), "KEPT" if i < top_k else "DROPPED_RERANK")
                for i, c in enumerate(ordered)
            ]
            return ranked, (time.perf_counter() - t0) * 1000.0

        head, tail = candidates[: self._max_candidates], candidates[self._max_candidates :]
        scores = self._executor.submit(self.score_pairs, query, [c.rerank_input for c in head]).result()
        paired = sorted(zip(head, scores, strict=True), key=lambda p: p[1], reverse=True)
        ranked = [RankedCandidate(c, s, "KEPT" if i < top_k else "DROPPED_RERANK") for i, (c, s) in enumerate(paired)]
        ranked.extend(RankedCandidate(c, 0.0, "DROPPED_RERANK") for c in tail)
        return ranked, (time.perf_counter() - t0) * 1000.0


def create_reranker(settings: Settings) -> CrossEncoderReranker:
    """Instantiate the configured cross-encoder reranker."""
    return CrossEncoderReranker(
        model_name=settings.reranker_model,
        backend=settings.reranker_backend,
        onnx_model_name=settings.reranker_onnx_model,
        lora_path=settings.reranker_lora_path,
        max_candidates=settings.reranker_max_candidates,
        onnx_threads=settings.onnx_threads,
        max_concurrency=settings.reranker_max_concurrency,
    )
