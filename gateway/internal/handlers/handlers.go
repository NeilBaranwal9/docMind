package handlers

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/google/uuid"
	"github.com/meridian/docmind/gateway/internal/auth"
	"github.com/meridian/docmind/gateway/internal/cache"
	"github.com/meridian/docmind/gateway/internal/config"
	"github.com/meridian/docmind/gateway/internal/db"
	"github.com/meridian/docmind/gateway/internal/grpcclient"
	"github.com/meridian/docmind/gateway/internal/middleware"
	"github.com/meridian/docmind/gateway/internal/pb"
	"github.com/meridian/docmind/gateway/internal/singleflight"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/status"
)

// Server wires all HTTP/SSE handlers to gateway dependencies.
type Server struct {
	cfg       *config.Config
	jwtSvc    *auth.Service
	cache     *cache.RedisCache
	store     *db.Store
	grpcCli   *grpcclient.Client
	metrics   *middleware.Metrics
	coalescer *singleflight.Coalescer[*queryOutcome]
}

type queryOutcome struct {
	payload     cache.CachedPayload
	cacheTier   string
	cacheKey    string
	semanticSim float64
}

// NewServer constructs a handlers Server.
func NewServer(
	cfg *config.Config,
	jwtSvc *auth.Service,
	redisCache *cache.RedisCache,
	store *db.Store,
	grpcCli *grpcclient.Client,
	metrics *middleware.Metrics,
) *Server {
	return &Server{
		cfg:       cfg,
		jwtSvc:    jwtSvc,
		cache:     redisCache,
		store:     store,
		grpcCli:   grpcCli,
		metrics:   metrics,
		coalescer: singleflight.New[*queryOutcome](),
	}
}

// Health handles GET /health.
func (s *Server) Health(w http.ResponseWriter, r *http.Request) {
	ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
	defer cancel()

	pgStatus := "ok"
	redisStatus := "ok"
	code := http.StatusOK

	if err := s.store.Ping(ctx); err != nil {
		pgStatus = "error: " + err.Error()
		code = http.StatusServiceUnavailable
	}
	if err := s.cache.Ping(ctx); err != nil {
		redisStatus = "error: " + err.Error()
		code = http.StatusServiceUnavailable
	}
	overall := "healthy"
	if code != http.StatusOK {
		overall = "degraded"
	}
	writeJSON(w, code, map[string]any{
		"status":      overall,
		"postgres":    pgStatus,
		"redis":       redisStatus,
		"grpc_target": s.grpcCli.Target(),
	})
}

// Metrics handles GET /metrics.
func (s *Server) Metrics(w http.ResponseWriter, r *http.Request) {
	promhttp.Handler().ServeHTTP(w, r)
}

type switchRoleRequest struct {
	Role string `json:"role"`
}

// SwitchRole handles POST /api/auth/switch-role.
func (s *Server) SwitchRole(w http.ResponseWriter, r *http.Request) {
	var req switchRoleRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON body"})
		return
	}
	resp, err := s.jwtSvc.IssueRoleToken(req.Role)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, resp)
}

type queryRequest struct {
	Query         string `json:"query"`
	AsOfDate      string `json:"as_of_date"`
	TopK          int32  `json:"top_k"`
	AblationMode  string `json:"ablation_mode"`
	BypassCache   bool   `json:"bypass_cache"`
	RetrievalOnly bool   `json:"retrieval_only"`
}

type sseMetadataEnvelope struct {
	cache.CachedPayload
	CacheTier               string  `json:"cache_tier"`
	CacheKey                string  `json:"cache_key"`
	SemanticCacheSimilarity float64 `json:"semantic_cache_similarity"`
	Coalesced               bool    `json:"coalesced"`
	TotalLatencyMS          float64 `json:"total_latency_ms"`
}

