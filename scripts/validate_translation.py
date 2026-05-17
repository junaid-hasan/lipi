#!/usr/bin/env python3
"""Structural validation for translated markdown output."""

from __future__ import annotations

import re


# Configurable threshold for no-op (untranslated) detection
NOOP_SIMILARITY_THRESHOLD = 0.80  # 80% character similarity → flagged


def validate_translation(
    source: str,
    translated: str,
    *,
    check_noop: bool = True,
) -> dict:
    """Check structural integrity of *translated* against *source*.

    Parameters
    ----------
    check_noop:
        When False, skip the no-op (untranslated) similarity check.
        Should be False when source == target (translation skipped).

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

    # 5. No-op detection: did the model actually translate?
    if check_noop:
        _check_noop(source, translated, warnings)

    return {
        "valid": len(failures) == 0,
        "failures": failures,
        "warnings": warnings,
    }


def _normalize(text: str) -> str:
    """Normalize text: collapse whitespace, lowercase."""
    return re.sub(r"\s+", " ", text).strip().lower()


def _similarity(a: str, b: str) -> float:
    """Character-level similarity between two strings.

    Uses simple character-overlap ratio: number of matching positions
    divided by the length of the longer string.
    """
    norm_a = _normalize(a)
    norm_b = _normalize(b)

    if not norm_a and not norm_b:
        return 1.0
    if not norm_a or not norm_b:
        return 0.0

    max_len = max(len(norm_a), len(norm_b))
    # Count matching characters at aligned positions
    matches = sum(1 for i in range(min(len(norm_a), len(norm_b)))
                  if norm_a[i] == norm_b[i])
    return matches / max_len


def _check_noop(source: str, translated: str, warnings: list[str]) -> None:
    """Detect when the model echoed input instead of translating.

    If source and translated text are >80% character-identical after
    normalization, the translation is likely a no-op.
    """
    sim = _similarity(source, translated)
    if sim >= NOOP_SIMILARITY_THRESHOLD:
        warnings.append(
            f"likely_untranslated (source/target similarity={sim:.0%})"
        )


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
