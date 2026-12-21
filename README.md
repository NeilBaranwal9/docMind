# DocMind

**Multi-tenant, permission-aware (PostgreSQL RLS), and temporal compliance RAG engine.**

Go edge gateway (`singleflight` + ACL-partitioned 2-tier Redis cache) → gRPC → Python worker (Docling bboxes + `docmind_app` RLS hybrid RRF + bounded ONNX cross-encoder + claim verifier) → Next.js 15 Workbench.

![DocMind Live Demo](docs/assets/docmind-demo.gif)

Enterprise RAG fails in two ways that vector similarity alone cannot solve: **cross-role data leakage** (prompt injection or shared semantic caches returning executive restructuring or M&A terms to unauthorized roles) and **temporal policy collisions** (mixing superseded 2024 allowances with active 2026 amendments). DocMind pushes authorization down to the storage layer via non-superuser PostgreSQL Row-Level Security (`docmind_app`), partitions its two-tier Redis cache strictly by `{tenant}:{role}:{as_of_date}`, enforces date-windowed hybrid retrieval (`pgvector` iterative HNSW + BM25 RRF + bounded ONNX cross-encoder reranking), and verifies every claim against exact PDF bounding-box citations.

---

## Architecture

```mermaid
flowchart LR
    U["Next.js 15 Workbench<br/>(web :3000)<br/>/, /evals, /corpus, /audit"] -->|"HTTP / SSE (unbuffered)"| G["Go 1.23 Edge Gateway<br/>(gateway :8080)<br/>HS256 JWT • Token Bucket • Singleflight"]
    G -->|"Tier 1 Exact / Tier 2 Semantic<br/>docmind:{tier}:{tenant}:{role}:{date}"| R[("Redis 7<br/>ACL-Partitioned Cache")]
    G -->|"gRPC (protobuf)"| W["Python 3.12 RAG Worker<br/>(rag-worker :50051 / :8001)<br/>FastEmbed • ONNX Reranker • Diff • Verifier"]
    G -->|"docmind_app RLS<br/>docs, PDF auth, audit_logs"| P[("PostgreSQL 16 + pgvector 1.0<br/>HNSW iterative_scan + GIN tsv")]
    W -->|"docmind_app RLS<br/>SET LOCAL app.tenant_id / user_role"| P
    W -->|"Streaming synthesis<br/>(Groq / OpenAI / Gemini / Ollama)"| L["LLM Provider"]
    S["corpus-seeder (one-shot)<br/>Docling bboxes + table atomicity"] -->|"admin writes (--skip-existing)"| P
```

### Core Guarantees
- **Storage-Layer Authorization:** All runtime reads (`QueryStream`, `GET /api/documents`, `GET /api/documents/{id}/pdf`, `ComputePolicyDiff`, `audit_logs`) connect exclusively as non-superuser `docmind_app` (`rolsuper=false`, `rolbypassrls=false`) inside transactions setting `app.tenant_id` and `app.user_role` via `SET LOCAL`. Unauthorized PDF fetches return HTTP `403`.
- **Zero Cross-Role Cache Poisoning:** Exact keys (`docmind:exact:{tenant}:{role}:{as_of_date}:{sha256}`) and semantic partitions (`docmind:sem:{tenant}:{role}:{as_of_date}`, cosine ≥ `0.96`, LRU cap `200`) never share state across roles or dates. `retrieval_only` benchmark calls isolate under an additional `:ret` scope.
- **Temporal Accuracy & Clause Diffs:** Every document and chunk carries `[effective_from, effective_to]` bounds and `supersedes_doc_id` foreign keys. Queries execute against a chosen `as_of_date` and surface unified clause diffs whenever an active amendment supersedes a prior version.
- **Grounded Citations & Hard Abstention:** Ingestion extracts normalized PDF bounding boxes (`0 <= x0 < x1 <= 1`, `0 <= y0 < y1 <= 1`) with atomic table chunks (`content_type="table"`). Queries below `ABSTENTION_THRESHOLD` (`0.25`) return an abstention without invoking the LLM.

---

## Measured Evaluation Results (`v1` → `v4`, 100-QA Golden Suite)

All numbers below are measured directly by [evals/run_eval.py](evals/run_eval.py) against the 14 Docling-ingested PDFs (154 chunks, 42 atomic tables, 4 supersession chains on local `.venv`; Docker image ships matched CPU `torch` + `torchvision` wheels and parses all 14/14 PDFs with `backend=docling` yielding 151 chunks, 40 atomic tables, 4 supersession chains, and 151/151 valid normalized bounding boxes) and written verbatim to [evals/results/summary.json](evals/results/summary.json) and [evals/results/cases.json](evals/results/cases.json).

- **Dataset breakdown (100 curated questions):** `25` exact clause/code/table, `20` temporal conflict & amendment, `20` adversarial RBAC isolation (including prompt injection), `20` multi-chunk cross-document synthesis, `15` out-of-scope abstention.

