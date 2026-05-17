"""Tests for scripts/translate.py — bbox splitting and interleaving."""

from __future__ import annotations

import sys
from pathlib import Path

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ============================================================================
# Bbox splitting / interleaving (pure functions, no server needed)
# ============================================================================

def test_split_preserve_bboxes_no_bbox() -> None:
    from translate import _split_preserve_bboxes

    text_segs, bboxes = _split_preserve_bboxes("Hello world.")
    assert text_segs == ["Hello world."]
    assert bboxes == [""]


def test_split_preserve_bboxes_one_bbox() -> None:
    from translate import _split_preserve_bboxes

    body = "Some text ![image](image_1.png) more text"
    text_segs, bboxes = _split_preserve_bboxes(body)
    assert len(text_segs) >= 2
    assert "Some text " in text_segs
    assert " more text" in "".join(text_segs)
    assert "![image](image_1.png)" in bboxes


def test_split_preserve_bboxes_multiple_bboxes() -> None:
    from translate import _split_preserve_bboxes

    body = "A ![image](image_1.png) B ![image](image_2.png) C"
    text_segs, bboxes = _split_preserve_bboxes(body)
    assert text_segs == ["A ", " B ", " C"]
    assert bboxes == ["![image](image_1.png)", "![image](image_2.png)", ""]


def test_split_preserve_bboxes_bbox_at_start() -> None:
    from translate import _split_preserve_bboxes

    body = "![image](image_1.png) text"
    text_segs, bboxes = _split_preserve_bboxes(body)
    assert text_segs[0] == ""
    assert text_segs[1] == " text"
    assert bboxes[0] == "![image](image_1.png)"


def test_split_preserve_bboxes_bbox_at_end() -> None:
    from translate import _split_preserve_bboxes

    body = "text ![image](image_1.png)"
    text_segs, bboxes = _split_preserve_bboxes(body)
    assert "text " in text_segs
    assert "![image](image_1.png)" in bboxes


def test_interleave_roundtrip() -> None:
    from translate import _split_preserve_bboxes, _interleave

    original = "A ![image](image_1.png) B ![image](image_2.png) C"
    text_segs, bboxes = _split_preserve_bboxes(original)
    result = _interleave(text_segs, bboxes)
    assert result == original


# ============================================================================
# translate_page_body integration (with mock SSE server)
# ============================================================================

def test_translate_page_body_preserves_bboxes():
    """translate_page_body extracts and re-interleaves bbox refs."""
    import json
    import threading
    from http.server import HTTPServer, BaseHTTPRequestHandler

    from translate import translate_page_body

    # Mock SSE server that echoes back modified text
    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len)
            payload = json.loads(body)
            user_content = payload["messages"][1]["content"]

            # Echo back: just return the user content split by --- reversed
            parts = user_content.split("---")
            response_text = "---".join(p.strip()[::-1] for p in parts)  # reverse each segment

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            # Stream token by token
            for char in response_text:
                chunk = json.dumps({"choices": [{"delta": {"content": char}}]})
                self.wfile.write(f"data: {chunk}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        source = "Hello ![image](image_1.png) world ![image](image_2.png) end"
        result = translate_page_body(
            source,
            host=f"http://127.0.0.1:{server.server_port}",
        )
        # Bboxes should be at their original positions
        assert "![image](image_1.png)" in result
        assert "![image](image_2.png)" in result
    finally:
        server.shutdown()
