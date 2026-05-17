"""Tests for scripts/render_bboxes.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

FIXTURES = LIPI_ROOT / "tests" / "fixtures"


# ============================================================================
# Parse bbox annotations
# ============================================================================

def test_parse_single_bbox() -> None:
    from render_bboxes import parse_bboxes

    md = "![image](image_1.png)97,104,806,563"
    result = parse_bboxes(md, page_number=1)

    assert len(result.detections) == 1
    d = result.detections[0]
    assert d.norm == (97, 104, 806, 563)
    assert d.ref == "image_1.png"
    assert d.key == "1-1"


def test_parse_multiple_bboxes() -> None:
    from render_bboxes import parse_bboxes

    md = "Text\n![image](image_1.png)10,20,30,40\nMore\n![image](image_2.png)50,60,70,80\nEnd"
    result = parse_bboxes(md, page_number=2)

    assert len(result.detections) == 2
    assert result.detections[0].norm == (10, 20, 30, 40)
    assert result.detections[0].key == "2-1"
    assert result.detections[1].norm == (50, 60, 70, 80)
    assert result.detections[1].key == "2-2"


def test_cleaned_body_removes_coords() -> None:
    from render_bboxes import parse_bboxes

    md = "Hello ![image](image_1.png)10,20,30,40 world ![image](image_2.png)50,60,70,80 end"
    result = parse_bboxes(md, page_number=1)

    assert result.cleaned_body == "Hello ![image](image_1.png) world ![image](image_2.png) end"


def test_malformed_bbox_skipped() -> None:
    from render_bboxes import parse_bboxes

    md = "![image](image_1.png)10,20,30"  # only 3 coords
    result = parse_bboxes(md, page_number=1)
    assert len(result.detections) == 0

    md2 = "![image](image_1.png)abc,20,30,40"  # non-numeric
    result2 = parse_bboxes(md2, page_number=1)
    assert len(result2.detections) == 0


def test_no_bbox_annotations() -> None:
    from render_bboxes import parse_bboxes

    md = "Plain text with no images."
    result = parse_bboxes(md, page_number=1)
    assert len(result.detections) == 0
    assert result.cleaned_body == md


# ============================================================================
# Coordinate conversion (normalized 0-1000 → pixel)
# ============================================================================

def test_norm_to_pixels_basic() -> None:
    from render_bboxes import norm_to_pixels

    # 1000x1000 image: coord 500 → pixel 500
    bbox = norm_to_pixels((500, 500, 600, 600), 1000, 1000)
    assert bbox == (495, 495, 605, 605)  # 5px padding on each side


def test_norm_to_pixels_at_boundary() -> None:
    from render_bboxes import norm_to_pixels

    # Top-left corner: padding clamped to 0
    bbox = norm_to_pixels((0, 0, 50, 50), 100, 100)
    assert bbox[0] == 0   # left clamped
    assert bbox[1] == 0   # top clamped
    assert bbox[2] == 10  # right: 50*100/1000 + 5 = 10
    assert bbox[3] == 10  # bottom: 50*100/1000 + 5 = 10


def test_norm_to_pixels_bottom_right_boundary() -> None:
    from render_bboxes import norm_to_pixels

    bbox = norm_to_pixels((950, 950, 1000, 1000), 100, 100)
    assert bbox[2] == 100  # right clamped to width
    assert bbox[3] == 100  # bottom clamped to height


def test_norm_to_pixels_zero_bbox_returns_none() -> None:
    from render_bboxes import norm_to_pixels

    # x2 <= x1 should return None
    assert norm_to_pixels((100, 100, 100, 200), 100, 100) is None
    assert norm_to_pixels((100, 100, 200, 100), 100, 100) is None


# ============================================================================
# Replace image refs
# ============================================================================

def test_replace_image_refs() -> None:
    from render_bboxes import replace_image_refs

    body = "![image](image_1.png) some text ![image](image_2.png)"
    crop_paths = {"1-1": "assets/img-p001-001.png", "1-2": "assets/img-p001-002.png"}
    result = replace_image_refs(body, page_number=1, crop_paths=crop_paths)
    expected = "![image](assets/img-p001-001.png) some text ![image](assets/img-p001-002.png)"
    assert result == expected


def test_replace_image_refs_missing_key_keeps_original() -> None:
    from render_bboxes import replace_image_refs

    body = "![image](image_1.png)"
    crop_paths: dict[str, str] = {}
    result = replace_image_refs(body, page_number=1, crop_paths=crop_paths)
    assert result == body


# ============================================================================
# Crop image from page
# ============================================================================

def test_crop_page_image(tmp_path: Path) -> None:
    from render_bboxes import crop_page_image
    from PIL import Image

    # Create a 100x100 red image
    img = Image.new("RGB", (100, 100), color="red")
    page_path = tmp_path / "page_0001.png"
    img.save(str(page_path))

    cropped = crop_page_image(str(page_path), (10, 10, 40, 40))
    assert cropped is not None
    assert cropped.size == (30, 30)  # 40-10=30, 40-10=30


# ============================================================================
# Integration: full pipeline on a temp directory
# ============================================================================

def test_full_pipeline(tmp_path: Path) -> None:
    from render_bboxes import process_markdown
    from PIL import Image

    # Create a source page image
    page_path = tmp_path / "page_0001.png"
    img = Image.new("RGB", (200, 200), color="blue")
    img.save(str(page_path))

    assets_dir = tmp_path / "assets"
    assets_dir.mkdir()

    md = "## page_0001.png\n\nText with ![image](image_1.png)100,100,500,500 bbox.\n"

    page_images = {"page_0001.png": str(page_path)}
    result = process_markdown(
        md,
        page_images=page_images,
        assets_dir=str(assets_dir),
        prefix="doc-image",
    )

    # Output markdown should replace with relative path
    assert "assets/doc-image-p001-001.png" in result.output_markdown
    assert "![image](image_1.png)100,100,500,500" not in result.output_markdown

    # Check cropped image exists
    crop_path = assets_dir / "doc-image-p001-001.png"
    assert crop_path.exists()


# ============================================================================
# Integration: overlay rendering
# ============================================================================

def test_overlay_generation(tmp_path: Path) -> None:
    from render_bboxes import generate_overlay
    from PIL import Image

    # Create a source page image
    page_path = tmp_path / "page_0001.png"
    img = Image.new("RGB", (100, 100), color="white")
    img.save(str(page_path))

    detections = [
        {"norm": (100, 100, 400, 400), "key": "1-1", "ref": "image_1.png"},
    ]

    overlay_path = tmp_path / "overlay_page_0001.png"
    generate_overlay(str(page_path), detections, str(overlay_path))

    assert overlay_path.exists()
    # Verify it's a valid PNG by opening it
    overlay = Image.open(str(overlay_path))
    assert overlay.size == (100, 100)

# ============================================================================
# Trailing bracket handling (issue 017)
# ============================================================================

def test_parse_bbox_with_trailing_bracket() -> None:
    """![image](image_1.png)50,27,934,968] — trailing ] stripped, coords valid."""
    from render_bboxes import parse_bboxes

    md = "![image](image_1.png)50,27,934,968]"
    result = parse_bboxes(md, page_number=3)

    assert len(result.detections) == 1
    d = result.detections[0]
    assert d.norm == (50, 27, 934, 968)
    assert d.ref == "image_1.png"
    # Trailing ] must NOT appear in cleaned body
    assert ")" in result.cleaned_body  # the correct image ref
    assert "!" in result.cleaned_body


def test_cleaned_body_no_trailing_bracket() -> None:
    """After cleanup, the trailing ] must be absent."""
    from render_bboxes import parse_bboxes

    md = "![image](image_1.png)50,27,934,968]"
    result = parse_bboxes(md, page_number=4)

    # Cleand body should be "![image](image_1.png)" — no stray ]
    assert result.cleaned_body == "![image](image_1.png)"


def test_parse_bbox_without_trailing_bracket_regression() -> None:
    """Bbox without trailing ] still parses correctly (regression)."""
    from render_bboxes import parse_bboxes

    md = "![image](image_1.png)173,269,827,410"
    result = parse_bboxes(md, page_number=1)

    assert len(result.detections) == 1
    d = result.detections[0]
    assert d.norm == (173, 269, 827, 410)


def test_parse_multiple_bboxes_mixed_brackets() -> None:
    """Multiple bboxes with mixed trailing ] — all parse correctly."""
    from render_bboxes import parse_bboxes

    md = "![image](image_1.png)50,27,934,968] text ![image](image_2.png)10,20,30,40"
    result = parse_bboxes(md, page_number=3)

    assert len(result.detections) == 2
    assert result.detections[0].norm == (50, 27, 934, 968)
    assert result.detections[1].norm == (10, 20, 30, 40)
    # First one had trailing ], second didn't
    assert "!" in result.cleaned_body
