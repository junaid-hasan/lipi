#!/usr/bin/env python3
"""Streaming OCR engine — sends page images to llama-server, returns markdown."""

from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Callable

import requests

from math_validator import validate_math


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

DEFAULT_HOST = "http://127.0.0.1:8080"
DEFAULT_MODEL = "OCR_BBOX_4_8"
DEFAULT_MAX_TOKENS = 1536

_RETRY_MAX_TOKENS = [2048, 3072, 4096]  # escalating max_tokens for retry attempts


def ocr_image(
    image_path: str,
    *,
    host: str = DEFAULT_HOST,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    on_chunk: Callable[[str], None] | None = None,
) -> str:
    """OCR a single page image and return the accumulated markdown text.

    Parameters
    ----------
    image_path:
        Path to a PNG or JPEG image.
    host:
        llama-server base URL (default http://127.0.0.1:8080).
    model:
        Model alias (default ``OCR_BBOX_4_8``).
    max_tokens:
        Maximum tokens to generate.
    on_chunk:
        Optional callback invoked with each token as it arrives.
    """
    data_url = _encode_data_url(image_path)
    return _stream_ocr(data_url, host=host, model=model, max_tokens=max_tokens, on_chunk=on_chunk)


def ocr_images(
    image_paths: list[str],
    *,
    host: str = DEFAULT_HOST,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    on_chunk: Callable[[str], None] | None = None,
) -> str:
    """OCR multiple images, joining outputs with page markers."""
    parts: list[str] = []
    for path in image_paths:
        name = Path(path).name
        text = ocr_image(
            path,
            host=host,
            model=model,
            max_tokens=max_tokens,
            on_chunk=on_chunk,
        )
        parts.append(f"## {name}\n\n{text}")
    return "\n\n".join(parts)


def ocr_image_with_retry(
    image_path: str,
    *,
    host: str = DEFAULT_HOST,
    model: str = DEFAULT_MODEL,
    max_tokens: int = 0,
    on_chunk: Callable[[str], None] | None = None,
    ocr_fn: Callable[..., str] | None = None,
) -> str:
    """OCR a single page image with math-validation retry.

    If the OCR output has unbalanced math delimiters, retry with
    escalating ``max_tokens`` (2048 → 3072 → 4096). Stops early
    when validation passes. Returns the best-effort (last) result.

    Parameters
    ----------
    ocr_fn:
        Inject a custom OCR function for testing. Must accept
        ``(image_path, host, model, max_tokens, on_chunk)``.
    """
    _ocr = ocr_fn or ocr_image

    result = ""
    for attempt, tokens in enumerate(_RETRY_MAX_TOKENS, 1):
        result = _ocr(
            image_path,
            host=host,
            model=model,
            max_tokens=tokens,
            on_chunk=on_chunk if attempt == 1 else None,
        )

        valid, reason = validate_math(result)
        if valid:
            return result

        print(
            f"[OCR RETRY page={Path(image_path).name} attempt={attempt}/3 tokens={tokens}] "
            f"{reason}",
            file=sys.stderr,
        )

    return result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _encode_data_url(image_path: str) -> str:
    """Read *image_path* and return a base64 data URL."""
    img = Path(image_path)
    ext = img.suffix.lower().lstrip(".")
    mime = "image/jpeg" if ext in ("jpg", "jpeg") else "image/png"
    data = img.read_bytes()
    b64 = base64.b64encode(data).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _stream_ocr(
    data_url: str,
    *,
    host: str,
    model: str,
    max_tokens: int,
    on_chunk: Callable[[str], None] | None,
) -> str:
    """Send *data_url* to the LLM server and stream back the markdown."""
    url = f"{host.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": data_url}},
                ],
            },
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
        timeout=300,
        headers={"Content-Type": "application/json"},
    )

    if response.status_code != 200:
        detail = response.text[:500] if response.text else ""
        raise RuntimeError(
            f"OCR request failed (HTTP {response.status_code}): {detail}"
        )

    accumulated = ""
    for raw_line in response.iter_lines(decode_unicode=True):
        if not raw_line:
            continue
        # iter_lines may return bytes depending on response encoding
        line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
        # SSE lines are "data: <json>" or "data: [DONE]"
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue

        token = _extract_token(data)
        if token:
            accumulated += token
            if on_chunk:
                on_chunk(token)

    return accumulated


def _extract_token(raw: str) -> str:
    """Pull a content token from an SSE data payload."""
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return ""

    delta = _get_nested(payload, "choices", 0, "delta", "content")
    if delta is None:
        return ""

    if isinstance(delta, str):
        return delta
    if isinstance(delta, list):
        return "".join(
            part.get("text", "") if isinstance(part, dict) else ""
            for part in delta
        )
    return ""


def _get_nested(d: dict, *keys):
    """Safely traverse nested dict/list structure."""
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
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="OCR one or more page images via llama-server."
    )
    parser.add_argument("images", nargs="+", help="One or more page image paths.")
    parser.add_argument(
        "--host", default=DEFAULT_HOST, help="llama-server base URL."
    )
    parser.add_argument(
        "--model", default=DEFAULT_MODEL, help="Model alias."
    )
    parser.add_argument(
        "--max-tokens", type=int, default=DEFAULT_MAX_TOKENS,
        help="Maximum tokens to generate.",
    )
    args = parser.parse_args()

    output = ocr_images(
        args.images,
        host=args.host,
        model=args.model,
        max_tokens=args.max_tokens,
    )
    print(output)


if __name__ == "__main__":
    main()
