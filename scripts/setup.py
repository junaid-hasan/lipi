#!/usr/bin/env python3
"""Model setup — download GGUF models from HuggingFace, verify checksums, write config."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Optional

try:
    import requests
except ImportError:
    requests = None  # type: ignore[assignment]

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SKILL_ROOT = Path(__file__).resolve().parents[1]

# Repos and files to download
MODELS = {
    "ocr": {
        "repo": "junaid-hasan/LightOnOCR-2-1B-bbox-GGUF",
        "files": ["LightOnOCR-2-1B-bbox-Q4_K_M.gguf", "mmproj-Q8_0.gguf"],
    },
    "translation": {
        "repo": "junaid-hasan/Qwen3.5-2B-Q4_K_M-GGUF",
        "files": ["Qwen3.5-2B-Q4_K_M.gguf"],
    },
}


def get_models_dir() -> Path:
    """Return the models directory (from env or default)."""
    env_dir = os.environ.get("LIGHTON_MODELS_DIR")
    if env_dir:
        return Path(env_dir)
    return SKILL_ROOT / "models"


def compute_sha256(filepath: Path) -> str:
    """Compute the SHA-256 hash of *filepath*."""
    h = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def download_model(
    repo_id: str,
    filename: str,
    dest_dir: Path,
    *,
    force: bool = False,
    hf_token: Optional[str] = None,
) -> Path:
    """Download *filename* from *repo_id* to *dest_dir*.

    Skips if the file already exists (unless *force* is True).
    """
    dest = dest_dir / filename

    if dest.exists() and not force:
        print(f"  ✓ {filename} already exists, skipping.")
        return dest

    from huggingface_hub import hf_hub_download

    print(f"  ⬇ Downloading {filename} from {repo_id}...")
    path = hf_hub_download(
        repo_id=repo_id,
        filename=filename,
        local_dir=str(dest_dir),
        token=hf_token,
    )
    return Path(path)


def setup_models(
    models_dir: Optional[str] = None,
    *,
    force: bool = False,
    skip_verify: bool = False,
    hf_token: Optional[str] = None,
) -> dict:
    """Download all GGUF models and write manifest + INI config.

    Returns a manifest dict.
    """
    dest = Path(models_dir) if models_dir else get_models_dir()
    dest.mkdir(parents=True, exist_ok=True)

    manifest: dict = {
        "models": {},
        "sha256": {},
        "huggingface_repos": {},
    }

    for model_key, info in MODELS.items():
        repo = info["repo"]
        manifest["huggingface_repos"][model_key] = repo

        for filename in info["files"]:
            local_path = download_model(
                repo, filename, dest, force=force, hf_token=hf_token
            )

            # Store relative path from skill root
            try:
                rel = local_path.relative_to(SKILL_ROOT)
            except ValueError:
                rel = local_path
            manifest["models"][filename] = str(rel)

            if not skip_verify:
                sha = compute_sha256(local_path)
                manifest["sha256"][filename] = sha
                print(f"     SHA256: {sha[:16]}...")

    # Write manifest
    manifest_path = dest / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
    print(f"\nManifest written to {manifest_path}")

    # Write .env if not exists (models auto-download via HF, INI already uses hf-repo)
    env_path = SKILL_ROOT / ".env"
    if not env_path.exists():
        example = SKILL_ROOT / ".env.example"
        if example.exists():
            env_path.write_text(example.read_text())
            print(f"Created {env_path} from .env.example")

    return manifest


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Lipi setup utilities."
    )
    sub = parser.add_subparsers(dest="command", help="Subcommand")

    # setup-models subcommand
    models_parser = sub.add_parser(
        "setup-models",
        help="Download GGUF models from HuggingFace"
    )
    models_parser.add_argument("--models-dir", help="Directory for model files (default: models/ or $LIGHTON_MODELS_DIR).")
    models_parser.add_argument("--skip-verify", action="store_true", help="Skip SHA256 verification.")
    models_parser.add_argument("--force", action="store_true", help="Re-download even if files exist.")
    models_parser.add_argument("--hf-token", help="HuggingFace token (default: $HF_TOKEN).")

    # verify-katex subcommand
    katex_parser = sub.add_parser(
        "verify-katex",
        help="Verify KaTeX CDN integrity hashes in the pandoc template"
    )
    katex_parser.add_argument(
        "--fix", action="store_true",
        help="Automatically update template with correct hashes"
    )
    katex_parser.add_argument(
        "--template",
        default=None,
        help="Path to pandoc.html template (default: templates/pandoc.html)"
    )

    args = parser.parse_args()

    if args.command == "verify-katex":
        template = args.template or str(SKILL_ROOT / "templates" / "pandoc.html")
        ok, report = verify_katex(template, fix=args.fix)
        print(report)
        sys.exit(0 if ok else 1)
    else:
        # Default: setup-models (also when no subcommand given for backward compat)
        token = args.hf_token or os.environ.get("HF_TOKEN")
        setup_models(
            models_dir=args.models_dir,
            force=args.force,
            skip_verify=args.skip_verify,
            hf_token=token,
        )


# ---------------------------------------------------------------------------
# KaTeX integrity hash verification
# ---------------------------------------------------------------------------

KATEX_CDN_PREFIX = "https://cdn.jsdelivr.net/npm/katex@"
KATEX_FILES = ["katex.min.css", "katex.min.js", "auto-render.min.js"]


def verify_katex(template_path: str, *, fix: bool = False) -> tuple[bool, str]:
    """Verify KaTeX CDN integrity hashes in *template_path* match the actual files.

    Returns (passes: bool, report: str).
    If *fix* is True and hashes don't match, updates the template with correct hashes.
    """
    if requests is None:
        return False, "requests library not installed"

    template = Path(template_path).read_text()

    # Find all KaTeX CDN links/scripts with integrity attributes
    pattern = re.compile(
        r'<(?:link|script)\s[^>]*?\b(?:href|src)\s*=\s*"(https://cdn\.jsdelivr\.net/npm/katex@[^"]+/(katex\.min\.css|katex\.min\.js|auto-render\.min\.js))"'
        r'[^>]*?\bintegrity\s*=\s*"(sha384-[^"]+)"',
        re.DOTALL,
    )

    matches = pattern.findall(template)
    if not matches:
        return False, "No KaTeX CDN integrity attributes found in template"

    lines: list[str] = []
    all_ok = True
    fixes: dict[str, str] = {}  # old_hash -> new_hash

    for url, filename, expected_hash in matches:
        try:
            resp = requests.get(url, timeout=30)
            resp.raise_for_status()
        except requests.RequestException as e:
            lines.append(f"FAIL {filename}: network error — {e}")
            all_ok = False
            continue

        # Compute sha384
        digest = hashlib.sha384(resp.content).digest()
        actual_hash = "sha384-" + base64.b64encode(digest).decode("ascii")

        if actual_hash == expected_hash:
            lines.append(f"PASS {filename}")
        else:
            lines.append(f"FAIL {filename}: expected {expected_hash}, got {actual_hash}")
            all_ok = False
            fixes[expected_hash] = actual_hash

    if all_ok:
        lines.insert(0, "All hashes match")
    elif fix and fixes:
        # Replace old hashes with new ones in template
        fixed_template = template
        for old_hash, new_hash in fixes.items():
            fixed_template = fixed_template.replace(old_hash, new_hash)
        Path(template_path).write_text(fixed_template)
        names = ", ".join(fixes.keys())
        lines.insert(0, f"Fixed {len(fixes)} integrity hash(es)")

    return all_ok, "\n".join(lines)


if __name__ == "__main__":
    main()
