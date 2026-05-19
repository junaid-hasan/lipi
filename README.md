# Lipi

Read and translate academic PDFs in your favorite language, fully local (no cloud).

## Installation

Hand off `SKILL.md` to your favorite agent. It walks through dependencies, llama.cpp setup,
model downloads, and running the scripts end-to-end.

## Usage

Tell your agent what to OCR/translate and share the PDF path. The skill handles the rest.

## Minimal manual (optional)

From the `lipi` repo root:

1. Install deps: `poppler-utils`, `node`, and `llama.cpp` (`llama-server` on PATH).
2. Install packages: `pip install -r requirements.txt` and `npm install`.
3. Download models (stored in `models/`): `python3 scripts/setup.py`.
4. OCR: `python3 scripts/run_ocr.py <pdf> --output-dir <out>`.
5. Translate: `python3 scripts/run_translate.py <pdf> --language it --output-dir <out>`.
6. Open `*.styled.html` (HTML is auto-generated; pandoc is optional).

See `SKILL.md` for the full agent instructions and script reference.
