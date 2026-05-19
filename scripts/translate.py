#!/usr/bin/env python3
"""Translation engine — translates OCR markdown pages to English via llama-server."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Callable

import requests

from validate_translation import validate_translation

# ---------------------------------------------------------------------------
# Constants / defaults
# ---------------------------------------------------------------------------

SKILL_ROOT = Path(__file__).resolve().parents[1]
PROMPTS_PATH = SKILL_ROOT / "prompts" / "translation.json"

DEFAULT_HOST = "http://127.0.0.1:8080"
DEFAULT_MODEL = "TRANSLATION"
DEFAULT_MAX_TOKENS = 2048

DEFAULT_PROMPT_FALLBACK = "You are a professional academic translator specializing in academic and historical texts. Translate the following text from {source} to {target}. Output only the translation, no explanations."

RETRY_PROMPTS_FALLBACK = [
    "You are a professional academic translator specializing in academic and historical texts. Translate the following text from {source} to {target}. Output only the translation, no explanations. Preserve all LaTeX math, citations, and formatting exactly as they appear.",
    "You are a professional academic translator specializing in academic and historical texts. Translate the following text from {source} to {target}. Output only the translation, no explanations. Do NOT modify: LaTeX math ($, $$, \\begin{{}}, \\end{{}}), citation markers ([1], [Smith et al., 2024]), inline Latin or Greek phrases that are used as terminology, HTML tags, or separators (---).",
    "You are a professional academic translator specializing in academic and historical texts. Translate ONLY the natural language words from {source} to {target}. Output only the translation. PRESERVE EXACTLY: all LaTeX expressions, citation markers, HTML tags, separators (---), and Latin or Greek terms used as technical terminology. If unsure whether something is translatable, leave it unchanged.",
]


def _load_prompt_templates() -> dict[str, str]:
    if not PROMPTS_PATH.is_file():
        return {}
    try:
        data = json.loads(PROMPTS_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Prompt file must contain a JSON object.")
        return data
    except Exception as exc:
        print(
            f"Warning: failed to load prompts from {PROMPTS_PATH} ({exc}); using defaults.",
            file=sys.stderr,
        )
        return {}


def _pick_prompt(data: dict[str, str], key: str, fallback: str) -> str:
    value = data.get(key)
    if isinstance(value, str) and value.strip():
        return value
    return fallback


_PROMPTS = _load_prompt_templates()
DEFAULT_PROMPT = _pick_prompt(_PROMPTS, "default", DEFAULT_PROMPT_FALLBACK)
RETRY_PROMPTS = [
    _pick_prompt(_PROMPTS, "retry_1", RETRY_PROMPTS_FALLBACK[0]),
    _pick_prompt(_PROMPTS, "retry_2", RETRY_PROMPTS_FALLBACK[1]),
    _pick_prompt(_PROMPTS, "retry_3", RETRY_PROMPTS_FALLBACK[2]),
]

# ---------------------------------------------------------------------------
# Bbox-aware text splitting / interleaving
# Ported from tools/amsart-markdown-viewer/src/translation/runPostOcrTranslation.ts
# ---------------------------------------------------------------------------

# Matches ![image](image_N.png) with optional trailing coords
_IMAGE_REF_PATTERN = re.compile(r"!\[image\]\([^)]+\)(?:\s*\d+(?:,\d+){3})?")

# Separator joining text segments. The model is instructed to preserve ---.
SEGMENT_SEPARATOR = "\n\n---\n\n"


def _split_bbox_segments(body: str) -> tuple[list[str], list[str]]:
    """Split body at image references. Returns (text_segments, bbox_lines).

    Image refs are stripped completely — both the ![image](...) marker
    and any trailing bbox coordinates. Only clean text goes to translation.
    """
    segments: list[str] = []
    bbox_lines: list[str] = []
    last_index = 0

    for m in _IMAGE_REF_PATTERN.finditer(body):
        segments.append(body[last_index:m.start()])
        bbox_lines.append(m.group(0))
        last_index = m.end()

    segments.append(body[last_index:])
    return segments, bbox_lines


def _join_segments_for_translation(segments: list[str]) -> str:
    """Join text segments with --- separator for translation."""
    return SEGMENT_SEPARATOR.join(s for s in segments if s.strip())


def _interleave_with_bboxes(translated_joined: str, bbox_lines: list[str]) -> str:
    """Re-interleave bbox refs at their original positions after translation.

    If the model preserved all --- separators, bboxes go back inline.
    If segment count doesn't match, fallback: append all bboxes at the bottom.
    """
    if not bbox_lines:
        return translated_joined

    translated_segments = translated_joined.split(SEGMENT_SEPARATOR)

    if len(translated_segments) == len(bbox_lines) + 1:
        # All separators preserved — interleave correctly
        parts: list[str] = []
        for i in range(len(bbox_lines)):
            seg = translated_segments[i].strip()
            if seg:
                parts.append(seg)
            parts.append(bbox_lines[i])
        last_seg = translated_segments[-1].strip()
        if last_seg:
            parts.append(last_seg)
        return "\n\n".join(parts)

    # Fallback: append all bboxes at the bottom
    trimmed = translated_joined.strip()
    return trimmed + "\n\n" + "\n".join(bbox_lines)


# ---------------------------------------------------------------------------
# SSE streaming client (same pattern as ocr.py)
# ---------------------------------------------------------------------------

def _stream_chat(
    prompt: str,
    user_content: str,
    *,
    host: str,
    model: str,
    max_tokens: int,
    on_chunk: Callable[[str], None] | None = None,
) -> str:
    """Send a chat completion request with streaming and return accumulated text."""
    url = f"{host.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": user_content},
        ],
        "stream": True,
        "temperature": 0.3,
        "top_k": 20,
        "top_p": 0.95,
        "presence_penalty": 1.0,
        "max_tokens": max_tokens,
    }

    response = requests.post(
        url,
        json=payload,
        stream=True,
        timeout=600,
        headers={"Content-Type": "application/json"},
    )

    if response.status_code != 200:
        detail = response.text[:500] if response.text else ""
        raise RuntimeError(f"Translation request failed (HTTP {response.status_code}): {detail}")

    accumulated = ""
    for raw_line in response.iter_lines(decode_unicode=True):
        if not raw_line:
            continue
        line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue

        import json
        try:
            payload_obj = json.loads(data)
        except json.JSONDecodeError:
            continue

        delta = _get_nested(payload_obj, "choices", 0, "delta", "content")
        if delta is None:
            continue

        if isinstance(delta, str):
            token = delta
        elif isinstance(delta, list):
            token = "".join(p.get("text", "") if isinstance(p, dict) else "" for p in delta)
        else:
            continue

        accumulated += token
        if on_chunk:
            on_chunk(token)

    return accumulated


def _get_nested(d: dict, *keys):
    current = d
    for key in keys:
        if isinstance(current, dict):
            current = current.get(key)
        elif isinstance(current, list) and isinstance(key, int) and key < len(current):
            current = current[key]
        else:
            return None
    return current


# ---------------------------------------------------------------------------
# Per-page translation
# ---------------------------------------------------------------------------

def translate_page_body(
    source_body: str,
    *,
    host: str = DEFAULT_HOST,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    on_chunk: Callable[[str], None] | None = None,
    source_language: str | None = None,
    target_language: str | None = None,
) -> str:
    """Translate a single page's body (with bbox refs) to the target language.

    Bbox references are extracted, the text is translated, then bboxes
    are re-interleaved at their original positions.  Up to 3 retries
    with escalating prompts if structural validation fails.

    Parameters
    ----------
    source_language:
        The detected source language (e.g. ``"latin"``, ``"french"``).
        When ``"english"``, translation is skipped and the input is
        returned as-is.  Injected into the prompt template.
    target_language:
        The target language for translation (e.g. ``"Chinese"``).
        Defaults to English.  Injected into the prompt template.
    """
    # Skip translation when source equals target (case-insensitive)
    src = (source_language or "").strip().lower()
    tgt = (target_language or "English").strip()
    if src and src == tgt.lower():
        return source_body

    # Skip translation when source is unknown
    if src == "unknown":
        return source_body

    source_name = source_language or "the source"
    target_name = target_language or "English"

    segments, bbox_lines = _split_bbox_segments(source_body)
    to_translate = _join_segments_for_translation(segments)

    if not to_translate.strip():
        return source_body  # nothing to translate, return as-is

    for attempt in range(4):  # 1 initial + 3 retries
        prompt = RETRY_PROMPTS[attempt - 1] if attempt > 0 else DEFAULT_PROMPT
        prompt = prompt.format(source=source_name, target=target_name)

        try:
            translated = _stream_chat(
                prompt=prompt,
                user_content=to_translate,
                host=host,
                model=model,
                max_tokens=max_tokens,
                on_chunk=on_chunk if attempt == 0 else None,
            )
        except Exception as exc:
            if attempt == 3:
                raise
            continue

        result = _interleave_with_bboxes(translated, bbox_lines)

        # Validate structural integrity
        validation = validate_translation(source_body, result)
        if validation["valid"]:
            return result

        if attempt == 3:
            # All retries exhausted — return best effort with warnings
            return result

    return result  # unreachable


# ---------------------------------------------------------------------------
# Full document translation
# ---------------------------------------------------------------------------

_PAGE_MARKER_RE = re.compile(r"^## (page_\d+\.png)\s*$", re.MULTILINE)


def translate_markdown(
    markdown: str,
    *,
    host: str = DEFAULT_HOST,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    on_chunk: Callable[[str], None] | None = None,
    source_language: str | None = None,
    target_language: str | None = None,
) -> str:
    """Translate each page in *markdown* to the target language, preserving markers.

    Pages are identified by ``## page_NNNN.png`` headers.
    """
    parts = _PAGE_MARKER_RE.split(markdown)
    output: list[str] = []

    # parts[0] is preamble (often empty)
    if parts[0].strip():
        output.append(parts[0].strip())
    start = 1

    idx = start
    while idx + 1 < len(parts):
        marker = parts[idx]
        body = parts[idx + 1]
        idx += 2

        output.append(f"## {marker}")
        translated_body = translate_page_body(
            body,
            host=host,
            model=model,
            max_tokens=max_tokens,
            on_chunk=on_chunk,
            source_language=source_language,
            target_language=target_language,
        )
        output.append(translated_body)

    return "\n".join(output)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Translate OCR markdown pages to English via llama-server."
    )
    parser.add_argument("input_md", help="Input markdown file.")
    parser.add_argument("--host", default=DEFAULT_HOST, help="llama-server base URL.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Model alias.")
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--source-language", default=None, help="Source language (e.g. latin, french). English skips translation.")
    parser.add_argument("--target-language", default=None, help="Target language for translation (e.g. Chinese, ja).")
    parser.add_argument("--output", "-o", default=None, help="Output file (default: stdout).")
    args = parser.parse_args()

    markdown = Path(args.input_md).read_text(encoding="utf-8")
    result = translate_markdown(
        markdown,
        host=args.host,
        model=args.model,
        max_tokens=args.max_tokens,
        source_language=args.source_language,
        target_language=args.target_language,
    )

    if args.output:
        Path(args.output).write_text(result, encoding="utf-8")
    else:
        print(result)


if __name__ == "__main__":
    main()
