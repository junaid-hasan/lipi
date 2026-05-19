#!/usr/bin/env python3
"""Convert a PDF file or PDF URL to per-page PNG images via pypdfium2."""

from __future__ import annotations

import concurrent.futures
import math
import os
import threading
from pathlib import Path

import pypdfium2 as pdfium


def convert_pdf_to_images(
    pdf_input: str,
    output_dir: str,
    *,
    dpi: int = 200,
    fmt: str = "png",
    first_page: int | None = None,
    last_page: int | None = None,
) -> list[Path]:
    """Convert *pdf_input* (file path or URL) to per-page images.

    Images are written to ``output_dir/<pdf-stem>/page_NNNN.<fmt>``.
    Returns a sorted list of output image paths.
    """
    pdf = _resolve_pdf(pdf_input)
    out_root = Path(output_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)

    page_count = _get_page_count(pdf)
    if page_count == 0:
        return []

    fst = max(1, first_page or 1)
    lst = min(page_count, last_page or page_count)

    out_sub = out_root / pdf.stem
    out_sub.mkdir(parents=True, exist_ok=True)

    num_cpus = os.cpu_count() or 1
    num_workers = max(1, math.floor(num_cpus * _PARALLEL_CPU_FRACTION))
    if num_workers > 1 and (lst - fst + 1) > 1:
        return _render_pages_parallel(
            pdf, out_sub, fst, lst, dpi=dpi, fmt=fmt, num_workers=num_workers
        )
    return _render_pages(pdf, out_sub, fst, lst, dpi=dpi, fmt=fmt)


# ---------------------------------------------------------------------------
# internal helpers
# ---------------------------------------------------------------------------

# Use 75% of available cores for parallel rendering.
_PARALLEL_CPU_FRACTION = 0.75


def _render_pages(
    pdf: Path,
    out_dir: Path,
    first_page: int,
    last_page: int,
    *,
    dpi: int,
    fmt: str,
) -> list[Path]:
    """Render a range of pages sequentially using pypdfium2.

    Each page is rendered directly to its final filename — no temp files,
    no renames needed.
    """
    scale = dpi / 72.0
    doc = pdfium.PdfDocument(str(pdf))

    images: list[Path] = []
    for page_num in range(first_page, last_page + 1):
        page = doc[page_num - 1]  # pypdfium2 is 0-indexed
        bitmap = page.render(scale=scale)
        pil_image = bitmap.to_pil()

        final = out_dir / f"page_{page_num:04d}.{fmt}"
        if fmt in ("jpeg", "jpg"):
            pil_image.save(str(final), format="JPEG")
        else:
            pil_image.save(str(final), format="PNG")
        images.append(final)

    doc.close()
    return images


def _render_pages_parallel(
    pdf: Path,
    out_dir: Path,
    first_page: int,
    last_page: int,
    *,
    dpi: int,
    fmt: str,
    num_workers: int,
    timeout: int = 600,
) -> list[Path]:
    """Render a range of pages using ThreadPoolExecutor with pypdfium2.

    PDF rendering is serialised behind a lock (pypdfium2's underlying
    PDFium library is not fully thread-safe for concurrent access to
    the same file).  Image encoding and I/O run in parallel.

    Returns sorted list of output image paths.
    """
    scale = dpi / 72.0
    pdf_lock = threading.Lock()

    def render_page(page_num: int) -> Path:
        with pdf_lock:
            doc = pdfium.PdfDocument(str(pdf))
            page = doc[page_num - 1]  # 0-indexed
            bitmap = page.render(scale=scale)
            pil_image = bitmap.to_pil()
            doc.close()

        # Image encoding and I/O happen outside the lock —
        # this is the CPU-bound portion we want to parallelise.
        final = out_dir / f"page_{page_num:04d}.{fmt}"
        if fmt in ("jpeg", "jpg"):
            pil_image.save(str(final), format="JPEG")
        else:
            pil_image.save(str(final), format="PNG")
        return final

    images: list[Path] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=num_workers) as executor:
        future_to_page = {
            executor.submit(render_page, page_num): page_num
            for page_num in range(first_page, last_page + 1)
        }
        for future in concurrent.futures.as_completed(future_to_page):
            try:
                result = future.result(timeout=timeout)
                images.append(result)
            except concurrent.futures.TimeoutError:
                page_num = future_to_page[future]
                raise TimeoutError(
                    f"Rendering page {page_num} timed out after {timeout}s"
                )

    images.sort(key=lambda p: p.name)
    return images


def _get_page_count(pdf_path: Path) -> int:
    """Return the number of pages in *pdf_path* via pypdfium2."""
    doc = pdfium.PdfDocument(str(pdf_path))
    count = len(doc)
    doc.close()
    return count


def _resolve_pdf(pdf_input: str) -> Path:
    """Return a local Path for *pdf_input*, downloading if it is a URL."""
    if pdf_input.startswith(("http://", "https://")):
        return _download_pdf(pdf_input)
    return Path(pdf_input).resolve()


def _download_pdf(url: str) -> Path:
    """Download *url* to a temporary file and return its Path."""
    import tempfile
    import urllib.parse
    import urllib.request

    # Derive a safe stem from the URL
    parsed = urllib.parse.urlparse(url)
    name = Path(parsed.path).stem or "downloaded"
    safe_name = _sanitize_filename(name)

    tmp = Path(tempfile.mkdtemp(prefix="lipi_pdf_"))
    dest = tmp / f"{safe_name}.pdf"

    urllib.request.urlretrieve(url, str(dest))
    return dest


def _sanitize_filename(name: str) -> str:
    """Replace characters unsafe for filenames with underscores."""
    unsafe = set(r'<>:"/\|?*')
    return "".join(c if c not in unsafe else "_" for c in name).strip()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Convert a PDF (file or URL) to per-page images."
    )
    parser.add_argument("pdf", help="Path to a PDF file or a PDF URL.")
    parser.add_argument(
        "--output-dir", "-o", default="output", help="Output root directory."
    )
    parser.add_argument("--dpi", type=int, default=200, help="DPI for rendering.")
    parser.add_argument(
        "--format", default="png", choices=["png", "jpeg"], help="Image format."
    )
    parser.add_argument(
        "--first-page", "-f", type=int, help="First page to render (1-based)."
    )
    parser.add_argument(
        "--last-page", "-l", type=int, help="Last page to render (1-based, inclusive)."
    )
    parser.add_argument(
        "--pages",
        help="Shorthand for --first-page/--last-page, e.g. '1-3' or '5'.",
    )
    args = parser.parse_args()

    first = args.first_page
    last = args.last_page

    if args.pages:
        parts = args.pages.split("-")
        first = int(parts[0])
        last = int(parts[1]) if len(parts) > 1 else first

    images = convert_pdf_to_images(
        args.pdf,
        args.output_dir,
        dpi=args.dpi,
        fmt=args.format,
        first_page=first,
        last_page=last,
    )
    for img in images:
        print(img)


if __name__ == "__main__":
    main()
