"""Math delimiter validator — checks per-page OCR markdown for balanced math."""

from __future__ import annotations


def validate_math(markdown: str) -> tuple[bool, str]:
    """Check that math delimiters (``$`` and ``$$``) are balanced.

    Returns ``(valid, reason)`` where *valid* is ``True`` when all delimiters
    are balanced, and *reason* describes the first failure when invalid.
    """
    total_dollars = markdown.count("$")
    doubledollar_count = markdown.count("$$")

    # Single $ count = total $ minus those used in $$
    single_count = total_dollars - 2 * doubledollar_count

    issues: list[str] = []

    if doubledollar_count % 2 != 0:
        issues.append(
            f"Unbalanced display math ($$): {doubledollar_count} occurrences"
        )

    if single_count % 2 != 0:
        issues.append(
            f"Unbalanced inline math ($): {single_count} occurrences"
        )

    if issues:
        return (False, "; ".join(issues))

    return (True, "")
