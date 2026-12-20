-- ============================================================================
-- DocMind Schema Migration 001: Core Tables, pgvector HNSW & Temporal Indexes
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Validates top-left normalized PDF bounding boxes:
-- {"x0": float, "y0": float, "x1": float, "y1": float, "page_width": float, "page_height": float}
CREATE OR REPLACE FUNCTION is_valid_bbox(b JSONB) RETURNS BOOLEAN AS $$
BEGIN
  IF b IS NULL OR jsonb_typeof(b) <> 'object' THEN
    RETURN FALSE;
  END IF;
  IF NOT (b ?& ARRAY['x0', 'y0', 'x1', 'y1', 'page_width', 'page_height']) THEN
    RETURN FALSE;
  END IF;
  IF jsonb_typeof(b->'x0') <> 'number'
     OR jsonb_typeof(b->'y0') <> 'number'
     OR jsonb_typeof(b->'x1') <> 'number'
     OR jsonb_typeof(b->'y1') <> 'number'
     OR jsonb_typeof(b->'page_width') <> 'number'
     OR jsonb_typeof(b->'page_height') <> 'number' THEN
    RETURN FALSE;
  END IF;
  RETURN (
    (b->>'x0')::double precision >= 0.0
    AND (b->>'x0')::double precision < (b->>'x1')::double precision
    AND (b->>'x1')::double precision <= 1.0
    AND (b->>'y0')::double precision >= 0.0
    AND (b->>'y0')::double precision < (b->>'y1')::double precision
    AND (b->>'y1')::double precision <= 1.0
    AND (b->>'page_width')::double precision > 0.0
    AND (b->>'page_height')::double precision > 0.0
  );
END;
$$ LANGUAGE plpgsql IMMUTABLE;

CREATE TABLE IF NOT EXISTS documents (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id TEXT NOT NULL DEFAULT 'meridian',
  doc_code TEXT NOT NULL,
  version TEXT NOT NULL,
  title TEXT NOT NULL,
  filename TEXT NOT NULL,
  storage_path TEXT NOT NULL,
  category TEXT NOT NULL,
  access_roles TEXT[] NOT NULL,
  effective_from DATE NOT NULL,
  effective_to DATE,
  supersedes_doc_id UUID REFERENCES documents(id) ON DELETE SET NULL,
  page_count INT NOT NULL CHECK (page_count >= 1),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT documents_unique_tenant_code_version UNIQUE (tenant_id, doc_code, version),
  CONSTRAINT documents_valid_effective_range CHECK (effective_to IS NULL OR effective_to >= effective_from),
  CONSTRAINT documents_nonempty_access_roles CHECK (array_length(access_roles, 1) >= 1)
);

CREATE TABLE IF NOT EXISTS chunks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id TEXT NOT NULL DEFAULT 'meridian',
  document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
  chunk_index INT NOT NULL CHECK (chunk_index >= 0),
  section_header TEXT NOT NULL,
  content TEXT NOT NULL,
  content_type TEXT NOT NULL DEFAULT 'paragraph' CHECK (content_type IN ('paragraph', 'table', 'clause')),
  page_number INT NOT NULL CHECK (page_number >= 1),
  bbox JSONB NOT NULL CHECK (is_valid_bbox(bbox)),
  access_roles TEXT[] NOT NULL,
  effective_from DATE NOT NULL,
  effective_to DATE,
  embedding vector(384) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', coalesce(section_header, '') || ' ' || content)) STORED,
  CONSTRAINT chunks_unique_doc_index UNIQUE (document_id, chunk_index),
  CONSTRAINT chunks_valid_effective_range CHECK (effective_to IS NULL OR effective_to >= effective_from),
  CONSTRAINT chunks_nonempty_access_roles CHECK (array_length(access_roles, 1) >= 1)
);

CREATE TABLE IF NOT EXISTS audit_logs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id TEXT NOT NULL,
  user_role TEXT NOT NULL,
  query_text TEXT NOT NULL,
  as_of_date DATE NOT NULL,
  cache_tier TEXT NOT NULL CHECK (cache_tier IN ('EXACT_HIT', 'SEMANTIC_HIT', 'MISS')),
  cache_key TEXT NOT NULL,
  rls_role_claim TEXT NOT NULL,
  chunks_retrieved INT NOT NULL CHECK (chunks_retrieved >= 0),
  chunks_superseded INT NOT NULL CHECK (chunks_superseded >= 0),
  abstained BOOLEAN NOT NULL,
  latency_ms DOUBLE PRECISION NOT NULL CHECK (latency_ms >= 0.0),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Required Retrieval & Security Indexes
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw
  ON chunks USING hnsw (embedding vector_cosine_ops)
  WITH (m = 16, ef_construction = 64);

CREATE INDEX IF NOT EXISTS idx_chunks_tsv_gin
  ON chunks USING GIN (tsv);

CREATE INDEX IF NOT EXISTS idx_chunks_access_roles_gin
  ON chunks USING GIN (access_roles);

CREATE INDEX IF NOT EXISTS idx_chunks_temporal
  ON chunks (tenant_id, effective_from, effective_to);

-- Supporting Relational & Audit Indexes
CREATE INDEX IF NOT EXISTS idx_chunks_document_id
  ON chunks (document_id);

CREATE INDEX IF NOT EXISTS idx_documents_access_roles_gin
  ON documents USING GIN (access_roles);

CREATE INDEX IF NOT EXISTS idx_documents_supersedes_doc_id
  ON documents (supersedes_doc_id);

CREATE INDEX IF NOT EXISTS idx_documents_temporal
  ON documents (tenant_id, effective_from, effective_to);

CREATE INDEX IF NOT EXISTS idx_audit_logs_created_at
  ON audit_logs (created_at DESC);

CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant_role_created
  ON audit_logs (tenant_id, user_role, created_at DESC);
