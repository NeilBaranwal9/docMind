export type RoleName = "engineering" | "legal" | "executive";

export interface TokenResponse {
  token: string;
  role: RoleName;
  tenant_id: string;
  allowed_tags: string[];
  expires_at: string;
}

export interface BBox {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  page_width: number;
  page_height: number;
}

export interface CitationDTO {
  index: number;
  chunk_id: string;
  document_id: string;
  doc_code: string;
  title: string;
  version: string;
  page_number: number;
  section_header: string;
  excerpt: string;
  bbox: BBox | null;
  effective_from: string;
  effective_to: string;
  access_roles: string[];
  content_type: string;
}

export interface XRayCandidateDTO {
  chunk_id: string;
  document_id: string;
  doc_code: string;
  version: string;
  section_header: string;
  page_number: number;
  bbox: BBox | null;
  bm25_rank: number | null;
  vector_rank: number | null;
  vector_sim: number;
  bm25_score: number;
  rrf_score: number;
  rerank_score: number;
  status: "KEPT" | "DROPPED_RERANK" | "SUPERSEDED" | string;
}

export interface SupersessionDTO {
  detected: boolean;
  old_doc_id: string;
  old_doc_code: string;
  old_version: string;
  old_effective_range: string;
  old_excerpt: string;
  new_doc_id: string;
  new_doc_code: string;
  new_version: string;
  new_effective_range: string;
  new_excerpt: string;
  diff_lines: string[];
}

export interface TelemetryDTO {
  embed_ms: number;
  bm25_vector_ms: number;
  rerank_ms: number;
  llm_ttft_ms: number;
  llm_total_ms: number;
  rls_role_enforced: string;
  rls_allowed_tags: string[];
  total_corpus_chunks: number;
  visible_active_chunks: number;
  superseded_candidates: number;
  model_name: string;
}

export interface VerificationDTO {
  abstained: boolean;
  abstention_reason: string;
  faithfulness_score: number;
  supported_claims: number;
  total_claims: number;
  top_rerank_score: number;
}

export type CacheTier = "EXACT_HIT" | "SEMANTIC_HIT" | "MISS";

export interface QueryMetadataEnvelope {
  query: string;
  role: RoleName | string;
  tenant_id: string;
  as_of_date: string;
  answer: string;
  citations: CitationDTO[];
  xray_candidates: XRayCandidateDTO[];
  supersession_alert: SupersessionDTO;
  telemetry: TelemetryDTO;
  verification: VerificationDTO;
  created_at: string;
  cache_tier: CacheTier;
  cache_key: string;
  semantic_cache_similarity: number;
  coalesced: boolean;
  total_latency_ms: number;
}

export interface StageEventPayload {
  stage: string;
  detail: string;
  elapsed_ms: number;
}

export interface DoneEventPayload {
  cache_tier: CacheTier;
  cache_key: string;
  total_latency_ms: number;
  coalesced: boolean;
  semantic_cache_similarity?: number;
}

export interface BriefEntry {
  id: string;
  query: string;
  role: RoleName;
  asOfDate: string;
  answer: string;
  streaming: boolean;
  stageLabel: string;
  metadata: QueryMetadataEnvelope | null;
  error: string | null;
}

export interface DocumentRecord {
  id: string;
  tenant_id: string;
  doc_code: string;
  version: string;
  title: string;
  filename: string;
  storage_path: string;
  category: string;
  access_roles: string[];
  effective_from: string;
  effective_to: string | null;
  supersedes_doc_id: string | null;
  supersedes_doc_code: string | null;
  supersedes_version: string | null;
  page_count: number;
  chunk_count: number;
  created_at: string;
}

export interface DocumentsListResponse {
  tenant_id: string;
  role: string;
  count: number;
  documents: DocumentRecord[];
}

export interface DiffLineDTO {
  kind: "header" | "context" | "removed" | "added" | string;
  text: string;
  old_line?: number;
  new_line?: number;
}

export interface PolicyDiffResponse {
  old_doc_id: string;
  old_doc_code: string;
  old_version: string;
  old_title: string;
  old_effective_range: string;
  new_doc_id: string;
  new_doc_code: string;
  new_version: string;
  new_title: string;
  new_effective_range: string;
  diff_lines: DiffLineDTO[];
  unified_diff: string;
}

export interface UploadDocumentResponse {
  document_id: string;
  doc_code: string;
  version: string;
  page_count: number;
  chunk_count: number;
  status: string;
}

export interface EvalVersionMetrics {
  version: string;
  label: string;
  recall_at_5: number;
  mrr_at_5: number;
  ndcg_at_5: number;
  retrieval_fact_coverage?: number;
  faithfulness: number;
  faithfulness_measured?: boolean;
  answer_correctness?: number | null;
  abstention_f1: number;
  rbac_leak_rate: number;
  rbac_leaks?: number;
  pass_rate?: number;
  avg_latency_ms?: number;
}

export interface EvalCaseResult {
  id: string;
  category: string;
  role: string;
  as_of_date: string;
  query: string;
  v1_passed?: boolean;
  v4_passed?: boolean;
  v1_reason?: string;
  v4_reason?: string;
  v1_docs?: string[];
  v4_docs?: string[];
}

export interface EvalsResponse {
  status: "not_run" | "ready";
  summary: {
    generated_at?: string;
    dataset_size?: number;
    answerable_count?: number;
    rbac_test_count?: number;
    abstention_test_count?: number;
    generation_eval_sample_size?: number;
    llm_provider?: string;
    llm_model?: string;
    versions?: EvalVersionMetrics[];
  } | null;
  cases: EvalCaseResult[];
}

export interface AuditLogEntry {
  id: string;
  tenant_id: string;
  user_role: string;
  query_text: string;
  as_of_date: string;
  cache_tier: CacheTier | string;
  cache_key: string;
  rls_role_claim: string;
  chunks_retrieved: number;
  chunks_superseded: number;
  abstained: boolean;
  latency_ms: number;
  created_at: string;
}

export interface RoleCacheStats {
  role: string;
  exact_hits: number;
  semantic_hits: number;
  misses: number;
}

export interface RedisKeyMetadata {
  key: string;
  tier: "EXACT" | "SEMANTIC" | string;
  tenant: string;
  role: string;
  as_of_date: string;
  ttl_seconds: number;
  entry_count: number;
}

export interface K6ModeMetrics {
  vus: number;
  total_requests?: number;
  rps: number;
  p50_ms: number;
  p95_ms: number;
  p99_ms: number;
  error_rate: number;
  cache_hit_rate?: number;
  exact_hits?: number;
  semantic_hits?: number;
  cache_misses?: number;
  rls_leak_count: number;
  singleflight_coalesced?: number;
  benchmark_mode?: string;
}

export interface K6Summary {
  generated_at?: string;
  cache_off?: K6ModeMetrics;
  cache_on?: K6ModeMetrics;
}

export interface AuditResponse {
  audit_logs: AuditLogEntry[];
  redis: {
    stats_by_role: Record<string, RoleCacheStats>;
    active_keys: RedisKeyMetadata[];
  };
  k6_summary: K6Summary | null;
}
