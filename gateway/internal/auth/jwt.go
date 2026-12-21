package auth

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

// ErrInvalidRole indicates an unsupported role claim was requested or presented.
var ErrInvalidRole = errors.New("invalid role; allowed roles are engineering, legal, executive")

// ErrInvalidToken indicates the JWT signature, algorithm, issuer, or claims failed validation.
var ErrInvalidToken = errors.New("invalid or expired authentication token")

type contextKey string

const claimsContextKey contextKey = "docmind_jwt_claims"

var roleAllowedTags = map[string][]string{
	"engineering": {"public_employee", "engineering"},
	"legal":       {"public_employee", "legal"},
	"executive":   {"public_employee", "engineering", "legal", "executive"},
}

// Claims represents verified DocMind HS256 JWT claims.
type Claims struct {
	TenantID    string   `json:"tenant_id"`
	Role        string   `json:"role"`
	AllowedTags []string `json:"allowed_tags"`
	jwt.RegisteredClaims
}

// TokenResponse is returned by POST /api/auth/switch-role.
type TokenResponse struct {
	Token       string   `json:"token"`
	Role        string   `json:"role"`
	TenantID    string   `json:"tenant_id"`
	AllowedTags []string `json:"allowed_tags"`
	ExpiresAt   string   `json:"expires_at"`
}

// IsValidRole returns true iff role is one of the 3 enterprise RBAC roles.
func IsValidRole(role string) bool {
	_, ok := roleAllowedTags[strings.ToLower(strings.TrimSpace(role))]
	return ok
}

// AllowedTags returns a copy of explicit RLS tags matching PostgreSQL allowed_access_tags().
func AllowedTags(role string) []string {
	tags, ok := roleAllowedTags[strings.ToLower(strings.TrimSpace(role))]
	if !ok {
		return []string{"public_employee"}
	}
	out := make([]string, len(tags))
	copy(out, tags)
	return out
}

// Service issues and validates HS256 JWT tokens.
type Service struct {
	secret   []byte
	issuer   string
	tenantID string
	ttl      time.Duration
}

// NewService constructs a JWT Service.
func NewService(secret, issuer, tenantID string, ttl time.Duration) *Service {
	return &Service{
		secret:   []byte(secret),
		issuer:   issuer,
		tenantID: tenantID,
		ttl:      ttl,
	}
}

// IssueRoleToken mints a signed HS256 JWT for the requested role.
func (s *Service) IssueRoleToken(role string) (*TokenResponse, error) {
	normalized := strings.ToLower(strings.TrimSpace(role))
	if !IsValidRole(normalized) {
		return nil, fmt.Errorf("%w: %q", ErrInvalidRole, role)
	}
	now := time.Now().UTC()
	exp := now.Add(s.ttl)
	tags := AllowedTags(normalized)

	claims := Claims{
		TenantID:    s.tenantID,
		Role:        normalized,
		AllowedTags: tags,
		RegisteredClaims: jwt.RegisteredClaims{
			Subject:   fmt.Sprintf("meridian-demo-%s", normalized),
			Issuer:    s.issuer,
			IssuedAt:  jwt.NewNumericDate(now),
			ExpiresAt: jwt.NewNumericDate(exp),
		},
	}

	token := jwt.NewWithClaims(jwt.SigningMethodHS256, claims)
	signed, err := token.SignedString(s.secret)
	if err != nil {
		return nil, fmt.Errorf("sign jwt: %w", err)
	}

	return &TokenResponse{
		Token:       signed,
		Role:        normalized,
		TenantID:    s.tenantID,
		AllowedTags: tags,
		ExpiresAt:   exp.Format(time.RFC3339),
	}, nil
}

func (s *Service) hs256KeyFunc(t *jwt.Token) (any, error) {
	if _, ok := t.Method.(*jwt.SigningMethodHMAC); !ok || t.Method.Alg() != jwt.SigningMethodHS256.Alg() {
		return nil, fmt.Errorf("%w: unexpected signing method %v", ErrInvalidToken, t.Header["alg"])
	}
	return s.secret, nil
}

func normalizeVerifiedClaims(raw jwt.Claims) (*Claims, error) {
	claims, ok := raw.(*Claims)
	if !ok || claims.TenantID == "" || !IsValidRole(claims.Role) {
		return nil, ErrInvalidToken
	}
	claims.Role = strings.ToLower(strings.TrimSpace(claims.Role))
	claims.AllowedTags = AllowedTags(claims.Role)
	return claims, nil
}

// VerifyToken validates HS256 signature, issuer, expiry, and role/tenant claims.
func (s *Service) VerifyToken(tokenStr string) (*Claims, error) {
	clean := strings.TrimSpace(tokenStr)
	if clean == "" {
		return nil, ErrInvalidToken
	}
	parsed, err := jwt.ParseWithClaims(
		clean,
		&Claims{},
		s.hs256KeyFunc,
		jwt.WithIssuer(s.issuer),
		jwt.WithExpirationRequired(),
		jwt.WithValidMethods([]string{jwt.SigningMethodHS256.Alg()}),
	)
	if err != nil || !parsed.Valid {
		return nil, ErrInvalidToken
	}
	return normalizeVerifiedClaims(parsed.Claims)
}

// WithClaims stores verified JWT claims in the request context.
func WithClaims(ctx context.Context, claims *Claims) context.Context {
	return context.WithValue(ctx, claimsContextKey, claims)
}

// ClaimsFromContext retrieves verified JWT claims from the request context.
func ClaimsFromContext(ctx context.Context) (*Claims, bool) {
	claims, ok := ctx.Value(claimsContextKey).(*Claims)
	return claims, ok && claims != nil
}
