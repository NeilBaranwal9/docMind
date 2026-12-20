#!/usr/bin/env python3
"""QLoRA / LoRA hard-negative cross-encoder reranker fine-tuning script.

Constructs real (query, positive_active_chunk, hard_negative_chunk) triplets directly
from PostgreSQL chunks + evals/golden_dataset.json, prioritizing superseded versions
and wrong-clause chunks as hard negatives.

Automatically uses 4-bit bitsandbytes QLoRA when CUDA is available and cleanly falls
back to FP32 LoRA (r=16, lora_alpha=32) on CPU hosts.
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
    kind: str  # "superseded_neg" | "wrong_clause_neg"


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
        f"Section: {row['section_header']} | "
        f"Effective: {eff_from} to {eff_to}]\n{row['content']}"
    )


def build_hard_negative_triplets(
    dataset_path: Path,
    *,
    seed: int = 42,
    max_triplets_per_query: int = 2,
) -> list[RerankerTriplet]:
    rng = random.Random(seed)
    settings = get_settings()
    db = DatabaseManager(settings)
    db.open(verify_app_role=False)

    try:
        with db.admin_transaction() as conn:
            rows = conn.execute(
                """
                SELECT
                    c.id::text AS chunk_id,
                    d.doc_code,
                    d.version,
                    d.title,
                    c.section_header,
                    c.content,
                    c.effective_from,
                    c.effective_to
                FROM chunks c
                INNER JOIN documents d ON d.id = c.document_id
                WHERE c.tenant_id = %s
                """,
                (settings.tenant_id,),
            ).fetchall()
    finally:
        db.close()

    by_doc: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        by_doc.setdefault(str(r["doc_code"]), []).append(dict(r))

    qa_items: list[dict[str, Any]] = json.loads(dataset_path.read_text(encoding="utf-8"))
    triplets: list[RerankerTriplet] = []

    for item in qa_items:
        if item["should_abstain"] or not item["expected_doc_codes"]:
            continue
        query = str(item["query"])
        expected_docs = set(item["expected_doc_codes"])
        expected_vers = set(item["expected_versions"])
        facts = [str(f).lower() for f in item["expected_facts"]]

        # Collect candidate positives matching expected doc+version (preferring fact-containing chunks)
        pos_cands: list[dict[str, Any]] = []
        superseded_negs: list[dict[str, Any]] = []
        for code in expected_docs:
            for ch in by_doc.get(code, []):
                if not expected_vers or ch["version"] in expected_vers:
                    pos_cands.append(ch)
                else:
                    superseded_negs.append(ch)

        if not pos_cands:
            continue

        pos_scored = sorted(
            pos_cands,
            key=lambda ch: sum(1 for f in facts if f in str(ch["content"]).lower()),
            reverse=True,
        )
        other_doc_cands = [r for r in rows if str(r["doc_code"]) not in expected_docs]
        rng.shuffle(other_doc_cands)

        for p_idx in range(min(max_triplets_per_query, len(pos_scored))):
            pos_text = _format_chunk(pos_scored[p_idx])
            if superseded_negs:
                neg_ch = rng.choice(superseded_negs)
                triplets.append(RerankerTriplet(query=query, positive=pos_text, negative=_format_chunk(neg_ch), kind="superseded_neg"))
            elif other_doc_cands:
                neg_ch = dict(other_doc_cands[p_idx % len(other_doc_cands)])
                triplets.append(RerankerTriplet(query=query, positive=pos_text, negative=_format_chunk(neg_ch), kind="wrong_clause_neg"))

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
            model = AutoModelForSequenceClassification.from_pretrained(
                model_name,
                num_labels=1,
                quantization_config=bnb_cfg,
                device_map="auto",
            )
            return model, "qlora_4bit_nf4"
        except Exception as exc:
            print(f"[warn] 4-bit bitsandbytes unavailable ({exc}); falling back to FP16/FP32 LoRA.")
    model = AutoModelForSequenceClassification.from_pretrained(
        model_name,
        num_labels=1,
        low_cpu_mem_usage=True,
    )
    return model, "lora_fp32_cpu" if not torch.cuda.is_available() else "lora_fp16_cuda"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Fine-tune cross-encoder reranker with QLoRA/LoRA hard negatives.")
    p.add_argument("--model", default="BAAI/bge-reranker-base", help="Base HF cross-encoder model name.")
    p.add_argument("--dataset", default=str(REPO_ROOT / "evals" / "golden_dataset.json"))
    p.add_argument("--output-dir", default=str(REPO_ROOT / "evals" / "checkpoints" / "docmind-reranker-lora"))
    p.add_argument("--epochs", type=int, default=1)
    p.add_argument("--batch-size", type=int, default=2)
    p.add_argument("--lr", type=float, default=2e-4)
    p.add_argument("--max-length", type=int, default=256)
    p.add_argument("--max-steps", type=int, default=0, help="Optional cap for smoke runs (0 = full epochs).")
    p.add_argument("--lora-r", type=int, default=16)
    p.add_argument("--lora-alpha", type=int, default=32)
    p.add_argument("--seed", type=int, default=42)
    return p.parse_args()


def main() -> None:
    args = parse_args()
    random.seed(args.seed)
    torch.manual_seed(args.seed)

    dataset_path = Path(args.dataset)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    t_start = time.perf_counter()
    triplets = build_hard_negative_triplets(dataset_path, seed=args.seed)
    sup_count = sum(1 for t in triplets if t.kind == "superseded_neg")
    clause_count = len(triplets) - sup_count
    print(f"Built {len(triplets)} hard-negative triplets (superseded_neg={sup_count}, wrong_clause_neg={clause_count})")
    if not triplets:
        raise RuntimeError("No training triplets extracted from Postgres + golden_dataset.json.")

    use_cuda = torch.cuda.is_available()
    device = torch.device("cuda" if use_cuda else "cpu")
    tokenizer = AutoTokenizer.from_pretrained(args.model)  # type: ignore[no-untyped-call]
    base_model, quant_mode = _load_base_model(args.model, use_cuda_qlora=use_cuda)
    target_modules = _resolve_target_modules(base_model)

    lora_cfg = LoraConfig(
        task_type=TaskType.SEQ_CLS,
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=0.05,
        target_modules=target_modules,
    )
    model = get_peft_model(base_model, lora_cfg)
    if quant_mode != "qlora_4bit_nf4":
        model = model.to(device)
    trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    total_params = sum(p.numel() for p in model.parameters())
    print(
        f"Loaded '{args.model}' mode={quant_mode} device={device} targets={target_modules} "
        f"trainable={trainable_params:,}/{total_params:,} ({100*trainable_params/total_params:.2f}%)"
    )

    loader = DataLoader(TripletDataset(triplets), batch_size=args.batch_size, shuffle=True, collate_fn=list)
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad], lr=args.lr, weight_decay=0.01)

    model.train()
    step = 0
    step_losses: list[float] = []
    pairwise_wins = 0
    pairwise_total = 0

    for epoch in range(args.epochs):
        for batch in loader:
            queries = [t.query for t in batch]
            positives = [t.positive for t in batch]
            negatives = [t.negative for t in batch]

            pos_enc = tokenizer(
                queries, positives, padding=True, truncation=True, max_length=args.max_length, return_tensors="pt"
            )
            neg_enc = tokenizer(
                queries, negatives, padding=True, truncation=True, max_length=args.max_length, return_tensors="pt"
            )
            pos_enc = {k: v.to(device) for k, v in pos_enc.items()}
            neg_enc = {k: v.to(device) for k, v in neg_enc.items()}

            pos_logits = model(**pos_enc).logits.squeeze(-1)
            neg_logits = model(**neg_enc).logits.squeeze(-1)
            # Pairwise logistic ranking loss: push pos_score > neg_score
            margin = pos_logits - neg_logits
            loss = F.softplus(-margin).mean()

            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()

            loss_val = float(loss.detach().cpu().item())
            if math.isnan(loss_val):
                raise RuntimeError("Encountered NaN loss during LoRA training.")
            step_losses.append(loss_val)
            pairwise_wins += int((margin.detach() > 0).sum().item())
            pairwise_total += int(margin.numel())
            step += 1

            if step == 1 or step % 2 == 0 or (args.max_steps > 0 and step >= args.max_steps):
                print(
                    f"  epoch={epoch+1} step={step:03d} loss={loss_val:.4f} "
                    f"running_pair_acc={pairwise_wins/max(1, pairwise_total):.3f}"
                )

            if args.max_steps > 0 and step >= args.max_steps:
                break
        if args.max_steps > 0 and step >= args.max_steps:
            break

    # Save PEFT adapter weights + tokenizer config + real training metrics
    model.save_pretrained(str(output_dir))
    tokenizer.save_pretrained(str(output_dir))

    elapsed_s = time.perf_counter() - t_start
    metrics = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "base_model": args.model,
        "quantization_mode": quant_mode,
        "device": str(device),
        "lora_r": args.lora_r,
        "lora_alpha": args.lora_alpha,
        "target_modules": target_modules,
        "trainable_params": trainable_params,
        "total_params": total_params,
        "triplets_total": len(triplets),
        "superseded_negatives": sup_count,
        "wrong_clause_negatives": clause_count,
        "steps_completed": step,
        "initial_loss": round(step_losses[0], 4),
        "final_loss": round(step_losses[-1], 4),
        "mean_loss": round(sum(step_losses) / len(step_losses), 4),
        "pairwise_train_accuracy": round(pairwise_wins / max(1, pairwise_total), 4),
        "duration_seconds": round(elapsed_s, 2),
        "step_losses": [round(x, 4) for x in step_losses],
    }
    metrics_path = output_dir / "training_metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2) + "\n", encoding="utf-8")

    print(f"Saved PEFT adapter to {output_dir}")
    print(f"Saved metrics to {metrics_path}")
    print(json.dumps({k: v for k, v in metrics.items() if k != "step_losses"}, indent=2))


if __name__ == "__main__":
    main()
