# Use the verified official Go builder and keep the compiler in this stage.
FROM golang:1.26.12-alpine3.24@sha256:331a6c8bb44067c328e5bf9b1dece056b1583432ece8f14fd160166c12fc98ef AS builder
WORKDIR /build
# Module downloads can be cached across changes to worker source.
COPY go.mod go.sum ./
RUN go mod download && go mod verify
COPY *.go ./
# Compile a static Linux binary using the versions committed in go.mod and go.sum.
RUN CGO_ENABLED=0 go build -mod=readonly -trimpath -ldflags="-s -w" -o /out/worker .

# Alpine already supplies the trusted CA bundle and BusyBox HTTP probe.
FROM alpine:3.24.4@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS runtime
# Patch the inherited packages flagged by the image scan.
RUN apk add --no-cache \
        busybox=1.37.0-r35 busybox-binsh=1.37.0-r35 ssl_client=1.37.0-r35 \
        libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 zlib=1.4-r0 \
    && addgroup -g 10001 -S securelink \
    && adduser -u 10001 -S -D -H -G securelink securelink
# Copy the executable. The Go toolchain and module cache stay in the builder.
COPY --from=builder /out/worker /usr/local/bin/worker
USER 10001:10001
# Check recent SQS polling on loopback. A successful empty poll counts as healthy.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD wget -q -T 2 -O /dev/null "http://127.0.0.1:${HEALTH_PORT:-8090}/pollz" || exit 1
# Start the worker directly so SIGTERM can cancel its long poll.
ENTRYPOINT ["/usr/local/bin/worker"]
