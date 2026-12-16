package main

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
)

type locationResult struct {
	Latitude  string `json:"lat"`
	Longitude string `json:"lon"`
	Name      string `json:"display_name"`
}

func (a *App) searchLocation(c *gin.Context) {
	query := strings.TrimSpace(c.Query("q"))
	if len(query) < 2 || len(query) > 80 {
		c.JSON(http.StatusBadRequest, gin.H{"error": "search text must be between 2 and 80 characters"})
		return
	}
	ctx, cancel := context.WithTimeout(c.Request.Context(), 8*time.Second)
	defer cancel()
	cacheKey := "traffic:location-search:" + strings.ToLower(query)
	if cached, err := a.cache.Get(ctx, cacheKey).Bytes(); err == nil {
		c.Data(http.StatusOK, "application/json", cached)
		return
	}
	allowed, err := a.cache.SetNX(ctx, "traffic:nominatim:one-request-per-second", "1", 1100*time.Millisecond).Result()
	if err != nil {
		c.JSON(http.StatusServiceUnavailable, gin.H{"error": "location search is temporarily unavailable"})
		return
	}
	if !allowed {
		c.JSON(http.StatusTooManyRequests, gin.H{"error": "wait briefly before searching again"})
		return
	}

	parts := strings.Split(envOr("OSM_BBOX", "11.6443,78.1260,11.6843,78.1660"), ",")
	if len(parts) != 4 {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "map region is misconfigured"})
		return
	}
	values := url.Values{
		"q": {query}, "format": {"jsonv2"}, "limit": {"5"}, "bounded": {"1"},
		"viewbox": {fmt.Sprintf("%s,%s,%s,%s", strings.TrimSpace(parts[1]), strings.TrimSpace(parts[2]), strings.TrimSpace(parts[3]), strings.TrimSpace(parts[0]))},
	}
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "https://nominatim.openstreetmap.org/search?"+values.Encode(), nil)
	if err != nil {
		c.JSON(http.StatusBadGateway, gin.H{"error": "location search provider unavailable"})
		return
	}
	request.Header.Set("Accept", "application/json")
	request.Header.Set("User-Agent", "FlowstateTrafficAnalytics/1.0 (interactive Salem map search)")
	allowedOrigins := strings.Split(envOr("CORS_ALLOWED_ORIGINS", "http://localhost:3000"), ",")
	request.Header.Set("Referer", strings.TrimRight(strings.TrimSpace(allowedOrigins[0]), "/")+"/")
	response, err := (&http.Client{Timeout: 7 * time.Second}).Do(request)
	if err != nil {
		c.JSON(http.StatusBadGateway, gin.H{"error": "location search provider unavailable"})
		return
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		c.JSON(http.StatusBadGateway, gin.H{"error": "location search provider unavailable"})
		return
	}
	var results []locationResult
	if err := json.NewDecoder(io.LimitReader(response.Body, 1<<20)).Decode(&results); err != nil {
		c.JSON(http.StatusBadGateway, gin.H{"error": "invalid location search response"})
		return
	}
	body, err := json.Marshal(gin.H{"items": results, "count": len(results)})
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not format location search results"})
		return
	}
	_ = a.cache.Set(ctx, cacheKey, body, 24*time.Hour).Err()
	c.Data(http.StatusOK, "application/json", body)
}
