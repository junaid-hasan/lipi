# Lipi

OCR and translate academic PDFs locally. Fully offline — no cloud required.

## Overview

Lipi converts PDFs to page images, runs local OCR via a GGUF vision model, translates to the user's
preferred language via a GGUF text model, and renders standalone HTML with preserved math, tables,
and figures. Everything runs on-device through `llama-server`.

Primary script: `run_translate.py` (OCR → translate → validate → render).

See [SKILL.md](./SKILL.md) for the full agent-facing documentation.

## Quick Start

```bash
# 1. Install dependencies
pip install -r requirements.txt  # includes pypdfium2, pillow, requests, huggingface_hub
npm install                      # unified, remark-*, rehype-*, katex

# 2. Build llama-server and ensure it's on PATH
#    https://github.com/ggml-org/llama.cpp — see table below

# 3. Download GGUF models (~3 GB)
python3 scripts/setup.py

# 4. Start inference server
python3 scripts/serve.py start

# 5. Translate a PDF
python3 scripts/run_translate.py document.pdf --output-dir output/

# 6. Open output/document.translated.styled.html
```

### Building llama-server

| OS | Command |
|----|---------|
| macOS | `cmake -B build && cmake --build build --config Release` |
| Linux (CPU) | `cmake -B build && cmake --build build --config Release` |
| Linux (NVIDIA) | `cmake -B build -DGGML_CUDA=ON && cmake --build build --config Release` |
| Linux (AMD) | `cmake -B build -DGGML_HIP=ON && cmake --build build --config Release` |
| Windows | `cmake -B build && cmake --build build --config Release` (requires VS Build Tools) |

Build from https://github.com/ggml-org/llama.cpp. GPU backends require the vendor toolkit installed (CUDA Toolkit, ROCm, etc).
See https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md for full build docs.

## Docker

Lipi ships with a multi-stage Dockerfile that builds llama-server from source,
installs all Python + Node.js dependencies, and bundles the application scripts.

### Prerequisites

