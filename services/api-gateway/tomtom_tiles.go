package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"sync"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/redis/go-redis/v9"
)

// The tile proxy keeps the TomTom credential out of browser requests. A short
// cache avoids repeated upstream requests while users pan or revisit tiles.
var tomtomTiles = struct {
	sync.Mutex
	items map[string]cachedTrafficTile
}{items: make(map[string]cachedTrafficTile)}

type cachedTrafficTile struct {
	image     []byte
	expiresAt time.Time
}

const tomtomMonthlyRequestLimit = 18000 // Keep a buffer below TomTom's 200K free tile allowance.

var sharedTrafficTileCache *redis.Client

func (a *App) tomtomMapTile(c *gin.Context) {
	key := strings.TrimSpace(envOr("TOMTOM_API_KEY", ""))
	if key == "" {
		c.JSON(http.StatusServiceUnavailable, gin.H{"error": "TomTom map tiles are not configured"})
		return
	}
	layer := c.Param("layer")
	format, contentType := "", ""
	switch layer {
	case "satellite":
		format, contentType = "jpg", "image/jpeg"
	case "hybrid":
		format, contentType = "png", "image/png"
	default:
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid map tile layer"})
		return
	}
	z, errZ := strconv.Atoi(c.Param("z"))
	x, errX := strconv.Atoi(c.Param("x"))
	y, errY := strconv.Atoi(c.Param("y"))
	if errZ != nil || errX != nil || errY != nil || z < 6 || z > 18 || x < 0 || y < 0 || x >= 1<<z || y >= 1<<z {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid map tile coordinates"})
		return
	}
	if !tileIntersectsConfiguredRegion(z, x, y) {
		c.Status(http.StatusNoContent)
		return
	}
	tileID := fmt.Sprintf("map/%s/%d/%d/%d", layer, z, x, y)
	if image, ok := getTrafficTile(tileID); ok {
		c.Header("Cache-Control", "public, max-age=3600")
		c.Data(http.StatusOK, contentType, image)
		return
	}
	usageKey := "traffic:tomtom:map-tile-requests:" + time.Now().UTC().Format("200601")
	usage, err := a.cache.Incr(c.Request.Context(), usageKey).Result()
	if err != nil {
		c.JSON(http.StatusServiceUnavailable, gin.H{"error": "map tile usage guard unavailable"})
		return
	}
	if usage == 1 {
		_ = a.cache.Expire(c.Request.Context(), usageKey, 35*24*time.Hour).Err()
	}
	if usage > tomtomMonthlyRequestLimit {
		c.Header("Cache-Control", "no-store")
		c.JSON(http.StatusTooManyRequests, gin.H{"error": "monthly TomTom map tile budget reached"})
		return
	}
	endpoint := fmt.Sprintf("https://api.tomtom.com/map/1/tile/%s/main/%d/%d/%d.%s", map[string]string{"satellite": "sat", "hybrid": "hybrid"}[layer], z, x, y, format)
	upstreamURL, _ := url.Parse(endpoint)
	query := upstreamURL.Query()
	query.Set("key", key)
	if layer == "hybrid" {
		query.Set("tileSize", "256")
		query.Set("view", "IN")
	}
	upstreamURL.RawQuery = query.Encode()
	request, err := http.NewRequestWithContext(c.Request.Context(), http.MethodGet, upstreamURL.String(), nil)
	if err != nil {
		c.JSON(http.StatusBadGateway, gin.H{"error": "TomTom map provider unavailable"})
		return
	}
	request.Header.Set("Accept", contentType)
	response, err := (&http.Client{Timeout: 7 * time.Second}).Do(request)
	if err != nil {
		c.JSON(http.StatusBadGateway, gin.H{"error": "TomTom map provider unavailable"})
		return
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		log.Printf("TomTom map tile provider returned HTTP %d for %s", response.StatusCode, layer)
		c.JSON(http.StatusBadGateway, gin.H{"error": "TomTom map provider unavailable"})
		return
	}
	image, err := io.ReadAll(io.LimitReader(response.Body, 2<<20))
	if err != nil || len(image) == 0 || len(image) >= 2<<20 {
		c.JSON(http.StatusBadGateway, gin.H{"error": "invalid TomTom map tile response"})
		return
	}
	setTrafficTile(tileID, image)
	c.Header("Cache-Control", "public, max-age=3600")
	c.Data(http.StatusOK, contentType, image)
}

