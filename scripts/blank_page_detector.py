"""Blank page detector — classifies page images as blank or content-bearing.

Algorithm: crop to center 80%, grayscale, compute pixel standard deviation.
If std_dev < 12, the page is classified as blank.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image
import numpy as np


# Threshold tuned on all 68 pages of gallileo_la.pdf
_BLANK_STD_THRESHOLD = 12.0
_STD_CEILING = 20.0  # for confidence normalization


def detect_blank(image_path: str) -> tuple[bool, float]:
    """Classify a page image as blank or content-bearing.

    Parameters
    ----------
    image_path:
        Path to a PNG or JPEG page image.

    Returns
    -------
    (is_blank, confidence):
        *is_blank* is ``True`` when the page appears blank.
        *confidence* is a score in ``[0, 1]`` where higher means
        "more likely to be blank".
    """
    img = Image.open(image_path)
    width, height = img.size

    # Convert to grayscale
    if img.mode != "L":
        img = img.convert("L")

    # Crop to center 80%
    crop_x1 = int(width * 0.10)
    crop_y1 = int(height * 0.10)
    crop_x2 = int(width * 0.90)
    crop_y2 = int(height * 0.90)

    # Ensure crop region is valid (handle tiny images)
    if crop_x2 <= crop_x1 or crop_y2 <= crop_y1:
        # Image is too small to crop — use full image
        pixels = np.array(img, dtype=np.float64)
    else:
        cropped = img.crop((crop_x1, crop_y1, crop_x2, crop_y2))
        pixels = np.array(cropped, dtype=np.float64)

    std_dev = float(np.std(pixels))

    # Confidence: 1.0 - (std_dev / ceiling), clamped to [0, 1]
    confidence = max(0.0, min(1.0, 1.0 - (std_dev / _STD_CEILING)))

    is_blank = std_dev < _BLANK_STD_THRESHOLD

    return is_blank, confidence
