package main

import (
	"context"
	"log"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/jackc/pgx/v5/pgxpool"
	"github.com/redis/go-redis/v9"
)

type App struct {
	db         *pgxpool.Pool
	cache      *redis.Client
	jwtSecret  []byte
	mlURL      string
	streamHub  *Hub
	metrics    *requestMetrics
}

func main() {
	port := envOr("API_PORT", "8080")
	ctx := context.Background()
	dbURL := envOr("DATABASE_URL", "postgres://"+envOr("POSTGRES_USER", "traffic")+":"+envOr("POSTGRES_PASSWORD", "traffic_dev_only")+"@"+envOr("POSTGRES_HOST", "postgres")+":"+envOr("POSTGRES_PORT", "5432")+"/"+envOr("POSTGRES_DB", "traffic"))
	db, err := pgxpool.New(ctx, dbURL)
	if err != nil {
		log.Fatalf("connect to PostgreSQL: %v", err)
	}
	defer db.Close()
	if err := db.Ping(ctx); err != nil {
		log.Fatalf("PostgreSQL is not ready: %v", err)
	}

	cache := redis.NewClient(&redis.Options{Addr: envOr("REDIS_ADDR", "redis:6379"), Password: os.Getenv("REDIS_PASSWORD"), DB: 0})
	if err := cache.Ping(ctx).Err(); err != nil {
		log.Fatalf("Redis is not ready: %v", err)
	}
	sharedTrafficTileCache = cache
	secret := envOr("JWT_SECRET", "local_dev_secret_change_me")
	if len(secret) < 32 {
		log.Fatal("JWT_SECRET must contain at least 32 characters")
	}
	app := &App{db: db, cache: cache, jwtSecret: []byte(secret), mlURL: strings.TrimRight(envOr("ML_SERVICE_URL", "http://ml-service:8000"), "/"), streamHub: NewHub(), metrics: newRequestMetrics()}
	if err := app.bootstrapAdmin(ctx); err != nil {
		log.Fatalf("bootstrap admin: %v", err)
	}
	if brokers := strings.TrimSpace(os.Getenv("KAFKA_BOOTSTRAP_SERVERS")); brokers != "" {
		go app.consumeTraffic(brokers)
	}

	router := gin.New()
	router.Use(gin.Logger(), gin.Recovery(), corsMiddleware(), app.metrics.middleware())
	router.GET("/metrics", app.metricsHandler)
	router.GET("/api/health", func(c *gin.Context) {
		c.JSON(http.StatusOK, gin.H{"status": "ok", "service": "api-gateway"})
	})
	router.GET("/api/health/ready", app.ready)
	router.POST("/api/auth/token", app.login)
	router.GET("/api/roads", app.listRoads)
	router.GET("/api/locations/search", app.searchLocation)
	router.GET("/api/traffic/sources", app.trafficSources)
	router.GET("/api/traffic/latest", app.latestTraffic)
	router.GET("/api/traffic/history", app.trafficHistory)
	router.GET("/api/traffic/tiles/flow/:z/:x/:y", app.tomtomFlowTile)
	router.GET("/api/map/tiles/:layer/:z/:x/:y", app.tomtomMapTile)
	router.GET("/api/alerts", app.listAlerts)
	router.GET("/api/predictions", app.listPredictions)
	router.GET("/api/ws", app.websocket)
	router.POST("/api/alerts/:id/acknowledge", app.requireRoles("operator", "admin"), app.updateAlert("acknowledged"))
	router.POST("/api/alerts/:id/resolve", app.requireRoles("operator", "admin"), app.updateAlert("resolved"))
	router.POST("/api/ml/train", app.requireRoles("admin"), app.trainModel)

	server := &http.Server{Addr: ":" + port, Handler: router, ReadHeaderTimeout: 5 * time.Second, IdleTimeout: 60 * time.Second}
	log.Printf("API gateway listening on :%s", port)
	if err := server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		log.Fatalf("API gateway stopped: %v", err)
	}
}

func envOr(key, fallback string) string {
	if value := os.Getenv(key); value != "" {
		return value
	}
	return fallback
}

func (a *App) ready(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), 2*time.Second)
	defer cancel()
	if err := a.db.Ping(ctx); err != nil {
		c.JSON(http.StatusServiceUnavailable, gin.H{"status": "not_ready", "dependency": "postgres"})
		return
	}
	if err := a.cache.Ping(ctx).Err(); err != nil {
		c.JSON(http.StatusServiceUnavailable, gin.H{"status": "not_ready", "dependency": "redis"})
		return
	}
	c.JSON(http.StatusOK, gin.H{"status": "ready", "service": "api-gateway"})
}
