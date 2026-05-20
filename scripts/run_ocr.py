#!/usr/bin/env python3
"""OCR pipeline orchestrator — PDF → images → OCR → bbox rendering → HTML."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

# Import sibling scripts
from blank_page_detector import detect_blank
from pdf_to_images import convert_pdf_to_images
from render_bboxes import process_markdown
from render_all_html import render_all
from serve import check_server, start_server, stop_server, wait_for_server, check_model_ready


def _default_ocr(image_path: str, **kwargs) -> str:
    """Default OCR implementation using ocr.py with math retry."""
    from ocr import ocr_image_with_retry
    return ocr_image_with_retry(image_path, **kwargs)


def run_ocr_pipeline(
    pdf_path: str,
    output_dir: str,
    *,
    pages: str | None = None,
    dpi: int = 200,
    host: str = "http://127.0.0.1:8080",
    max_tokens: int = 1024,
    render_overlay: bool = False,
    ocr_fn: Callable[..., str] | None = None,
    render_html: bool = True,
    auto_start_server: bool = True,
) -> dict:
    """Run the full OCR pipeline on *pdf_path*.

    Parameters
    ----------
    ocr_fn:
        Inject a custom OCR function for testing.  Signature:
        ``(image_path: str, host=str, model=str, max_tokens=int) -> str``

    Returns:
        ``{"raw_md": Path, "rendered_md": Path, "pages": [Path], "html": [Path]}``
    """
    out = Path(output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    pdf = Path(pdf_path).resolve()
    stem = pdf.stem

    _ocr = ocr_fn or _default_ocr
    assets_dir = out / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    started_server = _maybe_start_server(host, auto_start_server)
    try:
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
            shutil.rmtree(str(stem_dir), ignore_errors=True)

        # 2. OCR each page sequentially (skip blank pages)
        raw_md_parts: list[str] = []
        for img_path in page_images:
            page_name = img_path.name
            page_num = _extract_page_num(page_name)
            raw_md_parts.append(f"## {page_name}\n")

            # Check for blank pages before OCR
            try:
                blank, _ = detect_blank(str(img_path))
            except Exception:
                blank = False

            if blank:
                # Copy full page image to assets for inline rendering
                full_name = f"doc-page-p{page_num:03d}-full.png"
                shutil.copy(str(img_path), str(assets_dir / full_name))
                text = f"*[Page {page_num} appears blank]*\n\n![image](assets/{full_name})"
                print(f"  Page {page_num}: blank (skipped)", file=sys.stderr)
            else:
                try:
                    text = _ocr(
                        str(img_path),
                        host=host,
                        max_tokens=max_tokens,
                    )
                except Exception as exc:
                    text = f"[OCR FAILED: {exc}]"
                    print(f"  Page {page_num}: OCR FAILED ({exc})", file=sys.stderr)
            raw_md_parts.append(text)

        raw_md = "\n\n".join(raw_md_parts)
        raw_md_path = out / f"{stem}.ocr.raw.md"
        raw_md_path.write_text(raw_md, encoding="utf-8")

        # 3. Render bboxes: crop images, replace placeholders
        page_image_map = {img.name: str(img) for img in page_images}
        rendered = process_markdown(
            raw_md,
            page_images=page_image_map,
            assets_dir=str(assets_dir),
            prefix="doc-image",
        )
        rendered_md_path = out / f"{stem}.ocr.md"
        rendered_md_path.write_text(rendered.output_markdown, encoding="utf-8")

        html_outputs: list[Path] = []
        if render_html:
            html_outputs = _render_html_safe([str(rendered_md_path)])

        return {
            "raw_md": raw_md_path,
            "rendered_md": rendered_md_path,
            "pages": page_images,
            "html": html_outputs,
        }
    finally:
        if started_server:
            stop_server()


def _extract_page_num(name: str) -> int:
    """Extract page number from filename like page_0001.png."""
    try:
        return int(name.split("_")[-1].split(".")[0])
    except (ValueError, IndexError):
        return 0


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
        if not check_model_ready("OCR_BBOX_4_8", host=host, timeout=10):
            print("Warning: OCR model not responding. Restarting server...",
                  file=sys.stderr)
            stop_server()
            import time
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

    # After starting fresh, wait for OCR model to be ready
    if not _wait_for_model(host, "OCR_BBOX_4_8"):
        raise RuntimeError(
            "OCR model did not become ready. Check server logs at "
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
    parser.add_argument("--max-tokens", type=int, default=1024, help="Max tokens per OCR call.")
    parser.add_argument("--dpi", type=int, default=200, help="DPI for PDF rendering.")
    parser.add_argument("--render-overlay", action="store_true", help="Generate overlay images.")
    parser.add_argument("--no-html", action="store_true", help="Skip HTML rendering.")
    parser.add_argument("--no-auto-start", action="store_true", help="Do not auto-start llama-server.")
    args = parser.parse_args()

    result = run_ocr_pipeline(
        args.pdf,
        args.output_dir,
        pages=args.pages,
        dpi=args.dpi,
        host=args.host,
        max_tokens=args.max_tokens,
        render_overlay=args.render_overlay,
        render_html=not args.no_html,
        auto_start_server=not args.no_auto_start,
    )

    print(f"\nDone. Output written to {args.output_dir}/")
    print(f"  Raw OCR : {result['raw_md']}")
    print(f"  Rendered: {result['rendered_md']}")
    print(f"  Pages   : {len(result['pages'])}")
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