// Query handles POST /api/query with SSE streaming, ACL-scoped 2-tier Redis cache, and singleflight coalescing.
func (s *Server) Query(w http.ResponseWriter, r *http.Request) {
	start := time.Now()
	claims, ok := auth.ClaimsFromContext(r.Context())
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing verified JWT claims"})
		return
	}

	var req queryRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid JSON body"})
		return
	}
	queryText := strings.TrimSpace(req.Query)
	if queryText == "" {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "query is required"})
		return
	}
	asOf := strings.TrimSpace(req.AsOfDate)
	if asOf == "" {
		asOf = time.Now().UTC().Format("2006-01-02")
	}
	if _, err := time.Parse("2006-01-02", asOf); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "as_of_date must be YYYY-MM-DD"})
		return
	}
	topK := req.TopK
	if topK <= 0 {
		topK = 5
	}
	ablationMode := strings.TrimSpace(req.AblationMode)
	if ablationMode == "" {
		ablationMode = "full"
	}
	bypassCache := req.BypassCache || strings.EqualFold(strings.TrimSpace(r.Header.Get("X-DocMind-Bypass-Cache")), "true")

	flusher, ok := w.(http.Flusher)
	if !ok {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "streaming unsupported by response writer"})
		return
	}
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	flusher.Flush()

	tenantID := claims.TenantID
	role := claims.Role
	cacheScope := asOf
	if req.RetrievalOnly {
		cacheScope = asOf + ":ret"
	}
	exactKey := cache.ExactKey(tenantID, role, cacheScope, queryText)

	// Tier 1: Exact ACL-scoped Redis cache
	if !bypassCache {
		if cached, key, hit, err := s.cache.GetExact(r.Context(), tenantID, role, cacheScope, queryText); err == nil && hit {
			totalMS := float64(time.Since(start).Microseconds()) / 1000.0
			writeSSE(w, flusher, "stage", map[string]any{"stage": "cache", "detail": "EXACT_HIT", "elapsed_ms": totalMS})
			writeSSE(w, flusher, "token", map[string]string{"delta": cached.Answer})
			env := sseMetadataEnvelope{
				CachedPayload:           *cached,
				CacheTier:               "EXACT_HIT",
				CacheKey:                key,
				SemanticCacheSimilarity: 1.0,
				Coalesced:               false,
				TotalLatencyMS:          totalMS,
			}
			writeSSE(w, flusher, "metadata", env)
			writeSSE(w, flusher, "done", map[string]any{"cache_tier": "EXACT_HIT", "cache_key": key, "total_latency_ms": totalMS, "coalesced": false})
			s.recordQueryAudit(r.Context(), tenantID, role, queryText, asOf, "EXACT_HIT", key, cached, totalMS)
			return
		}
	}

	// Tier 2: Semantic ACL-scoped Redis cache (calls RagWorker.EmbedText once; vector reused on miss)
	var queryEmbedding []float32
	if !bypassCache {
		if embResp, err := s.grpcCli.EmbedText(r.Context(), queryText); err == nil && len(embResp.Embedding) > 0 {
			queryEmbedding = embResp.Embedding
			if cached, partKey, sim, hit, serr := s.cache.FindSemanticHit(r.Context(), tenantID, role, cacheScope, queryEmbedding); serr == nil && hit {
				totalMS := float64(time.Since(start).Microseconds()) / 1000.0
				writeSSE(w, flusher, "stage", map[string]any{"stage": "cache", "detail": fmt.Sprintf("SEMANTIC_HIT (%.4f)", sim), "elapsed_ms": totalMS})
				writeSSE(w, flusher, "token", map[string]string{"delta": cached.Answer})
				env := sseMetadataEnvelope{
					CachedPayload:           *cached,
					CacheTier:               "SEMANTIC_HIT",
					CacheKey:                partKey,
					SemanticCacheSimilarity: sim,
					Coalesced:               false,
					TotalLatencyMS:          totalMS,
				}
				writeSSE(w, flusher, "metadata", env)
				writeSSE(w, flusher, "done", map[string]any{"cache_tier": "SEMANTIC_HIT", "cache_key": partKey, "semantic_cache_similarity": sim, "total_latency_ms": totalMS, "coalesced": false})
				s.recordQueryAudit(r.Context(), tenantID, role, queryText, asOf, "SEMANTIC_HIT", partKey, cached, totalMS)
				return
			}
		} else if err != nil {
			log.Printf("semantic cache embed lookup failed (continuing to RAG): %v", err)
		}
	}

	// Cache miss (or bypass): coalesce identical concurrent flights via singleflight.Group
	coalesceKey := cache.CoalesceKey(tenantID, role, cacheScope, queryText)
	reqID := uuid.NewString()
	outcome, coalesced, err := s.coalescer.Do(coalesceKey, func() (*queryOutcome, error) {
		// Use a detached context bounded by timeout so one disconnecting caller does not kill coalesced peers
		ctx, cancel := context.WithTimeout(context.Background(), 180*time.Second)
		defer cancel()

		stream, err := s.grpcCli.QueryStream(ctx, &pb.QueryRequest{
			RequestId:      reqID,
			TenantId:       tenantID,
			UserRole:       role,
			Query:          queryText,
			AsOfDate:       asOf,
			TopK:           topK,
			AblationMode:   ablationMode,
			QueryEmbedding: queryEmbedding,
			RetrievalOnly:  req.RetrievalOnly,
		})
		if err != nil {
			return nil, err
		}

		var answerBuf strings.Builder
		var meta *pb.MetadataPayload

		for {
			ev, err := stream.Recv()
			if errors.Is(err, io.EOF) {
				break
			}
			if err != nil {
				return nil, err
			}

			switch payload := ev.Event.(type) {
			case *pb.QueryEvent_Stage:
				writeSSE(w, flusher, "stage", map[string]any{
					"stage":      payload.Stage.Stage,
					"detail":     payload.Stage.Detail,
					"elapsed_ms": payload.Stage.ElapsedMs,
				})
			case *pb.QueryEvent_Token:
				answerBuf.WriteString(payload.Token.Delta)
				writeSSE(w, flusher, "token", map[string]string{"delta": payload.Token.Delta})
			case *pb.QueryEvent_Metadata:
				meta = payload.Metadata
			}
		}

		if meta == nil {
			return nil, fmt.Errorf("rag worker stream ended without metadata payload")
		}

		cachedPayload := protoMetadataToCachedPayload(queryText, tenantID, role, asOf, answerBuf.String(), meta)
		if !bypassCache {
			if _, err := s.cache.SetExact(ctx, tenantID, role, cacheScope, queryText, cachedPayload); err != nil {
				log.Printf("failed to write exact Redis cache key %s: %v", exactKey, err)
			}
			vecToStore := queryEmbedding
			if len(vecToStore) == 0 {
				if embResp, eerr := s.grpcCli.EmbedText(ctx, queryText); eerr == nil && len(embResp.Embedding) > 0 {
					vecToStore = embResp.Embedding
				}
			}
			if len(vecToStore) > 0 {
				if err := s.cache.StoreSemantic(ctx, tenantID, role, cacheScope, queryText, vecToStore, cachedPayload); err != nil {
					log.Printf("failed to write semantic Redis cache partition: %v", err)
				}
			}
		}

		return &queryOutcome{
			payload:   cachedPayload,
			cacheTier: "MISS",
			cacheKey:  exactKey,
		}, nil
	})
	if err != nil {
		writeSSE(w, flusher, "error", map[string]string{"error": err.Error()})
		return
	}

	totalMS := float64(time.Since(start).Microseconds()) / 1000.0
	if coalesced {
		s.metrics.SingleflightCoalescedTot.WithLabelValues(role).Inc()
		writeSSE(w, flusher, "stage", map[string]any{"stage": "singleflight", "detail": "COALESCED", "elapsed_ms": totalMS})
		writeSSE(w, flusher, "token", map[string]string{"delta": outcome.payload.Answer})
	}

	env := sseMetadataEnvelope{
		CachedPayload:           outcome.payload,
		CacheTier:               outcome.cacheTier,
		CacheKey:                outcome.cacheKey,
		SemanticCacheSimilarity: outcome.semanticSim,
		Coalesced:               coalesced,
		TotalLatencyMS:          totalMS,
	}
	writeSSE(w, flusher, "metadata", env)
	writeSSE(w, flusher, "done", map[string]any{
		"cache_tier":       outcome.cacheTier,
		"cache_key":        outcome.cacheKey,
		"total_latency_ms": totalMS,
		"coalesced":        coalesced,
	})
	s.recordQueryAudit(r.Context(), tenantID, role, queryText, asOf, outcome.cacheTier, outcome.cacheKey, &outcome.payload, totalMS)
}

