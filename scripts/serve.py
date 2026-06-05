#!/usr/bin/env python3
"""Server lifecycle manager for llama-server — daemon + health check utilities."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

import requests

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

SKILL_ROOT = Path(__file__).resolve().parents[1]
PID_FILE = SKILL_ROOT / "models" / "llama-server.pid"
LOG_FILE = SKILL_ROOT / "models" / "llama-server.log"
INI_FILE = SKILL_ROOT / "lighton-router.ini"

DEFAULT_HOST = "http://127.0.0.1:8080"
DEFAULT_PORT = 8080


# ---------------------------------------------------------------------------
# Health check utilities (used by pipeline scripts)
# ---------------------------------------------------------------------------

def check_server(host: str = DEFAULT_HOST) -> bool:
    """Return True if the llama-server at *host* is reachable."""
    try:
        r = requests.get(f"{host.rstrip('/')}/v1/models", timeout=5)
        return r.status_code == 200
    except Exception:
        return False


def check_model_ready(
    model: str,
    host: str = DEFAULT_HOST,
    timeout: int = 15,
) -> bool:
    """Return True if *model* responds to a tiny inference request.

    This catches the case where the router responds to /v1/models but
    the backend model process has crashed (HTTP 500 'proxy error').
    """
    try:
        url = f"{host.rstrip('/')}/v1/chat/completions"
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": "Say 'ok'."}],
            "stream": False,
            "max_tokens": 2,
        }
        r = requests.post(url, json=payload, timeout=timeout)
        return r.status_code == 200
    except Exception:
        return False


def get_loaded_models(host: str = DEFAULT_HOST) -> list[str]:
    """Return list of loaded model IDs from the server."""
    try:
        r = requests.get(f"{host.rstrip('/')}/v1/models", timeout=5)
        if r.status_code != 200:
            return []
        data = r.json()
        return [m.get("id", "") for m in data.get("data", [])]
    except Exception:
        return []


def wait_for_server(
    host: str = DEFAULT_HOST,
    timeout_ms: int = 30000,
    poll_interval_ms: int = 500,
) -> bool:
    """Poll *host* until it responds or *timeout_ms* elapses."""
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if check_server(host):
            return True
        time.sleep(poll_interval_ms / 1000)
    return False


# ---------------------------------------------------------------------------
# PID file helpers
# ---------------------------------------------------------------------------

def _read_pid() -> Optional[int]:
    if not PID_FILE.exists():
        return None
    try:
        return int(PID_FILE.read_text().strip())
    except (ValueError, OSError):
        return None


def _write_pid(pid: int) -> None:
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(pid))


def _remove_pid() -> None:
    PID_FILE.unlink(missing_ok=True)


def _is_process_running(pid: int) -> bool:
    """Check if a process with *pid* is running."""
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Server launch
# ---------------------------------------------------------------------------

def _find_llama_server() -> str:
    """Locate the llama-server binary."""
    import shutil

    # 1. PATH (preferred — user installed it system-wide)
    which = shutil.which("llama-server")
    if which:
        return which

    # 2. Common build locations relative to skill root
    candidates = [
        SKILL_ROOT.parent / "llama.cpp" / "build" / "bin" / "llama-server",
        SKILL_ROOT.parent.parent / "llama.cpp" / "build" / "bin" / "llama-server",
        Path.home() / "llama.cpp" / "build" / "bin" / "llama-server",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)

    raise FileNotFoundError(
        "llama-server not found.\n"
        "Install it via:\n"
        "  git clone https://github.com/ggml-org/llama.cpp\n"
        "  cd llama.cpp && cmake -B build && cmake --build build --config Release -j\n"
        + "  export PATH=$PATH:$(pwd)/build/bin\n"
    )


def start_server(
    host: str = "127.0.0.1",
    port: int = DEFAULT_PORT,
    parallel: int = 1,
    low_vram: bool = False,
    daemon: bool = True,
) -> subprocess.Popen:
    """Start llama-server with the lighton-router.ini config.

    Returns the Popen handle. If *daemon* is True, writes PID file and
    redirects stdout/stderr to the log file.
    """
    binary = _find_llama_server()

    cmd = [
        binary,
        "--models-preset", str(INI_FILE),
        "--models-max", "1",
        "--host", host,
        "--port", str(port),
        "--parallel", str(parallel),
    ]

    if low_vram:
        cmd.extend(["--parallel", "1"])

    kwargs: dict = {}
    if daemon:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        log_fh = LOG_FILE.open("a")
        kwargs["stdout"] = log_fh
        kwargs["stderr"] = subprocess.STDOUT
        kwargs["start_new_session"] = True

    # Ensure relative model paths in INI resolve correctly
    proc = subprocess.Popen(cmd, cwd=str(SKILL_ROOT), **kwargs)

    if daemon:
        _write_pid(proc.pid)

    return proc


def stop_server() -> bool:
    """Kill the daemon process using the PID file. Returns True if killed."""
    pid = _read_pid()
    if pid is None:
        return False

    if not _is_process_running(pid):
        _remove_pid()
        return False

    try:
        os.kill(pid, signal.SIGTERM)
        # Wait up to 5s for graceful shutdown
        for _ in range(50):
            if not _is_process_running(pid):
                break
            time.sleep(0.1)
        else:
            os.kill(pid, signal.SIGKILL)
    except OSError:
        pass

    _remove_pid()
    return True


def server_status() -> dict:
    """Return daemon status dict: {running, pid, host, models}."""
    pid = _read_pid()
    running = pid is not None and _is_process_running(pid) and check_server()

    models = get_loaded_models() if running else []

    return {
        "running": running,
        "pid": pid,
        "host": DEFAULT_HOST,
        "models": models,
    }


# ---------------------------------------------------------------------------
# lighton-router.ini generation
# ---------------------------------------------------------------------------

def write_router_ini() -> None:
    """Write ``lighton-router.ini`` with HF repo refs (auto-download)."""
    content = """version = 1

