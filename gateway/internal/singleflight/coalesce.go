package singleflight

import (
	"sync/atomic"

	"golang.org/x/sync/singleflight"
)

// Coalescer deduplicates concurrent identical in-flight requests keyed by tenant+role+date+queryHash.
type Coalescer[T any] struct {
	group singleflight.Group
}

// New creates a new generic Coalescer.
func New[T any]() *Coalescer[T] {
	return &Coalescer[T]{}
}

// Do executes fn at most once for concurrent callers sharing key.
// It returns the result, whether the caller coalesced onto another flight (follower), and any error.
func (c *Coalescer[T]) Do(key string, fn func() (T, error)) (result T, coalesced bool, err error) {
	var ran atomic.Bool
	val, callErr, shared := c.group.Do(key, func() (any, error) {
		ran.Store(true)
		return fn()
	})
	isFollower := shared && !ran.Load()
	if callErr != nil {
		var zero T
		return zero, isFollower, callErr
	}
	return val.(T), isFollower, nil
}
