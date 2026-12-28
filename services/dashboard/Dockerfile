# Compile the dashboard as its own Go service.
FROM golang:1.26.12-alpine3.24@sha256:331a6c8bb44067c328e5bf9b1dece056b1583432ece8f14fd160166c12fc98ef AS builder
WORKDIR /build
# Cache dependency downloads before copying the dashboard source.
COPY go.mod go.sum ./
RUN go mod download && go mod verify
COPY *.go ./
# Disable cgo to build a static executable for the Alpine runtime.
RUN CGO_ENABLED=0 go build -mod=readonly -trimpath -ldflags="-s -w" -o /out/dashboard .

# Alpine supplies CA certificates and BusyBox. Patch the same base packages as the worker.
FROM alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS runtime
RUN apk add --no-cache \
        busybox=1.37.0-r35 busybox-binsh=1.37.0-r35 ssl_client=1.37.0-r35 \
        libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 zlib=1.4-r0 \
    && addgroup -g 10001 -S securelink \
    && adduser -u 10001 -S -D -H -G securelink securelink
# Bring across the dashboard binary from the builder.
COPY --from=builder /out/dashboard /usr/local/bin/dashboard
USER 10001:10001
# Document the default dashboard port. Compose controls host port publishing.
EXPOSE 8081
# Use BusyBox wget to check the HTTP server. /readyz checks PostgreSQL.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD wget -q -T 2 -O /dev/null "http://127.0.0.1:${PORT:-8081}/healthz" || exit 1
# Run the dashboard as PID 1.
ENTRYPOINT ["/usr/local/bin/dashboard"]
