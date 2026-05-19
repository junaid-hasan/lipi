"""Tests for scripts/pdf_to_images.py — behaviour through public interface."""

from __future__ import annotations

import concurrent.futures
import http.server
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
# Test PDFs (relative to the lipi root, standalone)
# ---------------------------------------------------------------------------
FIXTURES = LIPI_ROOT / "tests" / "fixtures"
GALLILEO_PDF = FIXTURES / "gallileo_la.pdf"
DELMONTE_PDF = FIXTURES / "delmonte_it.pdf"
ABKS_PDF = FIXTURES / "abks.pdf"


# ============================================================================
# Tracer bullet: convert a local PDF to per-page PNG images
# ============================================================================

def test_convert_local_pdf_to_pngs(tmp_path: Path) -> None:
    """pdf_to_images converts a local PDF into page_0001.png, page_0002.png, ..."""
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


# ============================================================================
# Page count — pypdfium2
# ============================================================================

def test_page_count_gallileo() -> None:
    """len(PdfDocument) on gallileo_la.pdf matches known page count (68)."""
    from pdf_to_images import _get_page_count

    count = _get_page_count(GALLILEO_PDF)
    assert count == 68


def test_page_count_delmonte() -> None:
    """len(PdfDocument) on delmonte_it.pdf matches known page count (280)."""
    from pdf_to_images import _get_page_count

    count = _get_page_count(DELMONTE_PDF)
    assert count == 280


# ============================================================================
# DPI pixel dimensions
# ============================================================================

def test_output_dimensions_at_200_dpi(tmp_path: Path) -> None:
    """At 200 DPI, output PNGs have correct pixel dimensions for the page size."""
    from pdf_to_images import convert_pdf_to_images
    from PIL import Image

    pdf = GALLILEO_PDF
    out_dir = tmp_path / "output"

    images = convert_pdf_to_images(
        str(pdf), str(out_dir), dpi=200, first_page=1, last_page=1
    )

    assert len(images) == 1
    img = Image.open(images[0])
    # gallileo_la page 1 at 200 DPI: ~1362×1889 (page size 490×680 pt)
    assert img.width == 1362
    assert img.height == 1889


# ============================================================================
# Sequential vs parallel path selection
# ============================================================================

def test_single_core_falls_back_to_sequential(tmp_path: Path, monkeypatch) -> None:
    """When cpu_count() == 1, sequential _render_pages is used."""
    from pdf_to_images import convert_pdf_to_images

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    pdf = tmp_path / "test.pdf"
    pdf.write_text("%PDF fake — not a real PDF, but prevents early error")

    called_parallel = []
    called_sequential = []

    def fake_parallel(pdf, out_dir, first, last, dpi, fmt, num_workers, timeout=600):
        called_parallel.append((first, last))
        return []

    def fake_sequential(pdf, out_dir, first, last, dpi, fmt):
        called_sequential.append((first, last))
        ext = fmt
        images = []
        for pg in range(first, last + 1):
            f = out_dir / f"page_{pg:04d}.{ext}"
            f.write_text("fake")
            images.append(f)
        return images

    import pdf_to_images as pti
    monkeypatch.setattr(pti, "_render_pages", fake_sequential)
    monkeypatch.setattr(pti, "_render_pages_parallel", fake_parallel)
    monkeypatch.setattr(pti, "_get_page_count", lambda p: 10)
    monkeypatch.setattr("os.cpu_count", lambda: 1)

    images = convert_pdf_to_images(str(pdf), str(out_dir), dpi=150, first_page=1, last_page=10)

    assert len(called_parallel) == 0
    assert len(called_sequential) == 1
    assert images[0].name == "page_0001.png"


def test_single_page_uses_sequential(tmp_path: Path, monkeypatch) -> None:
    """Single-page PDF uses sequential path regardless of core count."""
    from pdf_to_images import convert_pdf_to_images

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    pdf = tmp_path / "test.pdf"
    pdf.write_text("%PDF fake")

    called_parallel = []
    called_sequential = []

    def fake_parallel(pdf, out_dir, first, last, dpi, fmt, num_workers, timeout=600):
        called_parallel.append((first, last))
        return []

    def fake_sequential(pdf, out_dir, first, last, dpi, fmt):
        called_sequential.append((first, last))
        ext = fmt
        f = out_dir / f"page_{first:04d}.{ext}"
        f.write_text("fake")
        return [f]

    import pdf_to_images as pti
    monkeypatch.setattr(pti, "_render_pages", fake_sequential)
    monkeypatch.setattr(pti, "_render_pages_parallel", fake_parallel)
    monkeypatch.setattr(pti, "_get_page_count", lambda p: 1)
    monkeypatch.setattr("os.cpu_count", lambda: 4)

    images = convert_pdf_to_images(str(pdf), str(out_dir), dpi=150)

    assert len(called_parallel) == 0
    assert len(called_sequential) == 1
    assert images[0].name == "page_0001.png"


