package db

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

// ErrForbiddenOrNotFound indicates an RLS query returned zero rows for the caller's JWT role/tenant.
var ErrForbiddenOrNotFound = errors.New("document not accessible for current role")

// DocumentRecord represents an RLS-visible policy or contract document with lineage metadata.
type DocumentRecord struct {
	ID                 string   `json:"id"`
	TenantID           string   `json:"tenant_id"`
	DocCode            string   `json:"doc_code"`
	Version            string   `json:"version"`
	Title              string   `json:"title"`
	Filename           string   `json:"filename"`
	StoragePath        string   `json:"storage_path"`
	Category           string   `json:"category"`
	AccessRoles        []string `json:"access_roles"`
	EffectiveFrom      string   `json:"effective_from"`
	EffectiveTo        *string  `json:"effective_to"`
	SupersedesDocID    *string  `json:"supersedes_doc_id"`
	SupersedesDocCode  *string  `json:"supersedes_doc_code"`
	SupersedesVersion  *string  `json:"supersedes_version"`
	PageCount          int      `json:"page_count"`
	ChunkCount         int      `json:"chunk_count"`
	CreatedAt          string   `json:"created_at"`
}

// AuditLogEntry represents a row in Postgres audit_logs.
type AuditLogEntry struct {
	ID               string  `json:"id,omitempty"`
	TenantID         string  `json:"tenant_id"`
	UserRole         string  `json:"user_role"`
	QueryText        string  `json:"query_text"`
	AsOfDate         string  `json:"as_of_date"`
	CacheTier        string  `json:"cache_tier"`
	CacheKey         string  `json:"cache_key"`
	RLSRoleClaim     string  `json:"rls_role_claim"`
	ChunksRetrieved  int     `json:"chunks_retrieved"`
	ChunksSuperseded int     `json:"chunks_superseded"`
	Abstained        bool    `json:"abstained"`
	LatencyMS        float64 `json:"latency_ms"`
	CreatedAt        string  `json:"created_at,omitempty"`
}

// Store wraps a restricted pgxpool strictly authenticating as non-superuser docmind_app.
type Store struct {
	pool *pgxpool.Pool
}

// NewStore opens a pgxpool connection and verifies the DB role lacks superuser/bypassrls.
func NewStore(ctx context.Context, dsn string) (*Store, error) {
	pool, err := pgxpool.New(ctx, dsn)
	if err != nil {
		return nil, fmt.Errorf("create pgx pool: %w", err)
	}
	s := &Store{pool: pool}
	if err := s.AssertRestrictedRole(ctx); err != nil {
		pool.Close()
		return nil, err
	}
	return s, nil
}

// Close closes the underlying pool.
func (s *Store) Close() {
	s.pool.Close()
}

// Ping checks database reachability.
func (s *Store) Ping(ctx context.Context) error {
	var ok int
	return s.pool.QueryRow(ctx, "SELECT 1").Scan(&ok)
}

// AssertRestrictedRole fails startup if DATABASE_APP_URL connects as superuser or bypassrls.
func (s *Store) AssertRestrictedRole(ctx context.Context) error {
	var roleName string
	var isSuper, bypassRLS bool
	err := s.pool.QueryRow(ctx, `
		SELECT current_user, rolsuper, rolbypassrls
		FROM pg_roles
		WHERE rolname = current_user
	`).Scan(&roleName, &isSuper, &bypassRLS)
	if err != nil {
		return fmt.Errorf("verify app db role privileges: %w", err)
	}
	if isSuper || bypassRLS {
		return fmt.Errorf("unsafe gateway db role %q: rolsuper=%v rolbypassrls=%v (RLS must not be bypassed)", roleName, isSuper, bypassRLS)
	}
	return nil
}

// WithRLSTx executes fn inside a transaction carrying SET LOCAL app.tenant_id and app.user_role.
func (s *Store) WithRLSTx(ctx context.Context, tenantID, userRole string, fn func(pgx.Tx) error) error {
	if tenantID == "" || userRole == "" {
		return fmt.Errorf("tenantID and userRole are mandatory for RLS transactions")
	}
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return err
	}
	defer func() {
		_ = tx.Rollback(ctx)
	}()

	if _, err := tx.Exec(ctx, "SELECT set_config('app.tenant_id', $1, true)", tenantID); err != nil {
		return err
	}
	if _, err := tx.Exec(ctx, "SELECT set_config('app.user_role', $1, true)", userRole); err != nil {
		return err
	}
	if err := fn(tx); err != nil {
		return err
	}
	return tx.Commit(ctx)
}

