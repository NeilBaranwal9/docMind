#!/usr/bin/env python3
"""Merge raw k6 --summary-export JSON files (Cache OFF & Cache ON) into k6_summary.json."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _metric_val(metrics: dict[str, Any], name: str, key: str, default: float = 0.0) -> float:
    node = metrics.get(name)
    if not isinstance(node, dict):
        return default
    # k6 v0.50+ puts values directly or under "values"
    vals = node.get("values") if isinstance(node.get("values"), dict) else node
    raw = vals.get(key, default)
    return float(raw) if raw is not None else default


def _summarize(raw: dict[str, Any], *, vus: int, mode_label: str) -> dict[str, Any]:
    metrics = raw.get("metrics", {})
    total_reqs = int(_metric_val(metrics, "query_total_count", "count", _metric_val(metrics, "http_reqs", "count", 0)))
    rps = round(_metric_val(metrics, "query_total_count", "rate", _metric_val(metrics, "http_reqs", "rate", 0.0)), 2)
    p50 = round(_metric_val(metrics, "query_duration_ms", "med", _metric_val(metrics, "http_req_duration", "med", 0.0)), 2)
    p95 = round(_metric_val(metrics, "query_duration_ms", "p(95)", _metric_val(metrics, "http_req_duration", "p(95)", 0.0)), 2)
    # k6 summary-export emits p(90)/p(95); use p(99) if exported via --summary-trend-stats
    p99 = round(_metric_val(metrics, "query_duration_ms", "p(99)", _metric_val(metrics, "http_req_duration", "p(99)", p95)), 2)
    err_rate = round(
        _metric_val(
            metrics,
            "query_error_rate",
            "value",
            _metric_val(metrics, "http_req_failed", "value", 0.0),
        ),
        4,
    )

    hits = int(_metric_val(metrics, "cache_hit_count", "count", 0))
    misses = int(_metric_val(metrics, "cache_miss_count", "count", 0))
    exact = int(_metric_val(metrics, "cache_exact_hit_count", "count", 0))
    semantic = int(_metric_val(metrics, "cache_semantic_hit_count", "count", 0))
    coalesced = int(_metric_val(metrics, "singleflight_coalesced_count", "count", 0))
    leaks = int(_metric_val(metrics, "rls_leak_count", "count", 0))
    hit_rate = round(hits / (hits + misses), 4) if (hits + misses) > 0 else 0.0

    return {
        "vus": vus,
        "total_requests": total_reqs,
        "rps": rps,
        "p50_ms": p50,
        "p95_ms": p95,
        "p99_ms": p99,
        "error_rate": err_rate,
        "cache_hit_rate": hit_rate,
        "exact_hits": exact,
        "semantic_hits": semantic,
        "cache_misses": misses,
        "singleflight_coalesced": coalesced,
        "rls_leak_count": leaks,
        "benchmark_mode": mode_label,
    }


def main() -> None:
    if len(sys.argv) != 4:
        raise SystemExit("Usage: merge_k6_results.py <cache_off.json> <cache_on.json> <out_k6_summary.json>")
    off_raw = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    on_raw = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
    out_path = Path(sys.argv[3])
    out_path.parent.mkdir(parents=True, exist_ok=True)

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cache_off": _summarize(
            off_raw,
            vus=50,
            mode_label="retrieval_only=true, bypass_cache=true (60s, 70/30 real paraphrases, RATE_LIMIT_RPS=1000)",
        ),
        "cache_on": _summarize(
            on_raw,
            vus=50,
            mode_label="retrieval_only=true, bypass_cache=false (60s, 70/30 real paraphrases, RATE_LIMIT_RPS=1000)",
        ),
    }
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote merged k6 summary to {out_path}")
    print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
