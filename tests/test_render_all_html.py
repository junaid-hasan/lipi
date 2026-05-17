"""Tests for scripts/render_all_html.py."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


def test_page_marker_followed_by_image_has_blank_line() -> None:
    """The preprocessor adds a blank line after page marker <div> tag.

    Without this, CommonMark treats the image markdown as raw HTML
    (gallileo page 1, 3, 7 issues).
    """
    from render_all_html import _preprocess_markdown

    md = "## page_0001.png\n![image](image_1.png)"
    result = _preprocess_markdown(md)
    # After </div>, there must be a blank line (consecutive \n\n) before any
    # following markdown content.
    assert result.startswith('<div class="page-label">Page 1</div>\n\n!')


def test_page_marker_followed_by_text_still_works() -> None:
    """Page marker followed by text still renders correctly (regression)."""
    from render_all_html import _preprocess_markdown

    md = "## page_0002.png\nSome text here."
    result = _preprocess_markdown(md)
    assert result.startswith('<div class="page-label">Page 2</div>\n\nS')


def test_two_page_markers_sequential() -> None:
    """Two consecutive page markers are both replaced correctly."""
    from render_all_html import _preprocess_markdown

    md = "## page_0001.png\n![image](img.png)\n\n## page_0002.png\nMore text."
    result = _preprocess_markdown(md)
    assert result.count('<div class="page-label">') == 2
    # Both page divs are followed by blank lines before next content
    assert '<div class="page-label">Page 1</div>\n\n!' in result
    assert '<div class="page-label">Page 2</div>\n\nM' in result


# ============================================================================
# Pandoc preprocessor (strips page markers entirely)
# ============================================================================

def test_preprocess_pandoc_strips_page_markers() -> None:
    """_preprocess_pandoc removes ## page_NNNN.png lines entirely."""
    from render_all_html import _preprocess_pandoc

    md = "Some text.\n## page_0001.png\nMore text.\n## page_0002.png\nEnd."
    result = _preprocess_pandoc(md)
    assert "## page_" not in result
    assert "Page 1" not in result
    assert "Page 2" not in result
    assert "Some text." in result
    assert "More text." in result
    assert "End." in result


def test_preprocess_pandoc_no_labels_in_output() -> None:
    """_preprocess_pandoc output has zero <div class=\"page-label\"> tags."""
    from render_all_html import _preprocess_pandoc

    md = "## page_0019.png\nContent here.\n## page_0020.png\nFinal text."
    result = _preprocess_pandoc(md)
    assert '<div class="page-label">' not in result
    assert '## page_' not in result
    assert "Content here." in result
    assert "Final text." in result


def test_preprocess_pandoc_keeps_image_after_marker() -> None:
    """Regression: page marker stripping preserves images immediately after markers (issue 016)."""
    from render_all_html import _preprocess_pandoc

    md = "## page_0001.png\n![image](image_1.png)\nMore text."
    result = _preprocess_pandoc(md)
    assert "![image](image_1.png)" in result
    assert "## page_" not in result
    assert "More text." in result


def test_preprocess_pandoc_keeps_text_flow_continuous() -> None:
    """Document content flows continuously — no page breaks visible."""
    from render_all_html import _preprocess_pandoc

    md = "First paragraph.\n\n## page_0002.png\n\nSecond paragraph.\n\n## page_0003.png\n\nThird paragraph."
    result = _preprocess_pandoc(md)
    assert "## page_" not in result
    assert "page-label" not in result.lower()
    # Paragraphs should still be separated by blank lines
    assert "First paragraph." in result
    assert "Second paragraph." in result
    assert "Third paragraph." in result


# ============================================================================
# Dark mode toggle (Node HTML output)
# ============================================================================

def test_node_html_contains_theme_toggle(tmp_path: Path) -> None:
    """Generated Node HTML contains toggle button and theme script."""
    import subprocess
    import shutil

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    md = tmp_path / "test.md"
    md.write_text("# Hello\n\nSome content here.")

    html_out = tmp_path / "test.html"
    result = subprocess.run(
        [node, str(SCRIPTS / "render_html.js"), str(md), "--output", str(html_out)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr

    html = html_out.read_text()
    assert 'id="theme-toggle"' in html
    assert "lipi-theme" in html
    assert "localStorage" in html
    assert "matchMedia" in html


def test_node_html_dark_flag_sets_initial_theme(tmp_path: Path) -> None:
    """--dark flag sets data-theme=\"dark\" on <html>."""
    import subprocess
    import shutil

    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")

    md = tmp_path / "test.md"
    md.write_text("# Dark test")

    html_out = tmp_path / "test.html"
    result = subprocess.run(
        [node, str(SCRIPTS / "render_html.js"), str(md), "--output", str(html_out), "--dark"],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr

    html = html_out.read_text()
    # The <html> tag should have data-theme="dark"
    assert 'data-theme="dark"' in html
    # Toggle button should still be present
    assert 'id="theme-toggle"' in html