def test_multi_core_multi_page_uses_parallel(tmp_path: Path, monkeypatch) -> None:
    """4 cores + 10 pages → parallel path with 3 workers (0.75×4)."""
    from pdf_to_images import convert_pdf_to_images

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    pdf = tmp_path / "test.pdf"
    pdf.write_text("%PDF fake")

    called_parallel = []
    called_sequential = []

    def fake_parallel(pdf, out_dir, first, last, dpi, fmt, num_workers, timeout=600):
        called_parallel.append(num_workers)
        ext = fmt
        images = []
        for pg in range(first, last + 1):
            f = out_dir / f"page_{pg:04d}.{ext}"
            f.write_text("fake")
            images.append(f)
        return images

    def fake_sequential(pdf, out_dir, first, last, dpi, fmt):
        called_sequential.append((first, last))
        return []

    import pdf_to_images as pti
    monkeypatch.setattr(pti, "_render_pages", fake_sequential)
    monkeypatch.setattr(pti, "_render_pages_parallel", fake_parallel)
    monkeypatch.setattr(pti, "_get_page_count", lambda p: 10)
    monkeypatch.setattr("os.cpu_count", lambda: 4)

    images = convert_pdf_to_images(str(pdf), str(out_dir), dpi=150, first_page=1, last_page=10)

    assert len(called_parallel) == 1
    assert len(called_sequential) == 0
    assert called_parallel[0] == 3  # num_workers = floor(0.75 * 4)
    assert len(images) == 10


# ============================================================================
# Parallel rendering — behaviour through public API
# ============================================================================

def test_parallel_renders_all_pages(tmp_path: Path, monkeypatch) -> None:
    """Parallel rendering produces correct filenames for all requested pages."""
    from pdf_to_images import convert_pdf_to_images

    pdf = GALLILEO_PDF
    assert pdf.exists()

    out_dir = tmp_path / "output"

    # Force parallel path: fake cpu_count to 4, render a range > 1 page
    monkeypatch.setattr("os.cpu_count", lambda: 4)

    images = convert_pdf_to_images(
        str(pdf), str(out_dir), dpi=72, first_page=1, last_page=5
    )

    assert len(images) == 5
    for i, img in enumerate(images, start=1):
        assert img.exists()
        assert img.name == f"page_{i:04d}.png"


def test_parallel_render_timeout(tmp_path: Path, monkeypatch) -> None:
    """A timeout during parallel rendering surfaces via TimeoutError."""
    from pdf_to_images import _render_pages_parallel

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    pdf = GALLILEO_PDF

    # Open the real PDF so we can get a valid PdfDocument, but make
    # future.result() raise TimeoutError
    import pypdfium2 as pdfium

    original_submit = concurrent.futures.ThreadPoolExecutor.submit

    class _SlowFuture:
        def result(self, timeout=None):
            raise concurrent.futures.TimeoutError()

    def fake_submit(self, fn, *args, **kwargs):
        future = original_submit(self, fn, *args, **kwargs)
        # Wrap to simulate timeout
        original_result = future.result

        def _timed_out_result(timeout=None):
            raise concurrent.futures.TimeoutError()

        future.result = _timed_out_result
        return future

    monkeypatch.setattr(
        concurrent.futures.ThreadPoolExecutor, "submit", fake_submit
    )

    with pytest.raises(TimeoutError):
        _render_pages_parallel(
            pdf, out_dir, 1, 4, dpi=72, fmt="png", num_workers=2, timeout=1
        )


# ============================================================================
# JPEG output via public API
# ============================================================================

def test_jpeg_output_creates_valid_jpeg(tmp_path: Path) -> None:
    """fmt='jpeg' produces valid JPEG files from pypdfium2→PIL."""
    from pdf_to_images import convert_pdf_to_images
    from PIL import Image

    pdf = GALLILEO_PDF
    out_dir = tmp_path / "output"

    images = convert_pdf_to_images(
        str(pdf), str(out_dir), dpi=72, first_page=1, last_page=1, fmt="jpeg"
    )

    assert len(images) == 1
    assert images[0].suffix == ".jpeg"
    img = Image.open(images[0])
    assert img.format == "JPEG"


# ============================================================================
# Helpers
# ============================================================================

def _serve_file(filepath: Path) -> tuple[str, int, http.server.HTTPServer]:
    """Serve *filepath* on a random port and return (host, port, server)."""

    class _Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(filepath.parent), **kwargs)

    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return ("127.0.0.1", server.server_port, server)
