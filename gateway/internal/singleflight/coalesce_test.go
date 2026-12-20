package singleflight

import (
	"sync"
	"sync/atomic"
	"testing"
	"time"
)

func TestCoalescerDeduplicatesConcurrentCalls(t *testing.T) {
	c := New[string]()
	var executions atomic.Int32
	var coalescedCount atomic.Int32

	const workers = 20
	var wg sync.WaitGroup
	wg.Add(workers)
	start := make(chan struct{})

	for i := 0; i < workers; i++ {
		go func() {
			defer wg.Done()
			<-start
			val, coalesced, err := c.Do("meridian:executive:2026-04-01:abc123", func() (string, error) {
				executions.Add(1)
				time.Sleep(60 * time.Millisecond)
				return "single-result", nil
			})
			if err != nil {
				t.Errorf("unexpected error: %v", err)
			}
			if val != "single-result" {
				t.Errorf("unexpected value: %q", val)
			}
			if coalesced {
				coalescedCount.Add(1)
			}
		}()
	}

	close(start)
	wg.Wait()

	if got := executions.Load(); got != 1 {
		t.Fatalf("expected exactly 1 leader execution, got %d", got)
	}
	if got := coalescedCount.Load(); got < workers-5 {
		t.Fatalf("expected most of %d callers to coalesce, got %d", workers, got)
	}
}
