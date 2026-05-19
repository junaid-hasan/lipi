# PRD: lipi — Public Release Polish

## Problem Statement

lipi is a local OCR + translation CLI tool that extracts text from academic PDFs, translates it to English, and renders standalone HTML — all running on-device with GGUF models. The tool is functionally complete after a round of deep refactoring and hyperparameter tuning, but three surface-level gaps remain before it can be published publicly:

1. **Users have no way to discover tunable parameters.** Key constants (blank page threshold, OCR retry escalation, translation noop similarity threshold, context length) are buried in source files with no documentation. Users who need to adjust them for their documents must read the code.

2. **`requirements.txt` is incomplete.** Only 2 lines exist (`requests` and `huggingface_hub`), leaving users to discover missing dependencies through import errors.

3. **The blank page detector has no calibration tool.** The threshold was tuned on 2 PDFs; users scanning different materials (newsprint, manuscripts, modern books) will get different std-dev values and need a way to find the right threshold for their corpus.

## Solution

Three small, independent deliverables:

1. A **Tunable Parameters** section in the skill's documentation that lists each constant, its purpose, default, and adjustment guidance.

2. A complete **`requirements.txt`** covering all Python dependencies needed to run the full pipeline (OCR, translation, rendering, blank detection).

3. A **calibration script** that runs the blank page detector against a directory of page images and reports per-image statistics, letting users tune the threshold without editing source code.

## User Stories

1. As a user scanning a 19th-century newspaper, I want to adjust the blank page threshold so that pages with faint ink stains are not incorrectly classified as blank.

2. As a user setting up lipi on a fresh machine, I want a complete `requirements.txt` so that `pip install -r requirements.txt` installs everything I need without hunting down missing packages.

3. As a user with an unusual PDF (manuscripts, low-contrast scans), I want to run a calibration script to see what std-dev values my pages produce, so I can choose an appropriate blank-page threshold.

4. As a user with limited VRAM (3GB), I want documentation telling me which `c =` values to lower and what the trade-offs are.

5. As a user processing a math-heavy paper where OCR keeps retrying, I want to understand what the retry escalation does and whether I should increase the token ceiling.

6. As a user translating a bilingual document (Latin + English mixed on the same page), I want to know that the noop similarity check may false-positive and flag pages as untranslated, and how to adjust the threshold.

7. As a developer contributing to lipi, I want a PRD that captures the design decisions made during the polish phase so I understand why parameters were chosen.

## Implementation Decisions

### Decision 1: Tunable parameters live in SKILL.md, not a separate config file

A separate `CONFIG.md` or `tuning.md` would be Yet Another File to maintain. The skill's `SKILL.md` already serves as the primary documentation and is what an AI agent reads first. Adding a section there ensures both humans and agents see it. Each constant is documented with: what it controls, default value, file location, variable name, range of reasonable values, and symptoms that indicate it needs adjusting.

### Decision 2: requirements.txt covers only Python dependencies

`llama-server` is a system binary (from llama.cpp), not a Python package. Node.js is required for HTML rendering but is a system dependency documented in SKILL.md. The `requirements.txt` should cover only what `pip install -r requirements.txt` can provide: the HTTP client, image processing, model download, terminal output, and dev/test tools.

### Decision 3: Calibration script is read-only and non-destructive

`calibrate_blank_detector.py` takes a directory of page images, runs the existing `detect_blank()` function on each, and prints results. It does NOT modify files, move images, or change the detector's threshold. The `--threshold` flag overrides `_BLANK_STD_THRESHOLD` at runtime so users can experiment without editing source. Output is a table: filename, std_dev, classification (blank/content), and a summary count.

### Decision 4: Keep the fallback language list

The hardcoded `_FALLBACK_LANGUAGE_ENTRIES` in `language_sampler.py` was considered for removal (P1.5 in the original improvement plan). After discussion, it stays. The auto-detection model already fails on ~9% of technical texts; removing the fallback would cause a hard crash when `languages.json` is missing, which is worse than degraded-but-working behavior. The fallback prints a clear warning when it activates.

## Testing Decisions

Tests should verify external behavior, not implementation details.

- **`test_blank_page_detector.py`**: Existing tests verify correct classification. The calibration script gets a smoke test that runs against a small set of images and verifies output format (not specific values). No new unit tests needed — the script is a thin CLI wrapper around an already-tested function.

- **`requirements.txt`**: No tests needed. Verified by `pip install -r requirements.txt --dry-run` in CI.

- **SKILL.md**: Documentation-only change. Reviewed manually.

## Out of Scope

- Adding a GUI or web interface for parameter tuning
- Auto-detecting optimal blank-page threshold (user must decide based on calibration output)
- Changing the public API of `detect_blank()`, `ocr_image_with_retry()`, or any other function
- Adding `llama-cpp-python` as an alternative backend
- Removing the language fallback list (explicitly rejected)
- Adding the `mmproj` F32 recommendation (separate investigation)

## Further Notes

- The hyperparameter tuning in this round (temperature=0.3, top_k=20, top_p=0.95, presence_penalty=1.0 for Qwen3.5-2B) follows Qwen's official recommendations with a deliberately lower temperature (0.3 vs 0.7) to reduce translation variance for academic text.
- OCR retry escalation is capped at 1500 tokens per GGUF community guidance — exceeding this causes repetition in LightOnOCR-2.
- Context length for TRANSLATION is kept at 2048 (not 4096 as Claude originally suggested) because text-to-text translation doesn't need the extra context budget, and keeping it low leaves VRAM headroom.