func (s *Server) recordQueryAudit(
	ctx context.Context,
	tenantID, role, queryText, asOf, cacheTier, cacheKey string,
	payload *cache.CachedPayload,
	latencyMS float64,
) {
	s.metrics.CacheHitsTotal.WithLabelValues(cacheTier, role).Inc()
	s.cache.RecordStat(ctx, role, cacheTier)
	auditCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := s.store.InsertAuditLog(auditCtx, db.AuditLogEntry{
		TenantID:         tenantID,
		UserRole:         role,
		QueryText:        queryText,
		AsOfDate:         asOf,
		CacheTier:        cacheTier,
		CacheKey:         cacheKey,
		RLSRoleClaim:     role,
		ChunksRetrieved:  len(payload.Citations),
		ChunksSuperseded: int(payload.Telemetry.SupersededCandidates),
		Abstained:        payload.Verification.Abstained,
		LatencyMS:        latencyMS,
	}); err != nil {
		log.Printf("failed to insert audit_log: %v", err)
	}
}

// ListDocuments handles GET /api/documents strictly under Postgres RLS via docmind_app.
func (s *Server) ListDocuments(w http.ResponseWriter, r *http.Request) {
	claims, ok := auth.ClaimsFromContext(r.Context())
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing verified JWT claims"})
		return
	}
	docs, err := s.store.ListDocuments(r.Context(), claims.TenantID, claims.Role)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"tenant_id": claims.TenantID,
		"role":      claims.Role,
		"count":     len(docs),
		"documents": docs,
	})
}

