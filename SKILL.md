---
name: lipi
description: >
  OCR and translate academic PDFs locally using GGUF models, producing markdown + HTML with
  preserved math, tables, and figures. Use when the user needs OCR or translation of a PDF
  or image and the content is not available as plain text.
---

# Lipi — Local OCR and Translation

Lipi converts PDFs to page images, runs local OCR via a GGUF vision model, translates to the
user's preferred language via a GGUF text model, and renders standalone HTML. Everything runs
on-device — no cloud required.

## Required Execution Order

Always follow this order:

1. Check whether dependencies are installed: `pypdfium2` (pip), `node`, `llama-server`.
2. If `llama-server` is missing, stop and ask the user to install it.
   Build from https://github.com/ggml-org/llama.cpp.
3. If models are missing, run `python3 <lipi-root>/scripts/setup.py`.
4. If the server is not running on localhost, start it: `python3 <lipi-root>/scripts/serve.py start`.
5. Only after the server is ready, proceed to OCR or translation.

If the server is already running on localhost, `run_translate.py` and `run_ocr.py` detect it and
will not start a second instance. They will, however, verify the model backends are responsive
before proceeding. A crashed backend triggers an automatic server restart.

## Setup

### Native (no Docker)

```bash
# 1. Install Python dependencies
pip install -r requirements.txt

# 2. Install Node dependencies
npm install

# 3. Download models (~3 GB) to models/
python3 <lipi-root>/scripts/setup.py

# 3b. Configure preferred output language (optional)
# Check prompts/languages.json. If missing, ask the user:
#   "What language should translations be output in?
#    (e.g., English, Chinese, French, Japanese, Arabic, Russian)"
# If the user specifies a language, create prompts/languages.json with
# preferred_language set to that value. If "English" or no answer,
# proceed with the built-in English default — no file needed.

# 4. Start the inference server
python3 <lipi-root>/scripts/serve.py start

# 5. Verify
python3 <lipi-root>/scripts/serve.py status
```

### Docker

