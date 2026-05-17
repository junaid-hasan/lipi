# Lipi

**Lipi** is a PDF OCR, translation, and HTML rendering pipeline for scientific papers. It extracts text from PDFs via OCR, translates it, and renders the result as readable HTML with math support.

## Quickstart

```bash
# Install Python dependencies
pip install -r requirements.txt

# Install Node dependencies
npm install

# Convert a PDF to page images
python scripts/pdf_to_images.py input.pdf --output-dir output/
```

## Directory Layout

```
scripts/       # Python CLI tools (pdf_to_images, ocr, translate, etc.)
prompts/       # LLM prompt templates
css/           # Stylesheets for HTML rendering
templates/     # Jinja2 / HTML templates
models/        # Local GGUF model storage
references/    # Reference documents and notes
```

See `SKILL.md` (coming soon) for the full agent skill definition.
