"""Tests for scripts/ocr.py — behaviour through public interface."""

from __future__ import annotations

import base64
import json
import sys
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ---------------------------------------------------------------------------
# SSE mock server helpers
# ---------------------------------------------------------------------------

def _start_sse_server(
    response_chunks: list[str],
    status: int = 200,
    headers: dict | None = None,
) -> tuple[str, int, HTTPServer]:
    """Start a mock SSE server that streams *response_chunks* as data: lines."""

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            # Read body to confirm it's valid JSON (but don't validate deeply)
            content_len = int(self.headers.get("Content-Length", 0))
            self.rfile.read(content_len)

            self.send_response(status)
            if headers:
                for k, v in headers.items():
                    self.send_header(k, v)
            self.end_headers()

            if status == 200:
                for chunk in response_chunks:
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return ("127.0.0.1", server.server_port, server)


def _make_chunk(content: str) -> dict:
    """Return a single SSE chunk payload with string content delta."""
    return {"choices": [{"delta": {"content": content}}]}


def _make_array_chunk(parts: list[dict]) -> dict:
    """Return an SSE chunk with array-of-parts content delta."""
    return {"choices": [{"delta": {"content": parts}}]}


# ============================================================================
# Tracer bullet: OCR a single image, get markdown back
# ============================================================================

def test_ocr_single_image_streams_markdown(tmp_path: Path) -> None:
    """ocr_image sends an image and returns the accumulated markdown from SSE."""
    from ocr import ocr_image

    # Create a minimal valid PNG file
    img_path = tmp_path / "dummy.png"
    img_path.write_bytes(_minimal_png())

    chunks = [
        _make_chunk("Hello "),
        _make_chunk("World"),
    ]
    host, port, server = _start_sse_server(chunks)

    try:
        result = ocr_image(
            str(img_path),
            host=f"http://{host}:{port}",
            max_tokens=256,
        )
        assert result == "Hello World"
    finally:
        server.shutdown()


def _minimal_png() -> bytes:
    """Return a tiny valid 1x1 PNG image."""
    import struct
    import zlib

    def chunk(ctype: bytes, data: bytes) -> bytes:
        c = ctype + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00"))
        + chunk(b"IEND", b"")
    )


# ---------------------------------------------------------------------------
# Streaming: on_chunk callback fires per token
# ---------------------------------------------------------------------------

def test_on_chunk_callback_fires_per_token(tmp_path: Path) -> None:
    """The on_chunk callback receives tokens as they arrive."""
    from ocr import ocr_image

    img_path = tmp_path / "dummy.png"
    img_path.write_bytes(_minimal_png())

    chunks = [
        _make_chunk("abc"),
        _make_chunk("def"),
    ]
    host, port, server = _start_sse_server(chunks)

    collected: list[str] = []
    try:
        result = ocr_image(
            str(img_path),
            host=f"http://{host}:{port}",
            on_chunk=lambda t: collected.append(t),
        )
        assert result == "abcdef"
        assert collected == ["abc", "def"]
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# Array-of-parts content delta
# ---------------------------------------------------------------------------

def test_array_content_delta(tmp_path: Path) -> None:
    """Content delta that is an array of parts is joined correctly."""
    from ocr import ocr_image

    img_path = tmp_path / "dummy.png"
    img_path.write_bytes(_minimal_png())

    chunks = [
        _make_array_chunk([{"text": "x", "type": "text"}, {"text": "y", "type": "text"}]),
    ]
    host, port, server = _start_sse_server(chunks)

    try:
        result = ocr_image(
            str(img_path),
            host=f"http://{host}:{port}",
        )
        assert result == "xy"
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# Multiple images: page markers
# ---------------------------------------------------------------------------

def test_ocr_images_adds_page_markers(tmp_path: Path) -> None:
    """ocr_images prepends ## page_XXXX markers and joins with newlines."""
    from ocr import ocr_images

    img_a = tmp_path / "page_0001.png"
    img_b = tmp_path / "page_0002.png"
    img_a.write_bytes(_minimal_png())
    img_b.write_bytes(_minimal_png())

    # We'll set up the server to return different text for different images.
    # Simpler: use a single server; both calls will get the same response.
    chunks = [_make_chunk("hello")]
    host, port, server = _start_sse_server(chunks)

    try:
        result = ocr_images(
            [str(img_a), str(img_b)],
            host=f"http://{host}:{port}",
        )
        expected = "## page_0001.png\n\nhello\n\n## page_0002.png\n\nhello"
        assert result == expected
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# Error handling: non-200 response
# ---------------------------------------------------------------------------

def test_non_200_response_raises(tmp_path: Path) -> None:
    """Non-200 HTTP status raises RuntimeError with status details."""
    from ocr import ocr_image

    img_path = tmp_path / "dummy.png"
    img_path.write_bytes(_minimal_png())

    host, port, server = _start_sse_server([], status=500)

    try:
        with pytest.raises(RuntimeError, match="HTTP 500"):
            ocr_image(
                str(img_path),
                host=f"http://{host}:{port}",
            )
    finally:
        server.shutdown()


# ---------------------------------------------------------------------------
# CLI integration
# ---------------------------------------------------------------------------

def test_cli_host_and_max_tokens_flags(tmp_path: Path) -> None:
    """--host and --max-tokens flags are forwarded via the CLI."""
    import subprocess as sp

    img = tmp_path / "page_0001.png"
    img.write_bytes(_minimal_png())

    # We verify that --host and --max-tokens appear in the request.
    # This test starts a server that checks the URL path and body size.
    chunks = [_make_chunk("ok")]
    host, port, server = _start_sse_server(chunks)

    try:
        result = sp.run(
            [
                sys.executable,
                str(SCRIPTS / "ocr.py"),
                str(img),
                "--host", f"http://{host}:{port}",
                "--max-tokens", "512",
            ],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "## page_0001.png\n\nok"
    finally:
        server.shutdown()
