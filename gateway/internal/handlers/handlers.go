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

type validatedQuery struct {
	queryText     string
	asOf          string
	topK          int32
	ablationMode  string
	bypassCache   bool
	retrievalOnly bool
	tenantID      string
	role          string
	scope         cache.CacheScope
}

type auditRecord struct {
	scope     cache.CacheScope
	queryText string
	cacheTier string
	cacheKey  string
	payload   *cache.CachedPayload
	latencyMS float64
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

	pgStatus, redisStatus := "ok", "ok"
	code, overall := http.StatusOK, "healthy"

	if err := s.store.Ping(ctx); err != nil {
		pgStatus = "error: " + err.Error()
		code, overall = http.StatusServiceUnavailable, "degraded"
	}
	if err := s.cache.Ping(ctx); err != nil {
		redisStatus = "error: " + err.Error()
		code, overall = http.StatusServiceUnavailable, "degraded"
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

func defaultStr(raw, fallback string) string {
	if trimmed := strings.TrimSpace(raw); trimmed != "" {
		return trimmed
	}
	return fallback
}

func resolveAsOfDate(raw string) (string, error) {
	asOf := defaultStr(raw, time.Now().UTC().Format("2006-01-02"))
	if _, err := time.Parse("2006-01-02", asOf); err != nil {
		return "", errors.New("as_of_date must be YYYY-MM-DD")
	}
	return asOf, nil
}

func resolveTopK(raw int32) int32 {
	if raw > 0 {
		return raw
	}
	return 5
}

func resolveCacheDate(asOf string, retrievalOnly bool) string {
	if retrievalOnly {
		return asOf + ":ret"
	}
	return asOf
}

func parseAndValidateQuery(r *http.Request, claims *auth.Claims) (*validatedQuery, error) {
	var req queryRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		return nil, errors.New("invalid JSON body")
	}
	queryText := strings.TrimSpace(req.Query)
	if queryText == "" {
		return nil, errors.New("query is required")
	}
	asOf, err := resolveAsOfDate(req.AsOfDate)
	if err != nil {
		return nil, err
	}
	bypassHeader := strings.EqualFold(strings.TrimSpace(r.Header.Get("X-DocMind-Bypass-Cache")), "true")
	return &validatedQuery{
		queryText:     queryText,
		asOf:          asOf,
		topK:          resolveTopK(req.TopK),
		ablationMode:  defaultStr(req.AblationMode, "full"),
		bypassCache:   req.BypassCache || bypassHeader,
		retrievalOnly: req.RetrievalOnly,
		tenantID:      claims.TenantID,
		role:          claims.Role,
		scope:         cache.CacheScope{Tenant: claims.TenantID, Role: claims.Role, AsOfDate: resolveCacheDate(asOf, req.RetrievalOnly)},
	}, nil
}

func initSSEWriter(w http.ResponseWriter) (http.Flusher, bool) {
	flusher, ok := w.(http.Flusher)
	if !ok {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "streaming unsupported by response writer"})
		return nil, false
	}
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	flusher.Flush()
	return flusher, true
}

