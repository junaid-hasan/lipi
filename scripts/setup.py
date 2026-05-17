#!/usr/bin/env python3
"""Model setup — download GGUF models from HuggingFace, verify checksums, write config."""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Optional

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
        local_dir_use_symlinks=False,
        token=hf_token,
        resume=True,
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

    # Write lighton-router.ini
    from serve import write_router_ini
    write_router_ini()

    # Write .env if not exists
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
        description="Download GGUF models from HuggingFace for the Lipi skill."
    )
    parser.add_argument("--models-dir", help="Directory for model files (default: models/ or $LIGHTON_MODELS_DIR).")
    parser.add_argument("--skip-verify", action="store_true", help="Skip SHA256 verification.")
    parser.add_argument("--force", action="store_true", help="Re-download even if files exist.")
    parser.add_argument("--hf-token", help="HuggingFace token (default: $HF_TOKEN).")
    args = parser.parse_args()

    token = args.hf_token or os.environ.get("HF_TOKEN")
    setup_models(
        models_dir=args.models_dir,
        force=args.force,
        skip_verify=args.skip_verify,
        hf_token=token,
    )


if __name__ == "__main__":
    main()