func (a *App) tomtomFlowTile(c *gin.Context) {
	key := strings.TrimSpace(envOr("TOMTOM_API_KEY", ""))
	if key == "" {
		c.JSON(http.StatusServiceUnavailable, gin.H{"error": "TomTom traffic overlay is not configured"})
		return
	}
	z, errZ := strconv.Atoi(c.Param("z"))
	x, errX := strconv.Atoi(c.Param("x"))
	y, errY := strconv.Atoi(c.Param("y"))
	if errZ != nil || errX != nil || errY != nil || z < 6 || z > 16 || x < 0 || y < 0 || x >= 1<<z || y >= 1<<z {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid traffic tile coordinates"})
		return
	}
	if !tileIntersectsConfiguredRegion(z, x, y) {
		c.Status(http.StatusNoContent)
		return
	}

	tileID := fmt.Sprintf("%d/%d/%d", z, x, y)
	if image, ok := getTrafficTile(tileID); ok {
		c.Header("Cache-Control", "public, max-age=60")
		c.Data(http.StatusOK, "image/png", image)
		return
	}
	period := time.Now().UTC().Format("200601")
	usageKey := "traffic:tomtom:flow-tile-requests:" + period
	usage, err := a.cache.Incr(c.Request.Context(), usageKey).Result()
	if err != nil {
		log.Printf("TomTom flow tile usage guard unavailable (%T)", err)
		c.JSON(http.StatusServiceUnavailable, gin.H{"error": "traffic provider temporarily unavailable"})
		return
	}
	if usage == 1 {
		_ = a.cache.Expire(c.Request.Context(), usageKey, 35*24*time.Hour).Err()
	}
	if usage > tomtomMonthlyRequestLimit {
		c.Header("Cache-Control", "no-store")
		c.JSON(http.StatusTooManyRequests, gin.H{"error": "monthly TomTom traffic tile budget reached"})
		return
	}

	endpoint := fmt.Sprintf("https://api.tomtom.com/traffic/map/4/tile/flow/absolute/%d/%d/%d.png", z, x, y)
	upstreamURL, _ := url.Parse(endpoint)
	query := upstreamURL.Query()
	query.Set("key", key)
	upstreamURL.RawQuery = query.Encode()
	request, err := http.NewRequestWithContext(c.Request.Context(), http.MethodGet, upstreamURL.String(), nil)
	if err != nil {
		c.JSON(http.StatusBadGateway, gin.H{"error": "TomTom traffic provider unavailable"})
		return
	}
	request.Header.Set("Accept", "image/png")
	client := http.Client{Timeout: 5 * time.Second}
	response, err := client.Do(request)
	if err != nil {
		var urlFailure *url.Error
		if errors.As(err, &urlFailure) {
			var networkFailure *net.OpError
			if errors.As(urlFailure.Err, &networkFailure) {
				log.Printf("TomTom flow tile network request failed: operation=%s cause=%T timeout=%t", networkFailure.Op, networkFailure.Err, networkFailure.Timeout())
			} else {
				log.Printf("TomTom flow tile request failed: cause=%T", urlFailure.Err)
			}
		} else {
			log.Printf("TomTom flow tile request failed (%T)", err)
		}
		c.JSON(http.StatusBadGateway, gin.H{"error": "TomTom traffic provider unavailable"})
		return
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		// Never forward provider bodies or URLs; they may contain sensitive details.
		log.Printf("TomTom flow tile provider returned HTTP %d", response.StatusCode)
		c.JSON(http.StatusBadGateway, gin.H{"error": "TomTom traffic provider unavailable"})
		return
	}
	image, err := io.ReadAll(io.LimitReader(response.Body, 2<<20))
	if err != nil || len(image) == 0 || len(image) >= 2<<20 {
		c.JSON(http.StatusBadGateway, gin.H{"error": "invalid traffic tile response"})
		return
	}
	setTrafficTile(tileID, image)
	c.Header("Cache-Control", "public, max-age=60")
	c.Data(http.StatusOK, "image/png", image)
}

func getTrafficTile(id string) ([]byte, bool) {
	if sharedTrafficTileCache != nil {
		if cached, err := sharedTrafficTileCache.Get(context.Background(), "traffic:tile:"+id).Bytes(); err == nil {
		return cached, true
		}
	}
	tomtomTiles.Lock()
	defer tomtomTiles.Unlock()
	tile, ok := tomtomTiles.items[id]
	if !ok || time.Now().After(tile.expiresAt) {
		delete(tomtomTiles.items, id)
		return nil, false
	}
	return tile.image, true
}

func setTrafficTile(id string, image []byte) {
	if sharedTrafficTileCache != nil {
		_ = sharedTrafficTileCache.Set(context.Background(), "traffic:tile:"+id, image, 10*time.Minute).Err()
	}
	tomtomTiles.Lock()
	defer tomtomTiles.Unlock()
	now := time.Now()
	for tileID, tile := range tomtomTiles.items {
		if now.After(tile.expiresAt) {
			delete(tomtomTiles.items, tileID)
		}
	}
	if len(tomtomTiles.items) >= 2048 {
		for tileID := range tomtomTiles.items {
			delete(tomtomTiles.items, tileID)
			break
		}
	}
	tomtomTiles.items[id] = cachedTrafficTile{image: image, expiresAt: now.Add(60 * time.Second)}
}

func tileIntersectsConfiguredRegion(z, x, y int) bool {
	parts := strings.Split(envOr("OSM_BBOX", "11.6443,78.1260,11.6843,78.1660"), ",")
	if len(parts) != 4 {
		return true // Let TomTom's own API validate tiles if custom config is malformed.
	}
	south, errSouth := strconv.ParseFloat(strings.TrimSpace(parts[0]), 64)
	west, errWest := strconv.ParseFloat(strings.TrimSpace(parts[1]), 64)
	north, errNorth := strconv.ParseFloat(strings.TrimSpace(parts[2]), 64)
	east, errEast := strconv.ParseFloat(strings.TrimSpace(parts[3]), 64)
	if errSouth != nil || errWest != nil || errNorth != nil || errEast != nil {
		return true
	}
	n := math.Exp2(float64(z))
	tileWest := float64(x)/n*360 - 180
	tileEast := float64(x+1)/n*360 - 180
	latitude := func(tileY int) float64 {
		return math.Atan(math.Sinh(math.Pi*(1-2*float64(tileY)/n))) * 180 / math.Pi
	}
	tileNorth, tileSouth := latitude(y), latitude(y+1)
	return tileEast >= west && tileWest <= east && tileNorth >= south && tileSouth <= north
}