// Query handles POST /api/query with SSE streaming, ACL-scoped 2-tier Redis cache, and singleflight coalescing.
func (s *Server) Query(w http.ResponseWriter, r *http.Request) {
	start := time.Now()
	claims, ok := auth.ClaimsFromContext(r.Context())
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing verified JWT claims"})
		return
	}
	vq, err := parseAndValidateQuery(r, claims)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	flusher, ok := initSSEWriter(w)
	if !ok {
		return
	}

	queryVec, served := s.tryServeCachedQuery(r.Context(), w, flusher, start, vq)
	if served {
		return
	}
	outcome, coalesced, err := s.runCoalescedRAG(w, flusher, vq, queryVec)
	if err != nil {
		writeSSE(w, flusher, "error", map[string]string{"error": err.Error()})
		return
	}
	totalMS := float64(time.Since(start).Microseconds()) / 1000.0
	if coalesced {
		s.metrics.SingleflightCoalescedTot.WithLabelValues(vq.role).Inc()
		writeSSE(w, flusher, "stage", map[string]any{"stage": "singleflight", "detail": "COALESCED", "elapsed_ms": totalMS})
		writeSSE(w, flusher, "token", map[string]string{"delta": outcome.payload.Answer})
	}
	emitCompletionEvents(w, flusher, outcome, coalesced, totalMS)
	s.recordQueryAudit(r.Context(), auditRecord{
		scope:     cache.CacheScope{Tenant: vq.tenantID, Role: vq.role, AsOfDate: vq.asOf},
		queryText: vq.queryText,
		cacheTier: outcome.cacheTier,
		cacheKey:  outcome.cacheKey,
		payload:   &outcome.payload,
		latencyMS: totalMS,
	})
}

func (s *Server) tryServeCachedQuery(
	ctx context.Context,
	w http.ResponseWriter,
	flusher http.Flusher,
	start time.Time,
	vq *validatedQuery,
) ([]float32, bool) {
	if vq.bypassCache {
		return nil, false
	}
	if cached, key, hit, err := s.cache.GetExact(ctx, vq.scope, vq.queryText); err == nil && hit {
		s.emitCacheHit(ctx, w, flusher, start, vq, "EXACT_HIT", key, 1.0, cached)
		return nil, true
	}
	embResp, err := s.grpcCli.EmbedText(ctx, vq.queryText)
	if err != nil {
		log.Printf("semantic cache embed lookup failed (continuing to RAG): %v", err)
		return nil, false
	}
	if len(embResp.Embedding) == 0 {
		return nil, false
	}
	if cached, partKey, sim, hit, serr := s.cache.FindSemanticHit(ctx, vq.scope, embResp.Embedding); serr == nil && hit {
		s.emitCacheHit(ctx, w, flusher, start, vq, "SEMANTIC_HIT", partKey, sim, cached)
		return embResp.Embedding, true
	}
	return embResp.Embedding, false
}

func (s *Server) emitCacheHit(
	ctx context.Context,
	w http.ResponseWriter,
	flusher http.Flusher,
	start time.Time,
	vq *validatedQuery,
	tier, key string,
	sim float64,
	cached *cache.CachedPayload,
) {
	totalMS := float64(time.Since(start).Microseconds()) / 1000.0
	detail := tier
	if tier == "SEMANTIC_HIT" {
		detail = fmt.Sprintf("SEMANTIC_HIT (%.4f)", sim)
	}
	writeSSE(w, flusher, "stage", map[string]any{"stage": "cache", "detail": detail, "elapsed_ms": totalMS})
	writeSSE(w, flusher, "token", map[string]string{"delta": cached.Answer})
	outcome := &queryOutcome{payload: *cached, cacheTier: tier, cacheKey: key, semanticSim: sim}
	emitCompletionEvents(w, flusher, outcome, false, totalMS)
	s.recordQueryAudit(ctx, auditRecord{
		scope:     cache.CacheScope{Tenant: vq.tenantID, Role: vq.role, AsOfDate: vq.asOf},
		queryText: vq.queryText,
		cacheTier: tier,
		cacheKey:  key,
		payload:   cached,
		latencyMS: totalMS,
	})
}

