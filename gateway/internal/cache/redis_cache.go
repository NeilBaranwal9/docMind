package cache

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"log"
	"math"
	"sort"
	"strings"
	"time"

	"github.com/redis/go-redis/v9"
)

// CacheScope strictly scopes every Redis cache entry to one tenant, role, and date partition.
type CacheScope struct {
	Tenant   string
	Role     string
	AsOfDate string
}

// CachedPayload stores the complete query response serialized into ACL-scoped Redis partitions.
type CachedPayload struct {
	Query             string             `json:"query"`
	Role              string             `json:"role"`
	TenantID          string             `json:"tenant_id"`
	AsOfDate          string             `json:"as_of_date"`
	Answer            string             `json:"answer"`
	Citations         []CitationDTO      `json:"citations"`
	XRayCandidates    []XRayCandidateDTO `json:"xray_candidates"`
	SupersessionAlert SupersessionDTO    `json:"supersession_alert"`
	Telemetry         TelemetryDTO       `json:"telemetry"`
	Verification      VerificationDTO    `json:"verification"`
	CreatedAt         string             `json:"created_at"`
}

// CitationDTO represents one grounded citation returned to clients and cached per role.
type CitationDTO struct {
	Index         int32    `json:"index"`
	ChunkID       string   `json:"chunk_id"`
	DocumentID    string   `json:"document_id"`
	DocCode       string   `json:"doc_code"`
	Title         string   `json:"title"`
	Version       string   `json:"version"`
	PageNumber    int32    `json:"page_number"`
	SectionHeader string   `json:"section_header"`
	Excerpt       string   `json:"excerpt"`
	BBox          any      `json:"bbox"`
	EffectiveFrom string   `json:"effective_from"`
	EffectiveTo   string   `json:"effective_to"`
	AccessRoles   []string `json:"access_roles"`
	ContentType   string   `json:"content_type"`
}

// XRayCandidateDTO captures retrieval rank-shift and reranker score metadata.
type XRayCandidateDTO struct {
	ChunkID       string  `json:"chunk_id"`
	DocumentID    string  `json:"document_id"`
	DocCode       string  `json:"doc_code"`
	Version       string  `json:"version"`
	SectionHeader string  `json:"section_header"`
	PageNumber    int32   `json:"page_number"`
	BBox          any     `json:"bbox"`
	BM25Rank      *int32  `json:"bm25_rank"`
	VectorRank    *int32  `json:"vector_rank"`
	VectorSim     float64 `json:"vector_sim"`
	BM25Score     float64 `json:"bm25_score"`
	RRFScore      float64 `json:"rrf_score"`
	RerankScore   float64 `json:"rerank_score"`
	Status        string  `json:"status"`
}

// SupersessionDTO captures amendment alerts and clause diff lines.
type SupersessionDTO struct {
	Detected          bool     `json:"detected"`
	OldDocID          string   `json:"old_doc_id"`
	OldDocCode        string   `json:"old_doc_code"`
	OldVersion        string   `json:"old_version"`
	OldEffectiveRange string   `json:"old_effective_range"`
	OldExcerpt        string   `json:"old_excerpt"`
	NewDocID          string   `json:"new_doc_id"`
	NewDocCode        string   `json:"new_doc_code"`
	NewVersion        string   `json:"new_version"`
	NewEffectiveRange string   `json:"new_effective_range"`
	NewExcerpt        string   `json:"new_excerpt"`
	DiffLines         []string `json:"diff_lines"`
}

// TelemetryDTO holds stage timings and RLS visibility metrics.
type TelemetryDTO struct {
	EmbedMS              float64  `json:"embed_ms"`
	BM25VectorMS         float64  `json:"bm25_vector_ms"`
	RerankMS             float64  `json:"rerank_ms"`
	LLMTTFTMS            float64  `json:"llm_ttft_ms"`
	LLMTotalMS           float64  `json:"llm_total_ms"`
	RLSRoleEnforced      string   `json:"rls_role_enforced"`
	RLSAllowedTags       []string `json:"rls_allowed_tags"`
	TotalCorpusChunks    int32    `json:"total_corpus_chunks"`
	VisibleActiveChunks  int32    `json:"visible_active_chunks"`
	SupersededCandidates int32    `json:"superseded_candidates"`
	ModelName            string   `json:"model_name"`
}

