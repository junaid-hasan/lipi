"""Tests for scripts/blank_page_detector.py."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ============================================================================
# Helper: create synthetic images
# ============================================================================

def _create_blank_image(path: Path, size: tuple[int, int] = (100, 100)) -> None:
    """Create a pure white image."""
    from PIL import Image

    img = Image.new("L", size, 255)  # pure white
    img.save(str(path))


def _create_textured_image(path: Path, size: tuple[int, int] = (100, 100)) -> None:
    """Create an image with some variation (simulates content)."""
    from PIL import Image

    img = Image.new("L", size, 128)
    pixels = img.load()
    for y in range(size[1]):
        for x in range(size[0]):
            if (x + y) % 3 == 0:
                pixels[x, y] = 0 if (x // 10) % 2 == 0 else 255
    img.save(str(path))


# ============================================================================
# Tracer bullet: pure white image → blank
# ============================================================================

def test_pure_white_image_is_blank(tmp_path: Path) -> None:
    from blank_page_detector import detect_blank

    path = tmp_path / "white.png"
    _create_blank_image(path)
    is_blank, confidence = detect_blank(str(path))
    assert is_blank is True
    assert confidence >= 0.5


# ============================================================================
# Content image → not blank
# ============================================================================

def test_textured_image_is_not_blank(tmp_path: Path) -> None:
    from blank_page_detector import detect_blank

    path = tmp_path / "textured.png"
    _create_textured_image(path)
    is_blank, confidence = detect_blank(str(path))
    assert is_blank is False


# ============================================================================
# Edge cases
# ============================================================================

def test_small_image_no_crash(tmp_path: Path) -> None:
    """1x1 pixel image should not crash (edge case)."""
    from blank_page_detector import detect_blank

    path = tmp_path / "tiny.png"
    _create_blank_image(path, (1, 1))
    is_blank, confidence = detect_blank(str(path))
    # Should not crash, returns something
    assert isinstance(is_blank, bool)
    assert isinstance(confidence, float)


def test_nonexistent_file_raises(tmp_path: Path) -> None:
    from blank_page_detector import detect_blank

    with pytest.raises(FileNotFoundError):
        detect_blank(str(tmp_path / "does_not_exist.png"))


def test_confidence_is_meaningful(tmp_path: Path) -> None:
    """Blank images get high confidence; content images get low confidence."""
    from blank_page_detector import detect_blank

    blank_path = tmp_path / "white.png"
    _create_blank_image(blank_path)
    _, blank_conf = detect_blank(str(blank_path))

    content_path = tmp_path / "textured.png"
    _create_textured_image(content_path)
    _, content_conf = detect_blank(str(content_path))

    assert blank_conf > content_conf
