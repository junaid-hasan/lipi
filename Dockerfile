# =============================================================================
# Stage 1 — Build llama-server from llama.cpp
# =============================================================================
# ── Build args ──────────────────────────────────────────────────────────────────
# LLAMA_CPP_REV  — llama.cpp git tag (numeric part of "bNNNNN", e.g. 9487)
# CUDA_ARCHS     — comma-separated CUDA arch codes (e.g. "75;89") — auto if empty
# BASE_IMAGE     — final runtime base image (glibc required — see note below)
# GGML_NATIVE    — if ON, enables -march=native for best CPU perf (not portable)
#
# NOTE ON BASE IMAGE:
#   Alpine Linux (musl) is avoided because llama.cpp/GGML depends on glibc for
#   signal handling, thread scheduling, and AVX/FMA intrinsic behavior. Using
#   musl causes undefined behaviour and degraded inference performance. The GGUF
#   model files (~3 GB each) dominate total image size anyway, so the ~70 MB
#   difference between Ubuntu and Alpine is negligible.
#
ARG LLAMA_CPP_REV=9487
ARG CUDA_ARCHS=""
ARG BASE_IMAGE=ubuntu:26.04
ARG GGML_NATIVE=OFF

# ── CUDA builder ──────────────────────────────────────────────────────────────
FROM nvidia/cuda:12.8.0-devel-ubuntu22.04 AS builder-cuda
ARG LLAMA_CPP_REV
ARG CUDA_ARCHS
ARG GGML_NATIVE
RUN apt-get update && apt-get install -y --no-install-recommends \
    git cmake build-essential ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git clone --depth 1 --branch b${LLAMA_CPP_REV} https://github.com/ggml-org/llama.cpp.git .
RUN cmake -B build \
      -DGGML_CUDA=ON \
      -DGGML_NATIVE=${GGML_NATIVE} \
      -DGGML_CUDA_F16=ON \
      -DCMAKE_BUILD_TYPE=Release \
      -DLLAMA_CUDA_FORCE_MMQ=ON \
    && cmake --build build --config Release -j $(nproc) --target llama-server

# ── CPU builder ───────────────────────────────────────────────────────────────
FROM ubuntu:22.04 AS builder-cpu
ARG LLAMA_CPP_REV
ARG GGML_NATIVE
RUN apt-get update && apt-get install -y --no-install-recommends \
    git cmake build-essential ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /src
RUN git clone --depth 1 --branch b${LLAMA_CPP_REV} https://github.com/ggml-org/llama.cpp.git .
RUN cmake -B build \
      -DGGML_NATIVE=${GGML_NATIVE} \
      -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --config Release -j $(nproc) --target llama-server

# =============================================================================
# Stage 2 — Final image: Python + Node + lipi scripts + llama-server
# =============================================================================
FROM ${BASE_IMAGE} AS final
ARG BASE_IMAGE

LABEL org.opencontainers.image.title="lipi"
LABEL org.opencontainers.image.description="PDF OCR, translation and HTML rendering pipeline for scientific papers"
LABEL org.opencontainers.image.source="https://github.com/junaid-hasan/lipi"

# ── Install system deps ──────────────────────────────────────────────────────
# Ubuntu 26.04 ships Node 22 and Pandoc 3.7 natively — no manual binary needed.
RUN apt-get update && apt-get install -y --no-install-recommends \
    python3 \
    python3-pip \
    python3-venv \
    nodejs \
    npm \
    pandoc \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && python3 --version && node --version && npm --version && pandoc --version | head -1

# ── Copy llama-server binary + shared libs from builder ──────────────────────
# llama.cpp ≥ b9487 builds dynamically-linked binaries (.so in build/bin/)
ARG TARGET_GPU=cpu
COPY --from=builder-cpu /src/build/bin/ /usr/local/lib/llama/
RUN ln -s /usr/local/lib/llama/llama-server /usr/local/bin/llama-server && \
    ldconfig /usr/local/lib/llama

# ── Create app user ──────────────────────────────────────────────────────────
RUN groupadd -r lipi && useradd -r -g lipi -d /app -s /bin/bash lipi
WORKDIR /app

# ── Python dependencies ──────────────────────────────────────────────────────
COPY requirements.txt .
RUN python3 -m venv /app/.venv \
    && /app/.venv/bin/pip3 install --no-cache-dir -r requirements.txt
ENV PATH="/app/.venv/bin:${PATH}"

# ── Node.js dependencies ─────────────────────────────────────────────────────
COPY package.json package-lock.json* ./
RUN npm ci --only=production && rm -rf ~/.npm

# ── Lipi application files ───────────────────────────────────────────────────
COPY scripts/        scripts/
COPY prompts/        prompts/
COPY css/            css/
COPY templates/      templates/
COPY lighton-router.ini ./

# ── Runtime directories ──────────────────────────────────────────────────────
RUN mkdir -p models output tmp \
    && chown -R lipi:lipi /app

USER lipi

# ── Health check ─────────────────────────────────────────────────────────────
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -sf http://127.0.0.1:8080/v1/models > /dev/null 2>&1 || exit 1

# ── Default: show help ───────────────────────────────────────────────────────
ENTRYPOINT ["python3", "-u"]
CMD ["scripts/serve.py", "--help"]
