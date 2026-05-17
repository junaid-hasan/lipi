"""Tests for scripts/pdf_to_images.py — behaviour through public interface."""

from __future__ import annotations

import http.server
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

# Ensure the lipi scripts directory is on sys.path
LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ---------------------------------------------------------------------------
# Test PDFs (relative to the project root, not lipi root)
# ---------------------------------------------------------------------------
PROJECT_ROOT = LIPI_ROOT.parent.parent  # tools/lipi -> tools -> project root
GALLILEO_PDF = PROJECT_ROOT / "tools" / "gallileo_la.pdf"
DELMONTE_PDF = PROJECT_ROOT / "tools" / "delmonte_it.pdf"


def _require_pdftoppm() -> None:
    if shutil.which("pdftoppm") is None:
        pytest.skip("pdftoppm (poppler-utils) not installed")


# ============================================================================
# Tracer bullet: convert a local PDF to per-page PNG images
# ============================================================================

def test_convert_local_pdf_to_pngs(tmp_path: Path) -> None:
    """pdf_to_images converts a local PDF into page_0001.png, page_0002.png, ..."""
    _require_pdftoppm()

    from pdf_to_images import convert_pdf_to_images

    pdf = GALLILEO_PDF
    assert pdf.exists(), f"Test PDF not found: {pdf}"

    out_dir = tmp_path / "output"
    # Only render 3 pages at low DPI for test speed
    images = convert_pdf_to_images(
        str(pdf), str(out_dir), dpi=72, first_page=1, last_page=3
    )

    # Output directory should be named after the PDF stem
    expected_dir = out_dir / pdf.stem
    assert expected_dir.is_dir()
    assert len(images) == 3

    # All output paths should exist and follow page_NNNN.png naming
    for i, img in enumerate(images, start=1):
        assert img.exists()
        assert img.suffix == ".png"
        assert img.name == f"page_{i:04d}.png"


# ---------------------------------------------------------------------------
# CLI integration: --first-page / --last-page
# ---------------------------------------------------------------------------

def test_cli_first_last_page(tmp_path: Path) -> None:
    """--first-page / --last-page select a page range via the CLI."""
    _require_pdftoppm()

    pdf = GALLILEO_PDF
    out_dir = tmp_path / "output"

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "pdf_to_images.py"),
            str(pdf),
            "--output-dir", str(out_dir),
            "--dpi", "72",
            "--first-page", "2",
            "--last-page", "4",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    expected_dir = out_dir / pdf.stem
    images = sorted(expected_dir.glob("page_*.png"))
    assert len(images) == 3
    assert images[0].name == "page_0002.png"
    assert images[-1].name == "page_0004.png"


# ---------------------------------------------------------------------------
# CLI integration: --format jpeg
# ---------------------------------------------------------------------------

def test_cli_format_jpeg(tmp_path: Path) -> None:
    """--format jpeg produces .jpeg files."""
    _require_pdftoppm()

    pdf = GALLILEO_PDF
    out_dir = tmp_path / "output"

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "pdf_to_images.py"),
            str(pdf),
            "--output-dir", str(out_dir),
            "--dpi", "72",
            "--first-page", "1",
            "--last-page", "1",
            "--format", "jpeg",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    expected_dir = out_dir / pdf.stem
    images = sorted(expected_dir.glob("page_*.*"))
    assert len(images) == 1
    assert images[0].suffix == ".jpeg"


# ---------------------------------------------------------------------------
# CLI integration: --pages shorthand
# ---------------------------------------------------------------------------

def test_cli_pages_shorthand(tmp_path: Path) -> None:
    """--pages 1-3 renders exactly 3 pages via the CLI."""
    _require_pdftoppm()

    pdf = GALLILEO_PDF
    out_dir = tmp_path / "output"

    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPTS / "pdf_to_images.py"),
            str(pdf),
            "--output-dir", str(out_dir),
            "--dpi", "72",
            "--pages", "1-3",
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    expected_dir = out_dir / pdf.stem
    images = sorted(expected_dir.glob("page_*.png"))
    assert len(images) == 3
    for i, img in enumerate(images, start=1):
        assert img.name == f"page_{i:04d}.png"


# ---------------------------------------------------------------------------
# URL download
# ---------------------------------------------------------------------------

def test_convert_from_url(tmp_path: Path, monkeypatch) -> None:
    """pdf_to_images downloads a PDF from a URL and converts it."""
    _require_pdftoppm()

    from pdf_to_images import convert_pdf_to_images

    pdf = GALLILEO_PDF

    # Serve the test PDF on a local HTTP server
    server = _serve_file(pdf)
    url = f"http://{server[0]}:{server[1]}/{pdf.name}"

    try:
        out_dir = tmp_path / "output"
        images = convert_pdf_to_images(
            url, str(out_dir), dpi=72, first_page=1, last_page=2
        )
        # The stem is derived from URL path filename
        expected_dir = out_dir / pdf.stem
        assert expected_dir.is_dir()
        assert len(images) == 2
        for i, img in enumerate(images, start=1):
            assert img.exists()
            assert img.name == f"page_{i:04d}.png"
    finally:
        server[2].shutdown()


def _serve_file(filepath: Path) -> tuple[str, int, http.server.HTTPServer]:
    """Serve *filepath* on a random port and return (host, port, server)."""

    class _Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(filepath.parent), **kwargs)

    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return ("127.0.0.1", server.server_port, server)
