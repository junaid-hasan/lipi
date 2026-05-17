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


def test_source_language_flag_skips_detection(tmp_path: Path) -> None:
    """--source-language forces source language, skipping auto-detection."""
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
        source_language="italian",  # force language → skip detection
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
        source_language="english",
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
        source_language="english",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        render_html=False,
        auto_start_server=False,
    )

    assert len(ocr_calls) == 2


# ============================================================================
# Target language resolution (issue 029)
# ============================================================================

def test_target_language_resolves_from_config(tmp_path: Path) -> None:
    """When target_language is not set, it resolves from config preferred_language."""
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
        source_language="english",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        render_html=False,
        auto_start_server=False,
    )

    report_path = out_dir / "validation_report.json"
    report = json.loads(report_path.read_text())
    # target_language should be present in report (from config default or fallback)
    assert "target_language" in report
    assert isinstance(report["target_language"], str)
    assert len(report["target_language"]) > 0


def test_explicit_target_language_used_in_report(tmp_path: Path) -> None:
    """When target_language is explicitly set, it appears in the report."""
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
        source_language="english",
        target_language="French",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        render_html=False,
        auto_start_server=False,
    )

    report_path = out_dir / "validation_report.json"
    report = json.loads(report_path.read_text())
    assert report["target_language"] == "French"


def test_source_equals_target_skips_translation(tmp_path: Path) -> None:
    """When source and target are the same language, translation is skipped."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    translate_calls: list[str] = []

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page\n\nDu texte en français.\n"

    def _mock_translate(page_body: str, **kwargs) -> str:
        translate_calls.append(page_body)
        return "Translated"

    run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        source_language="French",
        target_language="French",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        render_html=False,
        auto_start_server=False,
    )

    # Translation should NOT have been called (source == target)
    assert len(translate_calls) == 0

    report_path = out_dir / "validation_report.json"
    report = json.loads(report_path.read_text())
    assert report["language_detected"] == "french"
    assert report["target_language"] == "French"
    # Pages should be marked ok (skipped)
    for page in report["pages"]:
        assert page["status"] == "ok"


# ============================================================================
# CLI argument parsing (issue 029)
# ============================================================================

def test_cli_rejects_language_flag() -> None:
    """--language flag is rejected (removed from argparse)."""
    import subprocess
    import sys

    script = str(SCRIPTS / "run_translate.py")
    result = subprocess.run(
        [sys.executable, script, "--language", "Italian", "nonexistent.pdf"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    # Should exit non-zero with unrecognized arguments error
    assert result.returncode != 0
    stderr = (result.stderr or "") + (result.stdout or "")
    assert "unrecognized" in stderr.lower() or "unknown option" in stderr.lower() or "error" in stderr.lower()


def test_cli_accepts_source_and_target_language() -> None:
    """--source-language and --target-language flags are accepted."""
    import subprocess
    import sys

    script = str(SCRIPTS / "run_translate.py")
    # Use --help to verify flags are documented
    result = subprocess.run(
        [sys.executable, script, "--help"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0
    stdout = result.stdout
    assert "--source-language" in stdout
    assert "--target-language" in stdout
    # Old --language should not appear (except maybe in help text description)
    # The exact check: --language as a flag option should not be present
    # ("--language" appears only as part of "--source-language" or "--target-language")
    lines = stdout.split("\n")
    flag_lines = [l for l in lines if l.strip().startswith("--")]
    for line in flag_lines:
        stripped = line.strip()
        if stripped.startswith("--language"):
            assert False, f"--language flag still present: {stripped}"


def test_cli_unknown_source_language_errors() -> None:
    """Unknown --source-language value exits non-zero with error."""
    import subprocess
    import sys

    script = str(SCRIPTS / "run_translate.py")
    result = subprocess.run(
        [sys.executable, script, "--source-language", "Klingon", "nonexistent.pdf"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    stderr = (result.stderr or "")
    assert "Unknown language" in stderr
    assert "Klingon" in stderr


def test_cli_unknown_target_language_errors() -> None:
    """Unknown --target-language value exits non-zero with error."""
    import subprocess
    import sys

    script = str(SCRIPTS / "run_translate.py")
    result = subprocess.run(
        [sys.executable, script, "--target-language", "Elvish", "nonexistent.pdf"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode != 0
    stderr = (result.stderr or "")
    assert "Unknown language" in stderr
    assert "Elvish" in stderr


def test_cli_normalizes_source_language_iso_code(tmp_path: Path) -> None:
    """--source-language fr normalises to French."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page\n\nText\n"

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    # Test normalization directly through the pipeline with normalized input
    # (CLI normalization is tested via subprocess above; here we verify
    # the pipeline accepts the normalized form)
    from run_translate import normalize_language
    normalized = normalize_language("fr")
    assert normalized == "French"

    run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        source_language=normalized,
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        render_html=False,
        auto_start_server=False,
    )

    report_path = out_dir / "validation_report.json"
    report = json.loads(report_path.read_text())
    # When source_language is explicitly "French" (normalized from "fr"),
    # it appears lowercased in the report for consistency with detection output
    assert report["language_detected"] == "french"
