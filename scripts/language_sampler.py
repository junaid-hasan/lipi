#!/usr/bin/env python3
"""Language-detection page sampler — picks representative pages via seeded LCG.

Ported from TypeScript: tools/amsart-markdown-viewer/src/languageSampler/
"""

from __future__ import annotations

from typing import Protocol


# ---------------------------------------------------------------------------
# Seeded RNG (LCG — ported from the TS version)
# ---------------------------------------------------------------------------

class SeededRng(Protocol):
    """Protocol for a seeded pseudo-random number generator."""

    def next(self) -> float:
        """Return a float in [0, 1)."""
        ...


class _LcgRng:
    """LCG with constants matching the TypeScript implementation."""

    def __init__(self, seed: int) -> None:
        self._state = seed

    def next(self) -> float:
        self._state = (self._state * 1664525 + 1013904223) & 0x7FFFFFFF
        return self._state / 0x7FFFFFFF


def create_seeded_rng(seed: int) -> SeededRng:
    """Create a deterministic seeded pseudo-random number generator.

    Same seed always produces the same sequence.
    """
    return _LcgRng(seed)


# ---------------------------------------------------------------------------
# Page sampler
# ---------------------------------------------------------------------------

PageSummary = dict  # expected shape: {"body": str}


def _pick_random_int(min_val: int, max_val: int, rng: SeededRng) -> int:
    """Pick a random integer in [min, max] inclusive."""
    return min_val + int(rng.next() * (max_val - min_val + 1))


def sample_pages_for_language_detection(
    pages: list[PageSummary],
    rng: SeededRng | None = None,
) -> str:
    """Pick representative pages for language detection.

    - ≤3 pages: concatenate all bodies.
    - >3 pages: pick one random page from each of three regions:
        Front  — pages 0..3
        Middle — centered at floor(N/2), ±2 pages
        Back   — pages N-4 .. N-1

    Returns bodies joined with ``\\n\\n``.
    """
    if not pages:
        return ""

    if len(pages) <= 3:
        return "\n\n".join(p["body"] for p in pages)

    M = len(pages)
    if rng is None:
        import time
        rng = create_seeded_rng(int(time.time() * 1000))

    # Region boundaries
    first_start = 0
    first_end = min(3, M - 1)

    mid_center = M // 2
    mid_start = max(0, mid_center - 2)
    mid_end = min(M - 1, mid_center + 1)

    last_start = max(0, M - 4)
    last_end = M - 1

    first_idx = _pick_random_int(first_start, first_end, rng)
    mid_idx = _pick_random_int(mid_start, mid_end, rng)
    last_idx = _pick_random_int(last_start, last_end, rng)

    selected = [
        pages[first_idx]["body"],
        pages[mid_idx]["body"],
        pages[last_idx]["body"],
    ]
    return "\n\n".join(selected)


def sample_pages_for_language_detection_multi(
    pages: list[PageSummary],
    rng: SeededRng | None = None,
) -> list[str]:
    """Pick representative pages for language detection as separate samples.

    Returns a list of individual page body strings (not concatenated):
    - Empty list → empty list
    - 1 page → [body] (single-element list)
    - 2-3 pages → list of all bodies
    - >3 pages → [front_body, middle_body, back_body] (3-element list)

    This mirrors the region-picking logic of sample_pages_for_language_detection
    but returns separate samples for multi-sample agreement checking.
    """
    if not pages:
        return []

    if len(pages) <= 3:
        return [p["body"] for p in pages]

    M = len(pages)
    if rng is None:
        import time
        rng = create_seeded_rng(int(time.time() * 1000))

    # Region boundaries (same as single-sample version)
    first_start = 0
    first_end = min(3, M - 1)

    mid_center = M // 2
    mid_start = max(0, mid_center - 2)
    mid_end = min(M - 1, mid_center + 1)

    last_start = max(0, M - 4)
    last_end = M - 1

    first_idx = _pick_random_int(first_start, first_end, rng)
    mid_idx = _pick_random_int(mid_start, mid_end, rng)
    last_idx = _pick_random_int(last_start, last_end, rng)

    return [
        pages[first_idx]["body"],
        pages[mid_idx]["body"],
        pages[last_idx]["body"],
    ]