// VerificationDTO holds abstention and claim-level faithfulness telemetry.
type VerificationDTO struct {
	Abstained         bool    `json:"abstained"`
	AbstentionReason  string  `json:"abstention_reason"`
	FaithfulnessScore float64 `json:"faithfulness_score"`
	SupportedClaims   int32   `json:"supported_claims"`
	TotalClaims       int32   `json:"total_claims"`
	TopRerankScore    float64 `json:"top_rerank_score"`
}

// SemanticEntry is stored inside a Redis list partitioned strictly by tenant+role+as_of_date.
type SemanticEntry struct {
	QueryHash string        `json:"query_hash"`
	Embedding []float32     `json:"embedding"`
	Payload   CachedPayload `json:"payload"`
	CreatedAt string        `json:"created_at"`
}

// RoleCacheStats reports hit/miss counters for a single RBAC role.
type RoleCacheStats struct {
	Role        string `json:"role"`
	ExactHits   int64  `json:"exact_hits"`
	SemanticHit int64  `json:"semantic_hits"`
	Misses      int64  `json:"misses"`
}

// KeyMetadata reports Redis namespace metadata without ever exposing cached payloads.
type KeyMetadata struct {
	Key        string `json:"key"`
	Tier       string `json:"tier"`
	Tenant     string `json:"tenant"`
	Role       string `json:"role"`
	AsOfDate   string `json:"as_of_date"`
	TTLSeconds int64  `json:"ttl_seconds"`
	EntryCount int64  `json:"entry_count"`
}

// AuditSnapshot summarizes cache isolation state for GET /api/audit.
type AuditSnapshot struct {
	StatsByRole map[string]RoleCacheStats `json:"stats_by_role"`
	ActiveKeys  []KeyMetadata             `json:"active_keys"`
}

// NormalizeQuery canonicalizes queries for deterministic exact caching and coalescing.
func NormalizeQuery(query string) string {
	return strings.Join(strings.Fields(strings.ToLower(strings.TrimSpace(query))), " ")
}

// QueryHash returns the hex SHA-256 hash of a normalized query string.
func QueryHash(query string) string {
	sum := sha256.Sum256([]byte(NormalizeQuery(query)))
	return hex.EncodeToString(sum[:])
}

// ExactKey builds the ACL-scoped Tier 1 exact cache key.
func ExactKey(tenant, role, asOfDate, query string) string {
	return fmt.Sprintf("docmind:exact:%s:%s:%s:%s", tenant, role, asOfDate, QueryHash(query))
}

// SemanticPartitionKey builds the ACL-scoped Tier 2 semantic cache partition list key.
func SemanticPartitionKey(tenant, role, asOfDate string) string {
	return fmt.Sprintf("docmind:sem:%s:%s:%s", tenant, role, asOfDate)
}

// CoalesceKey builds the singleflight deduplication key partitioned by tenant+role+date+query.
func CoalesceKey(tenant, role, asOfDate, query string) string {
	return fmt.Sprintf("%s:%s:%s:%s", tenant, role, asOfDate, QueryHash(query))
}

// StatsKey builds the Redis counter key for per-role cache hit/miss tracking.
func StatsKey(role, metric string) string {
	return fmt.Sprintf("docmind:stats:%s:%s", role, metric)
}

// CosineSimilarity computes cosine similarity between two equal-length float32 vectors.
func CosineSimilarity(a, b []float32) float64 {
	if len(a) == 0 || len(a) != len(b) {
		return 0.0
	}
	var dot, normA, normB float64
	for i := range a {
		av := float64(a[i])
		bv := float64(b[i])
		dot += av * bv
		normA += av * av
		normB += bv * bv
	}
	denom := math.Sqrt(normA) * math.Sqrt(normB)
	if denom <= 1e-12 {
		return 0.0
	}
	return dot / denom
}

// RedisCache implements a two-tier ACL-partitioned Redis cache.
type RedisCache struct {
	client            *redis.Client
	exactTTL          time.Duration
	semanticThreshold float64
	semanticMaxItems  int64
}

