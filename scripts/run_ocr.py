#!/usr/bin/env python3
"""OCR pipeline orchestrator — PDF → images → OCR → bbox rendering → HTML."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Callable

# Import sibling scripts
from pdf_to_images import convert_pdf_to_images
from render_bboxes import process_markdown


def _default_ocr(image_path: str, **kwargs) -> str:
    """Default OCR implementation using ocr.py."""
    from ocr import ocr_image
    return ocr_image(image_path, **kwargs)


def run_ocr_pipeline(
    pdf_path: str,
    output_dir: str,
    *,
    pages: str | None = None,
    dpi: int = 200,
    host: str = "http://127.0.0.1:8080",
    max_tokens: int = 1536,
    render_overlay: bool = False,
    ocr_fn: Callable[..., str] | None = None,
) -> dict:
    """Run the full OCR pipeline on *pdf_path*.

    Parameters
    ----------
    ocr_fn:
        Inject a custom OCR function for testing.  Signature:
        ``(image_path: str, host=str, model=str, max_tokens=int) -> str``

    Returns:
        ``{"raw_md": Path, "rendered_md": Path, "html": Path, "pages": [Path]}``
    """
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    pdf = Path(pdf_path).resolve()
    stem = pdf.stem

    _ocr = ocr_fn or _default_ocr

    # 1. Convert PDF to page images
    first_page, last_page = _parse_pages(pages)

    # pdf_to_images puts images in {out}/{stem}/ — we move them to pages/
    tmp_images = convert_pdf_to_images(
        str(pdf),
        str(out),
        dpi=dpi,
        first_page=first_page,
        last_page=last_page,
    )

    pages_dir = out / "pages"
    pages_dir.mkdir(parents=True, exist_ok=True)
    page_images: list[Path] = []
    for tmp in tmp_images:
        dest = pages_dir / tmp.name
        tmp.rename(dest)
        page_images.append(dest)

    # Clean up the stem-named temp dir
    stem_dir = out / pdf.stem
    if stem_dir.is_dir():
        import shutil
        shutil.rmtree(str(stem_dir), ignore_errors=True)

    # 2. OCR each page sequentially
    raw_md_parts: list[str] = []
    for img_path in page_images:
        page_name = img_path.name
        raw_md_parts.append(f"## {page_name}\n")
        try:
            text = _ocr(
                str(img_path),
                host=host,
                max_tokens=max_tokens,
            )
        except Exception as exc:
            text = f"[OCR FAILED: {exc}]"
        raw_md_parts.append(text)

    raw_md = "\n\n".join(raw_md_parts)
    raw_md_path = out / f"{stem}.ocr.raw.md"
    raw_md_path.write_text(raw_md, encoding="utf-8")

    # 3. Render bboxes: crop images, replace placeholders
    page_image_map = {img.name: str(img) for img in page_images}
    assets_dir = out / "assets"
    rendered = process_markdown(
        raw_md,
        page_images=page_image_map,
        assets_dir=str(assets_dir),
        prefix="doc-image",
    )
    rendered_md_path = out / f"{stem}.ocr.md"
    rendered_md_path.write_text(rendered.output_markdown, encoding="utf-8")

    # 4. Generate HTML stubs
    html_body = _build_html_stub(stem, rendered.output_markdown)
    html_path = out / f"{stem}.ocr.html"
    html_path.write_text(html_body, encoding="utf-8")

    return {
        "raw_md": raw_md_path,
        "rendered_md": rendered_md_path,
        "html": html_path,
        "pages": page_images,
    }


def _parse_pages(pages_spec: str | None) -> tuple[int | None, int | None]:
    if not pages_spec:
        return None, None
    parts = pages_spec.split("-")
    first = int(parts[0]) if parts[0] else None
    last = int(parts[1]) if len(parts) > 1 else first
    return first, last


def _build_html_stub(stem: str, markdown: str) -> str:
    """Build a standalone HTML stub embedding the rendered markdown."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{stem} — OCR Output</title>
<style>
  body {{ font-family: system-ui, sans-serif; max-width: 48rem; margin: 2rem auto; padding: 0 1rem; line-height: 1.5; }}
  pre {{ background: #f4f4f4; padding: 1rem; overflow-x: auto; border-radius: 4px; }}
</style>
</head>
<body>
<h1>{stem}</h1>
<pre>{_escape_html(markdown)}</pre>
</body>
</html>"""


def _escape_html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ---------------------------------------------------------------------------
# CLI with Rich progress
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="OCR pipeline: PDF → page images → OCR → rendered markdown → HTML."
    )
    parser.add_argument("pdf", help="Path to PDF file.")
    parser.add_argument("--output-dir", "-o", default="output", help="Output directory.")
    parser.add_argument("--host", default="http://127.0.0.1:8080", help="llama-server base URL.")
    parser.add_argument("--pages", help="Page range, e.g. '1-5' or '3'.")
    parser.add_argument("--max-tokens", type=int, default=1536, help="Max tokens per OCR call.")
    parser.add_argument("--dpi", type=int, default=200, help="DPI for PDF rendering.")
    parser.add_argument("--render-overlay", action="store_true", help="Generate overlay images.")
    args = parser.parse_args()

    result = run_ocr_pipeline(
        args.pdf,
        args.output_dir,
        pages=args.pages,
        dpi=args.dpi,
        host=args.host,
        max_tokens=args.max_tokens,
        render_overlay=args.render_overlay,
    )

    print(f"\nDone. Output written to {args.output_dir}/")
    print(f"  Raw OCR : {result['raw_md']}")
    print(f"  Rendered: {result['rendered_md']}")
    print(f"  HTML    : {result['html']}")


if __name__ == "__main__":
    main()
