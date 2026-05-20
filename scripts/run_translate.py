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
from serve import check_server, start_server, stop_server, wait_for_server, check_model_ready
from language_sampler import (
    _build_core_detection_prompt,
    _build_detection_prompt,
    _check_agreement,
    _CORE_LANGUAGE_NAMES,
    _default_detect_language,
    _default_detect_language_multi,
    _inject_detection_sample,
    _load_language_config,
    _LANGUAGE_CONFIG,
    _stream_detection,
    normalize_language,
    sample_pages_for_language_detection_multi,
)
from translate import translate_page_body
from validate_translation import validate_translation


def _default_ocr(image_path: str, **kwargs) -> str:
    from ocr import ocr_image_with_retry
    return ocr_image_with_retry(image_path, **kwargs)


_UNSUPPORTED_LANGUAGE_MESSAGE = "Translation unavailable: language not supported."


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
    dpi: int = 200,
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
        ocr_failed_pages: set[str] = set()  # page_name of failed OCR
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
                    ocr_failed_pages.add(page_name)
                    print(f"  Page {page_num}: OCR FAILED ({exc})", file=sys.stderr)
            raw_parts.append(text)
        raw_md = "\n\n".join(raw_parts)
        (out / f"{stem}.ocr.raw.md").write_text(raw_md, encoding="utf-8")

        # 3. Resolve source and target languages
        resolved_source = source_language.lower() if source_language else "unknown"
        explicit_source = source_language is not None
        if not source_language:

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
                page_name = img_path.name

                if page_name in ocr_failed_pages:
                    validation_pages.append({
                        "page": page_num if page_num else len(validation_pages) + 1,
                        "status": "failed",
                        "attempts": 0,
                        "warnings": ["OCR failed — page skipped"],
                    })
                else:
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

                # OCR failures must not be passed to the translation model.
                # They contain error strings, not translatable text, and will
                # cause structural validation to pass on garbage.
                if page_md.startswith("[OCR FAILED:") or page_name in ocr_failed_pages:
                    translated_parts.append("*[OCR failed — page skipped]*")
                    validation_pages.append({
                        "page": page_num if page_num else len(validation_pages) + 1,
                        "status": "failed",
                        "attempts": 0,
                        "warnings": ["OCR failed — page skipped"],
                    })
                    continue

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
        # Server is reachable — but model backends may have crashed.
        # Quick pre-flight check to avoid burning minutes on 500 errors.
        if not check_model_ready("TRANSLATION", host=host, timeout=10):
            print("Warning: TRANSLATION model not responding. Restarting server...",
                  file=sys.stderr)
            stop_server()
            time.sleep(2)
        else:
            return False  # Server healthy, don't touch it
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

    # After starting fresh, wait for model to be ready
    if not _wait_for_model(host, "TRANSLATION"):
        raise RuntimeError(
            "TRANSLATION model did not become ready. Check server logs at "
            f"{SKILL_ROOT / 'models' / 'llama-server.log'}."
        )

    return True


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

import time  # noqa: E402

SKILL_ROOT = Path(__file__).resolve().parents[1]


def _wait_for_model(host: str, model: str, timeout_s: int = 120) -> bool:
    """Poll *host* until *model* responds to an inference request."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if check_model_ready(model, host=host, timeout=10):
            return True
        time.sleep(2)
    return False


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
    parser.add_argument("--dpi", type=int, default=200)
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
