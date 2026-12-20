package cache

import (
	"math"
	"strings"
	"testing"
)

func TestACLScopedKeyIsolation(t *testing.T) {
	q1 := "What are the severance package terms under Project Borealis?"
	q2 := "  what   are the   severance package terms under project borealis? "

	if NormalizeQuery(q1) != NormalizeQuery(q2) {
		t.Fatalf("expected normalized queries to match: %q vs %q", NormalizeQuery(q1), NormalizeQuery(q2))
	}

	execKey := ExactKey("meridian", "executive", "2026-04-01", q1)
	engKey := ExactKey("meridian", "engineering", "2026-04-01", q2)
	oldDateKey := ExactKey("meridian", "executive", "2025-01-01", q1)
	otherTenantKey := ExactKey("acme", "executive", "2026-04-01", q1)

	if execKey == engKey {
		t.Fatalf("executive and engineering keys MUST differ, both got %s", execKey)
	}
	if execKey == oldDateKey {
		t.Fatalf("different as_of_date keys MUST differ, both got %s", execKey)
	}
	if execKey == otherTenantKey {
		t.Fatalf("different tenant keys MUST differ, both got %s", execKey)
	}
	if !strings.HasPrefix(execKey, "docmind:exact:meridian:executive:2026-04-01:") {
		t.Fatalf("unexpected exact key prefix: %s", execKey)
	}

	semExec := SemanticPartitionKey("meridian", "executive", "2026-04-01")
	semEng := SemanticPartitionKey("meridian", "engineering", "2026-04-01")
	if semExec == semEng {
		t.Fatalf("semantic partitions MUST differ across roles: %s", semExec)
	}
	if semExec != "docmind:sem:meridian:executive:2026-04-01" {
		t.Fatalf("unexpected semantic partition key: %s", semExec)
	}
}

func TestCosineSimilarity(t *testing.T) {
	same := CosineSimilarity([]float32{1, 2, 3}, []float32{2, 4, 6})
	if math.Abs(same-1.0) > 1e-6 {
		t.Fatalf("expected 1.0 for collinear vectors, got %f", same)
	}
	ortho := CosineSimilarity([]float32{1, 0, 0}, []float32{0, 1, 0})
	if math.Abs(ortho-0.0) > 1e-6 {
		t.Fatalf("expected 0.0 for orthogonal vectors, got %f", ortho)
	}
	near := CosineSimilarity([]float32{1, 0, 0}, []float32{0.98, 0.199, 0})
	if near < 0.96 {
		t.Fatalf("expected near >= 0.96, got %f", near)
	}
	if got := CosineSimilarity([]float32{1, 0}, []float32{1, 0, 0}); got != 0 {
		t.Fatalf("expected 0 for mismatched lengths, got %f", got)
	}
}
