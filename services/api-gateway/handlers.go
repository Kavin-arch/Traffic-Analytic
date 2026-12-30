package main

import (
	"context"
	"encoding/json"
	"io"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
)

func queryLimit(c *gin.Context) int {
	limit, err := strconv.Atoi(c.DefaultQuery("limit", "100"))
	if err != nil || limit < 1 {
		return 100
	}
	if limit > 500 {
		return 500
	}
	return limit
}

func roadQueryLimit(c *gin.Context) int {
	limit, err := strconv.Atoi(c.DefaultQuery("limit", "2500"))
	if err != nil || limit < 1 {
		return 2500
	}
	if limit > 5000 {
		return 5000
	}
	return limit
}

func (a *App) listRoads(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), 5*time.Second)
	defer cancel()
	city := c.Query("city")
	rows, err := a.db.Query(ctx, `SELECT road_id,road_name,road_type,start_latitude,start_longitude,
		end_latitude,end_longitude,city,geometry,free_flow_speed FROM road_segments
		WHERE ($1='' OR city=$1) ORDER BY road_name LIMIT $2`, city, roadQueryLimit(c))
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not load roads"})
		return
	}
	defer rows.Close()
	result := make([]gin.H, 0)
	for rows.Next() {
		var id, name, kind, roadCity string
		var startLat, startLon, endLat, endLon float64
		var geometry []byte
		var freeFlow *float64
		if err := rows.Scan(&id, &name, &kind, &startLat, &startLon, &endLat, &endLon, &roadCity, &geometry, &freeFlow); err != nil {
			c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read roads"})
			return
		}
		var parsedGeometry any
		_ = json.Unmarshal(geometry, &parsedGeometry)
		result = append(result, gin.H{"road_id": id, "road_name": name, "road_type": kind,
			"start_latitude": startLat, "start_longitude": startLon, "end_latitude": endLat,
			"end_longitude": endLon, "city": roadCity, "geometry": parsedGeometry, "free_flow_speed": freeFlow})
	}
	if err := rows.Err(); err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read roads"})
		return
	}
	c.JSON(http.StatusOK, gin.H{"items": result, "count": len(result)})
}

func (a *App) latestTraffic(c *gin.Context) {
	roadID := c.Query("road_id")
	source := strings.TrimSpace(c.Query("source"))
	if len(source) > 120 {
		c.JSON(http.StatusBadRequest, gin.H{"error": "source must be at most 120 characters"})
		return
	}
	cacheKey := "traffic:latest:" + roadID + ":" + source + ":" + strconv.Itoa(queryLimit(c))
	if cached, err := a.cache.Get(c.Request.Context(), cacheKey).Bytes(); err == nil {
		c.Data(http.StatusOK, "application/json", cached)
		return
	}
	ctx, cancel := context.WithTimeout(c.Request.Context(), 5*time.Second)
	defer cancel()
	rows, err := a.db.Query(ctx, `SELECT DISTINCT ON (e.road_id) e.event_id,e.road_id,r.road_name,
		e.timestamp,e.latitude,e.longitude,e.vehicle_count,e.average_speed,e.traffic_density,e.source
		FROM traffic_events e JOIN road_segments r ON r.road_id=e.road_id
		WHERE ($1='' OR e.road_id=$1) AND ($2='' OR e.source=$2)
		ORDER BY e.road_id,e.timestamp DESC LIMIT $3`, roadID, source, queryLimit(c))
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not load latest traffic"})
		return
	}
	defer rows.Close()
	items := make([]gin.H, 0)
	for rows.Next() {
		var eventID, id, name, source string
		var stamp time.Time
		var lat, lon, speed float64
		var count int
		var density *float64
		if err := rows.Scan(&eventID, &id, &name, &stamp, &lat, &lon, &count, &speed, &density, &source); err != nil {
			c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read latest traffic"})
			return
		}
		items = append(items, gin.H{"event_id": eventID, "road_id": id, "road_name": name,
			"timestamp": stamp, "latitude": lat, "longitude": lon, "vehicle_count": count,
			"average_speed": speed, "traffic_density": density, "source": source})
	}
	if err := rows.Err(); err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read latest traffic"})
		return
	}
	response, _ := json.Marshal(gin.H{"items": items, "count": len(items)})
	_ = a.cache.Set(ctx, cacheKey, response, 2*time.Second).Err()
	c.Data(http.StatusOK, "application/json", response)
}

