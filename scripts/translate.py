#!/usr/bin/env python3
"""Translation engine — translates OCR markdown pages to English via llama-server."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Callable

import requests

from validate_translation import validate_translation

# ---------------------------------------------------------------------------
# Constants / defaults
# ---------------------------------------------------------------------------

DEFAULT_HOST = "http://127.0.0.1:8080"
DEFAULT_MODEL = "TRANSLATION"
DEFAULT_MAX_TOKENS = 2048

DEFAULT_PROMPT = """\
You are a translator. Translate the following text to English.

Rules:
- Translate only natural-language text (paragraphs, headings, captions, footnotes).
- Preserve ALL math notation exactly as-is: $...$ and $$...$$
- Preserve ALL HTML <table> structures (only translate visible text within cells).
- Preserve ALL section separators exactly as-written: ---
- Do NOT modify any structural markup, math expressions, or separators.
- Output markdown only, no explanations or meta-commentary."""

RETRY_PROMPTS = [
    DEFAULT_PROMPT + "\n\nEnsure structural integrity.",
    DEFAULT_PROMPT + "\n\nCRITICAL: Do NOT modify any math ($, $$), HTML tags (<table>, <tr>, <td>), or separators (---).",
    DEFAULT_PROMPT + "\n\nWARNING: The previous translation corrupted document structure. Preserve ALL markup exactly. Only translate natural language words.",
]

# ---------------------------------------------------------------------------
# Bbox-aware text splitting / interleaving
# ---------------------------------------------------------------------------

_IMG_REF_RE = re.compile(r"!\[image\]\((image_\d+\.png)\)")


def _split_preserve_bboxes(body: str) -> tuple[list[str], list[str]]:
    """Split *body* around bbox references.  Returns (text_segments, bboxes).

    ``text_segments`` are the text portions between bbox references.
    ``bboxes`` are the full ``![image](image_N.png)`` strings in order.
    The two lists have the same length (bboxes may be empty strings when a
    segment doesn't end with a bbox, or text segments may be empty when a
    bbox appears at the start).
    """
    parts = _IMG_REF_RE.split(body)
    # parts alternates: text, ref, text, ref, ...
    text_segments: list[str] = []
    bboxes: list[str] = []

    for i, part in enumerate(parts):
        if i % 2 == 0:
            text_segments.append(part)
        else:
            bboxes.append(f"![image]({part})")

    # Ensure same length (text_segments may have one extra at the end)
    while len(bboxes) < len(text_segments):
        bboxes.append("")
    while len(text_segments) > len(bboxes):
        # Extra text segment at end without trailing bbox — pad bboxes
        bboxes.append("")

    return text_segments, bboxes


def _interleave(text_segments: list[str], bboxes: list[str]) -> str:
    """Recombine text segments and bbox references into a page body."""
    result: list[str] = []
    for txt, bbox in zip(text_segments, bboxes):
        result.append(txt)
        if bbox:
            result.append(bbox)
    # If there's an extra trailing text segment
    if len(text_segments) > len(bboxes):
        result.append(text_segments[-1])
    return "".join(result)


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
        "temperature": 0.2,
        "top_p": 0.9,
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
) -> str:
    """Translate a single page's body (with bbox refs) to English.

    Bbox references are extracted, the text is translated, then bboxes
    are re-interleaved at their original positions.  Up to 3 retries
    with escalating prompts if structural validation fails.
    """
    text_segments, bboxes = _split_preserve_bboxes(source_body)
    # Join non-empty text segments with --- separator
    to_translate = "\n---\n".join(s for s in text_segments if s.strip())

    if not to_translate.strip():
        return _interleave(text_segments, bboxes)  # nothing to translate

    last_error: Exception | None = None

    for attempt in range(4):  # 1 initial + 3 retries
        prompt = RETRY_PROMPTS[attempt] if attempt > 0 else DEFAULT_PROMPT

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
            last_error = exc
            continue

        # Re-interleave: split translated on ---, then reassemble
        t_parts = translated.split("---")

        # Pad or trim to match non-empty text segments count
        non_empty = [s for s in text_segments if s.strip()]
        while len(t_parts) < len(non_empty):
            t_parts.append("")
        t_parts = t_parts[: len(non_empty)]

        # Map back to original segments
        seg_idx = 0
        filled = list(text_segments)
        for i, s in enumerate(filled):
            if s.strip():
                filled[i] = t_parts[seg_idx].strip()
                seg_idx += 1

        result = _interleave(filled, bboxes)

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
) -> str:
    """Translate each page in *markdown* to English, preserving markers.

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
    parser.add_argument("--output", "-o", default=None, help="Output file (default: stdout).")
    args = parser.parse_args()

    markdown = Path(args.input_md).read_text(encoding="utf-8")
    result = translate_markdown(
        markdown,
        host=args.host,
        model=args.model,
        max_tokens=args.max_tokens,
    )

    if args.output:
        Path(args.output).write_text(result, encoding="utf-8")
    else:
        print(result)


if __name__ == "__main__":
    main()
