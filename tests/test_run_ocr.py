"""Tests for scripts/run_ocr.py — pipeline orchestration behaviour."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

FIXTURES = LIPI_ROOT / "tests" / "fixtures"


# ============================================================================
# Minimal integration test with mock OCR
# ============================================================================

def test_pipeline_produces_output_structure(tmp_path: Path) -> None:
    """run_ocr_pipeline converts a PDF and produces all expected output files."""
    from run_ocr import run_ocr_pipeline

    pdf = FIXTURES / "abks.pdf"  # 21-page English PDF
    out_dir = tmp_path / "output"

    # Mock OCR: return dummy markdown with a bbox
    def _mock_ocr(image_path: str, **kwargs) -> str:
        page_name = Path(image_path).name
        return f"Test content ![image](image_1.png)100,100,500,500\n"

    result = run_ocr_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        ocr_fn=_mock_ocr,
    )

    # Check directory structure
    pdf_stem = Path(pdf).stem
    assert (out_dir / f"{pdf_stem}.ocr.raw.md").exists()
    assert (out_dir / f"{pdf_stem}.ocr.md").exists()
    assert (out_dir / "pages").is_dir()
    assert (out_dir / "assets").is_dir()

    # Raw OCR should contain the mock markdown
    raw = (out_dir / f"{pdf_stem}.ocr.raw.md").read_text()
    assert "Test content" in raw
    assert "![image](image_1.png)100,100,500,500" in raw

    # Rendered OCR should have bbox coords replaced
    rendered = (out_dir / f"{pdf_stem}.ocr.md").read_text()
    assert "assets/" in rendered


def test_pipeline_page_range(tmp_path: Path) -> None:
    """--pages restricts processing to specified pages."""
    from run_ocr import run_ocr_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    ocr_calls: list[str] = []

    def _mock_ocr(image_path: str, **kwargs) -> str:
        ocr_calls.append(Path(image_path).name)
        return "Dummy\n"

    run_ocr_pipeline(
        str(pdf),
        str(out_dir),
        pages="2-3",
        dpi=72,
        ocr_fn=_mock_ocr,
    )

    # Only pages 2 and 3 should have been OCR'd
    page_names = [Path(c).name for c in ocr_calls]
    assert len(ocr_calls) == 2
    assert any("page_0002" in n for n in page_names)
    assert any("page_0003" in n for n in page_names)


# ============================================================================
# No HTML stubs — render_all_html.py does that separately
# ============================================================================

def test_pipeline_no_longer_produces_html_stubs(tmp_path: Path) -> None:
    """Orchestrators produce markdown only. HTML via render_all_html.py."""
    from run_ocr import run_ocr_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "Content\n"

    result = run_ocr_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        ocr_fn=_mock_ocr,
    )

    pdf_stem = Path(pdf).stem
    # HTML stubs should NOT exist
    assert not (out_dir / f"{pdf_stem}.ocr.html").exists()
    # But markdown files should
    assert result["raw_md"].exists()
    assert result["rendered_md"].exists()
    assert "pages" in result
