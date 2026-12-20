-- ============================================================================
-- DocMind Schema Migration 003: RLS-Scoped Hybrid Search & Supersession SQL
-- ============================================================================
-- Both functions are SECURITY INVOKER so PostgreSQL enforces Row-Level Security
-- strictly under the caller's role (docmind_app) and transaction-local session
-- claims (app.tenant_id, app.user_role).

CREATE OR REPLACE FUNCTION hybrid_search_chunks(
  p_query_text TEXT,
  p_query_embedding vector(384),
  p_as_of_date DATE,
  p_vector_limit INT DEFAULT 40,
  p_bm25_limit INT DEFAULT 40,
  p_result_limit INT DEFAULT 30,
  p_rrf_k INT DEFAULT 60
)
RETURNS TABLE (
  chunk_id UUID,
  document_id UUID,
  doc_code TEXT,
  title TEXT,
  version TEXT,
  section_header TEXT,
  content TEXT,
  content_type TEXT,
  page_number INT,
  bbox JSONB,
  access_roles TEXT[],
  effective_from DATE,
  effective_to DATE,
  supersedes_doc_id UUID,
  vector_rank INT,
  bm25_rank INT,
  vector_sim DOUBLE PRECISION,
  bm25_score DOUBLE PRECISION,
  rrf_score DOUBLE PRECISION
)
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
DECLARE
  v_tenant_id TEXT := current_setting('app.tenant_id', true);
  v_user_role TEXT := current_setting('app.user_role', true);
  v_strict_tsquery TSQUERY;
  v_or_tsquery TSQUERY;
  v_active_tsquery TSQUERY;
  v_plain_text TEXT;
  v_strict_hits INT := 0;
BEGIN
  IF v_tenant_id IS NULL OR v_tenant_id = '' THEN
    RAISE EXCEPTION 'RLS session variable app.tenant_id must be set via SET LOCAL before hybrid_search_chunks';
  END IF;
  IF v_user_role IS NULL OR v_user_role = '' THEN
    RAISE EXCEPTION 'RLS session variable app.user_role must be set via SET LOCAL before hybrid_search_chunks';
  END IF;

  -- Prevent pgvector post-filtering recall collapse when RLS + temporal filters drop most rows
  PERFORM set_config('hnsw.iterative_scan', 'relaxed_order', true);
  PERFORM set_config('hnsw.ef_search', '100', true);

  v_strict_tsquery := websearch_to_tsquery('english', coalesce(p_query_text, ''));
  v_plain_text := plainto_tsquery('english', coalesce(p_query_text, ''))::text;

  IF v_plain_text IS NOT NULL AND v_plain_text <> '' THEN
    v_or_tsquery := to_tsquery('english', replace(v_plain_text, ' & ', ' | '));
  ELSE
    v_or_tsquery := NULL;
  END IF;

  IF v_strict_tsquery IS NOT NULL AND numnode(v_strict_tsquery) > 0 THEN
    SELECT count(*) INTO v_strict_hits
    FROM chunks c
    WHERE c.effective_from <= p_as_of_date
      AND (c.effective_to IS NULL OR c.effective_to >= p_as_of_date)
      AND c.tsv @@ v_strict_tsquery;
  END IF;

  IF v_strict_hits > 0 THEN
    v_active_tsquery := v_strict_tsquery;
  ELSE
    v_active_tsquery := v_or_tsquery;
  END IF;

  RETURN QUERY
  WITH vector_candidates AS (
    SELECT
      c.id AS vc_chunk_id,
      (1.0 - (c.embedding <=> p_query_embedding))::double precision AS vc_sim,
      ROW_NUMBER() OVER (ORDER BY c.embedding <=> p_query_embedding ASC)::int AS vc_rank
    FROM chunks c
    WHERE c.effective_from <= p_as_of_date
      AND (c.effective_to IS NULL OR c.effective_to >= p_as_of_date)
    ORDER BY c.embedding <=> p_query_embedding ASC
    LIMIT GREATEST(p_vector_limit, 1)
  ),
  bm25_candidates AS (
    SELECT
      c.id AS bc_chunk_id,
      ts_rank_cd(c.tsv, v_active_tsquery, 32)::double precision AS bc_score,
      ROW_NUMBER() OVER (ORDER BY ts_rank_cd(c.tsv, v_active_tsquery, 32) DESC, c.id ASC)::int AS bc_rank
    FROM chunks c
    WHERE v_active_tsquery IS NOT NULL
      AND numnode(v_active_tsquery) > 0
      AND c.effective_from <= p_as_of_date
      AND (c.effective_to IS NULL OR c.effective_to >= p_as_of_date)
      AND c.tsv @@ v_active_tsquery
    ORDER BY ts_rank_cd(c.tsv, v_active_tsquery, 32) DESC, c.id ASC
    LIMIT GREATEST(p_bm25_limit, 1)
  ),
  rrf_fused AS (
    SELECT
      COALESCE(v.vc_chunk_id, b.bc_chunk_id) AS rf_chunk_id,
      v.vc_rank AS rf_vector_rank,
      b.bc_rank AS rf_bm25_rank,
      COALESCE(v.vc_sim, 0.0)::double precision AS rf_vector_sim,
      COALESCE(b.bc_score, 0.0)::double precision AS rf_bm25_score,
      (
        COALESCE(1.0 / (p_rrf_k + v.vc_rank), 0.0) +
        COALESCE(1.0 / (p_rrf_k + b.bc_rank), 0.0)
      )::double precision AS rf_rrf_score
    FROM vector_candidates v
    FULL OUTER JOIN bm25_candidates b
      ON v.vc_chunk_id = b.bc_chunk_id
  )
  SELECT
    c.id AS chunk_id,
    c.document_id,
    d.doc_code,
    d.title,
    d.version,
    c.section_header,
    c.content,
    c.content_type,
    c.page_number,
    c.bbox,
    c.access_roles,
    c.effective_from,
    c.effective_to,
    d.supersedes_doc_id,
    r.rf_vector_rank AS vector_rank,
    r.rf_bm25_rank AS bm25_rank,
    r.rf_vector_sim AS vector_sim,
    r.rf_bm25_score AS bm25_score,
    r.rf_rrf_score AS rrf_score
  FROM rrf_fused r
  INNER JOIN chunks c ON c.id = r.rf_chunk_id
  INNER JOIN documents d ON d.id = c.document_id
  ORDER BY r.rf_rrf_score DESC, r.rf_vector_sim DESC
  LIMIT GREATEST(p_result_limit, 1);