// NewRedisCache connects to Redis using redisURL and validates configuration.
func NewRedisCache(redisURL string, exactTTL time.Duration, semanticThreshold float64, semanticMaxItems int64) (*RedisCache, error) {
	opts, err := redis.ParseURL(redisURL)
	if err != nil {
		return nil, fmt.Errorf("parse redis url: %w", err)
	}
	if semanticMaxItems <= 0 {
		semanticMaxItems = 200
	}
	return &RedisCache{
		client:            redis.NewClient(opts),
		exactTTL:          exactTTL,
		semanticThreshold: semanticThreshold,
		semanticMaxItems:  semanticMaxItems,
	}, nil
}

// Ping verifies Redis connectivity.
func (c *RedisCache) Ping(ctx context.Context) error {
	return c.client.Ping(ctx).Err()
}

// Close closes the underlying Redis client.
func (c *RedisCache) Close() error {
	return c.client.Close()
}

// GetExact looks up Tier 1 exact cache strictly within the caller's CacheScope namespace.
func (c *RedisCache) GetExact(ctx context.Context, scope CacheScope, query string) (*CachedPayload, string, bool, error) {
	key := ExactKey(scope.Tenant, scope.Role, scope.AsOfDate, query)
	raw, err := c.client.Get(ctx, key).Bytes()
	if err == redis.Nil {
		return nil, key, false, nil
	}
	if err != nil {
		return nil, key, false, err
	}
	var payload CachedPayload
	if err := json.Unmarshal(raw, &payload); err != nil {
		return nil, key, false, fmt.Errorf("unmarshal exact cache entry: %w", err)
	}
	return &payload, key, true, nil
}

// SetExact writes a Tier 1 exact cache entry scoped to CacheScope with TTL.
func (c *RedisCache) SetExact(ctx context.Context, scope CacheScope, query string, payload CachedPayload) (string, error) {
	key := ExactKey(scope.Tenant, scope.Role, scope.AsOfDate, query)
	encoded, err := json.Marshal(payload)
	if err != nil {
		return key, fmt.Errorf("marshal exact cache entry: %w", err)
	}
	if err := c.client.Set(ctx, key, encoded, c.exactTTL).Err(); err != nil {
		return key, err
	}
	return key, nil
}

// FindSemanticHit scans ONLY the caller's CacheScope Redis partition for cosine >= threshold.
func (c *RedisCache) FindSemanticHit(
	ctx context.Context,
	scope CacheScope,
	queryVec []float32,
) (*CachedPayload, string, float64, bool, error) {
	partKey := SemanticPartitionKey(scope.Tenant, scope.Role, scope.AsOfDate)
	if len(queryVec) == 0 {
		return nil, partKey, 0, false, nil
	}
	items, err := c.client.LRange(ctx, partKey, 0, c.semanticMaxItems-1).Result()
	if err != nil {
		return nil, partKey, 0, false, err
	}
	bestPayload, bestSim := matchBestSemanticEntry(items, queryVec)
	if bestPayload != nil && bestSim >= c.semanticThreshold {
		return bestPayload, partKey, bestSim, true, nil
	}
	return nil, partKey, bestSim, false, nil
}

func matchBestSemanticEntry(items []string, queryVec []float32) (*CachedPayload, float64) {
	var bestSim float64
	var bestPayload *CachedPayload
	for _, raw := range items {
		var entry SemanticEntry
		if err := json.Unmarshal([]byte(raw), &entry); err != nil {
			continue
		}
		sim := CosineSimilarity(queryVec, entry.Embedding)
		if sim > bestSim {
			bestSim = sim
			p := entry.Payload
			bestPayload = &p
		}
	}
	return bestPayload, bestSim
}

// StoreSemantic inserts an entry at the head of the partition LRU list and caps length.
func (c *RedisCache) StoreSemantic(
	ctx context.Context,
	scope CacheScope,
	query string,
	queryVec []float32,
	payload CachedPayload,
) error {
	if len(queryVec) == 0 {
		return nil
	}
	partKey := SemanticPartitionKey(scope.Tenant, scope.Role, scope.AsOfDate)
	entry := SemanticEntry{
		QueryHash: QueryHash(query),
		Embedding: queryVec,
		Payload:   payload,
		CreatedAt: time.Now().UTC().Format(time.RFC3339),
	}
	encoded, err := json.Marshal(entry)
	if err != nil {
		return fmt.Errorf("marshal semantic entry: %w", err)
	}
	pipe := c.client.TxPipeline()
	pipe.LPush(ctx, partKey, encoded)
	pipe.LTrim(ctx, partKey, 0, c.semanticMaxItems-1)
	pipe.Expire(ctx, partKey, c.exactTTL)
	_, err = pipe.Exec(ctx)
	return err
}