If Docker is available, use the pre-built image instead of installing
dependencies and llama-server manually. See [README.md](./README.md#docker).

```bash
# Build (first time: ~10 min), download models, start server
docker compose build
docker compose run --rm lipi python3 scripts/setup.py
docker compose up -d

# Run pipeline on a PDF
docker compose exec lipi python3 scripts/run_translate.py /input/paper.pdf --output-dir /app/output

# Stop
docker compose down
```

All commands below work identically inside the container via
`docker compose exec lipi python3 scripts/<tool>.py ...`.

## Bundled Tools

### `run_translate.py` — Full OCR + translate + validate + render

```bash
python3 <lipi-root>/scripts/run_translate.py document.pdf --output-dir output/
python3 <lipi-root>/scripts/run_translate.py document.pdf --source-language German --target-language English
```

Flags: `--output-dir`, `--host`, `--pages`, `--source-language`, `--target-language`, `--max-tokens`,
`--dpi`, `--render-overlay`, `--no-html`, `--no-auto-start`

Auto-starts / auto-stops `llama-server` on localhost. Runs multi-sample language detection when
`--source-language` is omitted. Source and target languages are normalized through
`prompts/languages.json`. A translation metadata footer is appended to translated output.

### `run_ocr.py` — OCR-only pipeline

```bash
python3 <lipi-root>/scripts/run_ocr.py document.pdf --output-dir output/ --dpi 200
python3 <lipi-root>/scripts/run_ocr.py document.pdf --pages 1-10 --no-html
```

Flags: `--output-dir`, `--host`, `--pages`, `--max-tokens`, `--dpi`, `--render-overlay`,
`--no-html`, `--no-auto-start`

Skips blank pages. Produces raw and rendered markdown plus HTML.

### `pdf_to_images.py` — PDF → page images

```bash
python3 <lipi-root>/scripts/pdf_to_images.py input.pdf --output-dir output/ --dpi 200
python3 <lipi-root>/scripts/pdf_to_images.py https://example.com/paper.pdf --pages 1-5
```

Flags: `--dpi` (default 200), `--format` (png / jpeg), `--pages N-M`, `--first-page`, `--last-page`

Renders pages via pypdfium2 — no system dependencies. Parallel rendering at 75% of CPU cores.

### `ocr.py` — OCR a page image

```bash
python3 <lipi-root>/scripts/ocr.py page_0001.png page_0002.png --host http://127.0.0.1:8080
```

Flags: `--host`, `--model` (default OCR_BBOX_4_8), `--max-tokens`

Streaming SSE; outputs markdown with bbox annotations. Retries with escalating max_tokens on
unbalanced math.

### `translate.py` — Translate markdown

```bash
python3 <lipi-root>/scripts/translate.py input.md --host http://127.0.0.1:8080 \
  --source-language French --target-language Chinese
```

Flags: `--host`, `--model` (default TRANSLATION), `--max-tokens`, `--source-language`,
`--target-language`, `--output`

### `serve.py` — Server lifecycle

```bash
python3 <lipi-root>/scripts/serve.py start
python3 <lipi-root>/scripts/serve.py stop
python3 <lipi-root>/scripts/serve.py status
python3 <lipi-root>/scripts/serve.py restart
```

Flags: `--port`, `--parallel`, `--low-vram`

Model health check (`check_model_ready`) verifies backends respond to inference requests before
the pipeline proceeds.

### Other tools

```bash
python3 <lipi-root>/scripts/setup.py [--force]
python3 <lipi-root>/scripts/calibrate_blank_detector.py pages/ [--threshold 12.0]
node <lipi-root>/scripts/render_html.js input.md --output output.html [--dark]
```

- `validate_translation.py`, `language_sampler.py`, `blank_page_detector.py`, `math_validator.py`,
  `utils.py`: library-only modules used internally by the pipelines.
- `render_bboxes.py`: parse bbox annotations, crop images, generate overlays.
- `calibrate_blank_detector.py`: report per-image std-dev values to help tune the blank-page
  threshold for unusual document types (newsprint, manuscripts, low-contrast scans).

## Trigger Rules

Trigger this skill when all are true:

- The user provides a PDF or image that needs OCR or translation.
- The content cannot be obtained from an existing plain-text source.
- The user wants rendered output (markdown / HTML) or translated output.

Do NOT trigger when:

- The document text is already available in plain text.
- The user is asking for unrelated coding tasks or UI work.
- The task is about cloud OCR APIs instead of local processing.

## Language Handling

- `prompts/languages.json` stores supported languages, ISO aliases, and `preferred_language`.
- `--source-language French --target-language Chinese` overrides config.
- Language detection uses multi-sample agreement (3 pages, majority vote, core-language fallback).
- Source-equals-target skips translation entirely.
- Unknown source language skips translation with a warning.
- A translation metadata footer documents the translation direction and verification status.

## Output Contract

```
{output_dir}/
  {stem}.ocr.raw.md              # Raw OCR with bbox coordinates
  {stem}.ocr.md                  # Rendered OCR with crop image links
  {stem}.translated.raw.md       # Raw translation (+ footer)
  {stem}.translated.md           # Rendered translation (+ footer)
  assets/                        # Cropped bbox images
  pages/                         # Rendered PDF page images
  {stem}.ocr.styled.html         # Styled HTML (Node)
  {stem}.ocr.plain.html          # Plain HTML (Pandoc)
  {stem}.translated.styled.html  # Styled HTML (Node)
  {stem}.translated.plain.html   # Plain HTML (Pandoc)
  validation_report.json         # Per-page status, output verification, summary
```

The validation report tracks per-page status (`ok` / `failed` / `skipped` / `retried`), attempts,
warnings, and a summary. It also includes `output_verification` (whether the translated output
language matches the target).

## Translation Metadata Footer

Translated markdown and HTML carry a footer:

```markdown
<!-- translation-footer -->
**Translation:** French → Chinese — verified ✓
<!-- /translation-footer -->
```

Variants: `verified ✓`, `⚠ output detected as X, review needed`, `translation skipped`,
`could not detect source language`, `verification inconclusive`.

OCR-only output does not receive a footer.

## Tunable Parameters

These constants can be changed by editing the source file.

| Parameter | File | Variable | Default | Purpose |
|-----------|------|----------|---------|---------|
| Blank threshold | `blank_page_detector.py` | `_BLANK_STD_THRESHOLD` | 12.0 | Std-dev below this → page is blank (range 8–20) |
| OCR retry tokens | `ocr.py` | `_RETRY_MAX_TOKENS` | [1280, 1408, 1500] | Escalating max_tokens on unbalanced math |
| Noop similarity | `validate_translation.py` | `NOOP_SIMILARITY_THRESHOLD` | 0.80 | Above this ratio → flagged as untranslated |
| Context length | `lighton-router.ini` | `c` | OCR: 4096, TRANSLATION: 2048 | Lower for ≤3 GB VRAM |

Use `calibrate_blank_detector.py` to tune the blank threshold for your document corpus.
After changing `lighton-router.ini`, restart the server.

## Conservatism Rules

1. Do not invent text. Mark unreadable regions as `[unreadable]`.
2. Preserve structure: math, tables, and image references must survive translation intact.
3. Separate observation from inference: OCR output is what the model sees; translations are what
   it produces.
4. Validate and retry: structural validation runs after every translation; corrupted output
   triggers retry with escalating safeguards.
5. OCR failures are tracked and reported in the validation report. Pages that fail OCR are marked
   `"failed"` — they are never passed to the translation model.
6. The pre-flight model health check catches crashed backends before burning time on HTTP 500 errors.
