# Lipi

OCR and translation CLI for academic papers. Runs locally with GGUF models — no cloud services required.

## For friends (fresh clone)

```bash
# 0. System dependencies
sudo apt install poppler-utils        # pdftoppm (PDF → images)
# llama-server — build from source:
git clone https://github.com/ggml-org/llama.cpp
cd llama.cpp && cmake -B build && cmake --build build --config Release -j
export PATH=$PATH:$(pwd)/build/bin     # add to ~/.bashrc
cd ..

# 1. Install Python + Node dependencies
pip install -r requirements.txt
npm install

# 2. Download GGUF models (~2 GB) from HuggingFace
python3 scripts/setup.py

# 3. Start the inference server (daemon)
python3 scripts/serve.py start

# 4. OCR a paper
python3 scripts/run_ocr.py document.pdf --output-dir output/

# 5. OCR + translate a paper (e.g., Italian → English)
python3 scripts/run_translate.py document.pdf --language it --output-dir output/

# 6. View the result
open output/document.translated.html

# 7. Stop the server when done
python3 scripts/serve.py stop
```

## Quickstart (if you already have models)

```bash
pip install -r requirements.txt
npm install
python3 scripts/serve.py start
python3 scripts/run_translate.py document.pdf --language it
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
