---
name: lipi
description: >
  OCR and translate academic PDFs locally using GGUF models, producing
  markdown + HTML with preserved math, tables, and figures. Use when the
  user needs OCR or translation of a PDF/image and the content is not
  available as plain text.
---

# lipi — OCR and Translation Skill

**lipi** extracts text from academic PDFs via local OCR, translates it to English, and renders the result as standalone HTML. Everything runs locally with GGUF models — no cloud services required.

## When to use this skill

Invoke lipi when the user needs to:
- OCR a scanned or digital-born academic PDF (Latin-script languages)
- Translate an academic paper to English while preserving math, tables, and figures
- Get a standalone HTML version of a paper with embedded images
- Process non-English historical/scientific documents (Italian, French, German, Latin, Russian)

Default behavior: run OCR-only unless the user explicitly asks for translation. Translation target is configurable (defaults to English).

## Trigger rules

Trigger this skill when all are true:
- The user provides a PDF or image that needs OCR or translation.
- The content cannot be obtained from an existing plain-text source.
- The user wants rendered output (markdown/HTML) or translated English output.

Do NOT trigger when:
- The document text is already available in plain text.
- The user is asking for unrelated coding tasks or UI work.
- The task is about cloud OCR APIs instead of local processing.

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

# 3. Download models (~3 GB) to <lipi-root>/models
python3 <lipi-root>/scripts/setup.py

# 3b. Configure preferred output language (optional)
# Check if prompts/languages.json exists. If not, ask the user:
#   "What language should translations be output in?
#    (e.g., English, Chinese, French, Japanese, Arabic, Russian)"
# If the user specifies a language, create prompts/languages.json with
# that as preferred_language. If "English" or no answer, proceed with
# the built-in English default — no file needed.

# 4. Start the inference server
python3 <lipi-root>/scripts/serve.py start

# 5. Verify
python3 <lipi-root>/scripts/serve.py status
```

## First-run notes

- `llama-server` must be installed (build `llama.cpp`) and on your PATH.
- Models download on first use if not present — stored in <lipi-root>/models and the first run can take a while.
- When the host is localhost, `run_ocr.py` and `run_translate.py` auto-start
  `llama-server` if it is not running, and auto-stop it when finished.

## Skill root & path rules

- `<lipi-root>` is the directory containing this `SKILL.md`.
- Always call scripts by absolute path (do not rely on current working directory).

## Scripts reference

### `pdf_to_images.py` — PDF → page images
```
python3 <lipi-root>/scripts/pdf_to_images.py input.pdf --output-dir output/ --dpi 200
python3 <lipi-root>/scripts/pdf_to_images.py https://example.com/paper.pdf --pages 1-5
```
Flags: `--dpi`, `--format` (png/jpeg), `--pages N-M`, `--first-page`, `--last-page`

### `ocr.py` — OCR a page image
```
python3 <lipi-root>/scripts/ocr.py page_0001.png page_0002.png --host http://127.0.0.1:8080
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
python3 <lipi-root>/scripts/render_bboxes.py input.md --page-image page_0001.png=path/to/page.png --output-dir assets/
```
Flags: `--page-image PAGE=PATH` (repeatable), `--output-markdown`, `--render-overlay`

### `translate.py` — Translate markdown to English
```
python3 <lipi-root>/scripts/translate.py input.md --host http://127.0.0.1:8080 --max-tokens 2048
```
Flags: `--host`, `--model` (default: TRANSLATION), `--max-tokens`, `--source-language`, `--target-language`, `--output`

### Prompt customization

- Translation prompts live in `prompts/translation.json` (loaded when present, otherwise built-in defaults are used).
- `--source-language` flag sets source language (normalized via `languages.json` aliases).
- `--target-language` flag sets target language (default: `languages.json` preferred_language, then English).
- Language configuration (supported languages, aliases, preferred target) lives in `prompts/languages.json`.
- Unknown language values exit with an error listing valid language names.
- Source-equals-target skips translation (e.g., French→French).
- Unknown source language skips translation with a warning.
- A translation metadata footer (`<!-- translation-footer -->`) is appended to translated markdown/HTML.

### `validate_translation.py` — Structural validation
```python
from validate_translation import validate_translation
result = validate_translation(source, translated)
```
No CLI; library-only. Checks math, tables, separators, image refs.

### `run_ocr.py` — Full OCR pipeline
```
python3 <lipi-root>/scripts/run_ocr.py document.pdf --output-dir output/ --pages 1-5 --dpi 200
```
Flags: `--host`, `--pages`, `--max-tokens`, `--dpi`, `--render-overlay`, `--no-html`, `--no-auto-start`
Notes: auto-starts/auto-stops `llama-server` on localhost, and renders HTML by default.

### `run_translate.py` — Full OCR + translate pipeline
```
python3 <lipi-root>/scripts/run_translate.py document.pdf --source-language French --target-language Chinese --output-dir output/
```
Flags: `--host`, `--pages`, `--source-language` (force source language, skip detection), `--target-language` (target for translation), `--max-tokens`, `--dpi`, `--render-overlay`, `--no-html`, `--no-auto-start`
Notes: auto-starts/auto-stops `llama-server` on localhost, renders HTML by default. Multi-sample language detection runs when `--source-language` is omitted. Source and target languages are normalized through `prompts/languages.json`. Old `--language` flag is removed.

### `render_html.js` — Markdown → standalone HTML
```
node <lipi-root>/scripts/render_html.js input.md --output output.html [--dark]
```
Flags: `--output`, `--dark` (dark mode variant)

### `serve.py` — Server lifecycle
```
python3 <lipi-root>/scripts/serve.py start    # Start daemon
python3 <lipi-root>/scripts/serve.py stop     # Stop daemon
python3 <lipi-root>/scripts/serve.py status   # Check status
python3 <lipi-root>/scripts/serve.py restart  # Restart
```
Flags: `--port`, `--parallel`, `--low-vram`

### `setup.py` — Download GGUF models
```
python3 <lipi-root>/scripts/setup.py [--force]
```
Flags: `--models-dir`, `--skip-verify`, `--force`, `--hf-token`

## Output contract

After running `run_translate.py`, the output directory contains (translated files include a metadata footer):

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
  {stem}.ocr.styled.html         # Styled HTML (Node renderer)
  {stem}.ocr.plain.html          # Plain HTML (Pandoc renderer)
  {stem}.translated.styled.html  # Styled HTML (Node renderer)
  {stem}.translated.plain.html   # Plain HTML (Pandoc renderer)
  validation_report.json         # Per-page validation status + output verification
```

