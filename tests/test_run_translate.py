"""Tests for scripts/run_translate.py — translation pipeline behaviour."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

FIXTURES = LIPI_ROOT / "tests" / "fixtures"


# ============================================================================
# Pipeline output structure
# ============================================================================

def test_translate_pipeline_produces_output_structure(tmp_path: Path) -> None:
    """run_translate_pipeline produces all expected output files."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "Source text ![image](image_1.png)100,100,500,500\n"

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body.replace("Source", "Translated")

    def _mock_detect_language(sample: str, **kwargs) -> str:
        return "french"

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    pdf_stem = Path(pdf).stem
    assert (out_dir / f"{pdf_stem}.ocr.raw.md").exists()
    assert (out_dir / f"{pdf_stem}.ocr.md").exists()
    assert (out_dir / f"{pdf_stem}.translated.raw.md").exists()
    assert (out_dir / f"{pdf_stem}.translated.md").exists()
    assert (out_dir / "pages").is_dir()
    assert (out_dir / "assets").is_dir()
    assert (out_dir / "validation_report.json").exists()

    # Check translated content
    translated = (out_dir / f"{pdf_stem}.translated.md").read_text()
    assert "Translated" in translated


def test_language_flag_skips_detection(tmp_path: Path) -> None:
    """--language forces source language, skipping auto-detection."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    detect_calls: list[str] = []

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return f"## page\n\nText\n"

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        detect_calls.append("called")
        return "english"

    run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        language="italian",  # force language → skip detection
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    # Detection should NOT have been called
    assert len(detect_calls) == 0


def test_validation_report_generated(tmp_path: Path) -> None:
    """Validation report JSON is generated with per-page status."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page\n\nText\n"

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        language="english",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        render_html=False,
        auto_start_server=False,
    )

    report_path = out_dir / "validation_report.json"
    report = json.loads(report_path.read_text())
    assert "language_detected" in report
    assert "pages" in report
    assert "summary" in report
    assert len(report["pages"]) > 0


def test_pipeline_page_range(tmp_path: Path) -> None:
    """--pages restricts translation to specified pages."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    ocr_calls: list[str] = []

    def _mock_ocr(image_path: str, **kwargs) -> str:
        ocr_calls.append(Path(image_path).name)
        return "## page\n\nText\n"

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="2-3",
        dpi=72,
        language="english",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        render_html=False,
        auto_start_server=False,
    )

    assert len(ocr_calls) == 2
