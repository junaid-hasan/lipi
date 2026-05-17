"""Live integration tests — require a running llama-server on localhost:8080.

Run with:  pytest tests/test_live.py -v
Skip with:  pytest tests/test_live.py -v -k "not live"
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
FIXTURES = LIPI_ROOT / "tests" / "fixtures"
sys.path.insert(0, str(SCRIPTS))

HOST = os.environ.get("LIPI_HOST", "http://127.0.0.1:8080")


def _server_ready() -> bool:
    import requests
    try:
        r = requests.get(f"{HOST}/v1/models", timeout=3)
        return r.status_code == 200
    except Exception:
        return False


# Skip all tests if server isn't running
pytestmark = pytest.mark.skipif(
    not _server_ready(),
    reason="llama-server not running on $LIPI_HOST (default http://127.0.0.1:8080)",
)


# ============================================================================
# OCR tests
# ============================================================================

def test_ocr_abks_page_1_math_paper() -> None:
    """OCR page 1 of abks.pdf — should find title, abstract, math."""
    from ocr import ocr_image

    # Render page 1 to a temp image
    img_dir = Path("/tmp/lipi-live-test/abks")
    img_dir.mkdir(parents=True, exist_ok=True)
    from pdf_to_images import convert_pdf_to_images
    pages = convert_pdf_to_images(
        str(FIXTURES / "abks.pdf"), str(img_dir.parent),
        dpi=100, first_page=1, last_page=1,
    )

    result = ocr_image(str(pages[0]), host=HOST, max_tokens=1024)
    assert len(result) > 200, f"OCR output too short: {len(result)} chars"
    assert "CANONICAL" in result.upper() or "TROPICAL" in result.upper() or "GRAPH" in result.upper(), \
        f"Expected math paper keywords not found in: {result[:300]}"
    assert "$" in result, f"No math delimiters found in: {result[:300]}"


def test_ocr_abks_page_4_with_image() -> None:
    """OCR page 4 of abks.pdf — should contain bbox annotation for the figure."""
    from ocr import ocr_image

    img_dir = Path("/tmp/lipi-live-test/abks-p4")
    img_dir.mkdir(parents=True, exist_ok=True)
    from pdf_to_images import convert_pdf_to_images
    pages = convert_pdf_to_images(
        str(FIXTURES / "abks.pdf"), str(img_dir.parent),
        dpi=100, first_page=4, last_page=4,
    )

    result = ocr_image(str(pages[0]), host=HOST, max_tokens=1024)
    assert len(result) > 50, f"OCR output too short: {len(result)} chars"
    # Should contain bbox annotation for the image
    has_bbox = "![image](image_" in result and ".png)" in result
    assert has_bbox, f"No bbox annotation found on page 4: {result[:500]}"


def test_ocr_gallileo_latin_page_8() -> None:
    """OCR page 8 of gallileo_la.pdf — Latin text with diacritics."""
    from ocr import ocr_image

    img_dir = Path("/tmp/lipi-live-test/gallileo")
    img_dir.mkdir(parents=True, exist_ok=True)
    from pdf_to_images import convert_pdf_to_images
    pages = convert_pdf_to_images(
        str(FIXTURES / "gallileo_la.pdf"), str(img_dir.parent),
        dpi=100, first_page=8, last_page=8,
    )

    result = ocr_image(str(pages[0]), host=HOST, max_tokens=1024)
    assert len(result) > 100, f"OCR output too short: {len(result)} chars"
    # Should find Latin words
    latin_markers = any(w in result for w in ["tallis", "Musarum", "Caelum", "Cælum", "Syderum", "sempiternis"])
    assert latin_markers, f"No Latin words found in: {result[:500]}"


# ============================================================================
# Translation tests
# ============================================================================

def test_translate_math_preservation() -> None:
    """Translation preserves math notation."""
    from translate import translate_page_body

    source = "Let $x \\in \\mathbb{R}$ be a real number. The equation $$E = mc^2$$ is well known."
    result = translate_page_body(source, host=HOST, max_tokens=256)

    # The model may normalize $$..$$ to $..$ — both are valid math forms
    assert "$" in result, f"Math delimiters lost in translation: {result[:300]}"
    assert len(result) > 10, f"Translation too short: {len(result)} chars"


def test_translate_latin_to_english() -> None:
    """Translate a Latin sentence to English."""
    from translate import translate_page_body

    source = "Sidereus Nuncius, magna longeque admirabilia spectacula pandens."
    result = translate_page_body(source, host=HOST, max_tokens=256)
    assert len(result) > 20, f"Translation too short: {len(result)} chars"


def test_translate_bbox_preservation() -> None:
    """Translation preserves bbox references at their original positions."""
    from translate import translate_page_body

    source = "Text before ![image](image_1.png) text after ![image](image_2.png) end."
    result = translate_page_body(source, host=HOST, max_tokens=256)

    assert "![image](image_1.png)" in result, f"Bbox 1 lost: {result[:300]}"
    assert "![image](image_2.png)" in result, f"Bbox 2 lost: {result[:300]}"
    # Bboxes should be in same order
    pos1 = result.index("![image](image_1.png)")
    pos2 = result.index("![image](image_2.png)")
    assert pos1 < pos2, "Bbox order changed"


# ============================================================================
# Validation tests on live translation output
# ============================================================================

def test_validate_live_translation_passes() -> None:
    """Structural validation passes on a well-formed translation."""
    from translate import translate_page_body
    from validate_translation import validate_translation

    source = "Hello $x+y$ world. | A | B |\n|---|---|\n| 1 | 2 |\n"
    translated = translate_page_body(source, host=HOST, max_tokens=256)
    result = validate_translation(source, translated)
    assert result["valid"], f"Validation failed: {result['failures']}"


# ============================================================================
# Full pipeline smoke tests (ocr.py and translate.py modules only)
# ============================================================================

def test_ocr_images_multiple_pages() -> None:
    """ocr_images processes multiple images and adds page markers."""
    from ocr import ocr_images

    img_dir = Path("/tmp/lipi-live-test/multi")
    img_dir.mkdir(parents=True, exist_ok=True)
    from pdf_to_images import convert_pdf_to_images
    pages = convert_pdf_to_images(
        str(FIXTURES / "abks.pdf"), str(img_dir.parent),
        dpi=100, first_page=1, last_page=2,
    )

    result = ocr_images([str(p) for p in pages], host=HOST, max_tokens=512)
    assert "## page_0001.png" in result
    assert "## page_0002.png" in result
    parts = result.split("## ")
    assert len(parts) >= 3  # empty + page1 + page2


def test_run_ocr_pipeline_live(tmp_path: Path) -> None:
    """run_ocr_pipeline with real OCR produces output files."""
    from run_ocr import run_ocr_pipeline

    result = run_ocr_pipeline(
        str(FIXTURES / "abks.pdf"),
        str(tmp_path / "output"),
        pages="1-1",
        dpi=100,
        host=HOST,
        max_tokens=512,
    )

    raw = result["raw_md"].read_text()
    assert len(raw) > 100, f"Raw OCR too short: {len(raw)} chars"
    assert "## page_0001.png" in raw

    rendered = result["rendered_md"].read_text()
    assert "## page_0001.png" in rendered

    if not result.get("html"):
        pytest.skip("HTML renderer not available")
    html = result["html"][0].read_text()
    assert "<html" in html.lower() or "<!doctype" in html.lower()


def test_run_translate_pipeline_live(tmp_path: Path) -> None:
    """run_translate_pipeline with real OCR + translation produces all files."""
    from run_translate import run_translate_pipeline

    result = run_translate_pipeline(
        str(FIXTURES / "abks.pdf"),
        str(tmp_path / "output"),
        pages="1-1",
        dpi=100,
        host=HOST,
        max_tokens=512,
        source_language="english",
    )

    assert (tmp_path / "output" / "abks.ocr.raw.md").exists()
    assert (tmp_path / "output" / "abks.translated.raw.md").exists()
    assert (tmp_path / "output" / "validation_report.json").exists()

    report = json.loads((tmp_path / "output" / "validation_report.json").read_text())
    assert report["language_detected"] == "english"
    assert len(report["pages"]) == 1