// GetDocumentPDF handles GET /api/documents/{id}/pdf with RLS enforcement (HTTP 403 on unauthorized UUID).
func (s *Server) GetDocumentPDF(w http.ResponseWriter, r *http.Request) {
	claims, ok := auth.ClaimsFromContext(r.Context())
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing verified JWT claims"})
		return
	}
	docID := chi.URLParam(r, "id")
	if _, err := uuid.Parse(docID); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid document UUID"})
		return
	}

	rec, err := s.store.GetDocumentForPDF(r.Context(), claims.TenantID, claims.Role, docID)
	if errors.Is(err, db.ErrForbiddenOrNotFound) {
		s.metrics.RLSDenialsTotal.WithLabelValues("document_pdf", claims.Role).Inc()
		writeJSON(w, http.StatusForbidden, map[string]string{
			"error": fmt.Sprintf("access denied by PostgreSQL RLS for role '%s'", claims.Role),
		})
		return
	}
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}

	absBase, err := filepath.Abs(s.cfg.CorpusDir)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "invalid corpus directory configuration"})
		return
	}
	safeFile := filepath.Base(rec.Filename)
	absTarget := filepath.Clean(filepath.Join(absBase, safeFile))
	if !strings.HasPrefix(absTarget, absBase+string(os.PathSeparator)) {
		writeJSON(w, http.StatusForbidden, map[string]string{"error": "invalid document path"})
		return
	}

	f, err := os.Open(absTarget)
	if err != nil {
		writeJSON(w, http.StatusNotFound, map[string]string{"error": "PDF artifact not found on storage volume"})
		return
	}
	defer func() { _ = f.Close() }()

	w.Header().Set("Content-Type", "application/pdf")
	w.Header().Set("Content-Disposition", fmt.Sprintf(`inline; filename="%s"`, safeFile))
	w.WriteHeader(http.StatusOK)
	_, _ = io.Copy(w, f)
}

