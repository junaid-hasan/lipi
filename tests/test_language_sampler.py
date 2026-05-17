"""Tests for scripts/language_sampler.py — ported from languageSampler.test.ts."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Sequence

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_pages(bodies: list[str]) -> list[dict]:
    """Build the page list shape used by the sampler ({body: str})."""
    return [{"body": b} for b in bodies]


# ============================================================================
# Test cases (matching languageSampler.test.ts)
# ============================================================================

def test_empty_array_returns_empty() -> None:
    from language_sampler import sample_pages_for_language_detection

    assert sample_pages_for_language_detection([]) == ""


def test_single_page_returns_its_body() -> None:
    from language_sampler import sample_pages_for_language_detection

    pages = _make_pages(["Hello, world!"])
    assert sample_pages_for_language_detection(pages) == "Hello, world!"


def test_two_pages_concatenated() -> None:
    from language_sampler import sample_pages_for_language_detection

    pages = _make_pages(["Page one content.", "Page two content."])
    assert sample_pages_for_language_detection(pages) == "Page one content.\n\nPage two content."


def test_three_pages_concatenated() -> None:
    from language_sampler import sample_pages_for_language_detection

    pages = _make_pages(["First page.", "Second page.", "Third page."])
    assert sample_pages_for_language_detection(pages) == "First page.\n\nSecond page.\n\nThird page."


def test_20_pages_returns_3_distinct_bodies() -> None:
    from language_sampler import sample_pages_for_language_detection, create_seeded_rng

    pages = _make_pages([f"Page {i + 1} content." for i in range(20)])
    rng = create_seeded_rng(42)
    result = sample_pages_for_language_detection(pages, rng)

    parts = result.split("\n\n")
    assert len(parts) == 3

    # Each part should be a page body we recognize
    for part in parts:
        assert part.startswith("Page ")
        assert part.endswith(" content.")
        num = int(part.split()[1])
        assert 1 <= num <= 20

    # The three parts should come from different pages (no duplicates)
    indices = [int(p.split()[1]) for p in parts]
    assert len(set(indices)) == 3


def test_front_region_constraint() -> None:
    from language_sampler import sample_pages_for_language_detection, create_seeded_rng

    pages = _make_pages([f"Page {i}" for i in range(20)])

    for seed in range(20):
        rng = create_seeded_rng(seed)
        result = sample_pages_for_language_detection(pages, rng)
        first_body = result.split("\n\n")[0]
        idx = int(first_body.split()[1])
        assert 0 <= idx <= 3


def test_middle_region_constraint() -> None:
    from language_sampler import sample_pages_for_language_detection, create_seeded_rng

    M = 20
    pages = _make_pages([f"Page {i}" for i in range(M)])

    for seed in range(20):
        rng = create_seeded_rng(seed)
        result = sample_pages_for_language_detection(pages, rng)
        middle_body = result.split("\n\n")[1]
        idx = int(middle_body.split()[1])
        assert 8 <= idx <= 11


def test_back_region_constraint() -> None:
    from language_sampler import sample_pages_for_language_detection, create_seeded_rng

    M = 20
    pages = _make_pages([f"Page {i}" for i in range(M)])

    for seed in range(20):
        rng = create_seeded_rng(seed)
        result = sample_pages_for_language_detection(pages, rng)
        last_body = result.split("\n\n")[2]
        idx = int(last_body.split()[1])
        assert 16 <= idx <= 19


def test_deterministic_with_same_seed() -> None:
    from language_sampler import sample_pages_for_language_detection, create_seeded_rng

    pages = _make_pages([f"Content {i}" for i in range(20)])

    rng1 = create_seeded_rng(123)
    rng2 = create_seeded_rng(123)
    result1 = sample_pages_for_language_detection(pages, rng1)
    result2 = sample_pages_for_language_detection(pages, rng2)
    assert result1 == result2


def test_exactly_4_pages_boundary() -> None:
    from language_sampler import sample_pages_for_language_detection, create_seeded_rng

    pages = _make_pages([f"Page {i}" for i in range(4)])
    rng = create_seeded_rng(7)
    result = sample_pages_for_language_detection(pages, rng)

    parts = result.split("\n\n")
    assert len(parts) == 3

    for part in parts:
        assert part.startswith("Page ")
