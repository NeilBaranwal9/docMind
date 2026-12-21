#!/usr/bin/env python3
"""QLoRA / LoRA hard-negative cross-encoder reranker fine-tuning script.

Constructs real (query, positive_active_chunk, hard_negative_chunk) triplets directly
from PostgreSQL chunks + evals/golden_dataset.json, prioritizing superseded versions
and wrong-clause chunks as hard negatives.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import torch
import torch.nn.functional as F
from peft import LoraConfig, TaskType, get_peft_model
from torch.utils.data import DataLoader, Dataset
from transformers import AutoModelForSequenceClassification, AutoTokenizer

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "rag-worker" / "src"))

from docmind_worker.config import get_settings  # noqa: E402
from docmind_worker.db import DatabaseManager  # noqa: E402


@dataclass(frozen=True)
class RerankerTriplet:
    query: str
    positive: str
    negative: str
    kind: str


class TripletDataset(Dataset[RerankerTriplet]):
    def __init__(self, triplets: list[RerankerTriplet]) -> None:
        self.triplets = triplets

    def __len__(self) -> int:
        return len(self.triplets)

    def __getitem__(self, idx: int) -> RerankerTriplet:
        return self.triplets[idx]


def _format_chunk(row: dict[str, Any]) -> str:
    eff_to = row["effective_to"].isoformat() if isinstance(row["effective_to"], date) else (row["effective_to"] or "Present")
    eff_from = row["effective_from"].isoformat() if isinstance(row["effective_from"], date) else str(row["effective_from"])
    return (
        f"[Document: {row['title']} ({row['doc_code']} {row['version']}) | "
        f"Section: {row['section_header']} | Effective: {eff_from} to {eff_to}]\n{row['content']}"
    )


def _fetch_corpus_chunks() -> list[dict[str, Any]]:
    settings = get_settings()
    db = DatabaseManager(settings)
    db.open(verify_app_role=False)
    try:
        with db.admin_transaction() as conn:
            rows = conn.execute(
                """
                SELECT c.id::text AS chunk_id, d.doc_code, d.version, d.title,
                       c.section_header, c.content, c.effective_from, c.effective_to
                FROM chunks c
                INNER JOIN documents d ON d.id = c.document_id
                WHERE c.tenant_id = %s
                """,
                (settings.tenant_id,),
            ).fetchall()
    finally:
        db.close()
    return [dict(r) for r in rows]


def _partition_doc_candidates(
    by_doc: dict[str, list[dict[str, Any]]],
    expected_docs: set[str],
    expected_vers: set[str],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    positives: list[dict[str, Any]] = []
    superseded_negs: list[dict[str, Any]] = []
    for code in expected_docs:
        for ch in by_doc.get(code, []):
            target = positives if (not expected_vers or ch["version"] in expected_vers) else superseded_negs
            target.append(ch)
    return positives, superseded_negs


def _make_triplet(query: str, pos_ch: dict[str, Any], sup_negs: list[dict[str, Any]], other_cands: list[dict[str, Any]], idx: int, rng: random.Random) -> RerankerTriplet | None:
    pos_text = _format_chunk(pos_ch)
    if sup_negs:
        return RerankerTriplet(query, pos_text, _format_chunk(rng.choice(sup_negs)), "superseded_neg")
    if other_cands:
        return RerankerTriplet(query, pos_text, _format_chunk(other_cands[idx % len(other_cands)]), "wrong_clause_neg")
    return None


def _build_item_triplets(
    item: dict[str, Any],
    by_doc: dict[str, list[dict[str, Any]]],
    all_rows: list[dict[str, Any]],
    rng: random.Random,
    max_per_query: int,
) -> list[RerankerTriplet]:
    if item["should_abstain"] or not item["expected_doc_codes"]:
        return []
    expected_docs = set(item["expected_doc_codes"])
    pos_cands, sup_negs = _partition_doc_candidates(by_doc, expected_docs, set(item["expected_versions"]))
    if not pos_cands:
        return []
    facts = [str(f).lower() for f in item["expected_facts"]]
    ranked_pos = sorted(pos_cands, key=lambda ch: sum(1 for f in facts if f in str(ch["content"]).lower()), reverse=True)
    other_cands = [r for r in all_rows if str(r["doc_code"]) not in expected_docs]
    rng.shuffle(other_cands)
    built = [_make_triplet(item["query"], ranked_pos[i], sup_negs, other_cands, i, rng) for i in range(min(max_per_query, len(ranked_pos)))]
    return [t for t in built if t is not None]


def build_hard_negative_triplets(dataset_path: Path, *, seed: int = 42, max_triplets_per_query: int = 2) -> list[RerankerTriplet]:
    rng = random.Random(seed)
    rows = _fetch_corpus_chunks()
    by_doc: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_doc.setdefault(str(row["doc_code"]), []).append(row)
    qa_items: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    triplets: list[RerankerTriplet] = []
    for item in qa_items:
        triplets.extend(_build_item_triplets(item, by_doc, rows, rng, max_triplets_per_query))
    rng.shuffle(triplets)
    return triplets


def _resolve_target_modules(model: Any) -> list[str]:
    names = {n.split(".")[-1] for n, _ in model.named_modules()}
    for candidate in (["query", "key", "value"], ["q_lin", "k_lin", "v_lin"], ["q_proj", "k_proj", "v_proj"]):
        if all(c in names for c in candidate):
            return candidate
    return [c for c in ("query", "value", "q_proj", "v_proj") if c in names] or ["query", "value"]


def _load_base_model(model_name: str, use_cuda_qlora: bool) -> tuple[Any, str]:
    if use_cuda_qlora:
        try:
            from transformers import BitsAndBytesConfig

            bnb_cfg = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_use_double_quant=True,
                bnb_4bit_compute_dtype=torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16,
            )
            return AutoModelForSequenceClassification.from_pretrained(model_name, num_labels=1, quantization_config=bnb_cfg, device_map="auto"), "qlora_4bit_nf4"
        except (ImportError, RuntimeError, ValueError) as exc:
            print(f"[warn] 4-bit bitsandbytes unavailable ({exc}); falling back to FP16/FP32 LoRA.")
    model = AutoModelForSequenceClassification.from_pretrained(model_name, num_labels=1, low_cpu_mem_usage=True)
    return model, "lora_fp32_cpu" if not torch.cuda.is_available() else "lora_fp16_cuda"


def _train_step(model: Any, tokenizer: Any, optimizer: Any, batch: list[RerankerTriplet], device: torch.device, max_length: int) -> tuple[float, int, int]:
    queries = [t.query for t in batch]
    pos_enc = {k: v.to(device) for k, v in tokenizer(queries, [t.positive for t in batch], padding=True, truncation=True, max_length=max_length, return_tensors="pt").items()}
    neg_enc = {k: v.to(device) for k, v in tokenizer(queries, [t.negative for t in batch], padding=True, truncation=True, max_length=max_length, return_tensors="pt").items()}
    margin = model(**pos_enc).logits.squeeze(-1) - model(**neg_enc).logits.squeeze(-1)
    loss = F.softplus(-margin).mean()
    optimizer.zero_grad(set_to_none=True)
    loss.backward()
    torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
    optimizer.step()
    loss_val = float(loss.detach().cpu().item())
    if math.isnan(loss_val):
        raise RuntimeError("Encountered NaN loss during LoRA training.")
    return loss_val, int((margin.detach() > 0).sum().item()), int(margin.numel())


@dataclass(frozen=True)
class StepLogState:
    epoch: int
    step: int
    loss_val: float
    wins: int
    total: int
    max_steps: int


def _should_log_step(state: StepLogState) -> bool:
    if state.step == 1 or state.step % 2 == 0:
        return True
    return state.max_steps > 0 and state.step >= state.max_steps


def _maybe_log_step(state: StepLogState) -> None:
    if _should_log_step(state):
        acc = state.wins / max(1, state.total)
        print(f"  epoch={state.epoch+1} step={state.step:03d} loss={state.loss_val:.4f} running_pair_acc={acc:.3f}")


def _run_training_loop(model: Any, tokenizer: Any, loader: DataLoader[RerankerTriplet], args: argparse.Namespace, device: torch.device) -> tuple[list[float], int, int]:
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.01)
    model.train()
    losses: list[float] = []
    wins = total = 0
    for epoch in range(args.epochs):
        for batch in loader:
            loss_val, b_wins, b_total = _train_step(model, tokenizer, optimizer, batch, device, args.max_length)
            losses.append(loss_val)
            wins += b_wins
            total += b_total
            _maybe_log_step(StepLogState(epoch, len(losses), loss_val, wins, total, args.max_steps))
            if args.max_steps > 0 and len(losses) >= args.max_steps:
                return losses, wins, total
    return losses, wins, total


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fine-tune cross-encoder reranker with QLoRA/LoRA hard negatives.")
    p.add_argument("--model", default="BAAI/bge-reranker-base")
    p.add_argument("--dataset", default=str(REPO_ROOT / "evals" / "golden_dataset.json"))
    p.add_argument("--output-dir", default=str(REPO_ROOT / "evals" / "checkpoints" / "docmind-reranker-lora"))
    p.add_argument("--epochs", type=int, default=1)
    p.add_argument("--batch-size", type=int, default=2)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--max-length", type=int, default=256)
    p.add_argument("--max-steps", type=int, default=0)
    p.add_argument("--lora-r", type=int, default=16)
    p.add_argument("--lora-alpha", type=int, default=32)
    p.add_argument("--seed", type=int, default=42)
    return p.parse_args()


def main() -> None:
    args = parse_args()
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    t_start = time.perf_counter()

    triplets = build_hard_negative_triplets(Path(args.dataset), seed=args.seed)
    if not triplets:
        raise RuntimeError("No training triplets extracted from Postgres + golden_dataset.json.")
    sup_count = sum(1 for t in triplets if t.kind == "superseded_neg")
    print(f"Built {len(triplets)} hard-negative triplets (superseded_neg={sup_count}, wrong_clause_neg={len(triplets)-sup_count})")

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    tokenizer = AutoTokenizer.from_pretrained(args.model)  # type: ignore[no-untyped-call]
    base_model, quant_mode = _load_base_model(args.model, use_cuda_qlora=torch.cuda.is_available())
    targets = _resolve_target_modules(base_model)
    model = get_peft_model(base_model, LoraConfig(task_type=TaskType.SEQ_CLS, r=args.lora_r, lora_alpha=args.lora_alpha, lora_dropout=0.05, target_modules=targets))
    if quant_mode != "qlora_4bit_nf4":
        model = model.to(device)
    trainable = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total_params = sum(p.numel() for p in model.parameters())

    loader = DataLoader(TripletDataset(triplets), batch_size=args.batch_size, shuffle=True, collate_fn=list)
    losses, wins, total = _run_training_loop(model, tokenizer, loader, args, device)
    model.save_pretrained(str(output_dir))
    tokenizer.save_pretrained(str(output_dir))

    metrics = {
        "generated_at": datetime.now(timezone.utc).isoformat(), "base_model": args.model,
        "quantization_mode": quant_mode, "device": str(device), "lora_r": args.lora_r, "lora_alpha": args.lora_alpha,
        "target_modules": targets, "trainable_params": trainable, "total_params": total_params,
        "triplets_total": len(triplets), "superseded_negatives": sup_count, "wrong_clause_negatives": len(triplets) - sup_count,
        "steps_completed": len(losses), "initial_loss": round(losses[0], 4), "final_loss": round(losses[-1], 4),
        "mean_loss": round(sum(losses) / len(losses), 4), "pairwise_train_accuracy": round(wins / max(1, total), 4),
        "duration_seconds": round(time.perf_counter() - t_start, 2), "step_losses": [round(x, 4) for x in losses],
    }
    (output_dir / "training_metrics.json").write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")
    print(f"Saved PEFT adapter & metrics to {output_dir}")


if __name__ == "__main__":
    main()