- [Docker](https://docs.docker.com/engine/install/) ≥ 24
- [Docker Compose](https://docs.docker.com/compose/install/) v2 (built into Docker Desktop)
- 16 GB+ RAM recommended
- **Disk**: at least 10 GB free (image ~900 MB + GGUF models ~3 GB)
- NVIDIA Container Toolkit (optional, for GPU acceleration):
  https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/

### Quick start

```bash
# 1. Prepare directories and env
mkdir -p input output models tmp
cp .env.example .env          # edit HF_TOKEN if using gated models

# 2. Copy your PDFs into input/
cp /path/to/paper.pdf input/

# 3. Build the Docker image (first time: ~10 min — compiles llama.cpp)
LLAMA_CPP_REV=9487 docker compose build

# 4. Download GGUF models (~3 GB) into ./models/
docker compose run --rm lipi python3 scripts/setup.py

# 5. Start the inference server
docker compose up -d

# 6. Run the pipeline
docker compose exec lipi scripts/run_translate.py /input/paper.pdf --output-dir /app/output

# 7. Open the output HTML
docker compose exec lipi ls /app/output/*.html
# Open output/*.plain.html (recommended) or output/*.styled.html from the host

# 8. Stop the server
docker compose down
```

> **First build is slow** because it compiles llama.cpp from source.
> Subsequent builds reuse the cached builder stage and take seconds.

### GPU (NVIDIA CUDA)

```bash
# Build with CUDA support and start the server
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d

# Run a translation
docker compose exec lipi scripts/run_translate.py /input/paper.pdf --output-dir /app/output
```

### Which HTML file to open?

| File | Renderer | KaTeX | Best for |
|------|----------|-------|----------|
| `*.plain.html` | **Pandoc** | CDN (needs internet) | General reading, sharing |
| `*.styled.html` | Node | Embedded (offline) | Dark mode, offline viewing |

If you have internet, open `*.plain.html`. It's smaller and cleaner.
If offline or you want dark mode, open `*.styled.html`.

### One-shot translation (profile)

```bash
# Run a single translation and exit (server stays running)
docker compose run --rm translate
```

### Custom llama.cpp revision

To pin a specific llama.cpp build revision, pass `LLAMA_CPP_REV` as a build arg:

```bash
LLAMA_CPP_REV=9487 docker compose build
```

### Environment variables

Copy `.env.example` to `.env` and edit:

| Variable | Default | Description |
|----------|---------|-------------|
| `LLAMA_SERVER_HOST` | `http://127.0.0.1:8080` | Inference server URL |
| `LIGHTON_MODELS_DIR` | `/app/models` | GGUF model directory |
| `HF_TOKEN` | — | HuggingFace token (for gated models) |

### Image structure

| Layer | Contents |
|-------|----------|
| `builder-cpu` / `builder-cuda` | llama.cpp compilation → `llama-server` binary |
| `final` | Ubuntu 26.04, Python 3.14 + Node 22, pip/npm deps, lipi scripts |
| Volume `./models` | GGUF model files (~3 GB each) |
| Volume `./output` | Generated HTML, markdown, page images, assets |
| Volume `./input` | Source PDFs (read-only)

### Troubleshooting

| Symptom | Likely cause | Fix |
|---------|-------------|-----|
| `docker compose build` fails on `git clone` | Network or wrong revision | Check `LLAMA_CPP_REV` matches a valid [llama.cpp tag](https://github.com/ggml-org/llama.cpp/tags) |
| `Permission denied` on `/app/output` | Volume owned by host user, container runs as `lipi` | Run with `--user root` or `chmod 777 output/` |
| `Model not found` / `File not found` | Models not downloaded | Run `docker compose run --rm lipi python3 scripts/setup.py` |
| Server starts but OCR returns gibberish | Model not fully loaded yet | Wait 10–30s and check `docker compose logs lipi` |
| GPU not used | NVIDIA Container Toolkit not installed | See [nvidia docs](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/) |
| `HF_TOKEN` errors on model download | Token not set in `.env` | Copy `.env.example` to `.env` and add your HF token

## Bundled Scripts

| Script | Purpose |
|--------|---------|
| `run_translate.py` | Full OCR + translate + validate + render pipeline |
| `run_ocr.py` | OCR-only pipeline (PDF → markdown → HTML) |
| `pdf_to_images.py` | Convert PDF (file or URL) to per-page PNG/JPEG via pypdfium2 |
| `ocr.py` | Stream OCR from a single page image via llama-server SSE |
| `translate.py` | Translate markdown pages via llama-server |
| `validate_translation.py` | Structural validation: math, tables, separators, image refs |
| `render_bboxes.py` | Parse bbox annotations, crop images, render overlays |
| `render_html.js` | Convert markdown to standalone HTML with CSS (Node) |
| `blank_page_detector.py` | Classify pages as blank or content-bearing |
| `calibrate_blank_detector.py` | Report per-image std-dev to help tune the blank threshold |
| `language_sampler.py` | Pick representative pages for language detection |
| `serve.py` | Start / stop / status / restart for the llama-server daemon |
| `setup.py` | Download GGUF models from HuggingFace Hub |
| `math_validator.py` | Check for balanced math delimiters |
| `utils.py` | Shared helpers (nested dict traversal) |

## Language Configuration

`prompts/languages.json` defines all supported languages, ISO aliases, and the user's
`preferred_language` (default: English). Pass `--source-language` / `--target-language` on the
CLI to override.

Translation is skipped when source equals target. A metadata footer in the output marks the
translation direction and verification status.

## Server Lifecycle

- `run_ocr.py` and `run_translate.py` auto-start `llama-server` when running on localhost.
- A pre-flight model health check verifies the backend actually responds before starting work.
- If a model backend has crashed, the pipeline stops the stale server and starts a fresh one.
- The server is only auto-stopped when the pipeline started it — an already-running server is
  left untouched.
- Use `--no-auto-start` to disable server lifecycle management entirely.

## Output Contract

```
{output_dir}/
  {stem}.ocr.raw.md              # Raw OCR with bbox coordinates
  {stem}.ocr.md                  # Rendered OCR with crop image links
  {stem}.translated.raw.md       # Raw translation (+ footer)
  {stem}.translated.md           # Rendered translation (+ footer)
  assets/                        # Cropped bbox images
  pages/                         # Rendered PDF page images
  {stem}.ocr.styled.html         # Styled HTML (Node renderer)
  {stem}.ocr.plain.html          # Plain HTML (Pandoc renderer)
  {stem}.translated.styled.html  # Styled HTML (Node renderer)
  {stem}.translated.plain.html   # Plain HTML (Pandoc renderer)
  validation_report.json         # Per-page status, output verification, summary
```

## Conservatism Rules

1. Do not invent text. Mark unreadable regions as `[unreadable]`.
2. Preserve structure: math, tables, and image references must survive translation intact.
3. Separate observation from inference: OCR output is what the model sees; translations are what it
   produces.
4. Validate and retry: structural validation runs after every translation; corrupted output
   triggers retry with escalating safeguards.
