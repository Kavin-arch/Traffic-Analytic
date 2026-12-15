package main

import (
	"context"
	"encoding/json"
	"log"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/gin-gonic/gin"
	"github.com/gorilla/websocket"
	"github.com/twmb/franz-go/pkg/kgo"
)

type Hub struct {
	mu      sync.RWMutex
	clients map[chan []byte]struct{}
}

func NewHub() *Hub { return &Hub{clients: make(map[chan []byte]struct{})} }

func (h *Hub) add(client chan []byte) {
	h.mu.Lock()
	h.clients[client] = struct{}{}
	h.mu.Unlock()
}

func (h *Hub) remove(client chan []byte) {
	h.mu.Lock()
	delete(h.clients, client)
	h.mu.Unlock()
}

func (h *Hub) broadcast(message []byte) {
	h.mu.RLock()
	defer h.mu.RUnlock()
	for client := range h.clients {
		select {
		case client <- message:
		default:
			// A slow dashboard drops this update rather than blocking Kafka consumption.
		}
	}
}

func (a *App) consumeTraffic(brokers string) {
	seeds := strings.Split(brokers, ",")
	client, err := kgo.NewClient(kgo.SeedBrokers(seeds...), kgo.ConsumerGroup("traffic-api-ws"), kgo.ConsumeTopics("traffic.processed", "traffic.alerts"))
	if err != nil {
		log.Printf("Kafka WebSocket consumer could not start: %v", err)
		return
	}
	defer client.Close()
	for {
		fetches := client.PollFetches(context.Background())
		fetches.EachError(func(topic string, partition int32, err error) {
			log.Printf("Kafka WebSocket fetch %s[%d]: %v", topic, partition, err)
		})
		fetches.EachRecord(func(record *kgo.Record) {
			message, err := json.Marshal(map[string]any{"topic": record.Topic, "data": json.RawMessage(record.Value)})
			if err != nil {
				log.Printf("Skipping malformed Kafka event on %s: %v", record.Topic, err)
				return
			}
			a.streamHub.broadcast(message)
		})
	}
}

func (a *App) websocket(c *gin.Context) {
	allowed := strings.Split(envOr("CORS_ALLOWED_ORIGINS", "http://localhost:3000"), ",")
	upgrader := websocket.Upgrader{ReadBufferSize: 1024, WriteBufferSize: 4096, CheckOrigin: func(r *http.Request) bool {
		origin := r.Header.Get("Origin")
		if origin == "" {
			return true
		}
		for _, candidate := range allowed {
			if strings.TrimSpace(candidate) == origin {
				return true
			}
		}
		return false
	}}
	connection, err := upgrader.Upgrade(c.Writer, c.Request, nil)
	if err != nil {
		return
	}
	queue := make(chan []byte, 64)
	a.streamHub.add(queue)
	disconnected := make(chan struct{})
	go func() {
		defer close(disconnected)
		for {
			if _, _, err := connection.ReadMessage(); err != nil {
				return
			}
		}
	}()
	defer func() {
		a.streamHub.remove(queue)
		_ = connection.Close()
	}()
	_ = connection.SetWriteDeadline(time.Now().Add(10 * time.Second))
	for {
		select {
		case message := <-queue:
			_ = connection.SetWriteDeadline(time.Now().Add(10 * time.Second))
			if err := connection.WriteMessage(websocket.TextMessage, message); err != nil {
				return
			}
		case <-c.Request.Context().Done():
			return
		case <-disconnected:
			return
		}
	}
}