// ListDocuments returns all documents visible under PostgreSQL RLS for tenantID/userRole.
func (s *Store) ListDocuments(ctx context.Context, tenantID, userRole string) ([]DocumentRecord, error) {
	docs := make([]DocumentRecord, 0)
	err := s.WithRLSTx(ctx, tenantID, userRole, func(tx pgx.Tx) error {
		rows, err := tx.Query(ctx, `
			SELECT
				d.id::text,
				d.tenant_id,
				d.doc_code,
				d.version,
				d.title,
				d.filename,
				d.storage_path,
				d.category,
				d.access_roles,
				d.effective_from::text,
				d.effective_to::text,
				d.supersedes_doc_id::text,
				prev.doc_code,
				prev.version,
				d.page_count,
				(SELECT count(*)::int FROM chunks c WHERE c.document_id = d.id) AS chunk_count,
				d.created_at
			FROM documents d
			LEFT JOIN documents prev ON prev.id = d.supersedes_doc_id
			ORDER BY d.doc_code ASC, d.version ASC
		`)
		if err != nil {
			return err
		}
		defer rows.Close()

		for rows.Next() {
			var rec DocumentRecord
			var createdAt time.Time
			if err := rows.Scan(
				&rec.ID,
				&rec.TenantID,
				&rec.DocCode,
				&rec.Version,
				&rec.Title,
				&rec.Filename,
				&rec.StoragePath,
				&rec.Category,
				&rec.AccessRoles,
				&rec.EffectiveFrom,
				&rec.EffectiveTo,
				&rec.SupersedesDocID,
				&rec.SupersedesDocCode,
				&rec.SupersedesVersion,
				&rec.PageCount,
				&rec.ChunkCount,
				&createdAt,
			); err != nil {
				return err
			}
			rec.CreatedAt = createdAt.UTC().Format(time.RFC3339)
			docs = append(docs, rec)
		}
		return rows.Err()
	})
	return docs, err
}

// GetDocumentForPDF checks RLS visibility for docID before returning filename/storage metadata.
func (s *Store) GetDocumentForPDF(ctx context.Context, tenantID, userRole, docID string) (*DocumentRecord, error) {
	var rec DocumentRecord
	var found bool
	err := s.WithRLSTx(ctx, tenantID, userRole, func(tx pgx.Tx) error {
		row := tx.QueryRow(ctx, `
			SELECT id::text, tenant_id, doc_code, version, title, filename, storage_path, access_roles
			FROM documents
			WHERE id = $1::uuid
		`, docID)
		err := row.Scan(
			&rec.ID,
			&rec.TenantID,
			&rec.DocCode,
			&rec.Version,
			&rec.Title,
			&rec.Filename,
			&rec.StoragePath,
			&rec.AccessRoles,
		)
		if errors.Is(err, pgx.ErrNoRows) {
			return nil
		}
		if err != nil {
			return err
		}
		found = true
		return nil
	})
	if err != nil {
		return nil, err
	}
	if !found {
		return nil, ErrForbiddenOrNotFound
	}
	return &rec, nil
}

// InsertAuditLog persists one completed query event to audit_logs using docmind_app.
func (s *Store) InsertAuditLog(ctx context.Context, entry AuditLogEntry) error {
	_, err := s.pool.Exec(ctx, `
		INSERT INTO audit_logs (
			tenant_id, user_role, query_text, as_of_date, cache_tier,
			cache_key, rls_role_claim, chunks_retrieved, chunks_superseded,
			abstained, latency_ms
		)
		VALUES ($1, $2, $3, $4::date, $5, $6, $7, $8, $9, $10, $11)
	`,
		entry.TenantID,
		entry.UserRole,
		entry.QueryText,
		entry.AsOfDate,
		entry.CacheTier,
		entry.CacheKey,
		entry.RLSRoleClaim,
		entry.ChunksRetrieved,
		entry.ChunksSuperseded,
		entry.Abstained,
		entry.LatencyMS,
	)
	return err
}

// ListAuditLogs returns the most recent audit_logs entries for tenantID.
func (s *Store) ListAuditLogs(ctx context.Context, tenantID string, limit int) ([]AuditLogEntry, error) {
	if limit <= 0 || limit > 500 {
		limit = 100
	}
	rows, err := s.pool.Query(ctx, `
		SELECT
			id::text, tenant_id, user_role, query_text, as_of_date::text,
			cache_tier, cache_key, rls_role_claim, chunks_retrieved,
			chunks_superseded, abstained, latency_ms, created_at
		FROM audit_logs
		WHERE tenant_id = $1
		ORDER BY created_at DESC
		LIMIT $2
	`, tenantID, limit)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	entries := make([]AuditLogEntry, 0)
	for rows.Next() {
		var e AuditLogEntry
		var createdAt time.Time
		if err := rows.Scan(
			&e.ID,
			&e.TenantID,
			&e.UserRole,
			&e.QueryText,
			&e.AsOfDate,
			&e.CacheTier,
			&e.CacheKey,
			&e.RLSRoleClaim,
			&e.ChunksRetrieved,
			&e.ChunksSuperseded,
			&e.Abstained,
			&e.LatencyMS,
			&createdAt,
		); err != nil {
			return nil, err
		}
		e.CreatedAt = createdAt.UTC().Format(time.RFC3339)
		entries = append(entries, e)
	}
	return entries, rows.Err()
}
