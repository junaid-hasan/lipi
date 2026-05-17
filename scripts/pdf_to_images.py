#!/usr/bin/env python3
"""Convert a PDF file or PDF URL to per-page PNG images via pdftoppm."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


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

    return _render_pages(pdf, out_sub, fst, lst, dpi=dpi, fmt=fmt)


# ---------------------------------------------------------------------------
# internal helpers
# ---------------------------------------------------------------------------

# pdftoppm uses different extensions than the format flag name.
_PDFTOPPM_EXT = {"png": "png", "jpeg": "jpg"}


def _render_pages(
    pdf: Path,
    out_dir: Path,
    first_page: int,
    last_page: int,
    *,
    dpi: int,
    fmt: str,
) -> list[Path]:
    """Render a range of pages from *pdf* using a single pdftoppm call.

    pdftoppm produces ``<root>-<NN>.<ext>`` files (zero-padded to match
    total page-count width).  We rename them to ``page_NNNN.<ext>`` for a
    consistent, sortable convention.
    """
    ext = _PDFTOPPM_EXT.get(fmt, fmt)
    prefix = out_dir / "_tmp_page"
    cmd = [
        "pdftoppm",
        f"-{fmt}",
        "-r",
        str(dpi),
        "-f",
        str(first_page),
        "-l",
        str(last_page),
        str(pdf),
        str(prefix),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)

    # pdftoppm names use zero-padded numbers matching total page count width.
    # Rather than guess the width, glob for the files and sort naturally.
    tmp_files = sorted(
        out_dir.glob(f"_tmp_page-*.{ext}"),
        key=lambda p: _extract_page_number(p.name),
    )

    images: list[Path] = []
    for idx, tmp_file in enumerate(tmp_files):
        page_num = first_page + idx
        final = out_dir / f"page_{page_num:04d}.{fmt}"
        tmp_file.rename(final)
        images.append(final)

    return images


def _extract_page_number(filename: str) -> int:
    """Pull the page number from a pdftoppm filename like '_tmp_page-01.png'."""
    # filename is e.g. "_tmp_page-01.png" or "_tmp_page-001.png"
    stem = Path(filename).stem  # _tmp_page-01
    parts = stem.rsplit("-", 1)
    if len(parts) == 2:
        return int(parts[1])
    return 0


def _get_page_count(pdf_path: Path) -> int:
    """Return the number of pages in *pdf_path* via pdfinfo."""
    pdfinfo = shutil.which("pdfinfo")
    if not pdfinfo:
        # Fallback: try to render pages until pdftoppm fails (slow but works)
        return _count_pages_by_trial(pdf_path)

    result = subprocess.run(
        [pdfinfo, str(pdf_path)], capture_output=True, text=True
    )
    for line in result.stdout.splitlines():
        if line.startswith("Pages:"):
            return int(line.split(":")[1].strip())
    return 0


def _count_pages_by_trial(pdf_path: Path) -> int:
    """Count pages by attempting to render each one until failure."""
    n = 1
    while True:
        result = subprocess.run(
            [
                "pdftoppm",
                "-png",
                "-r", "1",
                "-f", str(n),
                "-l", str(n),
                "-singlefile",
                str(pdf_path),
                "/dev/null",
            ],
            capture_output=True,
        )
        if result.returncode != 0:
            return n - 1
        n += 1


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
