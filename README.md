# Lipi

OCR and translation CLI for academic papers. Runs locally with GGUF models — no cloud services required.

## Quickstart

```bash
# 1. Install dependencies
pip install -r requirements.txt
npm install

# 2. Download models (~3 GB)
python3 scripts/setup.py

# 3. Start the inference server
python3 scripts/serve.py start

# 4. OCR + translate a paper
python3 scripts/run_translate.py document.pdf --language it

# 5. View the result
open output/document.translated.html
```

## Directory Layout

```
scripts/        # Python + Node CLI tools
prompts/        # LLM prompt templates (translation, detection)
css/            # AMSart-inspired stylesheet
css/amsart.css  # Paper container + dark mode
templates/      # Pandoc HTML template
models/         # GGUF model storage (downloaded by setup.py)
references/     # Prompt strategy docs and notes
SKILL.md        # Full agent skill definition
```

See `SKILL.md` for the complete agent skill definition, trigger rules, and script reference.