func (s *Server) runCoalescedRAG(
	w http.ResponseWriter,
	flusher http.Flusher,
	vq *validatedQuery,
	queryVec []float32,
) (*queryOutcome, bool, error) {
	exactKey := cache.ExactKey(vq.scope.Tenant, vq.scope.Role, vq.scope.AsOfDate, vq.queryText)
	coalesceKey := cache.CoalesceKey(vq.scope.Tenant, vq.scope.Role, vq.scope.AsOfDate, vq.queryText)
	reqID := uuid.NewString()

	return s.coalescer.Do(coalesceKey, func() (*queryOutcome, error) {
		ctx, cancel := context.WithTimeout(context.Background(), 180*time.Second)
		defer cancel()

		stream, err := s.grpcCli.QueryStream(ctx, &pb.QueryRequest{
			RequestId:      reqID,
			TenantId:       vq.tenantID,
			UserRole:       vq.role,
			Query:          vq.queryText,
			AsOfDate:       vq.asOf,
			TopK:           vq.topK,
			AblationMode:   vq.ablationMode,
			QueryEmbedding: queryVec,
			RetrievalOnly:  vq.retrievalOnly,
		})
		if err != nil {
			return nil, err
		}
		answer, meta, err := consumeQueryStream(stream, w, flusher)
		if err != nil {
			return nil, err
		}
		cachedPayload := protoMetadataToCachedPayload(vq, answer, meta)
		if !vq.bypassCache {
			s.persistQueryCache(ctx, vq, exactKey, queryVec, cachedPayload)
		}
		return &queryOutcome{payload: cachedPayload, cacheTier: "MISS", cacheKey: exactKey}, nil
	})
}

func consumeQueryStream(stream pb.RagWorker_QueryStreamClient, w http.ResponseWriter, flusher http.Flusher) (string, *pb.MetadataPayload, error) {
	var answerBuf strings.Builder
	var meta *pb.MetadataPayload
	for {
		ev, err := stream.Recv()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return "", nil, err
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
		return "", nil, fmt.Errorf("rag worker stream ended without metadata payload")
	}
	return answerBuf.String(), meta, nil
}

func (s *Server) persistQueryCache(
	ctx context.Context,
	vq *validatedQuery,
	exactKey string,
	queryVec []float32,
	payload cache.CachedPayload,
) {
	if _, err := s.cache.SetExact(ctx, vq.scope, vq.queryText, payload); err != nil {
		log.Printf("failed to write exact Redis cache key %s: %v", exactKey, err)
	}
	vecToStore := queryVec
	if len(vecToStore) == 0 {
		if embResp, err := s.grpcCli.EmbedText(ctx, vq.queryText); err == nil && len(embResp.Embedding) > 0 {
			vecToStore = embResp.Embedding
		}
	}
	if len(vecToStore) > 0 {
		if err := s.cache.StoreSemantic(ctx, vq.scope, vq.queryText, vecToStore, payload); err != nil {
			log.Printf("failed to write semantic Redis cache partition: %v", err)
		}
	}
}

func emitCompletionEvents(w http.ResponseWriter, flusher http.Flusher, outcome *queryOutcome, coalesced bool, totalMS float64) {
	env := sseMetadataEnvelope{
		CachedPayload:           outcome.payload,
		CacheTier:               outcome.cacheTier,
		CacheKey:                outcome.cacheKey,
		SemanticCacheSimilarity: outcome.semanticSim,
		Coalesced:               coalesced,
		TotalLatencyMS:          totalMS,
	}
	writeSSE(w, flusher, "metadata", env)
	done := map[string]any{
		"cache_tier":       outcome.cacheTier,
		"cache_key":        outcome.cacheKey,
		"total_latency_ms": totalMS,
		"coalesced":        coalesced,
	}
	if outcome.cacheTier == "SEMANTIC_HIT" {
		done["semantic_cache_similarity"] = outcome.semanticSim
	}
	writeSSE(w, flusher, "done", done)
}

