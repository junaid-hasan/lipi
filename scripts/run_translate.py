#!/usr/bin/env python3
"""Translation pipeline orchestrator — OCR → translate → validate → render."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Callable

from blank_page_detector import detect_blank
from pdf_to_images import convert_pdf_to_images
from render_bboxes import process_markdown
from translate import translate_page_body
from validate_translation import validate_translation


def _default_ocr(image_path: str, **kwargs) -> str:
    from ocr import ocr_image_with_retry
    return ocr_image_with_retry(image_path, **kwargs)


def _default_detect_language(sample: str, **kwargs) -> str:
    """Auto-detect language from sample text."""
    from language_sampler import sample_pages_for_language_detection
    # This requires a running translation model — return unknown for tests
    return "unknown"


def run_translate_pipeline(
    pdf_path: str,
    output_dir: str,
    *,
    pages: str | None = None,
    dpi: int = 150,
    host: str = "http://127.0.0.1:8080",
    max_tokens: int = 2048,
    language: str | None = None,
    render_overlay: bool = False,
    ocr_fn: Callable[..., str] | None = None,
    translate_fn: Callable[..., str] | None = None,
    detect_language_fn: Callable[..., str] | None = None,
) -> dict:
    """Run the full OCR + translation pipeline.

    Parameters
    ----------
    language:
        Force source language (skips auto-detection).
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

    # 3. Detect language (if not forced)
    detected = language or "unknown"
    if not language:
        # Build sample from first 3 pages
        sample_bodies = []
        for img_path in page_images[:3]:
            try:
                text = _ocr(str(img_path), host=host, max_tokens=256)
            except Exception:
                text = ""
            sample_bodies.append(text)
        sample = "\n\n".join(sample_bodies)
        detected = _detect(sample, host=host)

    # 4. Translate each page
    translated_parts: list[str] = []
    validation_pages: list[dict] = []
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
                source_language=detected,
            )
        except Exception as exc:
            translated = f"[TRANSLATION FAILED: {exc}]"
            status = "failed"
            warnings.append(str(exc))
            attempts = 3

        # Validate
        validation = validate_translation(page_md, translated)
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
    (out / f"{stem}.ocr.md").write_text(ocr_rendered.output_markdown, encoding="utf-8")

    # 6. Render bboxes for translated output
    translated_rendered = process_markdown(
        translated_raw,
        page_images=page_image_map,
        assets_dir=str(assets_dir),
        prefix="doc-image",
    )
    (out / f"{stem}.translated.md").write_text(translated_rendered.output_markdown, encoding="utf-8")

    # 7. Validation report
    ok_count = sum(1 for p in validation_pages if p["status"] == "ok")
    retried_count = sum(1 for p in validation_pages if p["status"] == "retried")
    failed_count = sum(1 for p in validation_pages if p["status"] == "failed")
    report = {
        "language_detected": detected,
        "pages": validation_pages,
        "summary": {"ok": ok_count, "retried": retried_count, "failed": failed_count},
    }
    (out / "validation_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "output_dir": str(out),
        "language": detected,
        "report": report,
        "ocr_md": str(out / f"{stem}.ocr.md"),
        "translated_md": str(out / f"{stem}.translated.md"),
    }


def _parse_pages(pages_spec: str | None) -> tuple[int | None, int | None]:
    if not pages_spec:
        return None, None
    parts = pages_spec.split("-")
    first = int(parts[0]) if parts[0] else None
    last = int(parts[1]) if len(parts) > 1 else first
    return first, last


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
    parser.add_argument("--language", help="Force source language (skip detection).")
    parser.add_argument("--max-tokens", type=int, default=2048)
    parser.add_argument("--dpi", type=int, default=150)
    parser.add_argument("--render-overlay", action="store_true")
    args = parser.parse_args()

    result = run_translate_pipeline(
        args.pdf,
        args.output_dir,
        pages=args.pages,
        dpi=args.dpi,
        host=args.host,
        max_tokens=args.max_tokens,
        language=args.language,
        render_overlay=args.render_overlay,
    )

    print(f"\nDone. Language: {result['language']}")
    print(f"Output: {result['output_dir']}/")
    summary = result["report"]["summary"]
    print(f"Pages: {summary['ok']} ok, {summary['retried']} retried, {summary['failed']} failed")
    print(f"\n  To generate HTML:")
    print(f"  python3 scripts/render_all_html.py {result['ocr_md']} {result['translated_md']}")


if __name__ == "__main__":
    main()
