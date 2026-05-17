#!/usr/bin/env python3
"""Structural validation for translated markdown output."""

from __future__ import annotations

import re


def validate_translation(source: str, translated: str) -> dict:
    """Check structural integrity of *translated* against *source*.

    Returns:
        ``{valid: bool, failures: [str], warnings: [str]}``
    """
    failures: list[str] = []
    warnings: list[str] = []

    # 1. Math delimiters balanced
    _check_math(translated, failures)

    # 2. HTML table tags balanced
    _check_tables(translated, failures)

    # 3. Separator count preserved
    _check_separators(source, translated, failures)

    # 4. Image refs preserved
    _check_image_refs(source, translated, failures)

    return {
        "valid": len(failures) == 0,
        "failures": failures,
        "warnings": warnings,
    }


def _check_math(text: str, failures: list[str]) -> None:
    """Verify inline $ and display $$ are balanced."""
    # Count single $ (excluding $$)
    # Strategy: replace $$ with nothing, then count remaining $
    without_display = text.replace("$$", "")
    dollar_count = without_display.count("$")
    if dollar_count % 2 != 0:
        failures.append(f"Unbalanced inline math ($): {dollar_count} occurrences")

    # Count $$
    display_count = text.count("$$")
    if display_count % 2 != 0:
        failures.append(f"Unbalanced display math ($$): {display_count} occurrences")


def _check_tables(text: str, failures: list[str]) -> None:
    """Verify HTML table tags are balanced."""
    tags = ["table", "tr", "td", "th"]
    for tag in tags:
        open_count = len(re.findall(rf"<{tag}[>\s]", text, re.IGNORECASE))
        close_count = len(re.findall(rf"</{tag}>", text, re.IGNORECASE))
        if open_count != close_count:
            failures.append(
                f"Unbalanced <{tag}>: {open_count} open, {close_count} close"
            )


def _check_separators(source: str, translated: str, failures: list[str]) -> None:
    """Verify --- separator counts match between source and translated."""
    # Count --- lines (lines that are exactly --- or start with ---)
    src_count = len(re.findall(r"^---\s*$", source, re.MULTILINE))
    tgt_count = len(re.findall(r"^---\s*$", translated, re.MULTILINE))
    if src_count != tgt_count:
        failures.append(
            f"Separator (---) count mismatch: source={src_count}, translated={tgt_count}"
        )


def _check_image_refs(source: str, translated: str, failures: list[str]) -> None:
    """Verify image reference count is preserved."""
    src_count = source.count("![image](")
    tgt_count = translated.count("![image](")
    if src_count != tgt_count:
        failures.append(
            f"Image ref count mismatch: source={src_count}, translated={tgt_count}"
        )
