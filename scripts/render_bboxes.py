#!/usr/bin/env python3
"""Parse LightOnOCR bbox annotations, crop regions, and replace placeholders."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------

BboxNorm = tuple[int, int, int, int]  # (x1, y1, x2, y2) in [0, 1000]


@dataclass
class Detection:
    key: str
    ref: str
    norm: BboxNorm


@dataclass
class ParseResult:
    cleaned_body: str
    detections: list[Detection] = field(default_factory=list)


@dataclass
class ProcessResult:
    output_markdown: str
    cropped_paths: dict[str, str]  # key → relative asset path


# ---------------------------------------------------------------------------
# Regex patterns
# ---------------------------------------------------------------------------

# Matches: ![image](image_N.png)X1,Y1,X2,Y2
_BBOX_INLINE_PATTERN = re.compile(
    r"!\[image\]\((image_\d+\.png)\)\s*(\d+),(\d+),(\d+),(\d+)\]?"
)

_IMAGE_REF_PATTERN = re.compile(r"!\[image\]\((image_\d+\.png)\)")


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_bboxes(markdown: str, page_number: int) -> ParseResult:
    """Extract bbox annotations from *markdown* and remove coordinate numbers.

    Returns a cleaned body (coords stripped) and a list of detections.
    """
    detections: list[Detection] = []
    ordinal = 0

    def _replacer(m: re.Match) -> str:
        nonlocal ordinal
        ref = m.group(1)
        try:
            x1, y1, x2, y2 = int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
        except (ValueError, IndexError):
            return m.group(0)

        index_match = re.search(r"image_(\d+)\.png", ref)
        index = index_match.group(1) if index_match else str(ordinal)
        key = f"{page_number}-{index}"
        ordinal += 1
        detections.append(Detection(key=key, ref=ref, norm=(x1, y1, x2, y2)))
        return f"![image]({ref})"

    cleaned = _BBOX_INLINE_PATTERN.sub(_replacer, markdown)
    return ParseResult(cleaned_body=cleaned, detections=detections)


# ---------------------------------------------------------------------------
# Coordinate conversion
# ---------------------------------------------------------------------------

def clamp_bbox(norm: BboxNorm) -> BboxNorm | None:
    """Clamp coordinates to [0, 1000]. Returns None if bbox is invalid."""
    x1 = max(0, min(1000, norm[0]))
    y1 = max(0, min(1000, norm[1]))
    x2 = max(0, min(1000, norm[2]))
    y2 = max(0, min(1000, norm[3]))
    if x2 <= x1 or y2 <= y1:
        return None
    return (x1, y1, x2, y2)


def norm_to_pixels(norm: BboxNorm, width: int, height: int) -> tuple[int, int, int, int] | None:
    """Convert normalized [0,1000] coords to pixel bbox with 5px padding.

    Returns (left, top, right, bottom) or None if bbox is invalid.
    """
    clamped = clamp_bbox(norm)
    if clamped is None:
        return None

    padding = 5
    left = max(0, int(clamped[0] * width / 1000) - padding)
    top = max(0, int(clamped[1] * height / 1000) - padding)
    right = min(width, int(clamped[2] * width / 1000) + padding)
    bottom = min(height, int(clamped[3] * height / 1000) + padding)

    if right <= left or bottom <= top:
        return None
    return (left, top, right, bottom)


# ---------------------------------------------------------------------------
# Image cropping
# ---------------------------------------------------------------------------

def crop_page_image(
    page_image_path: str, pixel_bbox: tuple[int, int, int, int]
) -> Image.Image | None:
    """Crop *pixel_bbox* from *page_image_path* and return the sub-image."""
    img = Image.open(page_image_path)
    left, top, right, bottom = pixel_bbox
    if left >= img.width or top >= img.height:
        return None
    return img.crop((left, top, min(right, img.width), min(bottom, img.height)))


# ---------------------------------------------------------------------------
# Reference replacement
# ---------------------------------------------------------------------------

def replace_image_refs(
    body: str, page_number: int, crop_paths: dict[str, str]
) -> str:
    """Replace ``![image](image_N.png)`` with cropped asset paths."""

    def _replacer(m: re.Match) -> str:
        ref = m.group(1)
        index_match = re.search(r"image_(\d+)\.png", ref)
        if not index_match:
            return m.group(0)
        key = f"{page_number}-{index_match.group(1)}"
        new_path = crop_paths.get(key)
        if new_path:
            return f"![image]({new_path})"
        return m.group(0)

    return _IMAGE_REF_PATTERN.sub(_replacer, body)


# ---------------------------------------------------------------------------
# Overlay generation
# ---------------------------------------------------------------------------

def generate_overlay(
    page_image_path: str,
    detections: list[dict],
    output_path: str,
) -> None:
    """Draw bbox rectangles on a copy of the page image and save to *output_path*."""
    img = Image.open(page_image_path).convert("RGBA")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    colors = ["red", "blue", "green", "orange", "purple", "cyan", "magenta", "yellow"]
    for i, det in enumerate(detections):
        norm = det["norm"]
        pix = norm_to_pixels(norm, img.width, img.height)
        if pix is None:
            continue
        color = colors[i % len(colors)]
        draw.rectangle(pix, outline=color, width=2)
        # Label
        draw.text((pix[0] + 2, pix[1] + 2), det.get("key", str(i)), fill=color)

    combined = Image.alpha_composite(img.convert("RGBA"), overlay)
    combined.save(output_path)


# ---------------------------------------------------------------------------
# Full pipeline
# ---------------------------------------------------------------------------

def process_markdown(
    markdown: str,
    *,
    page_images: dict[str, str],  # page marker → image path
    assets_dir: str,
    prefix: str = "doc-image",
) -> ProcessResult:
    """Process OCR markdown: parse bboxes, crop, save, and replace refs.

    Parameters
    ----------
    markdown:
        Raw OCR output with bbox annotations.
    page_images:
        Mapping of page marker (e.g. ``page_0001.png``) to source image path.
    assets_dir:
        Directory to save cropped images.
    prefix:
        Filename prefix for cropped images.
    """
    assets = Path(assets_dir)
    assets.mkdir(parents=True, exist_ok=True)

    # Split by page markers
    page_pattern = re.compile(r"^## (page_\d+\.png)\s*$", re.MULTILINE)
    parts = page_pattern.split(markdown)

    # parts[0] is text before first marker (if any), then alternating marker, body
    output_parts: list[str] = []
    crop_paths: dict[str, str] = {}

    # parts[0] is text before the first marker (often empty).
    # After that, parts alternate: captured marker, then body text.
    start = 0
    if parts[0].strip():
        output_parts.append(parts[0].strip())
        start = 1
    else:
        start = 1  # skip empty leading text

    idx = start
    while idx + 1 < len(parts):
        marker = parts[idx]
        body = parts[idx + 1]
        idx += 2

        output_parts.append(f"## {marker}")

        page_num = _extract_page_number(marker)
        result = parse_bboxes(body, page_num)

        # Crop and save each detection
        source_path = page_images.get(marker)
        if source_path and result.detections:
            for det in result.detections:
                pix = norm_to_pixels(det.norm, _get_image_size(source_path)[0], _get_image_size(source_path)[1])
                if pix is None:
                    continue
                cropped = crop_page_image(source_path, pix)
                if cropped is None:
                    continue

                asset_name = f"{prefix}-p{page_num:03d}-{_det_index(det.key):03d}.png"
                asset_path = assets / asset_name
                cropped.save(str(asset_path))
                crop_paths[det.key] = f"assets/{asset_name}"

        # Replace refs in cleaned body
        rendered = replace_image_refs(result.cleaned_body, page_num, crop_paths)
        output_parts.append(rendered)

    return ProcessResult(
        output_markdown="\n".join(output_parts),
        cropped_paths=crop_paths,
    )


def _extract_page_number(marker: str) -> int:
    m = re.search(r"page_(\d+)\.png", marker)
    return int(m.group(1)) if m else 1


def _det_index(key: str) -> int:
    # key is "pageNum-imageIndex"
    parts = key.split("-")
    return int(parts[1]) if len(parts) > 1 else 0


def _get_image_size(path: str) -> tuple[int, int]:
    with Image.open(path) as img:
        return img.size


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Parse LightOnOCR bbox annotations, crop regions, and replace placeholders."
    )
    parser.add_argument("input_md", help="Input markdown file with bbox annotations.")
    parser.add_argument(
        "--page-image",
        action="append",
        default=[],
        help="Map page marker to source image: page_0001.png=path/to/image.png (repeatable).",
    )
    parser.add_argument(
        "--output-markdown", default=None, help="Output rendered markdown file."
    )
    parser.add_argument(
        "--output-dir", default="assets", help="Directory for cropped images."
    )
    parser.add_argument(
        "--prefix", default="doc-image", help="Filename prefix for cropped images."
    )
    parser.add_argument(
        "--render-overlay", action="store_true", help="Generate overlay images."
    )
    args = parser.parse_args()

    # Parse page image mappings
    page_images: dict[str, str] = {}
    for mapping in args.page_image:
        if "=" in mapping:
            marker, path = mapping.split("=", 1)
            page_images[marker.strip()] = path.strip()

    markdown = Path(args.input_md).read_text(encoding="utf-8")
    result = process_markdown(
        markdown,
        page_images=page_images,
        assets_dir=args.output_dir,
        prefix=args.prefix,
    )

    if args.output_markdown:
        Path(args.output_markdown).write_text(result.output_markdown, encoding="utf-8")
    else:
        print(result.output_markdown)


if __name__ == "__main__":
    main()