; Global defaults shared across all models
[*]
c = 3072
ngl = 99
temp = 0.2
top-k = 0
top-p = 0.9
cache-ram = 0
repeat-penalty = 1.15
repeat-last-n = 128

; LightOnOCR — multimodal vision model (auto-downloads GGUF + mmproj from HF)
[OCR_BBOX_4_8]
hf-repo = junaid-hasan/LightOnOCR-2-1B-bbox-GGUF:Q4_K_M

; Qwen3.5-2B — translation model (auto-downloads from HF)
[TRANSLATION]
hf-repo = junaid-hasan/Qwen3.5-2B-Q4_K_M-GGUF:Q4_K_M
ngl = 99
c = 3072
temp = 0.2
top-k = 0
top-p = 0.9
min-p = 0.05
presence-penalty = 0.0
repeat-penalty = 1.15
reasoning = off
"""
    INI_FILE.write_text(content)
    print(f"Wrote {INI_FILE}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="Manage the llama-server daemon lifecycle."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_start = sub.add_parser("start", help="Start llama-server in background.")
    p_start.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_start.add_argument("--parallel", type=int, default=1)
    p_start.add_argument("--low-vram", action="store_true")
    p_start.add_argument("--foreground", action="store_true", help="Run in foreground (no daemon).")

    sub.add_parser("stop", help="Stop the daemon.")
    sub.add_parser("status", help="Show daemon status.")
    sub.add_parser("restart", help="Stop and restart the daemon.")

    p_gen = sub.add_parser("gen-config", help="Write lighton-router.ini.")

    args = parser.parse_args()

    if args.command == "start":
        proc = start_server(
            port=args.port,
            parallel=args.parallel,
            low_vram=args.low_vram,
            daemon=not args.foreground,
        )
        if args.foreground:
            proc.wait()
        else:
            print(f"Server started (PID {proc.pid}). Log: {LOG_FILE}")
            if wait_for_server(f"http://127.0.0.1:{args.port}"):
                print("Server is ready.")
            else:
                print("Warning: server did not become ready within timeout.")

    elif args.command == "stop":
        if stop_server():
            print("Server stopped.")
        else:
            print("No running daemon found.")

    elif args.command == "status":
        st = server_status()
        print(json.dumps(st, indent=2))

    elif args.command == "restart":
        stop_server()
        time.sleep(1)
        proc = start_server()
        print(f"Server restarted (PID {proc.pid}).")
        if wait_for_server():
            print("Server is ready.")

    elif args.command == "gen-config":
        write_router_ini()


if __name__ == "__main__":
    main()