func (a *App) trafficSources(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), 5*time.Second)
	defer cancel()
	rows, err := a.db.Query(ctx, `SELECT DISTINCT source FROM traffic_events
		WHERE timestamp >= now() - INTERVAL '90 seconds' ORDER BY source`)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not load active traffic sources"})
		return
	}
	defer rows.Close()
	sources := make([]string, 0)
	for rows.Next() {
		var source string
		if err := rows.Scan(&source); err != nil {
			c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read active traffic sources"})
			return
		}
		sources = append(sources, source)
	}
	if err := rows.Err(); err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read active traffic sources"})
		return
	}
	c.JSON(http.StatusOK, gin.H{"items": sources, "count": len(sources)})
}

func (a *App) trafficHistory(c *gin.Context) {
	roadID := strings.TrimSpace(c.Query("road_id"))
	if roadID == "" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "road_id is required"})
		return
	}
	source := strings.TrimSpace(c.Query("source"))
	if len(source) > 120 {
		c.JSON(http.StatusBadRequest, gin.H{"error": "source must be at most 120 characters"})
		return
	}
	from, err := parseOptionalTime(c.Query("from"))
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "from must be an RFC3339 timestamp"})
		return
	}
	to, err := parseOptionalTime(c.Query("to"))
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "to must be an RFC3339 timestamp"})
		return
	}
	if from != nil && to != nil && from.After(*to) {
		c.JSON(http.StatusBadRequest, gin.H{"error": "from must be before or equal to to"})
		return
	}
	ctx, cancel := context.WithTimeout(c.Request.Context(), 8*time.Second)
	defer cancel()
	rows, err := a.db.Query(ctx, `SELECT event_id,road_id,timestamp,latitude,longitude,vehicle_count,
		average_speed,traffic_density,source FROM traffic_events
		WHERE road_id=$1 AND ($2::timestamptz IS NULL OR timestamp >= $2)
		AND ($3::timestamptz IS NULL OR timestamp <= $3) AND ($4='' OR source=$4)
		ORDER BY timestamp DESC LIMIT $5`, roadID, from, to, source, queryLimit(c))
	if err != nil {
		c.JSON(http.StatusBadRequest, gin.H{"error": "invalid time range or database query failed"})
		return
	}
	defer rows.Close()
	items := make([]gin.H, 0)
	for rows.Next() {
		var eventID, id, source string
		var stamp time.Time
		var lat, lon, speed float64
		var count int
		var density *float64
		if err := rows.Scan(&eventID, &id, &stamp, &lat, &lon, &count, &speed, &density, &source); err != nil {
			c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read traffic history"})
			return
		}
		items = append(items, gin.H{"event_id": eventID, "road_id": id, "timestamp": stamp,
			"latitude": lat, "longitude": lon, "vehicle_count": count, "average_speed": speed,
			"traffic_density": density, "source": source})
	}
	if err := rows.Err(); err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read traffic history"})
		return
	}
	c.JSON(http.StatusOK, gin.H{"items": items, "count": len(items)})
}

func parseOptionalTime(value string) (*time.Time, error) {
	if value == "" {
		return nil, nil
	}
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		return nil, err
	}
	return &parsed, nil
}

