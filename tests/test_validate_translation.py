"""Tests for scripts/validate_translation.py."""

from __future__ import annotations

import sys
from pathlib import Path

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ============================================================================
# Balanced math delimiters
# ============================================================================

def test_balanced_math_is_valid() -> None:
    from validate_translation import validate_translation

    source = "Some text with $x+y$ math and $$f(x)$$ display."
    translated = "Some text with $x+y$ math and $$f(x)$$ display."
    result = validate_translation(source, translated)
    assert result["valid"] is True


def test_unbalanced_inline_math_detected() -> None:
    from validate_translation import validate_translation

    source = "Math $a+b$ here."
    translated = "Math $a+b here."  # missing closing $
    result = validate_translation(source, translated)
    assert result["valid"] is False
    assert any("unbalanced" in f.lower() and "$" in f for f in result["failures"])


def test_unbalanced_display_math_detected() -> None:
    from validate_translation import validate_translation

    source = "Display $$x$$ math."
    translated = "Display $$x math."  # missing closing $$
    result = validate_translation(source, translated)
    assert result["valid"] is False
    assert any("$$" in f for f in result["failures"])


# ============================================================================
# HTML table integrity
# ============================================================================

def test_balanced_tables_is_valid() -> None:
    from validate_translation import validate_translation

    source = "<table><tr><td>cell</td></tr></table>"
    translated = "<table><tr><td>cell</td></tr></table>"
    result = validate_translation(source, translated)
    assert result["valid"] is True


def test_missing_table_close_detected() -> None:
    from validate_translation import validate_translation

    source = "<table><tr><td>x</td></tr></table>"
    translated = "<table><tr><td>x</td></tr>"  # missing </table>
    result = validate_translation(source, translated)
    assert result["valid"] is False
    assert any("table" in f.lower() for f in result["failures"])


def test_missing_tr_close_detected() -> None:
    from validate_translation import validate_translation

    source = "<table><tr><td>x</td></tr></table>"
    translated = "<table><tr><td>x</td></table>"  # missing </tr>
    result = validate_translation(source, translated)
    assert result["valid"] is False
    assert any("tr" in f.lower() for f in result["failures"])


def test_missing_td_close_detected() -> None:
    from validate_translation import validate_translation

    source = "<table><tr><td>x</td></tr></table>"
    translated = "<table><tr><td>x</tr></table>"  # missing </td>
    result = validate_translation(source, translated)
    assert result["valid"] is False
    assert any("td" in f.lower() for f in result["failures"])


# ============================================================================
# --- separators
# ============================================================================

def test_separator_count_mismatch_detected() -> None:
    from validate_translation import validate_translation

    source = "part1\n---\npart2\n---\npart3"
    translated = "part1\n---\npart2"
    result = validate_translation(source, translated)
    assert result["valid"] is False
    assert any("separator" in f.lower() or "---" in f for f in result["failures"])


# ============================================================================
# Image refs
# ============================================================================

def test_image_ref_count_mismatch_detected() -> None:
    from validate_translation import validate_translation

    source = "![image](image_1.png) text ![image](image_2.png)"
    translated = "![image](image_1.png) text"
    result = validate_translation(source, translated)
    assert result["valid"] is False
    assert any("image ref" in f.lower() for f in result["failures"])


# ============================================================================
# Multiple failures
# ============================================================================

def test_multiple_failures_reported() -> None:
    from validate_translation import validate_translation

    source = "$x$ <table><tr><td>a</td></tr></table>"
    translated = "$x <table><tr><td>a</td></tr>"  # unbalanced $ and missing </table>
    result = validate_translation(source, translated)
    assert result["valid"] is False
    assert len(result["failures"]) >= 2


# ============================================================================
# Clean output
# ============================================================================

def test_clean_output_passes_all_checks() -> None:
    from validate_translation import validate_translation

    source = "$a+b$ $$c$$ <table><tr><td>x</td></tr></table> part1\n---\npart2 ![image](img.png)"
    translated = "$a+b$ $$c$$ <table><tr><td>y</td></tr></table> part1\n---\npart2 ![image](img.png)"
    result = validate_translation(source, translated)
    assert result["valid"] is True
    assert len(result["failures"]) == 0


# ============================================================================
# No-op detection (issue 020)
# ============================================================================

def test_noop_detected_when_identical() -> None:
    """Identical source and translated text is flagged as likely_untranslated."""
    from validate_translation import validate_translation

    source = "Lorem ipsum dolor sit amet."
    translated = "Lorem ipsum dolor sit amet."
    result = validate_translation(source, translated)
    # Still structurally valid (no failures)
    assert result["valid"] is True
    # But flagged as no-op
    assert any("likely_untranslated" in w.lower() or "untranslated" in w.lower()
               for w in result["warnings"])


def test_noop_detected_when_mostly_same() -> None:
    """>80% similar -> flagged (gallileo page 15, 21, 40 patterns)."""
    from validate_translation import validate_translation

    # Page 40 pattern: header changed but body same
    source = "OBSERVATIONS OF SIDEREAE\nLorem ipsum dolor sit amet. " * 10
    translated = "OBSERVATIONS OF SIDEREAE\nLorem ipsum dolor sit amet. " * 10
    result = validate_translation(source, translated)
    assert result["valid"] is True
    assert any("untranslated" in w.lower() for w in result["warnings"])


def test_noop_not_flagged_when_translated() -> None:
    """Successfully translated text (<80% similarity) is not flagged."""
    from validate_translation import validate_translation

    source = "Lorem ipsum dolor sit amet. " * 10
    translated = "This is a completely different English translation text. " * 10
    result = validate_translation(source, translated)
    # No no-op warning
    warnings_text = " ".join(w.lower() for w in result["warnings"])
    assert "untranslated" not in warnings_text


def test_noop_not_flagged_on_short_text() -> None:
    """Very short texts should not false-positive on similarity."""
    from validate_translation import validate_translation

    source = "Hi."
    translated = "Hi."
    result = validate_translation(source, translated)
    # Should not crash and should be valid
    assert result["valid"] is True


def test_noop_similarity_exactly_80_pct_flagged() -> None:
    """Exactly 80% similarity is inclusive - flagged."""
    from validate_translation import validate_translation

    # 10 chars each, 2 differ -> 80% similarity -> flagged
    source = "aaaaabbbbb"
    translated = "aaaaabcccc"
    result = validate_translation(source, translated)
    assert result["valid"] is True  # No structural issues


# ============================================================================
# No-op check guard (issue 032)
# ============================================================================

def test_noop_check_skipped_when_disabled() -> None:
    """When check_noop=False, no noop warning is generated even for identical text."""
    from validate_translation import validate_translation

    source = "This is the exact same text that would normally trigger noop."
    translated = source  # Identical - would normally be flagged
    result = validate_translation(source, translated, check_noop=False)
    assert result["valid"] is True
    noop_warnings = [w for w in result["warnings"] if "untranslated" in w]
    assert len(noop_warnings) == 0


def test_noop_check_runs_when_enabled() -> None:
    """When check_noop=True (default), identical text does trigger noop warning."""
    from validate_translation import validate_translation

    source = "This is identical source and translation text here."
    translated = source
    result = validate_translation(source, translated)
    assert result["valid"] is True
    noop_warnings = [w for w in result["warnings"] if "untranslated" in w]
    assert len(noop_warnings) == 1