func (s *Server) recordQueryAudit(ctx context.Context, rec auditRecord) {
	s.metrics.CacheHitsTotal.WithLabelValues(rec.cacheTier, rec.scope.Role).Inc()
	s.cache.RecordStat(ctx, rec.scope.Role, rec.cacheTier)
	auditCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	if err := s.store.InsertAuditLog(auditCtx, db.AuditLogEntry{
		TenantID:         rec.scope.Tenant,
		UserRole:         rec.scope.Role,
		QueryText:        rec.queryText,
		AsOfDate:         rec.scope.AsOfDate,
		CacheTier:        rec.cacheTier,
		CacheKey:         rec.cacheKey,
		RLSRoleClaim:     rec.scope.Role,
		ChunksRetrieved:  len(rec.payload.Citations),
		ChunksSuperseded: int(rec.payload.Telemetry.SupersededCandidates),
		Abstained:        rec.payload.Verification.Abstained,
		LatencyMS:        rec.latencyMS,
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
	s.streamSafePDFFile(w, rec.Filename)
}

func (s *Server) streamSafePDFFile(w http.ResponseWriter, filename string) {
	absBase, err := filepath.Abs(s.cfg.CorpusDir)
	if err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "invalid corpus directory configuration"})
		return
	}
	safeFile := filepath.Base(filename)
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
	defer func() {
		if cerr := f.Close(); cerr != nil {
			log.Printf("close pdf %s: %v", safeFile, cerr)
		}
	}()
	w.Header().Set("Content-Type", "application/pdf")
	w.Header().Set("Content-Disposition", fmt.Sprintf(`inline; filename="%s"`, safeFile))
	w.WriteHeader(http.StatusOK)
	if _, err := io.Copy(w, f); err != nil {
		log.Printf("stream pdf %s: %v", safeFile, err)
	}
}

func readUploadedPDF(r *http.Request) ([]byte, string, error) {
	file, header, err := r.FormFile("file")
	if err != nil {
		return nil, "", errors.New("file field is required")
	}
	defer func() {
		if cerr := file.Close(); cerr != nil {
			log.Printf("close upload file: %v", cerr)
		}
	}()
	pdfBytes, err := io.ReadAll(io.LimitReader(file, 32<<20))
	if err != nil {
		return nil, "", errors.New("failed to read PDF bytes")
	}
	if !bytes.HasPrefix(pdfBytes, []byte("%PDF")) {
		return nil, "", errors.New("uploaded file must be a valid PDF")
	}
	return pdfBytes, filepath.Base(header.Filename), nil
}

func validateIngestRequest(req *pb.IngestRequest) error {
	required := []string{req.DocCode, req.Version, req.Title, req.EffectiveFrom}
	for _, field := range required {
		if field == "" {
			return errors.New("doc_code, version, title, effective_from, and access_roles are required")
		}
	}
	if len(req.AccessRoles) == 0 {
		return errors.New("doc_code, version, title, effective_from, and access_roles are required")
	}
	return nil
}

func parseUploadRequest(r *http.Request, tenantID string) (*pb.IngestRequest, error) {
	if err := r.ParseMultipartForm(32 << 20); err != nil {
		return nil, fmt.Errorf("invalid multipart form: %w", err)
	}
	pdfBytes, filename, err := readUploadedPDF(r)
	if err != nil {
		return nil, err
	}
	req := &pb.IngestRequest{
		TenantId:        tenantID,
		DocCode:         strings.TrimSpace(r.FormValue("doc_code")),
		Version:         strings.TrimSpace(r.FormValue("version")),
		Title:           strings.TrimSpace(r.FormValue("title")),
		Category:        strings.TrimSpace(r.FormValue("category")),
		AccessRoles:     splitLowerCSV(r.FormValue("access_roles")),
		EffectiveFrom:   strings.TrimSpace(r.FormValue("effective_from")),
		EffectiveTo:     strings.TrimSpace(r.FormValue("effective_to")),
		SupersedesDocId: strings.TrimSpace(r.FormValue("supersedes_doc_id")),
		Filename:        filename,
		PdfBytes:        pdfBytes,
	}
	if err := validateIngestRequest(req); err != nil {
		return nil, err
	}
	return req, nil
}

func splitLowerCSV(raw string) []string {
	var out []string
	for _, part := range strings.Split(strings.TrimSpace(raw), ",") {
		if trimmed := strings.ToLower(strings.TrimSpace(part)); trimmed != "" {
			out = append(out, trimmed)
		}
	}
	return out
}

