#!/usr/bin/env python3
"""Calibrate the blank page detector against a directory of page images.

Prints per-image statistics and a summary so users can choose an
appropriate ``_BLANK_STD_THRESHOLD`` for their documents without
editing source code.

Usage:
  python3 scripts/calibrate_blank_detector.py ./pages/ --threshold 12.0
  python3 scripts/calibrate_blank_detector.py ./pages/ --threshold 8.0 --sort
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Import the script (same package)
from blank_page_detector import detect_blank, _BLANK_STD_THRESHOLD, _STD_CEILING


def calibrate(
    image_dir: str,
    *,
    threshold: float | None = None,
    sort: bool = False,
) -> None:
    """Run blank detection on every image in *image_dir* and print results."""
    directory = Path(image_dir)
    if not directory.is_dir():
        print(f"Error: '{image_dir}' is not a directory.", file=sys.stderr)
        sys.exit(1)

    images = sorted(
        p for p in directory.iterdir()
        if p.suffix.lower() in (".png", ".jpg", ".jpeg")
    )
    if not images:
        print(f"No PNG/JPEG images found in '{image_dir}'.", file=sys.stderr)
        sys.exit(1)

    # Temporarily override threshold if provided
    if threshold is not None:
        import blank_page_detector
        original = blank_page_detector._BLANK_STD_THRESHOLD
        blank_page_detector._BLANK_STD_THRESHOLD = threshold

    results: list[tuple[str, bool, float, float]] = []
    try:
        for img in images:
            is_blank, confidence = detect_blank(str(img))
            pixels = _compute_std_dev(str(img))
            results.append((img.name, is_blank, confidence, pixels))

        # Sort by std_dev if requested
        if sort:
            results.sort(key=lambda r: r[3])

        threshold_used = threshold if threshold is not None else _BLANK_STD_THRESHOLD
        blank_count = sum(1 for _, is_blank, _, _ in results if is_blank)
        content_count = len(results) - blank_count

        print(f"Threshold: {threshold_used:.1f}  |  "
              f"Blank: {blank_count}  |  Content: {content_count}  "
              f"|  Total: {len(results)}")
        print("-" * 72)
        print(f"{'File':<30} {'Std Dev':>8} {'Confidence':>10} {'Class':>10}")
        print("-" * 72)

        for name, is_blank, confidence, std_dev in results:
            label = "BLANK" if is_blank else "content"
            print(f"{name:<30} {std_dev:>8.2f} {confidence:>10.3f} {label:>10}")

        print("-" * 72)
        print(f"Blank pages:    {blank_count}")
        print(f"Content pages:  {content_count}")
        print(f"Default threshold: {_BLANK_STD_THRESHOLD:.1f}")
        if threshold is not None:
            print(f"Override threshold: {threshold:.1f}")

        # Quick guidance
        if content_count == 0:
            print("\n⚠  All pages classified as blank — threshold may be too high.")
        elif blank_count == 0:
            print("\n⚠  All pages classified as content — threshold may be too low.")
        elif blank_count > content_count * 3:
            print("\n⚠  Many pages classified as blank — consider a lower threshold.")

    finally:
        if threshold is not None:
            import blank_page_detector
            blank_page_detector._BLANK_STD_THRESHOLD = original


def _compute_std_dev(image_path: str) -> float:
    """Compute pixel standard deviation (same algorithm as detect_blank)."""
    from PIL import Image
    import numpy as np

    img = Image.open(image_path)
    if img.mode != "L":
        img = img.convert("L")
    width, height = img.size
    crop_x1 = int(width * 0.10)
    crop_y1 = int(height * 0.10)
    crop_x2 = int(width * 0.90)
    crop_y2 = int(height * 0.90)
    if crop_x2 <= crop_x1 or crop_y2 <= crop_y1:
        pixels = np.array(img, dtype=np.float64)
    else:
        cropped = img.crop((crop_x1, crop_y1, crop_x2, crop_y2))
        pixels = np.array(cropped, dtype=np.float64)
    return float(np.std(pixels))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Calibrate blank page detector against a set of page images."
    )
    parser.add_argument(
        "image_dir",
        help="Directory containing page images (PNG/JPEG).",
    )
    parser.add_argument(
        "--threshold", "-t",
        type=float,
        default=None,
        help=f"Override blank threshold (default: {_BLANK_STD_THRESHOLD:.1f}).",
    )
    parser.add_argument(
        "--sort", "-s",
        action="store_true",
        help="Sort output by standard deviation (ascending).",
    )
    args = parser.parse_args()

    calibrate(args.image_dir, threshold=args.threshold, sort=args.sort)


if __name__ == "__main__":
    main()
