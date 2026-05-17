# lipi — OCR and Translation Skill

**lipi** extracts text from academic PDFs via local OCR, translates it to English, and renders the result as standalone HTML. Everything runs locally with GGUF models — no cloud services required.

## When to use this skill

Invoke lipi when the user needs to:
- OCR a scanned or digital-born academic PDF (Latin-script languages)
- Translate an academic paper to English while preserving math, tables, and figures
- Get a standalone HTML version of a paper with embedded images
- Process non-English historical/scientific documents (Italian, French, German, Latin, Russian)

## Dependencies

| Dependency | Purpose | How to install |
|---|---|---|
| `pdftoppm` (poppler-utils) | PDF → page images | `apt install poppler-utils` / `brew install poppler` |
| `python` ≥ 3.10 | All Python scripts | Already installed on most systems |
| `node` ≥ 18 | HTML rendering (remark/rehype pipeline) | `nvm install 18` |
| `llama-server` | OCR and translation inference | Build from `tools/llama.cpp/` or download prebuilt |
| GGUF models | ~3 GB total (OCR + translation) | Run `python3 setup.py` |
| `pip` packages | `pip install -r requirements.txt` | pillow, rich, requests, huggingface_hub |
| `npm` packages | `npm install` | unified, remark-*, rehype-*, katex |

## Setup procedure

```bash
# 1. Install Python dependencies
pip install -r requirements.txt

# 2. Install Node dependencies
npm install

# 3. Download models (~3 GB)
python3 scripts/setup.py

# 4. Start the inference server
python3 scripts/serve.py start

# 5. Verify
python3 scripts/serve.py status
```

## Scripts reference

### `pdf_to_images.py` — PDF → page images
```
python3 scripts/pdf_to_images.py input.pdf --output-dir output/ --dpi 200
python3 scripts/pdf_to_images.py https://example.com/paper.pdf --pages 1-5
```
Flags: `--dpi`, `--format` (png/jpeg), `--pages N-M`, `--first-page`, `--last-page`

### `ocr.py` — OCR a page image
```
python3 scripts/ocr.py page_0001.png page_0002.png --host http://127.0.0.1:8080
```
Flags: `--host`, `--model` (default: OCR_BBOX_4_8), `--max-tokens`
Uses streaming SSE; outputs markdown with bbox annotations.

### `language_sampler.py` — Pick representative pages for language detection
```python
from language_sampler import sample_pages_for_language_detection, create_seeded_rng
```
No CLI; library-only. Used internally by the translation pipeline.

### `render_bboxes.py` — Parse bbox annotations, crop images
```
python3 scripts/render_bboxes.py input.md --page-image page_0001.png=path/to/page.png --output-dir assets/
```
Flags: `--page-image PAGE=PATH` (repeatable), `--output-markdown`, `--render-overlay`

### `translate.py` — Translate markdown to English
```
python3 scripts/translate.py input.md --host http://127.0.0.1:8080 --max-tokens 2048
```
Flags: `--host`, `--model` (default: TRANSLATION), `--max-tokens`, `--output`

### `validate_translation.py` — Structural validation
```python
from validate_translation import validate_translation
result = validate_translation(source, translated)
```
No CLI; library-only. Checks math, tables, separators, image refs.

### `run_ocr.py` — Full OCR pipeline
```
python3 scripts/run_ocr.py document.pdf --output-dir output/ --pages 1-5 --dpi 200
```
Flags: `--host`, `--pages`, `--max-tokens`, `--dpi`, `--render-overlay`

### `run_translate.py` — Full OCR + translate pipeline
```
python3 scripts/run_translate.py document.pdf --language it --output-dir output/
```
Flags: `--host`, `--pages`, `--language` (force source language), `--max-tokens`, `--dpi`, `--render-overlay`

### `render_html.js` — Markdown → standalone HTML
```
node scripts/render_html.js input.md --output output.html [--dark]
```
Flags: `--output`, `--dark` (dark mode variant)

### `serve.py` — Server lifecycle
```
python3 scripts/serve.py start    # Start daemon
python3 scripts/serve.py stop     # Stop daemon
python3 scripts/serve.py status   # Check status
python3 scripts/serve.py restart  # Restart
```
Flags: `--port`, `--parallel`, `--low-vram`

### `setup.py` — Download GGUF models
```
python3 scripts/setup.py [--models-dir ./models] [--force]
```
Flags: `--models-dir`, `--skip-verify`, `--force`, `--hf-token`

## Output contract

After running `run_translate.py`, the output directory contains:

```
{output_dir}/
  {stem}.ocr.raw.md              # Raw OCR with bbox coordinates
  {stem}.ocr.md                  # Rendered OCR with crop image links
  {stem}.translated.raw.md       # Raw translation
  {stem}.translated.md           # Rendered translation
  assets/                        # Cropped bbox images
    doc-image-pNNN-MMM.png
  pages/                         # Rendered PDF page images
    page_0001.png ...
  {stem}.ocr.html                # Standalone HTML — OCR
  {stem}.translated.html         # Standalone HTML — Translated
  validation_report.json         # Per-page validation status
```

## Conservatism rules

1. **Do not invent text.** If a region is unreadable, mark it as `[unreadable]`.
2. **Preserve structure.** Math, tables, and image references must survive translation intact.
3. **Separate observation from inference.** The OCR output is what the model sees. Translations are what it produces. Don't blur the boundary.
4. **Validate and retry.** Structural validation runs after every translation. Corrupted output triggers retry with escalating safeguards.
