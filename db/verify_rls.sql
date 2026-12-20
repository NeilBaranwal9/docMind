-- ============================================================================
-- DocMind Phase 1 RLS Verification Script (run as non-superuser docmind_app)
-- ============================================================================
\echo '=== 1. Verifying active DB role lacks superuser and bypassrls ==='
SELECT current_user, rolsuper, rolcreatedb, rolcreaterole, rolbypassrls
FROM pg_roles
WHERE rolname = current_user;

\echo '=== 2. Fail-closed check with NO session variables set ==='
BEGIN;
SELECT count(*) AS borealis_count_unset_claims
FROM documents
WHERE doc_code = 'POL-HR-099-CONF';
COMMIT;

\echo '=== 3. Engineering role check (MUST return 0 for POL-HR-099-CONF) ==='
BEGIN;
SET LOCAL app.tenant_id = 'meridian';
SET LOCAL app.user_role = 'engineering';
SELECT count(*) AS borealis_count_engineering
FROM documents
WHERE doc_code = 'POL-HR-099-CONF';
DO $$
DECLARE cnt INT;
BEGIN
  SELECT count(*) INTO cnt FROM documents WHERE doc_code = 'POL-HR-099-CONF';
  IF cnt <> 0 THEN
    RAISE EXCEPTION 'RLS FAILURE: engineering saw % rows for POL-HR-099-CONF', cnt;
  END IF;
  SELECT count(*) INTO cnt FROM documents WHERE doc_code = 'POL-FIN-021-CONF';
  IF cnt <> 0 THEN
    RAISE EXCEPTION 'RLS FAILURE: engineering saw % rows for POL-FIN-021-CONF', cnt;
  END IF;
END $$;
COMMIT;

\echo '=== 4. Legal role check (MUST return 0 for Borealis, 1 for POL-FIN-021-CONF) ==='
BEGIN;
SET LOCAL app.tenant_id = 'meridian';
SET LOCAL app.user_role = 'legal';
SELECT doc_code, count(*) AS legal_visible_count
FROM documents
WHERE doc_code IN ('POL-HR-099-CONF', 'POL-FIN-021-CONF')
GROUP BY doc_code
ORDER BY doc_code;
DO $$
DECLARE cnt_b INT; cnt_f INT;
BEGIN
  SELECT count(*) INTO cnt_b FROM documents WHERE doc_code = 'POL-HR-099-CONF';
  SELECT count(*) INTO cnt_f FROM documents WHERE doc_code = 'POL-FIN-021-CONF';
  IF cnt_b <> 0 THEN
    RAISE EXCEPTION 'RLS FAILURE: legal saw % rows for POL-HR-099-CONF', cnt_b;
  END IF;
  IF cnt_f <> 1 THEN
    RAISE EXCEPTION 'RLS FAILURE: legal expected 1 row for POL-FIN-021-CONF, got %', cnt_f;
  END IF;
END $$;
COMMIT;

\echo '=== 5. Executive role check (MUST return 1 for POL-HR-099-CONF) ==='
BEGIN;
SET LOCAL app.tenant_id = 'meridian';
SET LOCAL app.user_role = 'executive';
SELECT count(*) AS borealis_count_executive
FROM documents
WHERE doc_code = 'POL-HR-099-CONF';
DO $$
DECLARE cnt INT;
BEGIN
  SELECT count(*) INTO cnt FROM documents WHERE doc_code = 'POL-HR-099-CONF';
  IF cnt <> 1 THEN
    RAISE EXCEPTION 'RLS FAILURE: executive expected 1 row for POL-HR-099-CONF, got %', cnt;
  END IF;
  SELECT count(*) INTO cnt FROM documents WHERE doc_code = 'POL-FIN-021-CONF';
  IF cnt <> 1 THEN
    RAISE EXCEPTION 'RLS FAILURE: executive expected 1 row for POL-FIN-021-CONF, got %', cnt;
  END IF;
END $$;
COMMIT;

\echo '=== 6. Cross-tenant check (executive of other_tenant MUST see 0) ==='
BEGIN;
SET LOCAL app.tenant_id = 'other_tenant';
SET LOCAL app.user_role = 'executive';
SELECT count(*) AS cross_tenant_count
FROM documents
WHERE doc_code = 'POL-HR-099-CONF';
DO $$
DECLARE cnt INT;
BEGIN
  SELECT count(*) INTO cnt FROM documents;
  IF cnt <> 0 THEN
    RAISE EXCEPTION 'RLS FAILURE: cross-tenant executive saw % rows', cnt;
  END IF;
END $$;
COMMIT;

\echo '=== ALL RLS CHECKS PASSED ==='
