#!/usr/bin/env python3
"""Translation pipeline orchestrator — OCR → translate → validate → render."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

import requests

from blank_page_detector import detect_blank
from pdf_to_images import convert_pdf_to_images
from render_bboxes import process_markdown
from render_all_html import render_all
from serve import check_server, start_server, stop_server, wait_for_server
from translate import translate_page_body
from validate_translation import validate_translation


def _default_ocr(image_path: str, **kwargs) -> str:
    from ocr import ocr_image_with_retry
    return ocr_image_with_retry(image_path, **kwargs)


SKILL_ROOT = Path(__file__).resolve().parents[1]
LANGUAGE_CONFIG_PATH = SKILL_ROOT / "prompts" / "languages.json"

_DETECTION_MODEL = "TRANSLATION"
_DETECTION_MAX_TOKENS = 256
_UNSUPPORTED_LANGUAGE_MESSAGE = "Translation unavailable: language not supported."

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

_LANGUAGE_CONFIG: dict | None = None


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


def _stream_detection(prompt: str, *, host: str) -> str:
    url = f"{host.rstrip('/')}/v1/chat/completions"
    payload = {
        "model": _DETECTION_MODEL,
        "messages": [
            {"role": "system", "content": prompt},
            {"role": "user", "content": ""},
        ],
        "stream": True,
        "temperature": 0.0,
        "top_p": 0.9,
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


def _default_detect_language(sample: str, *, host: str, **kwargs) -> str:
    """Auto-detect language from sample text using the translation model.

    Uses the detection prompt from languages.json.  Returns a lowercase
    prompt_name when detection succeeds, or ``"unknown"`` on failure.
    """
    if not sample.strip():
        return "unknown"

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

# Core 12-language fallback subset for detection
_CORE_LANGUAGE_NAMES = [
    "English", "French", "German", "Italian", "Spanish",
    "Russian", "Chinese (Simplified)", "Japanese", "Arabic",
    "Latin", "Ancient Greek", "Greek",
]


def _check_agreement(detects: list[str]) -> tuple[str, str] | None:
    """Check agreement among 3 detection results.

    Returns (language, confidence) where confidence is "high" or "low",
    or None if no agreement (all 3 disagree).
    """
    from collections import Counter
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


# ---------------------------------------------------------------------------
# Translation footer generation (issue 033)
# ---------------------------------------------------------------------------

def _generate_translation_footer(
    source_lang: str,
    target_lang: str,
    verification_status: str,
    detected_output: str | None = None,
) -> str:
    """Generate the translation metadata footer."""
    source_display = source_lang.capitalize() if source_lang != "unknown" else "Unknown"
    target_display = target_lang

    if verification_status == "skipped":
        body = f"**Translation:** Document is in {source_display} — translation skipped"
    elif verification_status == "unknown_source":
        body = f"**Translation:** Could not detect source language — output is {target_display}"
    elif verification_status == "verified":
        body = f"**Translation:** {source_display} → {target_display} — verified ✓"
    elif verification_status == "mismatch":
        detected_display = detected_output.capitalize() if detected_output else "unknown"
        body = f"**Translation:** {source_display} → {target_display} — ⚠ output detected as {detected_display}, review needed"
    elif verification_status == "inconclusive":
        body = f"**Translation:** {source_display} → {target_display} — verification inconclusive"
    else:
        body = f"**Translation:** {source_display} → {target_display}"

    return f"<!-- translation-footer -->\n{body}\n<!-- /translation-footer -->"


def run_translate_pipeline(
    pdf_path: str,
    output_dir: str,
    *,
    pages: str | None = None,
    dpi: int = 150,
    host: str = "http://127.0.0.1:8080",
    max_tokens: int = 2048,
    source_language: str | None = None,
    target_language: str | None = None,
    render_overlay: bool = False,
    ocr_fn: Callable[..., str] | None = None,
    translate_fn: Callable[..., str] | None = None,
    detect_language_fn: Callable[..., str] | None = None,
    render_html: bool = True,
    auto_start_server: bool = True,
) -> dict:
    """Run the full OCR + translation pipeline.

    Parameters
    ----------
    source_language:
        Force source language (skips auto-detection).
    target_language:
        Target language for translation (defaults to config preferred_language or English).
    ocr_fn:
        Custom OCR function for testing.
    translate_fn:
        Custom translate function for testing.
    detect_language_fn:
        Custom language detection function for testing.
    """
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    pdf = Path(pdf_path).resolve()
    stem = pdf.stem

    _ocr = ocr_fn or _default_ocr
    _translate = translate_fn or translate_page_body
    _detect = detect_language_fn or _default_detect_language

    started_server = _maybe_start_server(host, auto_start_server)
    try:
        # 1. Convert PDF to page images
        first_page, last_page = _parse_pages(pages)
        tmp_images = convert_pdf_to_images(
            str(pdf), str(out), dpi=dpi,
            first_page=first_page, last_page=last_page,
        )

        pages_dir = out / "pages"
        pages_dir.mkdir(parents=True, exist_ok=True)
        page_images: list[Path] = []
        for tmp in tmp_images:
            dest = pages_dir / tmp.name
            tmp.rename(dest)
            page_images.append(dest)

        # Clean up stem-named dir
        stem_dir = out / pdf.stem
        if stem_dir.is_dir():
            import shutil
            shutil.rmtree(str(stem_dir), ignore_errors=True)

        assets_dir = out / "assets"

        # 2. OCR each page → raw markdown (skip blank pages)
        raw_parts: list[str] = []
        for img_path in page_images:
            page_name = img_path.name
            page_num = int(page_name.split("_")[-1].split(".")[0]) if "_" in page_name else 0
            raw_parts.append(f"## {page_name}")

            # Blank page detection
            try:
                blank, _ = detect_blank(str(img_path))
            except Exception:
                blank = False

            if blank:
                from shutil import copy
                assets_dir.mkdir(parents=True, exist_ok=True)
                full_name = f"doc-page-p{page_num:03d}-full.png"
                copy(str(img_path), str(assets_dir / full_name))
                text = f"*[Page {page_num} appears blank]*\n\n![image](assets/{full_name})"
                print(f"  Page {page_num}: blank (skipped)", file=sys.stderr)
            else:
                try:
                    text = _ocr(str(img_path), host=host, max_tokens=max_tokens)
                except Exception as exc:
                    text = f"[OCR FAILED: {exc}]"
            raw_parts.append(text)
        raw_md = "\n\n".join(raw_parts)
        (out / f"{stem}.ocr.raw.md").write_text(raw_md, encoding="utf-8")

        # 3. Resolve source and target languages
        resolved_source = source_language.lower() if source_language else "unknown"
        explicit_source = source_language is not None
        if not source_language:
            from language_sampler import sample_pages_for_language_detection_multi

            pages = _split_pages(raw_md)
            samples = sample_pages_for_language_detection_multi(pages)
            detected = _default_detect_language_multi(samples, host=host, detect_fn=_detect)
            # Validate against the known detectable names
            config = _load_language_config()
            detectable_lower = [n.lower() for n in config["detectable_names"]]
            if detected in detectable_lower:
                resolved_source = detected
        else:
            # Cross-check: explicit flag vs auto-detection
            from language_sampler import sample_pages_for_language_detection_multi

            pages = _split_pages(raw_md)
            samples = sample_pages_for_language_detection_multi(pages)
            detected_auto = _default_detect_language_multi(samples, host=host, detect_fn=_detect)
            if detected_auto != "unknown" and detected_auto != resolved_source:
                print(
                    f"Warning: detected language '{detected_auto}' differs from "
                    f"--source-language '{source_language}'. Using '{source_language}'.",
                    file=sys.stderr,
                )

        # Resolve target language
        resolved_target = target_language
        if not resolved_target:
            config = _load_language_config()
            resolved_target = config["preferred_language"]
        if not resolved_target:
            resolved_target = "English"

        # 4. Translate each page
        translated_parts: list[str] = []
        validation_pages: list[dict] = []
        translated_raw: str

        if resolved_source == "unknown":
            for img_path in page_images:
                page_num = int(img_path.stem.split("_")[-1]) if "_" in img_path.stem else 0
                page_name = img_path.name

                translated_parts.append(f"## {page_name}")
                translated_parts.append(_UNSUPPORTED_LANGUAGE_MESSAGE)
                validation_pages.append({
                    "page": page_num if page_num else len(validation_pages) + 1,
                    "status": "failed",
                    "attempts": 0,
                    "warnings": ["language not supported"],
                })
            translated_raw = "\n\n".join(translated_parts)
        elif resolved_source.lower() == resolved_target.lower():
            translated_raw = raw_md
            for img_path in page_images:
                page_num = int(img_path.stem.split("_")[-1]) if "_" in img_path.stem else 0
                validation_pages.append({
                    "page": page_num if page_num else len(validation_pages) + 1,
                    "status": "skipped",
                    "attempts": 0,
                    "warnings": [],
                })
        else:
            for img_path in page_images:
                page_num = int(img_path.stem.split("_")[-1]) if "_" in img_path.stem else 0
                page_name = img_path.name

                # Find the raw OCR body for this page
                page_md = _extract_page_body(raw_md, page_name)

                translated_parts.append(f"## {page_name}")

                status = "ok"
                warnings: list[str] = []
                attempts = 1

                try:
                    translated = _translate(
                        page_md,
                        host=host,
                        max_tokens=max_tokens,
                        source_language=resolved_source,
                        target_language=resolved_target,
                    )
                except Exception as exc:
                    translated = f"[TRANSLATION FAILED: {exc}]"
                    status = "failed"
                    warnings.append(str(exc))
                    attempts = 3

                # Validate (skip noop check when source==target, which is already handled above)
                validation = validate_translation(
                    page_md,
                    translated,
                    check_noop=(resolved_source.lower() != resolved_target.lower()),
                )
                if not validation["valid"]:
                    status = "retried" if attempts < 3 else "failed"
                    warnings.extend(validation["failures"])

                translated_parts.append(translated)
                validation_pages.append({
                    "page": page_num if page_num else len(validation_pages) + 1,
                    "status": status,
                    "attempts": attempts,
                    "warnings": warnings,
                })

            translated_raw = "\n\n".join(translated_parts)

        # 4b. Output verification — run language detection on translated output
        output_verification: dict = {}
        translation_footer = ""
        if resolved_source == "unknown":
            translation_footer = _generate_translation_footer(
                resolved_source, resolved_target, "unknown_source"
            )
            output_verification = {"status": "skipped", "detected": None, "confidence": None}
        elif resolved_source.lower() == resolved_target.lower():
            translation_footer = _generate_translation_footer(
                resolved_source, resolved_target, "skipped"
            )
            output_verification = {"status": "skipped", "detected": None, "confidence": None}
        else:
            # Sample translated output and detect language
            from language_sampler import sample_pages_for_language_detection_multi

            trans_pages = _split_pages(translated_raw)
            trans_samples = sample_pages_for_language_detection_multi(trans_pages)
            if trans_samples:
                try:
                    detected_output = _default_detect_language_multi(
                        trans_samples, host=host, detect_fn=_detect
                    )
                except Exception as exc:
                    print(f"Warning: output verification failed ({exc}).", file=sys.stderr)
                    detected_output = "unknown"
            else:
                detected_output = "unknown"

            if detected_output == "unknown":
                translation_footer = _generate_translation_footer(
                    resolved_source, resolved_target, "inconclusive"
                )
                output_verification = {
                    "status": "inconclusive",
                    "detected": None,
                    "confidence": None,
                }
            elif detected_output.lower() == resolved_target.lower():
                translation_footer = _generate_translation_footer(
                    resolved_source, resolved_target, "verified"
                )
                output_verification = {
                    "status": "verified",
                    "detected": detected_output,
                    "confidence": "high",
                }
            else:
                translation_footer = _generate_translation_footer(
                    resolved_source, resolved_target, "mismatch",
                    detected_output=detected_output,
                )
                output_verification = {
                    "status": "mismatch",
                    "detected": detected_output,
                    "confidence": "low",
                }

        # Append footer to translated raw markdown
        if translation_footer:
            translated_raw = translated_raw.rstrip() + "\n\n" + translation_footer + "\n"

        (out / f"{stem}.translated.raw.md").write_text(translated_raw, encoding="utf-8")

        # 5. Render bboxes for OCR output
        page_image_map = {img.name: str(img) for img in page_images}
        assets_dir = out / "assets"

        ocr_rendered = process_markdown(
            raw_md,
            page_images=page_image_map,
            assets_dir=str(assets_dir),
            prefix="doc-image",
        )
        ocr_md_path = out / f"{stem}.ocr.md"
        ocr_md_path.write_text(ocr_rendered.output_markdown, encoding="utf-8")

        # 6. Render bboxes for translated output
        translated_rendered = process_markdown(
            translated_raw,
            page_images=page_image_map,
            assets_dir=str(assets_dir),
            prefix="doc-image",
        )
        translated_md_path = out / f"{stem}.translated.md"
        translated_md_path.write_text(translated_rendered.output_markdown, encoding="utf-8")

        # 7. Validation report
        ok_count = sum(1 for p in validation_pages if p["status"] == "ok")
        skipped_count = sum(1 for p in validation_pages if p["status"] == "skipped")
        retried_count = sum(1 for p in validation_pages if p["status"] == "retried")
        failed_count = sum(1 for p in validation_pages if p["status"] == "failed")
        report = {
            "language_detected": resolved_source,
            "target_language": resolved_target,
            "output_verification": output_verification,
            "pages": validation_pages,
            "summary": {
                "ok": ok_count,
                "skipped": skipped_count,
                "retried": retried_count,
                "failed": failed_count,
            },
        }
        (out / "validation_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

        html_outputs: list[Path] = []
        if render_html:
            html_outputs = _render_html_safe([str(ocr_md_path), str(translated_md_path)])

        return {
            "output_dir": str(out),
            "language": resolved_source,
            "report": report,
            "ocr_md": str(ocr_md_path),
            "translated_md": str(translated_md_path),
            "html": html_outputs,
        }
    finally:
        if started_server:
            stop_server()


def _is_local_host(host: str) -> bool:
    parsed = urlparse(host if "://" in host else f"http://{host}")
    hostname = parsed.hostname or ""
    return hostname in {"127.0.0.1", "localhost", "::1"}


def _parse_host_port(host: str) -> tuple[str, int]:
    parsed = urlparse(host if "://" in host else f"http://{host}")
    hostname = parsed.hostname or "127.0.0.1"
    port = parsed.port or 8080
    return hostname, port


def _maybe_start_server(host: str, auto_start: bool) -> bool:
    if not auto_start:
        return False
    if check_server(host):
        return False
    if not _is_local_host(host):
        return False

    hostname, port = _parse_host_port(host)
    try:
        start_server(host=hostname, port=port)
    except FileNotFoundError as exc:
        raise RuntimeError(
            "llama-server not found. Build it from llama.cpp or install it, "
            "then retry (see tools/lipi/README.md)."
        ) from exc

    if not wait_for_server(host):
        raise RuntimeError("llama-server did not become ready in time.")

    return True


def _render_html_safe(md_files: list[str]) -> list[Path]:
    try:
        results = render_all(md_files)
    except FileNotFoundError as exc:
        print(f"Warning: HTML renderer not available ({exc}).", file=sys.stderr)
        return []
    except Exception as exc:
        print(f"Warning: HTML rendering failed ({exc}).", file=sys.stderr)
        return []

    outputs: list[Path] = []
    for paths in results.values():
        outputs.extend(paths)
    return outputs


def _parse_pages(pages_spec: str | None) -> tuple[int | None, int | None]:
    if not pages_spec:
        return None, None
    parts = pages_spec.split("-")
    first = int(parts[0]) if parts[0] else None
    last = int(parts[1]) if len(parts) > 1 else first
    return first, last


_PAGE_MARKER_RE = re.compile(r"^## (page_\d+\.png)\s*$", re.MULTILINE)


def _split_pages(markdown: str) -> list[dict]:
    """Split multi-page markdown into page dicts (label, body)."""
    parts = _PAGE_MARKER_RE.split(markdown)
    pages: list[dict] = []

    idx = 1
    while idx + 1 < len(parts):
        marker = parts[idx]
        body = parts[idx + 1]
        pages.append({"label": marker, "body": body.strip()})
        idx += 2

    return pages


def _extract_page_body(markdown: str, page_name: str) -> str:
    """Extract the body for a specific page from multi-page markdown."""
    import re
    pattern = re.compile(rf"^## {re.escape(page_name)}\s*\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
    m = pattern.search(markdown)
    return m.group(1).strip() if m else markdown


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Translation pipeline: OCR → translate → validate → render."
    )
    parser.add_argument("pdf", help="Path to PDF file.")
    parser.add_argument("--output-dir", "-o", default="output", help="Output directory.")
    parser.add_argument("--host", default="http://127.0.0.1:8080", help="llama-server base URL.")
    parser.add_argument("--pages", help="Page range, e.g. '1-5'.")
    parser.add_argument("--source-language", default=None, help="Force source language (skip detection, e.g. 'French', 'fr').")
    parser.add_argument("--target-language", default=None, help="Target language for translation (e.g. 'Chinese', 'ja').")
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--render-overlay", action="store_true")
    parser.add_argument("--no-html", action="store_true", help="Skip HTML rendering.")
    parser.add_argument("--no-auto-start", action="store_true", help="Do not auto-start llama-server.")
    args = parser.parse_args()

    # Normalize language flags
    src = None
    tgt = None
    if args.source_language:
        try:
            src = normalize_language(args.source_language)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
    if args.target_language:
        try:
            tgt = normalize_language(args.target_language)
        except ValueError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

    result = run_translate_pipeline(
        args.pdf,
        args.output_dir,
        pages=args.pages,
        dpi=args.dpi,
        host=args.host,
        max_tokens=args.max_tokens,
        source_language=src,
        target_language=tgt,
        render_overlay=args.render_overlay,
        render_html=not args.no_html,
        auto_start_server=not args.no_auto_start,
    )

    print(f"\nDone. Language detected: {result['language']}")
    print(f"Translation target: {result['report'].get('target_language', 'English')}")
    print(f"Output: {result['output_dir']}/")
    summary = result["report"]["summary"]
    print(f"Pages: {summary.get('ok', 0)} ok, {summary.get('skipped', 0)} skipped, {summary.get('retried', 0)} retried, {summary.get('failed', 0)} failed")
    if result.get("html"):
        print("  HTML    :")
        for path in result["html"]:
            print(f"    - {path}")
    elif args.no_html:
        print("  HTML    : skipped")
    else:
        print("  HTML    : not generated (renderer missing)")


if __name__ == "__main__":
    main()