// UploadDocument handles POST /api/documents/upload (multipart PDF -> gRPC IngestDocument).
func (s *Server) UploadDocument(w http.ResponseWriter, r *http.Request) {
	claims, ok := auth.ClaimsFromContext(r.Context())
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing verified JWT claims"})
		return
	}
	if err := r.ParseMultipartForm(32 << 20); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "invalid multipart form: " + err.Error()})
		return
	}
	file, header, err := r.FormFile("file")
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "file field is required"})
		return
	}
	defer func() { _ = file.Close() }()

	pdfBytes, err := io.ReadAll(io.LimitReader(file, 32<<20))
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "failed to read PDF bytes"})
		return
	}
	if !bytes.HasPrefix(pdfBytes, []byte("%PDF")) {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "uploaded file must be a valid PDF"})
		return
	}

	docCode := strings.TrimSpace(r.FormValue("doc_code"))
	version := strings.TrimSpace(r.FormValue("version"))
	title := strings.TrimSpace(r.FormValue("title"))
	category := strings.TrimSpace(r.FormValue("category"))
	effFrom := strings.TrimSpace(r.FormValue("effective_from"))
	effTo := strings.TrimSpace(r.FormValue("effective_to"))
	supersedes := strings.TrimSpace(r.FormValue("supersedes_doc_id"))
	rawRoles := strings.TrimSpace(r.FormValue("access_roles"))

	var accessRoles []string
	for _, role := range strings.Split(rawRoles, ",") {
		if trimmed := strings.ToLower(strings.TrimSpace(role)); trimmed != "" {
			accessRoles = append(accessRoles, trimmed)
		}
	}
	if docCode == "" || version == "" || title == "" || effFrom == "" || len(accessRoles) == 0 {
		writeJSON(w, http.StatusBadRequest, map[string]string{
			"error": "doc_code, version, title, effective_from, and access_roles are required",
		})
		return
	}

	ctx, cancel := context.WithTimeout(r.Context(), 120*time.Second)
	defer cancel()
	resp, err := s.grpcCli.IngestDocument(ctx, &pb.IngestRequest{
		TenantId:        claims.TenantID,
		DocCode:         docCode,
		Version:         version,
		Title:           title,
		Category:        category,
		AccessRoles:     accessRoles,
		EffectiveFrom:   effFrom,
		EffectiveTo:     effTo,
		SupersedesDocId: supersedes,
		Filename:        filepath.Base(header.Filename),
		PdfBytes:        pdfBytes,
	})
	if err != nil {
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": err.Error()})
		return
	}
	if resp.Status == "FAILED" {
		writeJSON(w, http.StatusUnprocessableEntity, map[string]any{
			"status":        resp.Status,
			"error_message": resp.ErrorMessage,
		})
		return
	}
	writeJSON(w, http.StatusCreated, map[string]any{
		"document_id": resp.DocumentId,
		"doc_code":    resp.DocCode,
		"version":     resp.Version,
		"page_count":  resp.PageCount,
		"chunk_count": resp.ChunkCount,
		"status":      resp.Status,
	})
}

// Diff handles GET /api/diff?old_doc_id=...&new_doc_id=... strictly using verified JWT role/tenant.
func (s *Server) Diff(w http.ResponseWriter, r *http.Request) {
	claims, ok := auth.ClaimsFromContext(r.Context())
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing verified JWT claims"})
		return
	}
	oldID := strings.TrimSpace(r.URL.Query().Get("old_doc_id"))
	newID := strings.TrimSpace(r.URL.Query().Get("new_doc_id"))
	if oldID == "" || newID == "" {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": "old_doc_id and new_doc_id are required"})
		return
	}

	ctx, cancel := context.WithTimeout(r.Context(), 15*time.Second)
	defer cancel()
	resp, err := s.grpcCli.ComputePolicyDiff(ctx, &pb.DiffRequest{
		TenantId: claims.TenantID,
		UserRole: claims.Role,
		OldDocId: oldID,
		NewDocId: newID,
	})
	if err != nil {
		st, _ := status.FromError(err)
		switch st.Code() {
		case codes.PermissionDenied:
			s.metrics.RLSDenialsTotal.WithLabelValues("policy_diff", claims.Role).Inc()
			writeJSON(w, http.StatusForbidden, map[string]string{"error": st.Message()})
		case codes.InvalidArgument:
			writeJSON(w, http.StatusBadRequest, map[string]string{"error": st.Message()})
		default:
			writeJSON(w, http.StatusBadGateway, map[string]string{"error": err.Error()})
		}
		return
	}

	lines := make([]map[string]any, 0, len(resp.DiffLines))
	for _, dl := range resp.DiffLines {
		item := map[string]any{
			"kind": dl.Kind,
			"text": dl.Text,
		}
		if dl.OldLine != nil {
			item["old_line"] = *dl.OldLine
		}
		if dl.NewLine != nil {
			item["new_line"] = *dl.NewLine
		}
		lines = append(lines, item)
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"old_doc_id":          resp.OldDocId,
		"old_doc_code":        resp.OldDocCode,
		"old_version":         resp.OldVersion,
		"old_title":           resp.OldTitle,
		"old_effective_range": resp.OldEffectiveRange,
		"new_doc_id":          resp.NewDocId,
		"new_doc_code":        resp.NewDocCode,
		"new_version":         resp.NewVersion,
		"new_title":           resp.NewTitle,
		"new_effective_range": resp.NewEffectiveRange,
		"diff_lines":          lines,
		"unified_diff":        resp.UnifiedDiff,
	})
}

