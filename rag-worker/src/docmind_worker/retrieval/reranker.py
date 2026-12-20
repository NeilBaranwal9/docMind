"""Cross-encoder reranker with fast ONNX CPU path and PyTorch + PEFT LoRA path."""

from __future__ import annotations

import logging
import math
import os
import time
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
        z = math.exp(-min(logit, 60.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(logit, -60.0))
    return z / (1.0 + z)


class CrossEncoderReranker:
    """Scores (query, chunk) pairs via ONNX TextCrossEncoder or Torch + optional LoRA."""

    def __init__(
        self,
        model_name: str,
        *,
        backend: str = "onnx",
        onnx_model_name: str = "Xenova/ms-marco-MiniLM-L-6-v2",
        lora_path: str = "",
        max_candidates: int = 15,
    ) -> None:
        self._lora_path = lora_path.strip()
        self._max_candidates = max(1, int(max_candidates))
        requested_backend = backend.strip().lower()

        # Always use PyTorch backend when a fine-tuned PEFT LoRA adapter is supplied
        if self._lora_path and Path(self._lora_path).exists():
            self._backend = "torch"
        elif requested_backend in {"onnx", "torch"}:
            self._backend = requested_backend
        else:
            raise ValueError(f"Unsupported RERANKER_BACKEND '{backend}'; expected 'onnx' or 'torch'.")

        self._onnx_model: Any | None = None
        self._tokenizer: Any | None = None
        self._torch_model: Any | None = None
        self._device: Any | None = None

        if self._backend == "onnx":
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._model_name = onnx_model_name
            onnx_threads = min(8, os.cpu_count() or 4)
            logger.info("Loading ONNX cross-encoder reranker '%s' via FastEmbed (threads=%d)...", onnx_model_name, onnx_threads)
            self._onnx_model = TextCrossEncoder(model_name=onnx_model_name, threads=onnx_threads)
            # Warm up ONNX runtime session once so first live query stays sub-500ms
            _ = list(self._onnx_model.rerank("warmup query", ["warmup policy passage"]))
            return

        import torch
        from transformers import AutoModelForSequenceClassification, AutoTokenizer

        self._model_name = model_name
        self._device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        logger.info("Loading PyTorch cross-encoder reranker '%s' on device=%s...", model_name, self._device)
        self._tokenizer = AutoTokenizer.from_pretrained(model_name)  # type: ignore[no-untyped-call]
        base_model: Any = AutoModelForSequenceClassification.from_pretrained(
            model_name,
            low_cpu_mem_usage=True,
        )

        if self._lora_path:
            adapter_dir = Path(self._lora_path)
            if adapter_dir.exists():
                from peft import PeftModel

                logger.info("Attaching PEFT LoRA reranker adapter from '%s'.", adapter_dir)
                base_model = PeftModel.from_pretrained(base_model, str(adapter_dir))
                if hasattr(base_model, "merge_and_unload"):
                    base_model = base_model.merge_and_unload()
            else:
                logger.warning("RERANKER_LORA_PATH '%s' does not exist; using base model.", adapter_dir)

        self._torch_model = base_model.to(self._device)
        self._torch_model.eval()

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def backend(self) -> str:
        return self._backend

    def score_pairs(self, query: str, passages: list[str], batch_size: int = 4) -> list[float]:
        """Return calibrated sigmoid relevance scores in [0.0, 1.0] for each passage."""
        if not passages:
            return []

        if self._backend == "onnx":
            assert self._onnx_model is not None
            raw_scores = list(self._onnx_model.rerank(query, passages, batch_size=batch_size))
            return [_sigmoid(float(v)) for v in raw_scores]

        import torch

        assert self._tokenizer is not None
        assert self._torch_model is not None
        assert self._device is not None

        scores: list[float] = []
        with torch.inference_mode():
            for start in range(0, len(passages), batch_size):
                batch_passages = passages[start : start + batch_size]
                batch_queries = [query] * len(batch_passages)
                encoded = self._tokenizer(
                    batch_queries,
                    batch_passages,
                    padding=True,
                    truncation=True,
                    max_length=512,
                    return_tensors="pt",
                )
                encoded = {k: v.to(self._device) for k, v in encoded.items()}
                logits = self._torch_model(**encoded).logits
                if logits.ndim == 2 and logits.shape[1] == 1:
                    raw_vals = logits.squeeze(1).detach().cpu().tolist()
                elif logits.ndim == 2 and logits.shape[1] >= 2:
                    raw_vals = logits[:, -1].detach().cpu().tolist()
                else:
                    raw_vals = logits.reshape(-1).detach().cpu().tolist()

                if isinstance(raw_vals, float):
                    raw_vals = [raw_vals]
                scores.extend(_sigmoid(float(v)) for v in raw_vals)
        return scores

    def rerank(
        self,
        *,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: int,
        ablation_mode: str = "full",
    ) -> tuple[list[RankedCandidate], float]:
        """Rank top-N RRF candidates by cross-encoder score (or RRF/vector in ablations)."""
        t0 = time.perf_counter()
        if not candidates:
            return [], 0.0

        mode = (ablation_mode or "full").strip().lower()
        if mode in {"hybrid_only", "naive_vector"}:
            sorted_cands = sorted(
                candidates,
                key=lambda c: c.rrf_score if mode == "hybrid_only" else c.vector_sim,
                reverse=True,
            )
            ranked = [
                RankedCandidate(
                    chunk=cand,
                    rerank_score=float(
                        cand.vector_sim if mode == "naive_vector" else min(1.0, cand.rrf_score * 30.0)
                    ),
                    status="KEPT" if idx < top_k else "DROPPED_RERANK",
                )
                for idx, cand in enumerate(sorted_cands)
            ]
            return ranked, (time.perf_counter() - t0) * 1000.0

        head = candidates[: self._max_candidates]
        tail = candidates[self._max_candidates :]
        passages = [c.rerank_input for c in head]
        scores = self.score_pairs(query, passages)
        paired = sorted(zip(head, scores, strict=True), key=lambda p: p[1], reverse=True)

        ranked = [
            RankedCandidate(
                chunk=cand,
                rerank_score=score,
                status="KEPT" if idx < top_k else "DROPPED_RERANK",
            )
            for idx, (cand, score) in enumerate(paired)
        ]
        ranked.extend(
            RankedCandidate(chunk=cand, rerank_score=0.0, status="DROPPED_RERANK")
            for cand in tail
        )
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return ranked, elapsed_ms


def create_reranker(settings: Settings) -> CrossEncoderReranker:
    """Instantiate the configured cross-encoder reranker."""
    return CrossEncoderReranker(
        model_name=settings.reranker_model,
        backend=settings.reranker_backend,
        onnx_model_name=settings.reranker_onnx_model,
        lora_path=settings.reranker_lora_path,
        max_candidates=settings.reranker_max_candidates,
    )
