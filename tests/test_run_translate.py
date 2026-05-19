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


def test_source_language_flag_wins_over_detection(tmp_path: Path) -> None:
    """--source-language forces source language; cross-check detection runs but explicit flag wins."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    detect_calls: list[str] = []

    def _mock_ocr(image_path: str, **kwargs) -> str:
        # Multi-page markdown so sampler returns 3 samples
        return "## page_0001.png\nText.\n\n## page_0002.png\nMore.\n\n## page_0003.png\nMore.\n\n## page_0004.png\nEnd."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        detect_calls.append("called")
        return "french"  # Detected is French, but explicit says Italian

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-4",
        dpi=72,
        source_language="italian",  # force language → cross-check but explicit wins
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    # Detection still runs for cross-check (issue 031), but explicit flag wins
    assert len(detect_calls) > 0  # Detection did run for cross-check
    report = json.loads((out_dir / "validation_report.json").read_text())
    assert report["language_detected"] == "italian"  # Explicit flag wins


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
    # Pages should be marked skipped
    for page in report["pages"]:
        assert page["status"] == "skipped"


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
    from language_sampler import normalize_language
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


# ============================================================================
# Multi-sample detection agreement (issue 031)
# ============================================================================

def test_check_agreement_all_three_agree() -> None:
    """3/3 agreement returns language with 'high' confidence."""
    from language_sampler import _check_agreement

    result = _check_agreement(["french", "french", "french"])
    assert result is not None
    assert result == ("french", "high")


def test_check_agreement_two_of_three_agree() -> None:
    """2/3 agreement returns majority with 'low' confidence."""
    from language_sampler import _check_agreement

    result = _check_agreement(["french", "german", "french"])
    assert result is not None
    assert result == ("french", "low")


def test_check_agreement_all_disagree() -> None:
    """0/3 agreement returns None (no agreement)."""
    from language_sampler import _check_agreement

    result = _check_agreement(["french", "german", "italian"])
    assert result is None


def test_check_agreement_with_unknown_values() -> None:
    """Agreement check handles 'unknown' values correctly."""
    from language_sampler import _check_agreement

    # 2 say french, 1 says unknown → majority wins
    result = _check_agreement(["french", "unknown", "french"])
    assert result == ("french", "low")

    # All say unknown → that's still agreement
    result = _check_agreement(["unknown", "unknown", "unknown"])
    assert result == ("unknown", "high")


def test_multi_sample_detection_all_agree(tmp_path: Path) -> None:
    """Multi-sample detection when all 3 agree returns high confidence."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page_0001.png\nTexte en français.\n\n## page_0002.png\nPlus de texte.\n\n## page_0003.png\nEncore.\n\n## page_0004.png\nFin."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    call_count = [0]
    def _mock_detect_language(sample: str, **kwargs) -> str:
        call_count[0] += 1
        return "french"  # Always returns french

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-4",
        dpi=72,
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    # Detection should have been called 6 times (3 source + 3 output verification)
    assert call_count[0] == 6
    report = result["report"]
    assert report["language_detected"] == "french"


def test_multi_sample_detection_core_fallback(tmp_path: Path) -> None:
    """When all 3 disagree, core fallback is attempted."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page_0001.png\nText.\n\n## page_0002.png\nMore.\n\n## page_0003.png\nMore.\n\n## page_0004.png\nEnd."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    # First 3 calls all disagree, next 3 all agree on English (core fallback)
    call_responses = ["french", "german", "italian", "english", "english", "english"]
    call_idx = [0]
    def _mock_detect_language(sample: str, **kwargs) -> str:
        resp = call_responses[call_idx[0] % len(call_responses)]
        call_idx[0] += 1
        return resp

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-4",
        dpi=72,
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    # Should have made 6 calls (3 full + 3 core fallback)
    assert call_idx[0] == 6
    report = result["report"]
    assert report["language_detected"] == "english"


def test_multi_sample_detection_all_disagree_twice_becomes_unknown(tmp_path: Path) -> None:
    """When both full and core fallback disagree, result is 'unknown'."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page_0001.png\nText.\n\n## page_0002.png\nMore.\n\n## page_0003.png\nMore.\n\n## page_0004.png\nEnd."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    # All 6 calls disagree
    call_responses = ["french", "german", "italian", "spanish", "russian", "arabic"]
    call_idx = [0]
    def _mock_detect_language(sample: str, **kwargs) -> str:
        resp = call_responses[call_idx[0] % len(call_responses)]
        call_idx[0] += 1
        return resp

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-4",
        dpi=72,
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    report = result["report"]
    assert report["language_detected"] == "unknown"


