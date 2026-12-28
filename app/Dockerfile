# Use the same Python and musl ABI in the build and runtime stages.
ARG PYTHON_IMAGE=python:3.12.15-alpine3.24@sha256:b658b05ce9c4eb97ec6fc19424818a1f31993659c2b505a532f470e83807815d
FROM ${PYTHON_IMAGE} AS builder
WORKDIR /build

# Cache the wheel install independently of application source changes.
COPY requirements.txt .
# Install prebuilt wheels into the directory that the runtime stage will copy.
RUN python -m pip install --disable-pip-version-check --no-cache-dir \
    --only-binary=:all: --no-compile --target /opt/python -r requirements.txt \
    && PYTHONPATH=/opt/python python -m pip check

FROM ${PYTHON_IMAGE} AS runtime
# Resolve packages from the copied directory and write logs directly to stdout.
# Disable bytecode writes so imports work with a read-only root filesystem.
ENV PYTHONPATH=/opt/python \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Patch the inherited libraries flagged by the image scan.
RUN apk add --no-cache \
        busybox=1.37.0-r35 busybox-binsh=1.37.0-r35 ssl_client=1.37.0-r35 \
        krb5-libs=1.22.5-r0 libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 \
        sqlite-libs=3.54.1-r1 zlib=1.4-r0 \
    && python -m pip uninstall --yes --root-user-action=ignore pip \
    && addgroup -S -g 10001 securelink \
    && adduser -S -D -H -u 10001 -G securelink securelink
WORKDIR /app
# Bake the runtime packages and FastAPI source into the image.
COPY --from=builder /opt/python /opt/python
COPY src ./src

USER 10001:10001
# Document the application port. Compose controls host port publishing.
EXPOSE 8080
# Probe process liveness with the standard library. /readyz checks storage.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "from http.client import HTTPConnection; c = HTTPConnection('127.0.0.1', 8080, timeout=2); c.request('GET', '/healthz'); raise SystemExit(c.getresponse().status != 200)"]
# Exec form lets Uvicorn receive SIGTERM directly. CMD supplies its defaults.
ENTRYPOINT ["python", "-m", "uvicorn"]
CMD ["src.main:app", "--host", "0.0.0.0", "--port", "8080", "--timeout-graceful-shutdown", "8"]
