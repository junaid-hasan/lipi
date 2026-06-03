#!/usr/bin/env python3
"""Post-process markdown files into standalone HTML via Node + Pandoc.

Usage:
  python3 scripts/render_all_html.py output/abks.ocr.md output/abks.translated.md

For each input.md, produces:
  - input.styled.html (Node: remark → rehype → katex → styled HTML)
  - input.plain.html  (Pandoc: if pandoc is in PATH)

Note: The Node renderer (render_html.js) processes each page body
independently so an unclosed $ on page N cannot poison pages N+1.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = SKILL_ROOT / "templates"
CSS = SKILL_ROOT / "css" / "amsart.css"

_PANDOC = shutil.which("pandoc")


# ---------------------------------------------------------------------------
# Pre-processing: strip / convert page markers
# ---------------------------------------------------------------------------

_PAGE_MARKER_RE = re.compile(r"^## (page_\d+)\.png[ \t]*\n?", re.MULTILINE)


def _preprocess_markdown(md: str) -> str:
    """Replace ## page_NNNN.png with <div class="page-label">Page NNNN</div>."""
    def _replacer(m: re.Match) -> str:
        num = int(m.group(1).split("_")[-1])
        return f'<div class="page-label">Page {num}</div>\n\n'
    return _PAGE_MARKER_RE.sub(_replacer, md)


def _preprocess_pandoc(md: str) -> str:
    """Strip ## page_NNNN.png lines entirely (no page labels in pandoc output)."""
    return _PAGE_MARKER_RE.sub("", md)


# ---------------------------------------------------------------------------
# Node renderer
# ---------------------------------------------------------------------------

def _node_render(input_md: Path, output_html: Path, dark: bool = False) -> None:
    """Run scripts/render_html.js with the pre-processed markdown."""
    raw = input_md.read_text(encoding="utf-8")
    processed = _preprocess_markdown(raw)
    tmp_md = input_md.with_suffix(".pre.md")
    tmp_md.write_text(processed, encoding="utf-8")

    cmd = [
        "node", str(SKILL_ROOT / "scripts" / "render_html.js"),
        str(tmp_md),
        "--output", str(output_html),
    ]
    if dark:
        cmd.append("--dark")

    subprocess.run(cmd, check=True, capture_output=True, text=True)
    tmp_md.unlink()


# ---------------------------------------------------------------------------
# Pandoc renderer
# ---------------------------------------------------------------------------

def _pandoc_render(input_md: Path, output_html: Path) -> None:
    """Run pandoc with the AMSart template and KaTeX CDN."""
    if not _PANDOC:
        print(f"  ⚠ pandoc not found — skipping {output_html.name}")
        return

    raw = input_md.read_text(encoding="utf-8")
    processed = _preprocess_pandoc(raw)
    tmp_md = input_md.with_suffix(".pre.md")
    tmp_md.write_text(processed, encoding="utf-8")

    # Pandoc ≤ 2.9 does not support tex_math_dollars with gfm;
    # use gfm+raw_html and rely on the $…$ being passed through to KaTeX.
    from_format = "gfm+tex_math_dollars+raw_html"
    try:
        import subprocess
        result = subprocess.run(
            ["pandoc", "--version"], capture_output=True, text=True
        )
        ver = result.stdout.split()[1]
        if tuple(int(x) for x in ver.split(".")[:2]) < (2, 10):
            from_format = "gfm+raw_html"
    except Exception:
        pass

    cmd = [
        "pandoc", str(tmp_md),
        "--standalone",
        "--from", from_format,
        "--katex",
        "--template", str(TEMPLATES / "pandoc.html"),
        "-o", str(output_html),
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    tmp_md.unlink()


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def render_all(md_files: list[str], dark: bool = False) -> dict[str, list[Path]]:
    """Render each .md file to Node and Pandoc HTML.

    Returns: {input_path: [output_paths]}
    """
    results: dict[str, list[Path]] = {}

    for md_path_str in md_files:
        md_path = Path(md_path_str).resolve()
        if not md_path.exists():
            print(f"  ⚠ {md_path} not found — skipping")
            continue

        stem = md_path.stem
        outputs: list[Path] = []

        # Node
        node_out = md_path.with_name(f"{stem}.styled.html")
        print(f"  Node → {node_out.name}")
        _node_render(md_path, node_out, dark=dark)
        outputs.append(node_out)

        # Pandoc
        if _PANDOC:
            pandoc_out = md_path.with_name(f"{stem}.plain.html")
            print(f"  Pandoc → {pandoc_out.name}")
            _pandoc_render(md_path, pandoc_out)
            outputs.append(pandoc_out)

        results[str(md_path)] = outputs

    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Render markdown files to standalone HTML (Node + Pandoc)."
    )
    parser.add_argument("files", nargs="+", help="Markdown files to render.")
    parser.add_argument("--dark", action="store_true", help="Dark mode variant.")
    args = parser.parse_args()

    results = render_all(args.files, dark=args.dark)

    print(f"\nDone. Rendered {sum(len(v) for v in results.values())} HTML files.")


if __name__ == "__main__":
    main()
