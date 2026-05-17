"""Tests for scripts/math_validator.py."""

from __future__ import annotations

import sys
from pathlib import Path

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ============================================================================
# Empty and no-math cases
# ============================================================================

def test_empty_string_is_valid() -> None:
    from math_validator import validate_math

    valid, reason = validate_math("")
    assert valid is True
    assert reason == "" or "balanced" in reason.lower()


def test_no_math_is_valid() -> None:
    """Page 21 fixture pattern: 0 $$, 0 $ → valid."""
    from math_validator import validate_math

    body = "Just some plain text with no math delimiters at all."
    valid, reason = validate_math(body)
    assert valid is True


def test_balanced_math_is_valid() -> None:
    """0 $$, 58 $ singles (even) → valid (abks page 1 pattern)."""
    from math_validator import validate_math

    # 29 inline math expressions = 58 single $ (even)
    inline_pairs = " ".join(f"$x_{{{i}}}$" for i in range(29))
    body = f"Inline math: {inline_pairs} and some text."
    valid, reason = validate_math(body)
    assert valid is True


def test_balanced_display_math_is_valid() -> None:
    """Even count of $$ and $ → valid."""
    from math_validator import validate_math

    body = "Display $$x^2$$ and inline $y$ is balanced $$a+b$$ here."
    valid, reason = validate_math(body)
    assert valid is True


def test_even_doubledollar_and_singles_valid() -> None:
    """2 $$ blocks + 2 $ singles → both even → valid."""
    from math_validator import validate_math

    body = "$$A$$ text $x$ text $$B$$ $y$"
    valid, reason = validate_math(body)
    assert valid is True


# ============================================================================
# Invalid: unbalanced display math (odd $$)
# ============================================================================

def test_odd_doubledollar_is_invalid() -> None:
    """5 $$ (odd) → invalid (abks page 6 pattern)."""
    from math_validator import validate_math

    body = "$$a$$ $$b$$ $$c$$ $$d$$ $$e"  # 5 $$, last unclosed
    valid, reason = validate_math(body)
    assert valid is False
    assert "$$" in reason.lower()


def test_odd_doubledollar_truncated_eq() -> None:
    """5 $$ with truncated \\math (abks page 19 pattern)."""
    from math_validator import validate_math

    body = "$$x^2$$ $$y^3$$ and then $$\\math"
    valid, reason = validate_math(body)
    assert valid is False
    assert "$$" in reason.lower()


# ============================================================================
# Invalid: unbalanced inline math (odd $)
# ============================================================================

def test_odd_inline_dollar_is_invalid() -> None:
    """Odd count of single $ → invalid."""
    from math_validator import validate_math

    body = "Math $a+b$ and $c+d here."  # 3 singles, odd
    valid, reason = validate_math(body)
    assert valid is False
    assert "$" in reason.lower()


# ============================================================================
# Invalid: both unbalanced
# ============================================================================

def test_both_odd_reports_both() -> None:
    """Both odd $$ and odd $ → invalid, reports both issues."""
    from math_validator import validate_math

    body = "$$a $$b $$c $d"  # 3 $$ (odd), 1 $ single (odd)
    valid, reason = validate_math(body)
    assert valid is False
    assert "$$" in reason.lower()
    assert "$" in reason.lower()