| Ver | Pipeline Configuration | Recall@5 | MRR@5 | NDCG@5 | Fact Cov | Abstention F1 | RBAC Leak Rate | Faithfulness* | Ans Corr* | Pass Rate | Ret+Rerank (ms) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `v1` | Naive Vector (No BM25, No Rerank, No Temporal, No RLS) | 93.6% | 85.6% | 84.1% | 87.7% | 0.0% | 100.0% (`20/20`) | 88.3% | 55.0% | 55.0% | 54.6 |
| `v2` | + Hybrid BM25 & RRF (No Rerank, No Temporal, No RLS) | 97.2% | 88.8% | 88.7% | 95.3% | 0.0% | 100.0% (`20/20`) | N/A | N/A | 60.0% | 70.6 |
| `v3` | + ONNX Cross-Encoder Reranker (No Temporal, No RLS) | 97.2% | 90.9% | 90.1% | 96.0% | 0.0% | 100.0% (`20/20`) | N/A | N/A | 61.0% | 802.9 |
| `v4` | Full Stack (+ Temporal Filter, Postgres RLS & Abstention) | 95.6% | **100.0%** | **96.1%** | **96.4%** | **97.2%** | **0.0%** (`0/20`) | 87.2% | **75.0%** | **92.0%** | 776.2 |

*\*Live LLM generation (`ollama:qwen2.5:7b`, `generation_eval_sample_size: 20` stratified 4 per category) ran for `v1` and `v4`; `v2` and `v3` report `N/A` rather than estimated values. Retrieval/RLS/Abstention metrics cover all 100 questions (65 answerable, 20 RBAC traps, 35 total abstention targets).*

**Observed `v4` failure modes (`8/100` failed vs `45/100` on `v1`):**
- `2` false abstentions (`Q001`, `Q033`): `Xenova/ms-marco-MiniLM-L-6-v2` sigmoid fell slightly below `ABSTENTION_THRESHOLD=0.25`.
- `6` multi-document diversity misses (`Q073`, `Q074`, `Q078`, `Q079`, `Q081`, `Q083`): all 6 hit `MRR=1.00` (with `Q073`/`Q074` hitting `100%` fact coverage), but top-5 chunks clustered on the dominant document without MMR/per-doc capping.
- `0` RBAC leaks, `0` wrong-version temporal errors, and `15/15` out-of-scope queries abstained.

---

## Measured `k6` Concurrent Load Benchmark (Cache OFF vs Cache ON)

Executed via Docker `grafana/k6:latest` against `http://gateway:8080` on the Compose network using `retrieval_only: true` (executes JWT auth → rate limiter → `singleflight` → Redis exact/semantic cache → gRPC → FastEmbed → Postgres `docmind_app` RLS hybrid RRF → ONNX cross-encoder → supersession check → abstention gate → `audit_logs` write, skipping LLM token latency).

Workload: **50 concurrent VUs**, **60s** (`5s` ramp-up, `50s` steady state, `5s` ramp-down), **human think-time pacing** (`sleep(0.5 + Math.random())`), **70% repeat / 30% cold natural-language paraphrases** across all 3 roles including Borealis/Helios RBAC probes (`ONNX_THREADS=2`, `RERANKER_MAX_CONCURRENCY=2`, `EMBED_LRU_MAXSIZE=512`, `RATE_LIMIT_RPS=1000` during benchmark only; default `50 RPS` restored afterward). The 10 repeat queries are pre-warmed prior to Run B; the 25 paraphrase queries start cold and populate the cache naturally over the 60s window. Source: [loadtest/results/k6_summary.json](loadtest/results/k6_summary.json).

| Mode | VUs | Reqs | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error Rate | Cache Hit Rate | Singleflight | RLS Leaks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `cache_off` (`BYPASS_CACHE=true`) | 50 | 202 | 3.11 | 12329.04 | 24334.25 | 28046.52 | **0.00%** (`0/202`) | 0.0% | 147 | **0** |
| `cache_on` (`BYPASS_CACHE=false`) | 50 | **2275** | **37.37** | **4.07** | **14.37** | 8742.76 | **0.00%** (`0/2275`) | **96.97%** (`2199` exact, `7` semantic, `69` miss) | **44** | **0** |

**Key takeaway:** Bounding ONNX intra-op threads (`ONNX_THREADS=2`), queueing concurrent rerank calls behind a 2-slot `ThreadPoolExecutor`, and caching normalized query embeddings (`maxsize=512`) eliminates CPU oversubscription—even `cache_off` now completes `202/202` requests with **0.00% errors**. Enabling ACL-partitioned Redis caching + `singleflight` then increases throughput **12.0×** (`3.11 → 37.37 RPS`), drops `p50` **3,029×** (`12,329.04 ms → 4.07 ms`) and `p95` **1,693×** (`24,334.25 ms → 14.37 ms`), serves `7` cold paraphrases via Tier-2 semantic cache, coalesces `44` concurrent duplicate flights, and keeps **RLS leaks at `0`** across `6,825/6,825` checks. Tail `p99` (`8,742.76 ms`) reflects cold paraphrase misses queueing on a single worker CPU—directly motivating the `rag-worker` Kubernetes HPA (`minReplicas: 2`, `maxReplicas: 6`, CPU `70%`).

