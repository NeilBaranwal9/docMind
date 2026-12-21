package middleware

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"log"
	"net/http"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/go-chi/chi/v5"
	"github.com/meridian/docmind/gateway/internal/auth"
	"github.com/prometheus/client_golang/prometheus"
	"golang.org/x/time/rate"
)

// Metrics registers Prometheus telemetry required by SPEC Section 4.
type Metrics struct {
	RequestsTotal            *prometheus.CounterVec
	RequestDurationMS        *prometheus.HistogramVec
	CacheHitsTotal           *prometheus.CounterVec
	RLSDenialsTotal          *prometheus.CounterVec
	SingleflightCoalescedTot *prometheus.CounterVec
}

// NewMetrics creates and registers Prometheus collectors on reg.
func NewMetrics(reg prometheus.Registerer) *Metrics {
	m := &Metrics{
		RequestsTotal: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "docmind_requests_total",
			Help: "Total HTTP requests served by the DocMind Go edge gateway.",
		}, []string{"method", "route", "status"}),
		RequestDurationMS: prometheus.NewHistogramVec(prometheus.HistogramOpts{
			Name:    "docmind_request_duration_ms",
			Help:    "HTTP request latency distribution in milliseconds.",
			Buckets: []float64{2, 5, 10, 20, 50, 100, 250, 500, 1000, 2500, 5000, 15000, 60000},
		}, []string{"method", "route"}),
		CacheHitsTotal: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "docmind_cache_hits_total",
			Help: "Query cache outcomes partitioned by tier and role.",
		}, []string{"tier", "role"}),
		RLSDenialsTotal: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "docmind_rls_denials_total",
			Help: "Total authorization / RLS denials enforced by the gateway.",
		}, []string{"resource", "role"}),
		SingleflightCoalescedTot: prometheus.NewCounterVec(prometheus.CounterOpts{
			Name: "docmind_singleflight_coalesced_total",
			Help: "Concurrent identical requests coalesced by singleflight.",
		}, []string{"role"}),
	}
	reg.MustRegister(
		m.RequestsTotal,
		m.RequestDurationMS,
		m.CacheHitsTotal,
		m.RLSDenialsTotal,
		m.SingleflightCoalescedTot,
	)
	return m
}

type statusRecorder struct {
	http.ResponseWriter
	status int
}

func (sr *statusRecorder) WriteHeader(code int) {
	sr.status = code
	sr.ResponseWriter.WriteHeader(code)
}

// Flush forwards SSE flushes to the underlying ResponseWriter.
func (sr *statusRecorder) Flush() {
	if f, ok := sr.ResponseWriter.(http.Flusher); ok {
		f.Flush()
	}
}

// RequestID attaches a trace request ID header to every response.
func RequestID(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		reqID := strings.TrimSpace(r.Header.Get("X-Request-ID"))
		if reqID == "" {
			var b [8]byte
			if _, err := rand.Read(b[:]); err != nil {
				log.Printf("request id entropy error: %v", err)
			}
			reqID = hex.EncodeToString(b[:])
		}
		w.Header().Set("X-Request-ID", reqID)
		next.ServeHTTP(w, r)
	})
}

// CORS configures browser access for the Next.js workbench.
func CORS(allowedOrigins []string) func(http.Handler) http.Handler {
	allowed := make(map[string]bool, len(allowedOrigins))
	for _, o := range allowedOrigins {
		allowed[o] = true
	}
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			origin := r.Header.Get("Origin")
			if origin != "" && allowed[origin] {
				w.Header().Set("Access-Control-Allow-Origin", origin)
				w.Header().Set("Vary", "Origin")
				w.Header().Set("Access-Control-Allow-Credentials", "true")
				w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
				w.Header().Set("Access-Control-Allow-Headers", "Authorization, Content-Type, X-DocMind-Bypass-Cache, X-Request-ID")
				w.Header().Set("Access-Control-Expose-Headers", "X-Request-ID")
			}
			if r.Method == http.MethodOptions {
				w.WriteHeader(http.StatusNoContent)
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

// Instrument records Prometheus request count and latency histograms.
func Instrument(metrics *Metrics) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			start := time.Now()
			rec := &statusRecorder{ResponseWriter: w, status: http.StatusOK}
			next.ServeHTTP(rec, r)
			route := r.URL.Path
			if rc := chi.RouteContext(r.Context()); rc != nil && rc.RoutePattern() != "" {
				route = rc.RoutePattern()
			}
			elapsedMS := float64(time.Since(start).Microseconds()) / 1000.0
			metrics.RequestsTotal.WithLabelValues(r.Method, route, strconv.Itoa(rec.status)).Inc()
			metrics.RequestDurationMS.WithLabelValues(r.Method, route).Observe(elapsedMS)
		})
	}
}

// TenantRateLimiter enforces a per-tenant token bucket limiter.
type TenantRateLimiter struct {
	mu       sync.Mutex
	limiters map[string]*rate.Limiter
	rps      rate.Limit
	burst    int
}

// NewTenantRateLimiter creates a per-tenant token bucket rate limiter.
func NewTenantRateLimiter(rps float64, burst int) *TenantRateLimiter {
	if rps <= 0 {
		rps = 50
	}
	if burst <= 0 {
		burst = 100
	}
	return &TenantRateLimiter{
		limiters: make(map[string]*rate.Limiter),
		rps:      rate.Limit(rps),
		burst:    burst,
	}
}

func (rl *TenantRateLimiter) getLimiter(tenantID string) *rate.Limiter {
	rl.mu.Lock()
	defer rl.mu.Unlock()
	lim, ok := rl.limiters[tenantID]
	if !ok {
		lim = rate.NewLimiter(rl.rps, rl.burst)
		rl.limiters[tenantID] = lim
	}
	return lim
}

// Middleware rejects requests exceeding the tenant token bucket.
func (rl *TenantRateLimiter) Middleware(defaultTenant string) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			tenant := defaultTenant
			if claims, ok := auth.ClaimsFromContext(r.Context()); ok && claims.TenantID != "" {
				tenant = claims.TenantID
			}
			if !rl.getLimiter(tenant).Allow() {
				writeJSONError(w, http.StatusTooManyRequests, "rate limit exceeded for tenant")
				return
			}
			next.ServeHTTP(w, r)
		})
	}
}

// RequireAuth validates the HS256 Bearer JWT and stores verified claims on request context.
// allowQueryToken is enabled strictly for the PDF viewer endpoint.
func RequireAuth(jwtSvc *auth.Service, allowQueryToken bool) func(http.Handler) http.Handler {
	return func(next http.Handler) http.Handler {
		return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			var tokenStr string
			authHeader := strings.TrimSpace(r.Header.Get("Authorization"))
			if strings.HasPrefix(strings.ToLower(authHeader), "bearer ") {
				tokenStr = strings.TrimSpace(authHeader[7:])
			} else if allowQueryToken {
				tokenStr = strings.TrimSpace(r.URL.Query().Get("token"))
			}

			claims, err := jwtSvc.VerifyToken(tokenStr)
			if err != nil {
				writeJSONError(w, http.StatusUnauthorized, "missing or invalid bearer JWT")
				return
			}
			next.ServeHTTP(w, r.WithContext(auth.WithClaims(r.Context(), claims)))
		})
	}
}

func writeJSONError(w http.ResponseWriter, code int, msg string) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(map[string]string{"error": msg})
}