END;
$$;

CREATE OR REPLACE FUNCTION find_superseded_matches(
  p_query_embedding vector(384),
  p_as_of_date DATE,
  p_min_sim DOUBLE PRECISION DEFAULT 0.55,
  p_limit INT DEFAULT 5
)
RETURNS TABLE (
  old_chunk_id UUID,
  old_doc_id UUID,
  old_doc_code TEXT,
  old_title TEXT,
  old_version TEXT,
  old_section_header TEXT,
  old_excerpt TEXT,
  old_effective_from DATE,
  old_effective_to DATE,
  old_page_number INT,
  old_bbox JSONB,
  vector_sim DOUBLE PRECISION,
  new_doc_id UUID,
  new_doc_code TEXT,
  new_title TEXT,
  new_version TEXT,
  new_effective_from DATE,
  new_effective_to DATE
)
LANGUAGE plpgsql
SECURITY INVOKER
AS $$
DECLARE
  v_tenant_id TEXT := current_setting('app.tenant_id', true);
  v_user_role TEXT := current_setting('app.user_role', true);
BEGIN
  IF v_tenant_id IS NULL OR v_tenant_id = '' THEN
    RAISE EXCEPTION 'RLS session variable app.tenant_id must be set via SET LOCAL before find_superseded_matches';
  END IF;
  IF v_user_role IS NULL OR v_user_role = '' THEN
    RAISE EXCEPTION 'RLS session variable app.user_role must be set via SET LOCAL before find_superseded_matches';
  END IF;

  PERFORM set_config('hnsw.iterative_scan', 'relaxed_order', true);
  PERFORM set_config('hnsw.ef_search', '100', true);

  RETURN QUERY
  SELECT
    c.id AS old_chunk_id,
    d.id AS old_doc_id,
    d.doc_code AS old_doc_code,
    d.title AS old_title,
    d.version AS old_version,
    c.section_header AS old_section_header,
    c.content AS old_excerpt,
    c.effective_from AS old_effective_from,
    c.effective_to AS old_effective_to,
    c.page_number AS old_page_number,
    c.bbox AS old_bbox,
    (1.0 - (c.embedding <=> p_query_embedding))::double precision AS vector_sim,
    newer.id AS new_doc_id,
    newer.doc_code AS new_doc_code,
    newer.title AS new_title,
    newer.version AS new_version,
    newer.effective_from AS new_effective_from,
    newer.effective_to AS new_effective_to
  FROM chunks c
  INNER JOIN documents d ON d.id = c.document_id
  LEFT JOIN LATERAL (
    SELECT nd.id, nd.doc_code, nd.title, nd.version, nd.effective_from, nd.effective_to
    FROM documents nd
    WHERE nd.supersedes_doc_id = d.id
      AND nd.effective_from <= p_as_of_date
      AND (nd.effective_to IS NULL OR nd.effective_to >= p_as_of_date)
    ORDER BY nd.effective_from DESC
    LIMIT 1
  ) newer ON TRUE
  WHERE (
    (c.effective_to IS NOT NULL AND c.effective_to < p_as_of_date)
    OR newer.id IS NOT NULL
  )
    AND (1.0 - (c.embedding <=> p_query_embedding)) >= p_min_sim
  ORDER BY c.embedding <=> p_query_embedding ASC
  LIMIT GREATEST(p_limit, 1);
END;
$$;

GRANT EXECUTE ON FUNCTION hybrid_search_chunks(TEXT, vector(384), DATE, INT, INT, INT, INT) TO docmind_app;
GRANT EXECUTE ON FUNCTION find_superseded_matches(vector(384), DATE, DOUBLE PRECISION, INT) TO docmind_app;