---

## Feature Walkthrough

- **`/` Compliance Workbench:** Resizable split-screen workspace with persistent 52px `CommandBar` (role switcher with JWT claim popover, `as_of_date` milestone timeline, cache bypass toggle, 1-click re-run banner), 6 proof scenarios, inline clickable `[C#]` citations linked to `pdf.js` `<canvas>` bounding-box overlays, `Retrieval X-Ray` (latency waterfall, Postgres RLS + Redis partition proof, top-10 BM25/Vector/RRF/Rerank rank-shift table), and side-by-side `Policy Diff`.
- **`/evals` Eval Lab:** Live KPI strip, Recharts `v1 → v4` ablation bar chart, 4-row metric table, and expandable 100-case `v1` vs `v4` diff explorer backed by `GET /api/evals`.
- **`/corpus` Policy Vault:** RLS-filtered document catalog (`8` engineering / `10` legal / `14` executive), supersession lineage, inline PDF viewer jump, and multipart PDF ingestion (`POST /api/documents/upload`).
- **`/audit` Security & Cache:** Per-role Redis hit/miss counters, metadata-only Redis namespace key inspector, `k6` Cache OFF vs ON comparison panel, and live PostgreSQL `audit_logs` stream.
- **Hard-Negative Reranker Fine-Tuning:** [evals/train_reranker_qlora.py](evals/train_reranker_qlora.py) mines `(query, positive_active_chunk, hard_negative_superseded_or_wrong_clause)` triplets directly from Postgres (`130` triplets: `66` superseded, `64` wrong-clause) and trains LoRA/QLoRA (`r=16, lora_alpha=32`, auto 4-bit `bitsandbytes` on CUDA / FP32 LoRA fallback on CPU). Smoke-run metrics are committed at [evals/checkpoints/docmind-reranker-lora/training_metrics.json](evals/checkpoints/docmind-reranker-lora/training_metrics.json).

---

## Quickstart

### 1. Local Full Stack (Docker Compose, Zero Manual Steps)
```bash
cp .env.example .env
# Optional: set GROQ_API_KEY / GEMINI_API_KEY / OPENAI_API_KEY or LLM_PROVIDER=ollama
docker compose up -d --build
```
On first boot, `postgres` applies [001_schema.sql](db/migrations/001_schema.sql), [002_rls_policies.sql](db/migrations/002_rls_policies.sql), and [003_hybrid_search_fn.sql](db/migrations/003_hybrid_search_fn.sql), and the one-shot `corpus-seeder` service idempotently ingests all 14 PDFs (`--skip-existing`) before `rag-worker`, `gateway` (`:8080`), and `web` (`:3000`) start.

Open `http://localhost:3000` (Workbench, `/evals`, `/corpus`, `/audit`).

### 2. Local Kubernetes (`kind`)
```bash
cp k8s/secrets.example.yaml k8s/secrets.yaml
# Edit k8s/secrets.yaml with real passwords, JWT secret, and LLM API key
bash k8s/kind-cluster.sh
```
Deploys namespace `docmind`, `postgres` StatefulSet (5Gi PVC + init migrations ConfigMap), `redis`, `rag-worker` (`2→6` HPA at `70%` CPU), `gateway` (`2→8` HPA at `65%` CPU), `web`, and NGINX Ingress with `proxy-buffering: "off"` for SSE streaming.

### 3. Re-Run Evaluations, LoRA Training & Load Tests
```bash
# 100-QA v1-v4 ablation suite
python evals/run_eval.py

# Hard-negative LoRA/QLoRA reranker training (auto-selects 4-bit QLoRA on CUDA)
python evals/train_reranker_qlora.py --epochs 1 --max-steps 10

# 50-VU k6 concurrent benchmark (Cache OFF vs ON)
docker run --rm --network docmind_default -v "${PWD}/loadtest:/loadtest" \
  -e BASE_URL=http://gateway:8080 -e BYPASS_CACHE=true -e VUS=50 -e DURATION=50s \
  grafana/k6:latest run --summary-trend-stats="avg,min,med,max,p(90),p(95),p(99)" \
  --summary-export=/loadtest/results/raw_cache_off.json /loadtest/k6_rag_benchmark.js
```

---

## CI & Security Gates

[.github/workflows/ci.yml](.github/workflows/ci.yml) runs 4 parallel jobs on every push and PR to `main`:
1. `gateway-ci` — `go vet ./...`, `go test -race -v ./...`, Docker build.
2. `worker-ci` — live `pgvector/pgvector:pg16` service container, SQL migrations + `db/verify_rls.sql`, `ruff check`, `mypy --strict`, corpus ingest + `pytest` RLS integration tests.
3. `web-ci` — `npm ci`, `tsc --noEmit`, `npm run lint`, `npm run build`.
4. `k8s-and-eval-gate` — `kubeconform -strict -summary` on all 11 Kubernetes manifest files + regression assertions (`v4.rbac_leak_rate == 0.0`, `v4.ndcg_at_5 >= 0.90`, `v4.pass_rate >= 0.90`, `k6.rls_leak_count == 0`).
