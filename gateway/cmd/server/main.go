package main

import (
	"context"
	"errors"
	"log"
	"net/http"
	"os"
	"os/signal"
	"syscall"
	"time"

	"github.com/go-chi/chi/v5"
	chimw "github.com/go-chi/chi/v5/middleware"
	"github.com/meridian/docmind/gateway/internal/auth"
	"github.com/meridian/docmind/gateway/internal/cache"
	"github.com/meridian/docmind/gateway/internal/config"
	"github.com/meridian/docmind/gateway/internal/db"
	"github.com/meridian/docmind/gateway/internal/grpcclient"
	"github.com/meridian/docmind/gateway/internal/handlers"
	"github.com/meridian/docmind/gateway/internal/middleware"
	"github.com/prometheus/client_golang/prometheus"
)

func buildRouter(cfg *config.Config, jwtSvc *auth.Service, rateLimiter *middleware.TenantRateLimiter, metrics *middleware.Metrics, srv *handlers.Server) http.Handler {
	r := chi.NewRouter()
	r.Use(chimw.Recoverer)
	r.Use(middleware.RequestID)
	r.Use(middleware.CORS(cfg.AllowedOrigins))
	r.Use(middleware.Instrument(metrics))

	r.Get("/health", srv.Health)
	r.Get("/metrics", srv.Metrics)
	r.Post("/api/auth/switch-role", srv.SwitchRole)

	// PDF streaming allows ?token= fallback solely for browser PDF frame compatibility
	r.Group(func(pr chi.Router) {
		pr.Use(middleware.RequireAuth(jwtSvc, true))
		pr.Use(rateLimiter.Middleware(cfg.TenantID))
		pr.Get("/api/documents/{id}/pdf", srv.GetDocumentPDF)
	})

	// Strict Bearer-only JWT protected API routes
	r.Group(func(ar chi.Router) {
		ar.Use(middleware.RequireAuth(jwtSvc, false))
		ar.Use(rateLimiter.Middleware(cfg.TenantID))
		ar.Post("/api/query", srv.Query)
		ar.Get("/api/documents", srv.ListDocuments)
		ar.Post("/api/documents/upload", srv.UploadDocument)
		ar.Get("/api/diff", srv.Diff)
		ar.Get("/api/evals", srv.Evals)
		ar.Get("/api/audit", srv.Audit)
	})
	return r
}

func runServer(cfg *config.Config, handler http.Handler) {
	httpServer := &http.Server{
		Addr:              ":" + cfg.Port,
		Handler:           handler,
		ReadHeaderTimeout: 10 * time.Second,
		WriteTimeout:      0, // SSE streams remain open while tokens stream
		IdleTimeout:       120 * time.Second,
	}
	go func() {
		log.Printf("DocMind Go Edge Gateway listening on :%s (gRPC -> %s)", cfg.Port, cfg.RagWorkerGRPCAddr)
		if err := httpServer.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
			log.Fatalf("http server error: %v", err)
		}
	}()
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGINT, syscall.SIGTERM)
	<-stop
	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer shutdownCancel()
	if err := httpServer.Shutdown(shutdownCtx); err != nil {
		log.Printf("graceful shutdown error: %v", err)
	}
}

func main() {
	cfg, err := config.Load()
	if err != nil {
		log.Fatalf("load config: %v", err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
	store, err := db.NewStore(ctx, cfg.DatabaseAppURL)
	cancel()
	if err != nil {
		log.Fatalf("init postgres store: %v", err)
	}
	defer store.Close()

	redisCache, err := cache.NewRedisCache(cfg.RedisURL, cfg.CacheExactTTL, cfg.CacheSemanticThreshold, cfg.CacheSemanticMaxItems)
	if err != nil {
		log.Fatalf("init redis cache: %v", err)
	}
	defer func() {
		if cerr := redisCache.Close(); cerr != nil {
			log.Printf("close redis cache: %v", cerr)
		}
	}()

	pingCtx, pingCancel := context.WithTimeout(context.Background(), 5*time.Second)
	if err := redisCache.Ping(pingCtx); err != nil {
		pingCancel()
		log.Fatalf("redis ping failed: %v", err)
	}
	pingCancel()

	grpcCli, err := grpcclient.New(cfg.RagWorkerGRPCAddr)
	if err != nil {
		log.Fatalf("init grpc client: %v", err)
	}
	defer func() {
		if cerr := grpcCli.Close(); cerr != nil {
			log.Printf("close grpc client: %v", cerr)
		}
	}()

	jwtSvc := auth.NewService(cfg.JWTSecret, cfg.JWTIssuer, cfg.TenantID, cfg.JWTTTL)
	metrics := middleware.NewMetrics(prometheus.DefaultRegisterer)
	rateLimiter := middleware.NewTenantRateLimiter(cfg.RateLimitRPS, cfg.RateLimitBurst)
	srv := handlers.NewServer(cfg, jwtSvc, redisCache, store, grpcCli, metrics)
	runServer(cfg, buildRouter(cfg, jwtSvc, rateLimiter, metrics, srv))
}