def test_explicit_source_language_cross_check_warning(tmp_path: Path, capsys) -> None:
    """When explicit --source-language differs from detected, warning is printed."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page_0001.png\nItalian text here.\n\n## page_0002.png\nMore Italian.\n\n## page_0003.png\nMore.\n\n## page_0004.png\nEnd."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        return "italian"  # Detected is Italian

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-4",
        dpi=72,
        source_language="French",  # Explicit says French
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    # Explicit flag wins
    report = result["report"]
    assert report["language_detected"] == "french"

    # Warning should be on stderr about mismatch
    captured = capsys.readouterr()
    assert ("warning" in captured.err.lower() or "mismatch" in captured.err.lower()
            or "differs" in captured.err.lower())


def test_explicit_source_language_matches_detected_no_warning(tmp_path: Path, capsys) -> None:
    """When explicit --source-language matches detected, no warning."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page_0001.png\nFrench text.\n\n## page_0002.png\nMore.\n\n## page_0003.png\nMore.\n\n## page_0004.png\nEnd."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        return "french"  # Detected matches

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-4",
        dpi=72,
        source_language="French",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    report = result["report"]
    assert report["language_detected"] == "french"

    # No warning about mismatch
    captured = capsys.readouterr()
    assert "mismatch" not in captured.err.lower()


# ============================================================================
# Translation footer and output verification (issue 033)
# ============================================================================

def test_footer_verified_variant() -> None:
    """Footer for successful translation with verification."""
    from run_translate import _generate_translation_footer

    footer = _generate_translation_footer(
        source_lang="French",
        target_lang="Chinese",
        verification_status="verified",
    )
    assert "translation-footer" in footer
    assert "French → Chinese" in footer
    assert "verified ✓" in footer


def test_footer_mismatch_variant() -> None:
    """Footer when output language doesn't match target."""
    from run_translate import _generate_translation_footer

    footer = _generate_translation_footer(
        source_lang="French",
        target_lang="Chinese",
        verification_status="mismatch",
        detected_output="English",
    )
    assert "translation-footer" in footer
    assert "French → Chinese" in footer
    assert "English" in footer
    assert "review needed" in footer


def test_footer_skipped_variant() -> None:
    """Footer when translation was skipped (source==target)."""
    from run_translate import _generate_translation_footer

    footer = _generate_translation_footer(
        source_lang="French",
        target_lang="French",
        verification_status="skipped",
    )
    assert "translation-footer" in footer
    assert "translation skipped" in footer


def test_footer_unknown_source_variant() -> None:
    """Footer when source language could not be detected."""
    from run_translate import _generate_translation_footer

    footer = _generate_translation_footer(
        source_lang="unknown",
        target_lang="English",
        verification_status="unknown_source",
    )
    assert "translation-footer" in footer
    assert "could not detect" in footer.lower() or "Could not detect" in footer


def test_footer_inconclusive_variant() -> None:
    """Footer when output verification itself fails."""
    from run_translate import _generate_translation_footer

    footer = _generate_translation_footer(
        source_lang="German",
        target_lang="English",
        verification_status="inconclusive",
    )
    assert "translation-footer" in footer
    assert "verification inconclusive" in footer


