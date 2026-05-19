#!/usr/bin/env python3
"""Language detection — sampler, config loading, model-based detection, and agreement checking.

Ported from TypeScript: tools/amsart-markdown-viewer/src/languageSampler/
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Protocol

import requests

from utils import _get_nested

# ---------------------------------------------------------------------------
# Paths & constants
# ---------------------------------------------------------------------------

SKILL_ROOT = Path(__file__).resolve().parents[1]
LANGUAGE_CONFIG_PATH = SKILL_ROOT / "prompts" / "languages.json"

_DETECTION_MODEL = "TRANSLATION"
_DETECTION_MAX_TOKENS = 256
_MAX_SAMPLE_CHARS = 1500  # truncate samples to fit within 2048 context with prompt

_FALLBACK_LANGUAGE_ENTRIES = [
    {"prompt_name": "English", "aliases": ["english", "en"], "detectable": True},
    {"prompt_name": "French", "aliases": ["french", "fr"], "detectable": True},
    {"prompt_name": "Spanish", "aliases": ["spanish", "es"], "detectable": True},
    {"prompt_name": "German", "aliases": ["german", "de"], "detectable": True},
    {"prompt_name": "Italian", "aliases": ["italian", "it"], "detectable": True},
    {"prompt_name": "Russian", "aliases": ["russian", "ru"], "detectable": True},
    {"prompt_name": "Arabic", "aliases": ["arabic", "ar"], "detectable": True},
    {"prompt_name": "Japanese", "aliases": ["japanese", "ja"], "detectable": True},
    {"prompt_name": "Chinese (Simplified)", "aliases": ["chinese", "zh"], "detectable": True},
    {"prompt_name": "Latin", "aliases": ["latin", "la"], "detectable": True},
    {"prompt_name": "Ancient Greek", "aliases": ["ancient greek", "grc"], "detectable": True},
    {"prompt_name": "Greek", "aliases": ["greek", "el"], "detectable": True},
]

_FALLBACK_DETECTION_PROMPT = (
    "You are a language detection assistant. Identify the language of the text below.\n"
    "Supported languages: {detectable_languages}.\n"
    "Respond with only the language name, nothing else.\n"
    "---\n{text}\n---"
)

# Core 12-language fallback subset for retry detection
_CORE_LANGUAGE_NAMES = [
    "English", "French", "German", "Italian", "Spanish",
    "Russian", "Chinese (Simplified)", "Japanese", "Arabic",
    "Latin", "Ancient Greek", "Greek",
]

_LANGUAGE_CONFIG: dict | None = None


# ---------------------------------------------------------------------------
# Seeded RNG (LCG — ported from the TS version)
# ---------------------------------------------------------------------------

class SeededRng(Protocol):
    """Protocol for a seeded pseudo-random number generator."""

    def next(self) -> float:
        """Return a float in [0, 1)."""
        ...


class _LcgRng:
    """LCG with constants matching the TypeScript implementation."""

    def __init__(self, seed: int) -> None:
        self._state = seed

    def next(self) -> float:
        self._state = (self._state * 1664525 + 1013904223) & 0x7FFFFFFF
        return self._state / 0x7FFFFFFF


def create_seeded_rng(seed: int) -> SeededRng:
    """Create a deterministic seeded pseudo-random number generator.

    Same seed always produces the same sequence.
    """
    return _LcgRng(seed)


# ---------------------------------------------------------------------------
# Page sampler
# ---------------------------------------------------------------------------

PageSummary = dict  # expected shape: {"body": str}


def _pick_random_int(min_val: int, max_val: int, rng: SeededRng) -> int:
    """Pick a random integer in [min, max] inclusive."""
    return min_val + int(rng.next() * (max_val - min_val + 1))


def sample_pages_for_language_detection(
    pages: list[PageSummary],
    rng: SeededRng | None = None,
) -> str:
    """Pick representative pages for language detection.

    - ≤3 pages: concatenate all bodies.
    - >3 pages: pick one random page from each of three regions:
        Front  — pages 0..3
        Middle — centered at floor(N/2), ±2 pages
        Back   — pages N-4 .. N-1

    Returns bodies joined with ``\\n\\n``.
    """
    if not pages:
        return ""

    if len(pages) <= 3:
        return "\n\n".join(p["body"] for p in pages)

    M = len(pages)
    if rng is None:
        import time
        rng = create_seeded_rng(int(time.time() * 1000))

    # Region boundaries
    first_start = 0
    first_end = min(3, M - 1)

    mid_center = M // 2
    mid_start = max(0, mid_center - 2)
    mid_end = min(M - 1, mid_center + 1)

    last_start = max(0, M - 4)
    last_end = M - 1

    first_idx = _pick_random_int(first_start, first_end, rng)
    mid_idx = _pick_random_int(mid_start, mid_end, rng)
    last_idx = _pick_random_int(last_start, last_end, rng)

    selected = [
        pages[first_idx]["body"],
        pages[mid_idx]["body"],
        pages[last_idx]["body"],
    ]
    return "\n\n".join(selected)


def sample_pages_for_language_detection_multi(
    pages: list[PageSummary],
    rng: SeededRng | None = None,
) -> list[str]:
    """Pick representative pages for language detection as separate samples.

    Returns a list of individual page body strings (not concatenated):
    - Empty list → empty list
    - 1 page → [body] (single-element list)
    - 2-3 pages → list of all bodies
    - >3 pages → [front_body, middle_body, back_body] (3-element list)

    This mirrors the region-picking logic of sample_pages_for_language_detection
    but returns separate samples for multi-sample agreement checking.
    """
    if not pages:
        return []

    if len(pages) <= 3:
        return [p["body"] for p in pages]

    M = len(pages)
    if rng is None:
        import time
        rng = create_seeded_rng(int(time.time() * 1000))

    # Region boundaries (same as single-sample version)
    first_start = 0
    first_end = min(3, M - 1)

    mid_center = M // 2
    mid_start = max(0, mid_center - 2)
    mid_end = min(M - 1, mid_center + 1)

    last_start = max(0, M - 4)
    last_end = M - 1

    first_idx = _pick_random_int(first_start, first_end, rng)
    mid_idx = _pick_random_int(mid_start, mid_end, rng)
    last_idx = _pick_random_int(last_start, last_end, rng)

    return [
        pages[first_idx]["body"],
        pages[mid_idx]["body"],
        pages[last_idx]["body"],
    ]


# ---------------------------------------------------------------------------
# Language config loading
# ---------------------------------------------------------------------------

def _load_language_config() -> dict:
    """Load languages.json, returning a config dict.

    Returns a dict with keys:
      - preferred_language: str (default target)
      - detection_prompt: str (template with {detectable_languages} / {text})
      - languages: list[dict] (each with prompt_name, aliases, detectable)
      - alias_map: dict[str, str] (lowercase alias → prompt_name)
      - detectable_names: list[str] (prompt_names where detectable is True)

    On missing/broken file, falls back to English-only defaults with a warning.
    """
    global _LANGUAGE_CONFIG
    if _LANGUAGE_CONFIG is not None:
        return _LANGUAGE_CONFIG

    if LANGUAGE_CONFIG_PATH.is_file():
        try:
            data = json.loads(LANGUAGE_CONFIG_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                preferred = str(data.get("preferred_language", "English")).strip()
                detection_prompt = str(data.get("detection_prompt", _FALLBACK_DETECTION_PROMPT))
                raw_languages = data.get("languages")
                if not isinstance(raw_languages, list) or len(raw_languages) == 0:
                    raise ValueError("'languages' must be a non-empty array")

                languages: list[dict] = []
                for entry in raw_languages:
                    if not isinstance(entry, dict):
                        continue
                    name = str(entry.get("prompt_name", "")).strip()
                    if not name:
                        continue
                    aliases = [
                        str(a).strip().lower()
                        for a in entry.get("aliases", [])
                        if isinstance(a, str) and a.strip()
                    ]
                    detectable = bool(entry.get("detectable", True))
                    languages.append({
                        "prompt_name": name,
                        "aliases": aliases,
                        "detectable": detectable,
                    })

                if not languages:
                    raise ValueError("no valid language entries")

                # Normalize preferred_language through the alias map
                alias_map: dict[str, str] = {}
                for lang in languages:
                    name_lower = lang["prompt_name"].lower()
                    alias_map[name_lower] = lang["prompt_name"]
                    for alias in lang["aliases"]:
                        alias_map[alias] = lang["prompt_name"]

                preferred_language = alias_map.get(preferred.lower(), "English")
                detectable_names = [
                    lang["prompt_name"] for lang in languages if lang["detectable"]
                ]

                config = {
                    "preferred_language": preferred_language,
                    "detection_prompt": detection_prompt,
                    "languages": languages,
                    "alias_map": alias_map,
                    "detectable_names": detectable_names,
                }
                _LANGUAGE_CONFIG = config
                return config

        except Exception as exc:
            print(
                f"Warning: failed to load language config from {LANGUAGE_CONFIG_PATH} ({exc}); "
                f"using English-only defaults.",
                file=sys.stderr,
            )
    else:
        print(
            f"Warning: {LANGUAGE_CONFIG_PATH} not found; using English-only defaults.",
            file=sys.stderr,
        )

    # Fallback
    languages = list(_FALLBACK_LANGUAGE_ENTRIES)
    alias_map: dict[str, str] = {}
    for lang in languages:
        name_lower = lang["prompt_name"].lower()
        alias_map[name_lower] = lang["prompt_name"]
        for alias in lang["aliases"]:
            alias_map[alias] = lang["prompt_name"]

    config = {
        "preferred_language": "English",
        "detection_prompt": _FALLBACK_DETECTION_PROMPT,
        "languages": languages,
        "alias_map": alias_map,
        "detectable_names": [lang["prompt_name"] for lang in languages if lang["detectable"]],
    }
    _LANGUAGE_CONFIG = config
    return config


def normalize_language(name: str) -> str:
    """Normalize a language input to its canonical prompt_name.

    Accepts any case and resolves through the alias map from languages.json.

    Raises ValueError if the name is not recognised, with a message listing
    valid languages.
    """
    config = _load_language_config()
    alias_map: dict[str, str] = config["alias_map"]

    key = name.lower().strip()
    resolved = alias_map.get(key)
    if resolved is not None:
        return resolved

    valid = sorted(set(alias_map.values()))
    raise ValueError(
        f"Unknown language '{name}'. Valid languages: {', '.join(valid)}"
    )


# ---------------------------------------------------------------------------
# Detection prompt building
# ---------------------------------------------------------------------------

def _build_detection_prompt(detectable_only: bool = True) -> str:
    """Build the detection prompt with filled-in {detectable_languages} list."""
    config = _load_language_config()
    template: str = config["detection_prompt"]
    detectable_names: list[str] = config["detectable_names"]

    if detectable_only:
        names = detectable_names
    else:
        names = [lang["prompt_name"] for lang in config["languages"]]

    language_list = ", ".join(names)
    return template.replace("{detectable_languages}", language_list)


def _inject_detection_sample(prompt_template: str, sample: str) -> str:
    """Inject a text sample into the detection prompt template."""
    if "{text}" in prompt_template:
        return prompt_template.replace("{text}", sample)
    return f"{prompt_template.strip()}\n\n---\n{sample}\n---"


# ---------------------------------------------------------------------------
# SSE streaming detection client
# ---------------------------------------------------------------------------

def _stream_detection(prompt: str, *, host: str) -> str:
    """Send a language detection request and stream back the result."""
    url = f"{host.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": _DETECTION_MODEL,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": ""},
        ],
        "stream": True,
        "temperature": 0.0,
        "top_k": 20,
        "top_p": 0.95,
        "presence_penalty": 1.0,
        "max_tokens": _DETECTION_MAX_TOKENS,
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
        raise RuntimeError(
            f"Language detection request failed (HTTP {response.status_code}): {detail}"
        )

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

    return accumulated.strip()


# ---------------------------------------------------------------------------
# Single-sample detection
# ---------------------------------------------------------------------------

def _default_detect_language(sample: str, *, host: str, **kwargs) -> str:
    """Auto-detect language from sample text using the translation model.

    Uses the detection prompt from languages.json.  Returns a lowercase
    prompt_name when detection succeeds, or ``"unknown"`` on failure.
    """
    if not sample.strip():
        return "unknown"

    # Truncate sample to avoid exceeding context window (2048 tokens)
    if len(sample) > _MAX_SAMPLE_CHARS:
        sample = sample[:_MAX_SAMPLE_CHARS]

    config = _load_language_config()
    detectable_names: list[str] = config["detectable_names"]

    prompt_template = _build_detection_prompt(detectable_only=True)
    prompt = _inject_detection_sample(prompt_template, sample)

    try:
        result = _stream_detection(prompt, host=host)
    except Exception as exc:
        print(f"Warning: language detection failed ({exc}).", file=sys.stderr)
        return "unknown"

    cleaned = result.strip()
    # Attempt lookup through alias map (case-insensitive)
    alias_map: dict[str, str] = config["alias_map"]
    resolved = alias_map.get(cleaned.lower(), None)
    if resolved is not None and resolved in detectable_names:
        return resolved.lower()

    # Fallback: substring match against known detectable names
    cleaned_lower = cleaned.lower()
    for name in detectable_names:
        if name.lower() in cleaned_lower:
            return name.lower()

    return "unknown"


# ---------------------------------------------------------------------------
# Multi-sample detection with agreement check (issue 031)
# ---------------------------------------------------------------------------

def _check_agreement(detects: list[str]) -> tuple[str, str] | None:
    """Check agreement among 3 detection results.

    Returns (language, confidence) where confidence is "high" or "low",
    or None if no agreement (all 3 disagree).
    """
    counts = Counter(detects)
    most_common = counts.most_common(1)[0]
    if most_common[1] == 3:
        return most_common[0], "high"
    elif most_common[1] == 2:
        return most_common[0], "low"
    return None


def _build_core_detection_prompt() -> str:
    """Build a detection prompt restricted to the core 12-language subset."""
    config = _load_language_config()
    template: str = config["detection_prompt"]
    language_list = ", ".join(_CORE_LANGUAGE_NAMES)
    return template.replace("{detectable_languages}", language_list)


def _default_detect_language_multi(
    samples: list[str],
    *,
    host: str,
    detect_fn: Callable[..., str] | None = None,
    **kwargs,
) -> str:
    """Run multi-sample language detection with agreement check.

    - For multi-page (3 samples): runs detection once per sample.
    - For single-page (1 sample): runs detection 3 times on the same body.
    - If all 3 agree → high confidence, use that language.
    - If 2/3 agree → majority wins, low confidence.
    - If 0/3 agree → retry with core 12-language subset.
    - If core retry also 0/3 → fallback to "unknown".

    *detect_fn* allows injecting a mock for testing.

    Returns a lowercase language name or "unknown".
    """
    _detect_one = detect_fn or (lambda s, **kw: _default_detect_language(s, host=host))

    if not samples:
        return "unknown"

    config = _load_language_config()
    detectable_lower = [n.lower() for n in config["detectable_names"]]

    # Run initial detection pass
    if len(samples) == 1:
        detects = [_detect_one(samples[0], host=host) for _ in range(3)]
    else:
        detects = [_detect_one(s, host=host) for s in samples]

    # Check agreement on full set
    result = _check_agreement(detects)
    if result is not None:
        lang, _confidence = result
        if lang in detectable_lower:
            return lang

    # All 3 disagree — retry with core 12-language subset
    core_prompt_template = _build_core_detection_prompt()

    def _detect_core(sample: str) -> str:
        # If mock is injected, use it for core detection too
        if detect_fn is not None:
            return detect_fn(sample, host=host)
        prompt = _inject_detection_sample(core_prompt_template, sample)
        try:
            raw = _stream_detection(prompt, host=host)
        except Exception as exc:
            print(f"Warning: core detection failed ({exc}).", file=sys.stderr)
            return "unknown"
        cleaned = raw.strip()
        alias_map: dict[str, str] = config["alias_map"]
        resolved = alias_map.get(cleaned.lower())
        if resolved is not None and resolved in _CORE_LANGUAGE_NAMES:
            return resolved.lower()
        cleaned_lower = cleaned.lower()
        for name in _CORE_LANGUAGE_NAMES:
            if name.lower() in cleaned_lower:
                return name.lower()
        return "unknown"

    if len(samples) == 1:
        core_detects = [_detect_core(samples[0]) for _ in range(3)]
    else:
        core_detects = [_detect_core(samples[i % len(samples)]) for i in range(3)]

    core_result = _check_agreement(core_detects)
    if core_result is not None:
        lang, _confidence = core_result
        if lang in detectable_lower:
            return lang

    return "unknown"