func (a *App) listAlerts(c *gin.Context) {
	status := c.Query("status")
	if status != "" && status != "open" && status != "acknowledged" && status != "resolved" {
		c.JSON(http.StatusBadRequest, gin.H{"error": "status must be open, acknowledged, or resolved"})
		return
	}
	var total int
	if err := a.db.QueryRow(c.Request.Context(), `SELECT COUNT(*) FROM alerts WHERE ($1='' OR status=$1)`, status).Scan(&total); err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not count alerts"})
		return
	}
	rows, err := a.db.Query(c.Request.Context(), `SELECT alert_id,road_id,alert_type,severity,message,created_at,status
		FROM alerts WHERE ($1='' OR status=$1) ORDER BY created_at DESC LIMIT $2`, status, queryLimit(c))
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not load alerts"})
		return
	}
	defer rows.Close()
	items := make([]gin.H, 0)
	for rows.Next() {
		var id, roadID, kind, severity, message, state string
		var created time.Time
		if err := rows.Scan(&id, &roadID, &kind, &severity, &message, &created, &state); err != nil {
			c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read alerts"})
			return
		}
		items = append(items, gin.H{"alert_id": id, "road_id": roadID, "alert_type": kind,
			"severity": severity, "message": message, "created_at": created, "status": state})
	}
	c.JSON(http.StatusOK, gin.H{"items": items, "count": total})
}

func (a *App) listPredictions(c *gin.Context) {
	rows, err := a.db.Query(c.Request.Context(), `SELECT prediction_id,road_id,prediction_timestamp,forecast_timestamp,
		predicted_speed,predicted_vehicle_count,predicted_congestion_level,model_version
		FROM congestion_predictions WHERE ($1='' OR road_id=$1) ORDER BY forecast_timestamp DESC LIMIT $2`, c.Query("road_id"), queryLimit(c))
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not load predictions"})
		return
	}
	defer rows.Close()
	items := make([]gin.H, 0)
	for rows.Next() {
		var id, roadID, level, model string
		var predictedAt, forecastAt time.Time
		var speed float64
		var count int64
		if err := rows.Scan(&id, &roadID, &predictedAt, &forecastAt, &speed, &count, &level, &model); err != nil {
			c.JSON(http.StatusInternalServerError, gin.H{"error": "could not read predictions"})
			return
		}
		items = append(items, gin.H{"prediction_id": id, "road_id": roadID, "prediction_timestamp": predictedAt,
			"forecast_timestamp": forecastAt, "predicted_speed": speed, "predicted_vehicle_count": count,
			"predicted_congestion_level": level, "model_version": model})
	}
	c.JSON(http.StatusOK, gin.H{"items": items, "count": len(items)})
}

func (a *App) updateAlert(status string) gin.HandlerFunc {
	return func(c *gin.Context) {
		var id, roadID, kind, severity, message, resultStatus string
		var created time.Time
		err := a.db.QueryRow(c.Request.Context(), `UPDATE alerts SET status=$2
			WHERE alert_id=$1 AND (($2='acknowledged' AND status='open') OR ($2='resolved' AND status IN ('open','acknowledged')))
			RETURNING alert_id,road_id,alert_type,severity,message,created_at,status`, c.Param("id"), status).
			Scan(&id, &roadID, &kind, &severity, &message, &created, &resultStatus)
		if err != nil {
			c.JSON(http.StatusNotFound, gin.H{"error": "alert not found or transition not allowed"})
			return
		}
		c.JSON(http.StatusOK, gin.H{"alert_id": id, "road_id": roadID, "alert_type": kind,
			"severity": severity, "message": message, "created_at": created, "status": resultStatus})
	}
}

func (a *App) trainModel(c *gin.Context) {
	ctx, cancel := context.WithTimeout(c.Request.Context(), 3*time.Minute)
	defer cancel()
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, a.mlURL+"/train", nil)
	if err != nil {
		c.JSON(http.StatusInternalServerError, gin.H{"error": "could not create ML request"})
		return
	}
	response, err := (&http.Client{Timeout: 175 * time.Second}).Do(request)
	if err != nil {
		c.JSON(http.StatusBadGateway, gin.H{"error": "ML service is unavailable"})
		return
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, 1<<20))
	if err != nil {
		c.JSON(http.StatusBadGateway, gin.H{"error": "could not read ML response"})
		return
	}
	c.Data(response.StatusCode, "application/json", body)
}
