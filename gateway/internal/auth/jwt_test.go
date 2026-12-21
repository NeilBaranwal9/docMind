package auth

import (
	"errors"
	"testing"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

func assertRoleTokenRoundTrip(t *testing.T, svc *Service, role string) {
	t.Helper()
	resp, err := svc.IssueRoleToken(role)
	if err != nil {
		t.Fatalf("IssueRoleToken(%q) unexpected error: %v", role, err)
	}
	if resp.Role != role || resp.TenantID != "meridian" || resp.Token == "" {
		t.Fatalf("unexpected token response: %+v", resp)
	}
	claims, err := svc.VerifyToken(resp.Token)
	if err != nil {
		t.Fatalf("VerifyToken(%q) unexpected error: %v", role, err)
	}
	if claims.Role != role || claims.TenantID != "meridian" {
		t.Fatalf("unexpected claims: %+v", claims)
	}
}

func TestIssueAndVerifyRoleToken(t *testing.T) {
	svc := NewService("super-secret-signing-key-32-bytes!", "docmind-gateway", "meridian", time.Hour)
	for _, role := range []string{"engineering", "legal", "executive"} {
		t.Run(role, func(t *testing.T) {
			assertRoleTokenRoundTrip(t, svc, role)
		})
	}
}

func TestRejectInvalidRoleAndTamperedToken(t *testing.T) {
	svc := NewService("super-secret-signing-key-32-bytes!", "docmind-gateway", "meridian", time.Hour)

	if _, err := svc.IssueRoleToken("superadmin"); !errors.Is(err, ErrInvalidRole) {
		t.Fatalf("expected ErrInvalidRole, got %v", err)
	}

	other := NewService("different-signing-key-32-bytes!!", "docmind-gateway", "meridian", time.Hour)
	forged, err := other.IssueRoleToken("executive")
	if err != nil {
		t.Fatalf("forge token error: %v", err)
	}
	if _, err := svc.VerifyToken(forged.Token); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("expected ErrInvalidToken for wrong secret, got %v", err)
	}

	// Reject expired token
	expiredSvc := NewService("super-secret-signing-key-32-bytes!", "docmind-gateway", "meridian", -time.Minute)
	expiredTok, err := expiredSvc.IssueRoleToken("legal")
	if err != nil {
		t.Fatalf("issue expired error: %v", err)
	}
	if _, err := svc.VerifyToken(expiredTok.Token); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("expected ErrInvalidToken for expired token, got %v", err)
	}

	// Reject alg=none
	noneTok := jwt.NewWithClaims(jwt.SigningMethodNone, jwt.MapClaims{
		"tenant_id": "meridian",
		"role":      "executive",
		"iss":       "docmind-gateway",
		"exp":       time.Now().Add(time.Hour).Unix(),
	})
	unsigned, err := noneTok.SignedString(jwt.UnsafeAllowNoneSignatureType)
	if err != nil {
		t.Fatalf("sign none token error: %v", err)
	}
	if _, err := svc.VerifyToken(unsigned); !errors.Is(err, ErrInvalidToken) {
		t.Fatalf("expected ErrInvalidToken for alg=none, got %v", err)
	}
}