def test_footer_appended_to_translated_files(tmp_path: Path) -> None:
    """Footer is appended to .translated.raw.md and .translated.md."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page_0001.png\nTexte en français.\n\n## page_0002.png\nPlus de texte.\n\n## page_0003.png\nEncore.\n\n## page_0004.png\nFin."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body.replace("Texte", "Text").replace("français", "French")

    def _mock_detect_language(sample: str, **kwargs) -> str:
        # Source detection: all french
        return "french"

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-4",
        dpi=72,
        target_language="English",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    pdf_stem = Path(pdf).stem
    translated_raw = (out_dir / f"{pdf_stem}.translated.raw.md").read_text()
    translated_rendered = (out_dir / f"{pdf_stem}.translated.md").read_text()
    ocr_raw = (out_dir / f"{pdf_stem}.ocr.raw.md").read_text()
    ocr_rendered = (out_dir / f"{pdf_stem}.ocr.md").read_text()

    # Translated files should have footer
    assert "translation-footer" in translated_raw
    assert "translation-footer" in translated_rendered

    # OCR files should NOT have footer
    assert "translation-footer" not in ocr_raw
    assert "translation-footer" not in ocr_rendered


def test_ocr_failure_marks_page_as_failed(tmp_path: Path) -> None:
    """When OCR raises an exception, the page is marked 'failed' — not 'ok'.

    Regression test: OCR failures like HTTP 500 were being silently
    swallowed because the error text '[OCR FAILED: ...]' flowed through
    to translation as valid input, and structural validation passed.
    """
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    # Simulate 2 pages — one fails, one succeeds
    call_count = [0]

    def _mock_ocr(image_path: str, **kwargs) -> str:
        call_count[0] += 1
        if call_count[0] == 1:
            raise RuntimeError("proxy error: Could not establish connection")
        return "## page_0002.png\nValid German text here."

    def _mock_translate(page_body: str, **kwargs) -> str:
        # Even the failure text might reach translation — don't crash.
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        return "german"

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-2",
        dpi=72,
        target_language="English",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    report = result["report"]

    # Page 1 should be "failed" (OCR threw)
    assert report["pages"][0]["status"] == "failed"
    assert len(report["pages"][0]["warnings"]) > 0

    # Page 2 should be "ok" (OCR succeeded)
    assert report["pages"][1]["status"] == "ok"

    # Summary must reflect the failure
    assert report["summary"]["failed"] >= 1
    assert report["summary"]["ok"] >= 1

    # OCR failure text must NOT reach translation output
    translated_raw = (
        out_dir / f"{Path(pdf).stem}.translated.raw.md"
    ).read_text()
    assert "[OCR FAILED" not in translated_raw


def test_connection_error_marks_page_as_failed(tmp_path: Path) -> None:
    """ConnectionError (server down) → page 'failed' in validation report.

    The real-world failure mode in the fullbooks run was
    'proxy error: Could not establish connection' — an HTTP 500 from
    llama-server.  This test covers the case where the server is
    completely unreachable (requests.ConnectionError).
    """
    from run_translate import run_translate_pipeline
    import requests as rq

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        raise rq.ConnectionError("Connection refused")

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        return "german"

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        target_language="English",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    report = result["report"]
    assert report["pages"][0]["status"] == "failed"
    assert len(report["pages"][0]["warnings"]) > 0
    assert report["summary"]["failed"] == 1


def test_ocr_failure_when_source_equals_target(tmp_path: Path) -> None:
    """OCR failure is 'failed' even when source==target skips translation.

    Regression test: when source==target, the code took a shortcut and
    marked ALL pages 'skipped', ignoring OCR failures entirely.  This
    meant 33 pages of HTTP 500 errors showed as 'skipped' instead of
    'failed' in the algebraischen_gleichungen run.
    """
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    call_count = [0]

    def _mock_ocr(image_path: str, **kwargs) -> str:
        call_count[0] += 1
        if call_count[0] == 1:
            raise RuntimeError("HTTP 500: proxy error")
        return "Some English text."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        return "english"

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-2",
        dpi=72,
        source_language="English",  # source==target → translation skipped
        target_language="English",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    report = result["report"]
    assert report["pages"][0]["status"] == "failed", \
        "OCR-failed page must be 'failed' even when source==target"
    assert report["pages"][1]["status"] == "skipped", \
        "OCR-succeeded page should be 'skipped' (source==target)"
    assert report["summary"]["failed"] == 1
    assert report["summary"]["skipped"] == 1


def test_output_verification_in_report(tmp_path: Path) -> None:
    """validation_report.json includes output_verification field."""
    from run_translate import run_translate_pipeline

    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "## page_0001.png\nTexte en français.\n\n## page_0002.png\nPlus de texte.\n\n## page_0003.png\nEncore.\n\n## page_0004.png\nFin."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body.replace("Texte", "Text").replace("français", "French")

    # Detection returns french for source, english for output verification
    call_count = [0]
    def _mock_detect_language(sample: str, **kwargs) -> str:
        call_count[0] += 1
        if call_count[0] <= 3:
            return "french"  # Source detection
        else:
            return "english"  # Output verification (matches target)

    result = run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-4",
        dpi=72,
        target_language="English",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=False,
    )

    report = result["report"]
    assert "output_verification" in report
    ov = report["output_verification"]
    assert "status" in ov
    assert "detected" in ov
    assert "confidence" in ov
    assert ov["status"] in ("verified", "mismatch", "inconclusive")
