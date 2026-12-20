-- ============================================================================
-- DocMind Schema Migration 002: Strict PostgreSQL Row-Level Security (RLS)
-- ============================================================================
-- Non-superuser runtime role used by the Python RAG worker for ALL query reads.
-- Only migrations and ingestion connect as the admin owner role.
-- Rotate password in production with:
--   ALTER ROLE docmind_app WITH PASSWORD '<strong-secret>';

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'docmind_app') THEN
    CREATE ROLE docmind_app
      LOGIN
      PASSWORD 'docmind_app_local_dev'
      NOSUPERUSER
      NOCREATEDB
      NOCREATEROLE
      NOBYPASSRLS;
  ELSE
    ALTER ROLE docmind_app
      LOGIN
      NOSUPERUSER
      NOCREATEDB
      NOCREATEROLE
      NOBYPASSRLS;
  END IF;
END
$$;

-- Helper function mapping active app.user_role to explicit allowed access tags
CREATE OR REPLACE FUNCTION allowed_access_tags(role_name TEXT) RETURNS TEXT[] AS $$
BEGIN
  CASE role_name
    WHEN 'executive'   THEN RETURN ARRAY['public_employee', 'engineering', 'legal', 'executive'];
    WHEN 'legal'       THEN RETURN ARRAY['public_employee', 'legal'];
    WHEN 'engineering' THEN RETURN ARRAY['public_employee', 'engineering'];
    ELSE                    RETURN ARRAY['public_employee'];
  END CASE;
END;
$$ LANGUAGE plpgsql IMMUTABLE;

-- Enable AND Force RLS on both documents and chunks
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE documents FORCE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks FORCE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS chunks_rls_policy ON chunks;
CREATE POLICY chunks_rls_policy ON chunks
  FOR SELECT TO docmind_app
  USING (
    tenant_id = current_setting('app.tenant_id', true)
    AND access_roles && allowed_access_tags(current_setting('app.user_role', true))
  );

DROP POLICY IF EXISTS documents_rls_policy ON documents;
CREATE POLICY documents_rls_policy ON documents
  FOR SELECT TO docmind_app
  USING (
    tenant_id = current_setting('app.tenant_id', true)
    AND access_roles && allowed_access_tags(current_setting('app.user_role', true))
  );

-- Least-privilege grants for docmind_app
GRANT USAGE ON SCHEMA public TO docmind_app;
GRANT SELECT ON documents, chunks TO docmind_app;
GRANT SELECT, INSERT ON audit_logs TO docmind_app;
GRANT EXECUTE ON FUNCTION allowed_access_tags(TEXT) TO docmind_app;
GRANT EXECUTE ON FUNCTION is_valid_bbox(JSONB) TO docmind_app;
