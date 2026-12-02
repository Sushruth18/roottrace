# ShopLite image. One codebase; SERVICE_NAME picks the service and both build args are baked in:
#   docker build --build-arg SERVICE_NAME=payment --build-arg SERVICE_VERSION=1.4.0 \
#     -t shoplite:payment-1.4.0 apps/shoplite        (scripts/build_images.sh builds them all)
#
# SERVICE_VERSION lives only in this image's ENV, so that changing the image changes the
# version label. Do not set it in a Kubernetes manifest.

# Pinned by tag and digest. uv is copied from its own pinned image.
FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv

FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON_PREFERENCE=only-system \
    UV_COMPILE_BYTECODE=0 \
    UV_LINK_MODE=copy
WORKDIR /app
# Dependencies first, so the layer is reused until pyproject.toml or uv.lock changes.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-group loadgen --no-install-project --no-editable
COPY shoplite ./shoplite
RUN uv sync --frozen --no-dev --no-group loadgen --no-editable

FROM python:3.12.16-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
# A numeric user, so that Kubernetes runAsNonRoot can verify it.
# The base image leaves empty __pycache__ folders behind; the image should have none.
RUN groupadd --gid 10001 shoplite \
 && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin shoplite \
 && mkdir -p /var/run/shoplite \
 && chown 10001:10001 /var/run/shoplite \
 && find /usr/local -depth \( -name __pycache__ -o -name '*.pyc' \) -exec rm -rf {} +
COPY --from=build /app/.venv /app/.venv
WORKDIR /app
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    OTEL_SEMCONV_STABILITY_OPT_IN=http \
    OTEL_METRIC_EXPORT_INTERVAL=10000 \
    OTEL_EXPORTER_OTLP_PROTOCOL=grpc \
    STATE_DIR=/var/run/shoplite

# Last, so the layers above are shared by every service and version.
ARG SERVICE_NAME
ARG SERVICE_VERSION
RUN test -n "$SERVICE_NAME" -a -n "$SERVICE_VERSION" \
 || { echo "build args SERVICE_NAME and SERVICE_VERSION are required" >&2; exit 1; }
ENV SERVICE_NAME=$SERVICE_NAME \
    SERVICE_VERSION=$SERVICE_VERSION

USER 10001:10001
# The main port only.
EXPOSE 8000
CMD ["python", "-m", "shoplite.main"]
