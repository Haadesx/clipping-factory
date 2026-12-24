# syntax=docker/dockerfile:1
# The clip factory in a container. CPU by default; compose.nvidia.yaml adds the GPU. See DEPLOYMENT.md, "Docker".
#   docker compose -f deploy/docker/compose.yaml build
ARG BASE=ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09
FROM ${BASE} AS build
ARG EXTRAS="media asr-onnx mcp api"
RUN apt-get update && apt-get install -y --no-install-recommends python3 python3-pip ca-certificates \
 && pip install --break-system-packages --no-cache-dir --disable-pip-version-check uv==0.11.32
WORKDIR /app
COPY pyproject.toml uv.lock ./
# The libraries first, from the lock file: they change less often than our code.
RUN set -f; uv sync --frozen --no-dev --no-install-project --compile-bytecode --no-cache --python /usr/bin/python3 $(for e in $EXTRAS; do printf -- '--extra %s ' "$e"; done)
COPY . .
RUN set -f; uv sync --frozen --no-dev --compile-bytecode --no-cache --python /usr/bin/python3 $(for e in $EXTRAS; do printf -- '--extra %s ' "$e"; done) \
 && .venv/bin/python -m compileall -q src

FROM ${BASE}
# Ubuntu's ffmpeg 6.1 has libx264, libass and NVENC. git is for one of the model files, which is pinned to a commit.
RUN apt-get update && apt-get install -y --no-install-recommends python3 ffmpeg git ca-certificates && rm -rf /var/lib/apt/lists/* \
 && useradd --uid 10001 --home-dir /data --shell /usr/sbin/nologin clipfactory && install -d -o 10001 -g 10001 -m 700 /data /models
COPY --from=build /app /app
ENV PATH=/app/.venv/bin:/usr/local/bin:/usr/bin:/bin CLIPFACTORY_CONFIG=/config/config.yaml CLIPFACTORY_MODELS=/models PYTHONDONTWRITEBYTECODE=1 HOME=/data \
    LD_LIBRARY_PATH=/app/.venv/lib/python3.12/site-packages/nvidia/cublas/lib:/app/.venv/lib/python3.12/site-packages/nvidia/cudnn/lib
WORKDIR /app
USER 10001
VOLUME ["/data", "/models"]
CMD ["clipfactory", "worker"]
