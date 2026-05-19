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
# Test PDFs (relative to the lipi root, standalone)
# ---------------------------------------------------------------------------
FIXTURES = LIPI_ROOT / "tests" / "fixtures"
GALLILEO_PDF = FIXTURES / "gallileo_la.pdf"
DELMONTE_PDF = FIXTURES / "delmonte_it.pdf"
ABKS_PDF = FIXTURES / "abks.pdf"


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


# ============================================================================
# Parallel rendering — chunking logic
# ============================================================================

def test_split_page_range_even_chunks() -> None:
    """_split_page_range splits evenly divisible ranges correctly."""
    from pdf_to_images import _split_page_range

    chunks = _split_page_range(1, 8, num_workers=4)
    assert chunks == [(1, 2), (3, 4), (5, 6), (7, 8)]


def test_split_page_range_odd_pages() -> None:
    """7 pages on 2 cores -> 4 + 3."""
    from pdf_to_images import _split_page_range

    chunks = _split_page_range(1, 7, num_workers=2)
    assert chunks == [(1, 4), (5, 7)]


def test_split_page_range_more_workers_than_pages() -> None:
    """5 pages on 8 cores -> 5 chunks of 1 page each."""
    from pdf_to_images import _split_page_range

    chunks = _split_page_range(1, 5, num_workers=8)
    assert chunks == [(1, 1), (2, 2), (3, 3), (4, 4), (5, 5)]


def test_split_page_range_single_worker() -> None:
    """Single worker gets the full range."""
    from pdf_to_images import _split_page_range

    chunks = _split_page_range(1, 10, num_workers=1)
    assert chunks == [(1, 10)]


def test_split_page_range_single_page() -> None:
    """Single page on multiple workers -> still one chunk."""
    from pdf_to_images import _split_page_range

    chunks = _split_page_range(5, 5, num_workers=4)
    assert chunks == [(5, 5)]


# ============================================================================
# Parallel rendering — subprocess dispatch
# ============================================================================

class _FakePopen:
    """Fake subprocess.Popen that records arguments and simulates success."""

    def __init__(self, args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        self.returncode = 0

    def communicate(self, timeout=None):
        return (b"", b"")

    def wait(self, timeout=None):
        return 0


def test_parallel_render_dispatches_correct_page_ranges(tmp_path: Path, monkeypatch) -> None:
    """With 4 workers and 10 pages, pdftoppm processes get correct chunks."""
    from pdf_to_images import _render_pages_parallel

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    pdf = tmp_path / "test.pdf"
    pdf.write_text("%PDF fake")

    pops = []
    def fake_popen(args, **kwargs):
        p = _FakePopen(args, **kwargs)
        pops.append(p)
        # Create dummy output files so the function can find them
        # Extract page range from args: -f FIRST -l LAST
        try:
            f_idx = args.index("-f")
            l_idx = args.index("-l")
            first = int(args[f_idx + 1])
            last = int(args[l_idx + 1])
            ext_idx = None
            for i, a in enumerate(args):
                if a.startswith("-png") or a.startswith("-jpeg"):
                    ext_idx = i
                    break
            fmt_flag = args[ext_idx] if ext_idx else "-png"
            ext = fmt_flag[1:]  # strip leading -
            # pdftoppm names: _tmp_<uuid>-<NN>.<ext>
            # Find the prefix arg (last arg before the file? Actually the prefix is after the pdf)
            prefix = args[-1]  # expected prefix
            for pg in range(first, last + 1):
                # Create dummy files following pdftoppm naming pattern
                fname = f"{prefix}-{pg:02d}.{ext}"
                (out_dir / fname).write_text("fake")
        except Exception:
            pass
        return p

    monkeypatch.setattr("subprocess.Popen", fake_popen)
    monkeypatch.setattr("os.cpu_count", lambda: 4)

    _render_pages_parallel(pdf, out_dir, 1, 10, dpi=150, fmt="png", num_workers=4)

    # Verify 4 subprocesses were spawned
    assert len(pops) == 4

    # Verify each got the correct page range
    page_ranges = []
    for p in pops:
        args = p.args
        f_idx = args.index("-f")
        l_idx = args.index("-l")
        first = int(args[f_idx + 1])
        last = int(args[l_idx + 1])
        page_ranges.append((first, last))

    assert page_ranges == [(1, 3), (4, 6), (7, 8), (9, 10)]


def test_single_core_falls_back_to_sequential(tmp_path: Path, monkeypatch) -> None:
    """When cpu_count() == 1, sequential _render_pages is used."""
    from pdf_to_images import convert_pdf_to_images

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    pdf = tmp_path / "test.pdf"
    pdf.write_text("%PDF fake")

    called_parallel = []
    called_sequential = []

    def fake_parallel(pdf, out_dir, first, last, dpi, fmt, num_workers, timeout=600):
        called_parallel.append((first, last))
        # Create dummy files
        ext = fmt
        images = []
        for pg in range(first, last + 1):
            f = out_dir / f"page_{pg:04d}.{ext}"
            f.write_text("fake")
            images.append(f)
        return images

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


def test_dual_core_falls_back_to_sequential(tmp_path: Path, monkeypatch) -> None:
    """When cpu_count() == 2, sequential _render_pages is used."""
    from pdf_to_images import convert_pdf_to_images

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    pdf = tmp_path / "test.pdf"
    pdf.write_text("%PDF fake")

    called_parallel = []
    called_sequential = []

    def fake_parallel(pdf, out_dir, first, last, dpi, fmt, num_workers, timeout=600):
        called_parallel.append((first, last))
        ext = fmt
        images = []
        for pg in range(first, last + 1):
            f = out_dir / f"page_{pg:04d}.{ext}"
            f.write_text("fake")
            images.append(f)
        return images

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
    monkeypatch.setattr("os.cpu_count", lambda: 2)

    images = convert_pdf_to_images(str(pdf), str(out_dir), dpi=150, first_page=1, last_page=10)

    assert len(called_parallel) == 0
    assert len(called_sequential) == 1
    assert images[0].name == "page_0001.png"


def test_multi_core_uses_parallel(tmp_path: Path, monkeypatch) -> None:
    """When cpu_count() > 1, _render_pages_parallel is used."""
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
    assert called_parallel[0] == 3  # num_workers = floor(0.75 * cpu_count)
    assert len(images) == 10


def test_parallel_render_timeout_raises(tmp_path: Path, monkeypatch) -> None:
    """If a subprocess times out, a clear error is raised."""
    from pdf_to_images import _render_pages_parallel

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    pdf = tmp_path / "test.pdf"
    pdf.write_text("%PDF fake")

    class _TimeoutPopen:
        def __init__(self, args, **kwargs):
            self.args = args
            self.returncode = None

        def communicate(self, timeout=None):
            import subprocess as sp
            raise sp.TimeoutExpired(self.args, timeout or 1)

        def kill(self):
            pass

        def wait(self):
            return -1

    monkeypatch.setattr("subprocess.Popen", _TimeoutPopen)
    monkeypatch.setattr("os.cpu_count", lambda: 2)

    import subprocess as sp
    with pytest.raises(sp.TimeoutExpired):
        _render_pages_parallel(
            pdf, out_dir, 1, 4, dpi=150, fmt="png", num_workers=2, timeout=1
        )


def _serve_file(filepath: Path) -> tuple[str, int, http.server.HTTPServer]:
    """Serve *filepath* on a random port and return (host, port, server)."""

    class _Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(filepath.parent), **kwargs)

    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return ("127.0.0.1", server.server_port, server)
