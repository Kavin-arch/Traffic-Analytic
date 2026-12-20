package main

import (
	"fmt"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/gin-gonic/gin"
)

var latencyBuckets = []float64{0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10}

type requestObservation struct {
	count   uint64
	sum     float64
	buckets []uint64
}

type requestMetrics struct {
	mu      sync.RWMutex
	entries map[string]*requestObservation
}

func newRequestMetrics() *requestMetrics {
	return &requestMetrics{entries: make(map[string]*requestObservation)}
}

func (m *requestMetrics) middleware() gin.HandlerFunc {
	return func(c *gin.Context) {
		started := time.Now()
		c.Next()
		route := c.FullPath()
		if route == "" {
			route = "unmatched"
		}
		key := c.Request.Method + "\x00" + route + "\x00" + strconv.Itoa(c.Writer.Status())
		seconds := time.Since(started).Seconds()
		m.mu.Lock()
		entry := m.entries[key]
		if entry == nil {
			entry = &requestObservation{buckets: make([]uint64, len(latencyBuckets))}
			m.entries[key] = entry
		}
		entry.count++
		entry.sum += seconds
		for i, upper := range latencyBuckets {
			if seconds <= upper {
				entry.buckets[i]++
			}
		}
		m.mu.Unlock()
	}
}

func (a *App) metricsHandler(c *gin.Context) {
	var mem runtime.MemStats
	runtime.ReadMemStats(&mem)
	c.Header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	_, _ = fmt.Fprintf(c.Writer, "# HELP api_http_requests_total Total HTTP requests handled by the API gateway.\n# TYPE api_http_requests_total counter\n")
	_, _ = fmt.Fprintf(c.Writer, "# HELP api_http_request_duration_seconds HTTP request duration in seconds.\n# TYPE api_http_request_duration_seconds histogram\n")
	_, _ = fmt.Fprintf(c.Writer, "# HELP api_go_goroutines Number of current goroutines.\n# TYPE api_go_goroutines gauge\napi_go_goroutines %d\n", runtime.NumGoroutine())
	_, _ = fmt.Fprintf(c.Writer, "# HELP api_go_heap_alloc_bytes Bytes of allocated heap objects.\n# TYPE api_go_heap_alloc_bytes gauge\napi_go_heap_alloc_bytes %d\n", mem.HeapAlloc)

	a.metrics.mu.RLock()
	defer a.metrics.mu.RUnlock()
	keys := make([]string, 0, len(a.metrics.entries))
	for key := range a.metrics.entries {
		keys = append(keys, key)
	}
	sort.Strings(keys)
	for _, key := range keys {
		parts := strings.Split(key, "\x00")
		if len(parts) != 3 {
			continue
		}
		labels := fmt.Sprintf("method=%q,route=%q,status=%q", parts[0], parts[1], parts[2])
		entry := a.metrics.entries[key]
		_, _ = fmt.Fprintf(c.Writer, "api_http_requests_total{%s} %d\n", labels, entry.count)
		for i, upper := range latencyBuckets {
			_, _ = fmt.Fprintf(c.Writer, "api_http_request_duration_seconds_bucket{%s,le=%q} %d\n", labels, strconv.FormatFloat(upper, 'g', -1, 64), entry.buckets[i])
		}
		_, _ = fmt.Fprintf(c.Writer, "api_http_request_duration_seconds_bucket{%s,le=\"+Inf\"} %d\n", labels, entry.count)
		_, _ = fmt.Fprintf(c.Writer, "api_http_request_duration_seconds_sum{%s} %g\napi_http_request_duration_seconds_count{%s} %d\n", labels, entry.sum, labels, entry.count)
	}
}

