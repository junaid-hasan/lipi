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

def test_split_bbox_segments_no_bbox() -> None:
    from translate import _split_bbox_segments

    text_segs, bbox_lines = _split_bbox_segments("Hello world.")
    assert text_segs == ["Hello world."]
    assert bbox_lines == []


def test_split_bbox_segments_one_bbox() -> None:
    from translate import _split_bbox_segments

    body = "Some text ![image](image_1.png)100,200,300,400 more text"
    text_segs, bbox_lines = _split_bbox_segments(body)
    assert len(text_segs) == 2
    assert "Some text " in text_segs[0]
    assert " more text" in text_segs[1]
    assert "![image](image_1.png)100,200,300,400" in bbox_lines


def test_split_bbox_segments_multiple_bboxes() -> None:
    from translate import _split_bbox_segments

    body = "A ![image](image_1.png)10,20,30,40 B ![image](image_2.png)50,60,70,80 C"
    text_segs, bbox_lines = _split_bbox_segments(body)
    assert text_segs == ["A ", " B ", " C"]
    assert bbox_lines == ["![image](image_1.png)10,20,30,40", "![image](image_2.png)50,60,70,80"]


def test_split_bbox_segments_bbox_at_start() -> None:
    from translate import _split_bbox_segments

    body = "![image](image_1.png)100,100,500,500 text"
    text_segs, bbox_lines = _split_bbox_segments(body)
    assert text_segs[0] == ""
    assert " text" in text_segs[1]
    assert len(bbox_lines) == 1


def test_split_bbox_segments_bbox_at_end() -> None:
    from translate import _split_bbox_segments

    body = "text ![image](image_1.png)100,100,500,500"
    text_segs, bbox_lines = _split_bbox_segments(body)
    assert "text " in text_segs[0]
    assert text_segs[-1] == ""
    assert len(bbox_lines) == 1


def test_interleave_with_bboxes_preserved() -> None:
    from translate import _interleave_with_bboxes

    # Model preserved all --- separators
    translated = "Hello\n\n---\n\nWorld"
    bbox_lines = ["![image](image_1.png)100,100,500,500"]
    result = _interleave_with_bboxes(translated, bbox_lines)
    assert "Hello" in result
    assert "![image](image_1.png)100,100,500,500" in result
    assert "World" in result
    # Bbox should be between Hello and World
    assert result.index("Hello") < result.index("![image]") < result.index("World")


def test_interleave_with_bboxes_fallback() -> None:
    from translate import _interleave_with_bboxes

    # Model didn't preserve separator — fallback to append
    translated = "Hello World"
    bbox_lines = ["![image](image_1.png)10,20,30,40", "![image](image_2.png)50,60,70,80"]
    result = _interleave_with_bboxes(translated, bbox_lines)
    assert "Hello World" in result
    assert "![image](image_1.png)" in result
    assert "![image](image_2.png)" in result
    # Bboxes should be at the bottom
    assert result.index("![image]") > result.index("Hello")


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

            # Echo back: split by --- (the segment separator) and reverse each part
            sep = "\n\n---\n\n"
            parts = user_content.split(sep)
            response_text = sep.join(p.strip()[::-1] for p in parts if p.strip())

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
        source = "Hello ![image](image_1.png)100,200,300,400 world ![image](image_2.png)50,60,70,80 end"
        result = translate_page_body(
            source,
            host=f"http://127.0.0.1:{server.server_port}",
        )
        # Bboxes should be at their original positions
        assert "![image](image_1.png)" in result
        assert "![image](image_2.png)" in result
    finally:
        server.shutdown()


# ============================================================================
# Source language injection (issue 019)
# ============================================================================

def test_translate_page_body_skips_english() -> None:
    """When source language is English, translation is skipped."""
    from translate import translate_page_body

    body = "This is English text with math $x^2$ here."

    def mock_stream(prompt, user_content, *, host, model, max_tokens, on_chunk=None):
        # Should never be called
        raise RuntimeError("Translation should not be called for English")

    # Monkey-patch _stream_chat
    import translate
    original = translate._stream_chat
    translate._stream_chat = mock_stream
    try:
        result = translate_page_body(body, source_language="english")
        assert result == body  # unchanged
    finally:
        translate._stream_chat = original


def test_translate_page_body_uses_language_in_prompt() -> None:
    """The source language is injected into the translation prompt."""
    from translate import translate_page_body

    body = "Quid est veritas?"
    captured_prompt = []

    def mock_stream(prompt, user_content, *, host, model, max_tokens, on_chunk=None):
        captured_prompt.append(prompt)
        return "What is truth?"

    import translate
    original = translate._stream_chat
    translate._stream_chat = mock_stream
    try:
        result = translate_page_body(body, source_language="latin")
        assert result == "What is truth?"
        assert "latin" in captured_prompt[0].lower()
    finally:
        translate._stream_chat = original


def test_translate_markdown_passes_language() -> None:
    """translate_markdown passes source_language through to per-page calls."""
    from translate import translate_markdown

    captured_languages = []

    def mock_translate_page(source_body, *, host, model, max_tokens, on_chunk=None,
                           source_language=None, target_language=None):
        captured_languages.append(source_language)
        return source_body  # echo

    import translate
    original = translate.translate_page_body
    translate.translate_page_body = mock_translate_page
    try:
        md = "## page_0001.png\nSome text.\n\n## page_0002.png\nMore text."
        result = translate_markdown(md, source_language="french")
        assert all(lang == "french" for lang in captured_languages)
        assert len(captured_languages) == 2
    finally:
        translate.translate_page_body = original


