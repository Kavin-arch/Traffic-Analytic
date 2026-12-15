FROM golang:1.25-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/api-gateway . && \
    CGO_ENABLED=0 GOOS=linux go build -tags=healthcheck -trimpath -ldflags="-s -w" -o /out/healthcheck ./healthcheck.go

FROM gcr.io/distroless/static-debian12:nonroot
WORKDIR /app
COPY --from=build /out/api-gateway /app/api-gateway
COPY --from=build /out/healthcheck /app/healthcheck
EXPOSE 8080
USER nonroot:nonroot
ENTRYPOINT ["/app/api-gateway"]