// UploadDocument handles POST /api/documents/upload (multipart PDF -> gRPC IngestDocument).
func (s *Server) UploadDocument(w http.ResponseWriter, r *http.Request) {
	claims, ok := auth.ClaimsFromContext(r.Context())
	if !ok {
		writeJSON(w, http.StatusUnauthorized, map[string]string{"error": "missing verified JWT claims"})
		return
	}
	ingestReq, err := parseUploadRequest(r, claims.TenantID)
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": err.Error()})
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 120*time.Second)
	defer cancel()
	resp, err := s.grpcCli.IngestDocument(ctx, ingestReq)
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
		s.writeDiffError(w, claims.Role, err)
		return
	}
	writeJSON(w, http.StatusOK, formatDiffResponse(resp))
}

func (s *Server) writeDiffError(w http.ResponseWriter, role string, err error) {
	st, ok := status.FromError(err)
	if !ok {
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": err.Error()})
		return
	}
	switch st.Code() {
	case codes.PermissionDenied:
		s.metrics.RLSDenialsTotal.WithLabelValues("policy_diff", role).Inc()
		writeJSON(w, http.StatusForbidden, map[string]string{"error": st.Message()})
	case codes.InvalidArgument:
		writeJSON(w, http.StatusBadRequest, map[string]string{"error": st.Message()})
	default:
		writeJSON(w, http.StatusBadGateway, map[string]string{"error": err.Error()})
	}
}

func formatDiffResponse(resp *pb.DiffResponse) map[string]any {
	lines := make([]map[string]any, 0, len(resp.DiffLines))
	for _, dl := range resp.DiffLines {
		item := map[string]any{"kind": dl.Kind, "text": dl.Text}
		if dl.OldLine != nil {
			item["old_line"] = *dl.OldLine
		}
		if dl.NewLine != nil {
			item["new_line"] = *dl.NewLine
		}
		lines = append(lines, item)
	}
	return map[string]any{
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
	}
}

// Evals handles GET /api/evals reading real benchmark JSON artifacts (no fake data if unrun).
func (s *Server) Evals(w http.ResponseWriter, r *http.Request) {
	summaryPath := filepath.Join(s.cfg.EvalsResultsDir, "summary.json")
	casesPath := filepath.Join(s.cfg.EvalsResultsDir, "cases.json")
	summaryBytes, err := os.ReadFile(summaryPath)
	if err != nil {
		writeJSON(w, http.StatusOK, map[string]any{"status": "not_run", "summary": nil, "cases": []any{}})
		return
	}
	var summary any
	if err := json.Unmarshal(summaryBytes, &summary); err != nil {
		writeJSON(w, http.StatusInternalServerError, map[string]string{"error": "invalid eval summary JSON"})
		return
	}
	var cases any = []any{}
	if casesBytes, err := os.ReadFile(casesPath); err == nil {
		if err := json.Unmarshal(casesBytes, &cases); err != nil {
			log.Printf("parse evals cases json: %v", err)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"status": "ready", "summary": summary, "cases": cases})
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
		if err := json.Unmarshal(raw, &k6Summary); err != nil {
			log.Printf("parse k6 summary json: %v", err)
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"audit_logs": logs,
		"redis":      redisSnap,
		"k6_summary": k6Summary,
	})
}

func protoMetadataToCachedPayload(vq *validatedQuery, answer string, meta *pb.MetadataPayload) cache.CachedPayload {
	return cache.CachedPayload{
		Query:             vq.queryText,
		Role:              vq.role,
		TenantID:          vq.tenantID,
		AsOfDate:          vq.asOf,
		Answer:            answer,
		Citations:         mapCitations(meta.Citations),
		XRayCandidates:    mapXRay(meta.XrayCandidates),
		SupersessionAlert: mapSupersession(meta.SupersessionAlert),
		Telemetry:         mapTelemetry(meta.Telemetry),
		Verification:      mapVerification(meta.Verification),
		CreatedAt:         time.Now().UTC().Format(time.RFC3339),
	}
}