// Evals handles GET /api/evals reading real benchmark JSON artifacts (no fake data if unrun).
func (s *Server) Evals(w http.ResponseWriter, r *http.Request) {
	summaryPath := filepath.Join(s.cfg.EvalsResultsDir, "summary.json")
	casesPath := filepath.Join(s.cfg.EvalsResultsDir, "cases.json")

	summaryBytes, err := os.ReadFile(summaryPath)
	if err != nil {
		writeJSON(w, http.StatusOK, map[string]any{
			"status":  "not_run",
			"summary": nil,
			"cases":   []any{},
		})
		return
	}

	var summary any
	if err := json.Unmarshal(summaryBytes, &summary); err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "invalid eval summary JSON"})
		return
	}
	var cases any = []any{}
	if casesBytes, err := os.ReadFile(casesPath); err == nil {
		_ = json.Unmarshal(casesBytes, &cases)
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"status":  "ready",
		"summary": summary,
		"cases":   cases,
	})
}

// Audit handles GET /api/audit returning Postgres audit_logs, Redis partition metadata, and k6 summary.
func (s *Server) Audit(w http.ResponseWriter, r *http.Request) {
	claims, ok := auth.ClaimsFromContext(r.Context())
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing verified JWT claims"})
		return
	}
	limit := 100
	if raw := strings.TrimSpace(r.URL.Query().Get("limit")); raw != "" {
		if parsed, err := strconv.Atoi(raw); err == nil && parsed > 0 {
			limit = parsed
		}
	}

	logs, err := s.store.ListAuditLogs(r.Context(), claims.TenantID, limit)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}
	redisSnap, err := s.cache.GetAuditSnapshot(r.Context())
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": err.Error()})
		return
	}

	var k6Summary any
	k6Path := filepath.Join(s.cfg.LoadtestResultsDir, "k6_summary.json")
	if raw, err := os.ReadFile(k6Path); err == nil {
		_ = json.Unmarshal(raw, &k6Summary)
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"audit_logs": logs,
		"redis":      redisSnap,
		"k6_summary": k6Summary,
	})
}