// RecordStat increments docmind:stats:{role}:{exact_hit|semantic_hit|miss}.
func (c *RedisCache) RecordStat(ctx context.Context, role, tier string) {
	metric := "miss"
	switch tier {
	case "EXACT_HIT":
		metric = "exact_hit"
	case "SEMANTIC_HIT":
		metric = "semantic_hit"
	}
	_ = c.client.Incr(ctx, StatsKey(role, metric)).Err()
}

// GetAuditSnapshot returns per-role cache stats and metadata-only key listings.
func (c *RedisCache) GetAuditSnapshot(ctx context.Context) (*AuditSnapshot, error) {
	stats := c.collectRoleStats(ctx)
	exactKeys, err := c.scanPatternMetadata(ctx, "docmind:exact:*")
	if err != nil {
		return nil, err
	}
	semKeys, err := c.scanPatternMetadata(ctx, "docmind:sem:*")
	if err != nil {
		return nil, err
	}
	keys := append(exactKeys, semKeys...)
	sort.Slice(keys, func(i, j int) bool {
		if keys[i].Role != keys[j].Role {
			return keys[i].Role < keys[j].Role
		}
		return keys[i].Key < keys[j].Key
	})
	return &AuditSnapshot{StatsByRole: stats, ActiveKeys: keys}, nil
}

func (c *RedisCache) getInt64Stat(ctx context.Context, key string) int64 {
	val, err := c.client.Get(ctx, key).Int64()
	if err != nil && !errors.Is(err, redis.Nil) {
		log.Printf("redis stat read %s: %v", key, err)
	}
	return val
}

func (c *RedisCache) collectRoleStats(ctx context.Context) map[string]RoleCacheStats {
	roles := []string{"engineering", "legal", "executive"}
	stats := make(map[string]RoleCacheStats, len(roles))
	for _, role := range roles {
		stats[role] = RoleCacheStats{
			Role:        role,
			ExactHits:   c.getInt64Stat(ctx, StatsKey(role, "exact_hit")),
			SemanticHit: c.getInt64Stat(ctx, StatsKey(role, "semantic_hit")),
			Misses:      c.getInt64Stat(ctx, StatsKey(role, "miss")),
		}
	}
	return stats
}

func (c *RedisCache) scanPatternMetadata(ctx context.Context, pattern string) ([]KeyMetadata, error) {
	keys := make([]KeyMetadata, 0)
	var cursor uint64
	for {
		batch, nextCursor, err := c.client.Scan(ctx, cursor, pattern, 100).Result()
		if err != nil {
			return nil, fmt.Errorf("redis scan %s: %w", pattern, err)
		}
		for _, key := range batch {
			keys = append(keys, c.buildKeyMetadata(ctx, key))
		}
		cursor = nextCursor
		if cursor == 0 {
			break
		}
	}
	return keys, nil
}

func (c *RedisCache) buildKeyMetadata(ctx context.Context, key string) KeyMetadata {
	meta := KeyMetadata{Key: key, Tier: "EXACT", EntryCount: 1, TTLSeconds: -1}
	parts := strings.Split(key, ":")
	if len(parts) >= 5 {
		meta.Tenant = parts[2]
		meta.Role = parts[3]
		meta.AsOfDate = parts[4]
		if parts[1] == "sem" {
			meta.Tier = "SEMANTIC"
			count, err := c.client.LLen(ctx, key).Result()
			if err != nil && !errors.Is(err, redis.Nil) {
				log.Printf("redis llen %s: %v", key, err)
			}
			meta.EntryCount = count
		}
	}
	ttlDur, err := c.client.TTL(ctx, key).Result()
	if err != nil {
		log.Printf("redis ttl %s: %v", key, err)
		return meta
	}
	if ttlSec := int64(ttlDur / time.Second); ttlSec >= 0 {
		meta.TTLSeconds = ttlSec
	}
	return meta
}