func mapCitations(items []*pb.Citation) []cache.CitationDTO {
	out := make([]cache.CitationDTO, 0, len(items))
	for _, c := range items {
		var bbox any
		if err := json.Unmarshal([]byte(c.BboxJson), &bbox); err != nil {
			log.Printf("parse citation bbox json: %v", err)
		}
		out = append(out, cache.CitationDTO{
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
	return out
}

func mapXRay(items []*pb.XRayCandidate) []cache.XRayCandidateDTO {
	out := make([]cache.XRayCandidateDTO, 0, len(items))
	for _, x := range items {
		var bbox any
		if err := json.Unmarshal([]byte(x.BboxJson), &bbox); err != nil {
			log.Printf("parse xray bbox json: %v", err)
		}
		out = append(out, cache.XRayCandidateDTO{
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
	return out
}

func mapSupersession(src *pb.SupersessionAlert) cache.SupersessionDTO {
	if src == nil {
		return cache.SupersessionDTO{DiffLines: []string{}}
	}
	diffLines := src.DiffLines
	if diffLines == nil {
		diffLines = []string{}
	}
	return cache.SupersessionDTO{
		Detected:          src.Detected,
		OldDocID:          src.OldDocId,
		OldDocCode:        src.OldDocCode,
		OldVersion:        src.OldVersion,
		OldEffectiveRange: src.OldEffectiveRange,
		OldExcerpt:        src.OldExcerpt,
		NewDocID:          src.NewDocId,
		NewDocCode:        src.NewDocCode,
		NewVersion:        src.NewVersion,
		NewEffectiveRange: src.NewEffectiveRange,
		NewExcerpt:        src.NewExcerpt,
		DiffLines:         diffLines,
	}
}

func mapTelemetry(src *pb.Telemetry) cache.TelemetryDTO {
	if src == nil {
		return cache.TelemetryDTO{}
	}
	return cache.TelemetryDTO{
		EmbedMS:              src.EmbedMs,
		BM25VectorMS:         src.Bm25VectorMs,
		RerankMS:             src.RerankMs,
		LLMTTFTMS:            src.LlmTtftMs,
		LLMTotalMS:           src.LlmTotalMs,
		RLSRoleEnforced:      src.RlsRoleEnforced,
		RLSAllowedTags:       src.RlsAllowedTags,
		TotalCorpusChunks:    src.TotalCorpusChunks,
		VisibleActiveChunks:  src.VisibleActiveChunks,
		SupersededCandidates: src.SupersededCandidates,
		ModelName:            src.ModelName,
	}
}

func mapVerification(src *pb.Verification) cache.VerificationDTO {
	if src == nil {
		return cache.VerificationDTO{}
	}
	return cache.VerificationDTO{
		Abstained:         src.Abstained,
		AbstentionReason:  src.AbstentionReason,
		FaithfulnessScore: src.FaithfulnessScore,
		SupportedClaims:   src.SupportedClaims,
		TotalClaims:       src.TotalClaims,
		TopRerankScore:    src.TopRerankScore,
	}
}

func writeSSE(w http.ResponseWriter, flusher http.Flusher, event string, data any) {
	encoded, err := json.Marshal(data)
	if err != nil {
		encoded = []byte(`{"error":"marshal failure"}`)
	}
	if _, err := fmt.Fprintf(w, "event: %s\ndata: %s\n\n", event, encoded); err != nil {
		log.Printf("write sse event %s: %v", event, err)
	}
	flusher.Flush()
}

func writeJSON(w http.ResponseWriter, statusCode int, data any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(statusCode)
	if err := json.NewEncoder(w).Encode(data); err != nil {
		log.Printf("encode json response: %v", err)
	}
}
