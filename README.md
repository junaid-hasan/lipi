# Lipi

OCR and translation CLI for academic papers. Runs locally with GGUF models — no cloud services required. Models auto-download from HuggingFace on first use.

## For friends (fresh clone)

```bash
# 0. System dependencies
sudo apt install poppler-utils        # pdftoppm (PDF → images)
# llama-server — build from source:
git clone https://github.com/ggml-org/llama.cpp
cd llama.cpp && cmake -B build && cmake --build build --config Release -j
export PATH=$PATH:$(pwd)/build/bin     # add to ~/.bashrc

# 1. Clone and install
cd tools/lipi
pip install -r requirements.txt
npm install

# 2. Start the server (models download from HF on first request)
python3 scripts/serve.py start

# 3. OCR + translate a paper (e.g., Italian → English)
python3 scripts/run_translate.py document.pdf --language it --output-dir output/

# 4. View the result
open output/document.translated.html

# 5. Stop the server when done
python3 scripts/serve.py stop
```

## Advanced: pre-download models for offline use

```bash
python3 scripts/setup.py              # downloads all models to models/
# Then edit lighton-router.ini to use local paths if desired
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