### Translation metadata footer

Translated markdown files (`.translated.raw.md`, `.translated.md`) and their HTML renders contain a footer block:
```markdown
<!-- translation-footer -->
**Translation:** French → Chinese — verified ✓
<!-- /translation-footer -->
```
The footer documents the translation direction and output verification status. Variants include:
- `verified ✓` — output language matches target
- `⚠ output detected as X, review needed` — model translated to wrong language
- `translation skipped` — source and target are the same language
- `could not detect source language` — detection failed

OCR-only output (`.ocr.raw.md`, `.ocr.md`) does NOT receive a footer.

## Tunable Parameters

These constants control pipeline behaviour. Change them by editing the source file directly.

### Blank page detection

| | |
|---|---|
| **File** | `scripts/blank_page_detector.py` |
| **Variable** | `_BLANK_STD_THRESHOLD` |
| **Default** | `12.0` |
| **Range** | 8–20 (lower = more aggressive blank detection) |
| **Tuned on** | 2 scanned PDFs (one typeset, one handwritten) |

A page is classified as blank when its pixel standard deviation falls below this threshold. Increase the value if content pages are incorrectly marked blank; decrease it if blank pages (with faint stains, bleed-through, or scanner noise) are being OCR'd as content. Use `calibrate_blank_detector.py` to find the right value for your documents.

### OCR retry escalation

| | |
|---|---|
| **File** | `scripts/ocr.py` |
| **Variable** | `_RETRY_MAX_TOKENS` |
| **Default** | `[1280, 1408, 1500]` |
| **Ceiling** | 1500 (per GGUF community guidance — exceeding this causes repetition in LightOnOCR-2) |

When OCR output has unbalanced math delimiters (e.g., an unclosed `$`), the pipeline retries with escalating `max_tokens` to give the model more room. The three values are used in order; if all three fail, the last result is returned with a warning. Should rarely fire when context length is set to 4096. If it fires frequently, your pages may be too dense for the model — try a lower DPI or split very long pages.

### Translation noop similarity

| | |
|---|---|
| **File** | `scripts/validate_translation.py` |
| **Variable** | `NOOP_SIMILARITY_THRESHOLD` |
| **Default** | `0.80` |
| **Range** | 0.50–0.95 |

Flags a translation as untranslated if more than 80% of characters are identical to the source. May false-positive on bilingual documents where Latin/Greek technical terminology is preserved verbatim in the translation. Lower the threshold to be more lenient; raise it to be stricter about catching untranslated output.

### Context length

| | |
|---|---|
| **File** | `lighton-router.ini` |
| **Variable** | `c` under `[OCR_BBOX_4_8]` and `[TRANSLATION]` |
| **Defaults** | OCR: 4096, TRANSLATION: 2048 |
| **VRAM** | ~3 GB total with both models at these sizes |

Controls how many tokens the model can attend to. Higher values allow processing denser pages and longer translations but consume more VRAM. For systems with ≤3 GB VRAM, lower TRANSLATION to 1024 and OCR to 2048. CPU-only users can leave both at 4096 since RAM is not the constraint.

After changing `lighton-router.ini`, restart the server: `python3 scripts/serve.py restart`.

## Conservatism rules

1. **Do not invent text.** If a region is unreadable, mark it as `[unreadable]`.
2. **Preserve structure.** Math, tables, and image references must survive translation intact.
3. **Separate observation from inference.** The OCR output is what the model sees. Translations are what it produces. Don't blur the boundary.
4. **Validate and retry.** Structural validation runs after every translation. Corrupted output triggers retry with escalating safeguards.
