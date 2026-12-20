package config

import (
	"fmt"
	"os"
	"strconv"
	"strings"
	"time"
)

// Config holds all runtime settings for the DocMind Go Edge API Gateway.
type Config struct {
	Port                   string
	TenantID               string
	JWTSecret              string
	JWTIssuer              string
	JWTTTL                 time.Duration
	DatabaseAppURL         string
	RedisURL               string
	CacheExactTTL          time.Duration
	CacheSemanticThreshold float64
	CacheSemanticMaxItems  int64
	RagWorkerGRPCAddr      string
	RagWorkerHTTPAddr      string
	CorpusDir              string
	EvalsResultsDir        string
	LoadtestResultsDir     string
	RateLimitRPS           float64
	RateLimitBurst         int
	AllowedOrigins         []string
}

func envOrDefault(key, fallback string) string {
	if v := strings.TrimSpace(os.Getenv(key)); v != "" {
		return v
	}
	return fallback
}

func envIntOrDefault(key string, fallback int) int {
	v := strings.TrimSpace(os.Getenv(key))
	if v == "" {
		return fallback
	}
	n, err := strconv.Atoi(v)
	if err != nil {
		return fallback
	}
	return n
}

func envFloatOrDefault(key string, fallback float64) float64 {
	v := strings.TrimSpace(os.Getenv(key))
	if v == "" {
		return fallback
	}
	f, err := strconv.ParseFloat(v, 64)
	if err != nil {
		return fallback
	}
	return f
}

// Load reads environment variables into a validated Config struct.
func Load() (*Config, error) {
	originsRaw := envOrDefault("CORS_ALLOWED_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000")
	var origins []string
	for _, o := range strings.Split(originsRaw, ",") {
		if trimmed := strings.TrimSpace(o); trimmed != "" {
			origins = append(origins, trimmed)
		}
	}

	cfg := &Config{
		Port:                   envOrDefault("PORT", "8080"),
		TenantID:               envOrDefault("TENANT_ID", "meridian"),
		JWTSecret:              envOrDefault("JWT_SECRET", "change-me-in-production-use-at-least-32-random-bytes"),
		JWTIssuer:              envOrDefault("JWT_ISSUER", "docmind-gateway"),
		JWTTTL:                 time.Duration(envIntOrDefault("JWT_TTL_SECONDS", 86400)) * time.Second,
		DatabaseAppURL:         envOrDefault("DATABASE_APP_URL", "postgresql://docmind_app:docmind_app_local_dev@localhost:5432/docmind"),
		RedisURL:               envOrDefault("REDIS_URL", "redis://localhost:6380/0"),
		CacheExactTTL:          time.Duration(envIntOrDefault("CACHE_EXACT_TTL_SECONDS", 3600)) * time.Second,
		CacheSemanticThreshold: envFloatOrDefault("CACHE_SEMANTIC_THRESHOLD", 0.96),
		CacheSemanticMaxItems:  int64(envIntOrDefault("CACHE_SEMANTIC_MAX_ENTRIES", 200)),
		RagWorkerGRPCAddr:      envOrDefault("RAG_WORKER_GRPC_ADDR", "localhost:50051"),
		RagWorkerHTTPAddr:      envOrDefault("RAG_WORKER_HTTP_ADDR", "http://localhost:8001"),
		CorpusDir:              envOrDefault("CORPUS_DIR", "./corpus/pdfs"),
		EvalsResultsDir:        envOrDefault("EVALS_RESULTS_DIR", "./evals/results"),
		LoadtestResultsDir:     envOrDefault("LOADTEST_RESULTS_DIR", "./loadtest/results"),
		RateLimitRPS:           envFloatOrDefault("RATE_LIMIT_RPS", 50.0),
		RateLimitBurst:         envIntOrDefault("RATE_LIMIT_BURST", 100),
		AllowedOrigins:         origins,
	}

	if len(cfg.JWTSecret) < 16 {
		return nil, fmt.Errorf("JWT_SECRET must be at least 16 characters")
	}
	if cfg.CacheSemanticThreshold <= 0 || cfg.CacheSemanticThreshold > 1 {
		return nil, fmt.Errorf("CACHE_SEMANTIC_THRESHOLD must be in (0, 1]")
	}
	if cfg.CacheSemanticMaxItems <= 0 {
		cfg.CacheSemanticMaxItems = 200
	}
	return cfg, nil
}