# ============================================================================
# Prompt interpolation with {source} and {target} (issue 030)
# ============================================================================

def test_prompt_interpolation_source_and_target() -> None:
    """The translation prompt uses {source} and {target} placeholders."""
    from translate import translate_page_body

    body = "Bonjour le monde."
    captured_prompt = []

    def mock_stream(prompt, user_content, *, host, model, max_tokens, on_chunk=None):
        captured_prompt.append(prompt)
        return "Hello world."

    import translate
    original = translate._stream_chat
    translate._stream_chat = mock_stream
    try:
        result = translate_page_body(body, source_language="French", target_language="Chinese")
        assert result == "Hello world."
        prompt = captured_prompt[0]
        # Should contain "French" and "Chinese"
        assert "French" in prompt
        assert "Chinese" in prompt
        # Should use the academic translator format
        assert "professional academic translator" in prompt.lower()
        # Should mention both source and target
        assert "from" in prompt.lower()
        assert "to" in prompt.lower()
    finally:
        translate._stream_chat = original


def test_prompt_interpolation_all_four_levels() -> None:
    """All 4 retry levels use {source} and {target} placeholders correctly."""
    from translate import translate_page_body, validate_translation

    body = "Texte à traduire."
    captured_prompts = []

    def mock_stream(prompt, user_content, *, host, model, max_tokens, on_chunk=None):
        captured_prompts.append(prompt)
        return "Translated text"  # Return valid enough for validation

    import translate
    original_stream = translate._stream_chat
    translate._stream_chat = mock_stream

    # Monkey-patch validation to always fail first 3 times, pass on 4th
    call_count = [0]
    def mock_validate(source, result):
        call_count[0] += 1
        if call_count[0] < 4:
            return {"valid": False, "failures": ["mock failure"]}
        return {"valid": True, "failures": []}
    original_validate = translate.validate_translation
    translate.validate_translation = mock_validate

    try:
        result = translate_page_body(body, source_language="Spanish", target_language="English")
        assert len(captured_prompts) == 4  # default + 3 retries

        # All prompts should have source and target languages
        for i, prompt in enumerate(captured_prompts):
            assert "Spanish" in prompt, f"Prompt {i} missing source language"
            assert "English" in prompt, f"Prompt {i} missing target language"
            assert "{source}" not in prompt, f"Prompt {i} has unsubstituted {{source}}"
            assert "{target}" not in prompt, f"Prompt {i} has unsubstituted {{target}}"
            assert "{language}" not in prompt, f"Prompt {i} still has old {{language}} placeholder"
    finally:
        translate._stream_chat = original_stream
        translate.validate_translation = original_validate
        call_count[0] = 0


def test_skip_translation_when_source_equals_target() -> None:
    """When source_language == target_language, return input unchanged."""
    from translate import translate_page_body

    body = "This text is in English."
    stream_called = []

    def mock_stream(prompt, user_content, *, host, model, max_tokens, on_chunk=None):
        stream_called.append(True)
        return "Should not be called"

    import translate
    original = translate._stream_chat
    translate._stream_chat = mock_stream
    try:
        result = translate_page_body(body, source_language="English", target_language="English")
        assert result == body
        assert len(stream_called) == 0
        # Also test case-insensitive
        result2 = translate_page_body(body, source_language="english", target_language="ENGLISH")
        assert result2 == body
        assert len(stream_called) == 0
        # Also test: french == french
        result3 = translate_page_body("Texte français.", source_language="French", target_language="french")
        assert result3 == "Texte français."
        assert len(stream_called) == 0
    finally:
        translate._stream_chat = original


def test_skip_translation_when_source_unknown() -> None:
    """When source_language is 'unknown', translation is skipped."""
    from translate import translate_page_body

    body = "Some text in an unknown language."
    stream_called = []

    def mock_stream(prompt, user_content, *, host, model, max_tokens, on_chunk=None):
        stream_called.append(True)
        return "Should not be called"

    import translate
    original = translate._stream_chat
    translate._stream_chat = mock_stream
    try:
        result = translate_page_body(body, source_language="unknown", target_language="English")
        assert result == body
        assert len(stream_called) == 0
    finally:
        translate._stream_chat = original


def test_target_language_defaults_to_english() -> None:
    """When target_language is not set, it defaults to English."""
    from translate import translate_page_body

    body = "Hola mundo."
    captured_prompt = []

    def mock_stream(prompt, user_content, *, host, model, max_tokens, on_chunk=None):
        captured_prompt.append(prompt)
        return "Hello world."

    import translate
    original = translate._stream_chat
    translate._stream_chat = mock_stream
    try:
        result = translate_page_body(body, source_language="Spanish")
        assert "Hello world." in result
        prompt = captured_prompt[0]
        assert "Spanish" in prompt
        assert "English" in prompt  # default target
    finally:
        translate._stream_chat = original


def test_translate_markdown_passes_target_language() -> None:
    """translate_markdown passes target_language through to per-page calls."""
    from translate import translate_markdown

    captured_targets = []

    def mock_translate_page(source_body, *, host, model, max_tokens, on_chunk=None,
                           source_language=None, target_language=None):
        captured_targets.append(target_language)
        return source_body

    import translate
    original = translate.translate_page_body
    translate.translate_page_body = mock_translate_page
    try:
        md = "## page_0001.png\nSome text.\n\n## page_0002.png\nMore text."
        result = translate_markdown(md, source_language="french", target_language="Chinese")
        assert all(t == "Chinese" for t in captured_targets)
        assert len(captured_targets) == 2
    finally:
        translate.translate_page_body = original