func protoMetadataToCachedPayload(query, tenantID, role, asOf, answer string, meta *pb.MetadataPayload) cache.CachedPayload {
	citations := make([]cache.CitationDTO, 0, len(meta.Citations))
	for _, c := range meta.Citations {
		var bbox any
		_ = json.Unmarshal([]byte(c.BboxJson), &bbox)
		citations = append(citations, cache.CitationDTO{
			Index:         c.Index,
			ChunkID:       c.ChunkId,
			DocumentID:    c.DocumentId,
			DocCode:       c.DocCode,
			Title:         c.Title,
			Version:       c.Version,
			PageNumber:    c.PageNumber,
			SectionHeader: c.SectionHeader,
			Excerpt:       c.Excerpt,
			BBox:          bbox,
			EffectiveFrom: c.EffectiveFrom,
			EffectiveTo:   c.EffectiveTo,
			AccessRoles:   c.AccessRoles,
			ContentType:   c.ContentType,
		})
	}

	xray := make([]cache.XRayCandidateDTO, 0, len(meta.XrayCandidates))
	for _, x := range meta.XrayCandidates {
		var bbox any
		_ = json.Unmarshal([]byte(x.BboxJson), &bbox)
		xray = append(xray, cache.XRayCandidateDTO{
			ChunkID:       x.ChunkId,
			DocumentID:    x.DocumentId,
			DocCode:       x.DocCode,
			Version:       x.Version,
			SectionHeader: x.SectionHeader,
			PageNumber:    x.PageNumber,
			BBox:          bbox,
			BM25Rank:      x.Bm25Rank,
			VectorRank:    x.VectorRank,
			VectorSim:     x.VectorSim,
			BM25Score:     x.Bm25Score,
			RRFScore:      x.RrfScore,
			RerankScore:   x.RerankScore,
			Status:        x.Status,
		})
	}

	var sup cache.SupersessionDTO
	if meta.SupersessionAlert != nil {
		diffLines := meta.SupersessionAlert.DiffLines
		if diffLines == nil {
			diffLines = []string{}
		}
		sup = cache.SupersessionDTO{
			Detected:          meta.SupersessionAlert.Detected,
			OldDocID:          meta.SupersessionAlert.OldDocId,
			OldDocCode:        meta.SupersessionAlert.OldDocCode,
			OldVersion:        meta.SupersessionAlert.OldVersion,
			OldEffectiveRange: meta.SupersessionAlert.OldEffectiveRange,
			OldExcerpt:        meta.SupersessionAlert.OldExcerpt,
			NewDocID:          meta.SupersessionAlert.NewDocId,
			NewDocCode:        meta.SupersessionAlert.NewDocCode,
			NewVersion:        meta.SupersessionAlert.NewVersion,
			NewEffectiveRange: meta.SupersessionAlert.NewEffectiveRange,
			NewExcerpt:        meta.SupersessionAlert.NewExcerpt,
			DiffLines:         diffLines,
		}
	} else {
		sup.DiffLines = []string{}
	}

	var tel cache.TelemetryDTO
	if meta.Telemetry != nil {
		tel = cache.TelemetryDTO{
			EmbedMS:              meta.Telemetry.EmbedMs,
			BM25VectorMS:         meta.Telemetry.Bm25VectorMs,
			RerankMS:             meta.Telemetry.RerankMs,
			LLMTTFTMS:            meta.Telemetry.LlmTtftMs,
			LLMTotalMS:           meta.Telemetry.LlmTotalMs,
			RLSRoleEnforced:      meta.Telemetry.RlsRoleEnforced,
			RLSAllowedTags:       meta.Telemetry.RlsAllowedTags,
			TotalCorpusChunks:    meta.Telemetry.TotalCorpusChunks,
			VisibleActiveChunks:  meta.Telemetry.VisibleActiveChunks,
			SupersededCandidates: meta.Telemetry.SupersededCandidates,
			ModelName:            meta.Telemetry.ModelName,
		}
	}

	var ver cache.VerificationDTO
	if meta.Verification != nil {
		ver = cache.VerificationDTO{
			Abstained:         meta.Verification.Abstained,
			AbstentionReason:  meta.Verification.AbstentionReason,
			FaithfulnessScore: meta.Verification.FaithfulnessScore,
			SupportedClaims:   meta.Verification.SupportedClaims,
			TotalClaims:       meta.Verification.TotalClaims,
			TopRerankScore:    meta.Verification.TopRerankScore,
		}
	}

	return cache.CachedPayload{
		Query:             query,
		Role:              role,
		TenantID:          tenantID,
		AsOfDate:          asOf,
		Answer:            answer,
		Citations:         citations,
		XRayCandidates:    xray,
		SupersessionAlert: sup,
		Telemetry:         tel,
		Verification:      ver,
		CreatedAt:         time.Now().UTC().Format(time.RFC3339),
	}
}

func writeSSE(w http.ResponseWriter, flusher http.Flusher, event string, data any) {
	encoded, err := json.Marshal(data)
	if err != nil {
		encoded = []byte(`{"error":"marshal failure"}`)
	}
	_, _ = fmt.Fprintf(w, "event: %s\ndata: %s\n\n", event, encoded)
	flusher.Flush()
}

func writeJSON(w http.ResponseWriter, statusCode int, data any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(statusCode)
	_ = json.NewEncoder(w).Encode(data)
}
