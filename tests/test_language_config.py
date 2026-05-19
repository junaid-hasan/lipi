"""Tests for language config loading and normalization (issue 028)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

# Import the module (it has side-effect loads, reset cache between tests)
from language_sampler import _LANGUAGE_CONFIG, _load_language_config, normalize_language


def _reset_language_cache() -> None:
    """Reset the module-level cache between tests."""
    import language_sampler
    language_sampler._LANGUAGE_CONFIG = None


# ============================================================================
# Valid load
# ============================================================================

def test_valid_load_loads_all_languages() -> None:
    """Loading languages.json returns the full config with all 28 languages."""
    _reset_language_cache()
    config = _load_language_config()

    assert "preferred_language" in config
    assert "detection_prompt" in config
    assert "languages" in config
    assert "alias_map" in config
    assert "detectable_names" in config

    languages = config["languages"]
    assert len(languages) == 28

    # Spot-check a few entries
    names = [lang["prompt_name"] for lang in languages]
    assert "English" in names
    assert "French" in names
    assert "Chinese (Simplified)" in names
    assert "Arabic" in names

    # All should be detectable
    detectable = config["detectable_names"]
    assert len(detectable) == 28

    # preferred_language should be English
    assert config["preferred_language"] == "English"


def test_valid_load_alias_map_coverage() -> None:
    """Every language name and alias resolves through the alias map."""
    _reset_language_cache()
    config = _load_language_config()
    alias_map = config["alias_map"]

    # prompt_name itself in lowercase should resolve
    for lang in config["languages"]:
        name_lower = lang["prompt_name"].lower()
        assert name_lower in alias_map
        assert alias_map[name_lower] == lang["prompt_name"]

    # Each alias should resolve to its parent
    for lang in config["languages"]:
        for alias in lang["aliases"]:
            assert alias in alias_map, f"alias '{alias}' not in alias_map"
            assert alias_map[alias] == lang["prompt_name"], (
                f"alias '{alias}' resolved to '{alias_map[alias]}', expected '{lang['prompt_name']}'"
            )


# ============================================================================
# Normalization (alias resolution)
# ============================================================================

def test_normalize_exact_prompt_name() -> None:
    """Full prompt_name normalises to itself."""
    _reset_language_cache()
    assert normalize_language("English") == "English"
    assert normalize_language("French") == "French"
    assert normalize_language("Chinese (Simplified)") == "Chinese (Simplified)"


def test_normalize_lowercase_name() -> None:
    """Lowercase prompt_name resolves to canonical form."""
    _reset_language_cache()
    assert normalize_language("english") == "English"
    assert normalize_language("french") == "French"
    assert normalize_language("german") == "German"


def test_normalize_iso_two_letter_codes() -> None:
    """ISO 639-1 codes resolve via aliases."""
    _reset_language_cache()
    assert normalize_language("fr") == "French", "fr → French"
    assert normalize_language("de") == "German", "de → German"
    assert normalize_language("ja") == "Japanese", "ja → Japanese"
    assert normalize_language("zh") == "Chinese (Simplified)", "zh → Chinese (Simplified)"
    assert normalize_language("ar") == "Arabic", "ar → Arabic"


def test_normalize_mixed_case_iso_codes() -> None:
    """Case-insensitive: mixed-case ISO codes resolve correctly."""
    _reset_language_cache()
    assert normalize_language("FR") == "French"
    assert normalize_language("De") == "German"
    assert normalize_language("jA") == "Japanese"


def test_normalize_mixed_case_full_names() -> None:
    """Case-insensitive: weird casing resolves."""
    _reset_language_cache()
    assert normalize_language("fRENch") == "French"
    assert normalize_language("ItALIaN") == "Italian"
    assert normalize_language("ENGLISH") == "English"
    assert normalize_language("ruSSian") == "Russian"
    assert normalize_language("sPanIsh") == "Spanish"


def test_normalize_localised_names() -> None:
    """Non-English aliases (e.g. français, deutsch) resolve to prompt_name."""
    _reset_language_cache()
    assert normalize_language("français") == "French"
    assert normalize_language("francais") == "French"
    assert normalize_language("deutsch") == "German"
    assert normalize_language("italiano") == "Italian"
    assert normalize_language("español") == "Spanish"


def test_normalize_unknown_language_errors() -> None:
    """Unknown language input raises ValueError with valid-name list."""
    _reset_language_cache()
    with pytest.raises(ValueError) as exc_info:
        normalize_language("Klingon")
    msg = str(exc_info.value)
    assert "Unknown language" in msg
    assert "Klingon" in msg
    assert "English" in msg  # valid names should be listed
    assert "French" in msg


def test_normalize_empty_string_errors() -> None:
    """Empty string is not a valid language."""
    _reset_language_cache()
    with pytest.raises(ValueError):
        normalize_language("")


# ============================================================================
# Missing file fallback
# ============================================================================

def test_missing_file_falls_back_to_defaults(tmp_path: Path) -> None:
    """When languages.json does not exist, fallback to English-only defaults with warning."""
    import language_sampler

    # Redirect config path to a nonexistent temp location
    original_path = language_sampler.LANGUAGE_CONFIG_PATH
    language_sampler.LANGUAGE_CONFIG_PATH = tmp_path / "nonexistent.json"
    language_sampler._LANGUAGE_CONFIG = None
    try:
        config = language_sampler._load_language_config()
        # Should have fallback languages
        assert len(config["languages"]) == len(language_sampler._FALLBACK_LANGUAGE_ENTRIES)
        assert config["preferred_language"] == "English"
        # All fallback languages should be detectable
        assert len(config["detectable_names"]) == len(language_sampler._FALLBACK_LANGUAGE_ENTRIES)
    finally:
        language_sampler.LANGUAGE_CONFIG_PATH = original_path
        language_sampler._LANGUAGE_CONFIG = None


# ============================================================================
# Malformed file fallback
# ============================================================================

def test_malformed_json_falls_back(tmp_path: Path) -> None:
    """Invalid JSON triggers fallback to defaults with warning."""
    import language_sampler

    bad_path = tmp_path / "bad_languages.json"
    bad_path.write_text("this is not json {{{")

    original_path = language_sampler.LANGUAGE_CONFIG_PATH
    language_sampler.LANGUAGE_CONFIG_PATH = bad_path
    language_sampler._LANGUAGE_CONFIG = None
    try:
        config = language_sampler._load_language_config()
        assert len(config["languages"]) == len(language_sampler._FALLBACK_LANGUAGE_ENTRIES)
        assert config["preferred_language"] == "English"
    finally:
        language_sampler.LANGUAGE_CONFIG_PATH = original_path
        language_sampler._LANGUAGE_CONFIG = None


def test_missing_languages_key_falls_back(tmp_path: Path) -> None:
    """JSON without 'languages' key triggers fallback."""
    import language_sampler

    bad_path = tmp_path / "no_languages.json"
    bad_path.write_text('{"preferred_language": "French"}')

    original_path = language_sampler.LANGUAGE_CONFIG_PATH
    language_sampler.LANGUAGE_CONFIG_PATH = bad_path
    language_sampler._LANGUAGE_CONFIG = None
    try:
        config = language_sampler._load_language_config()
        assert config["preferred_language"] == "English"  # default, not French
    finally:
        language_sampler.LANGUAGE_CONFIG_PATH = original_path
        language_sampler._LANGUAGE_CONFIG = None


def test_empty_languages_array_falls_back(tmp_path: Path) -> None:
    """JSON with empty languages array triggers fallback."""
    import language_sampler

    bad_path = tmp_path / "empty_languages.json"
    bad_path.write_text('{"languages": []}')

    original_path = language_sampler.LANGUAGE_CONFIG_PATH
    language_sampler.LANGUAGE_CONFIG_PATH = bad_path
    language_sampler._LANGUAGE_CONFIG = None
    try:
        config = language_sampler._load_language_config()
        assert len(config["languages"]) == len(language_sampler._FALLBACK_LANGUAGE_ENTRIES)
    finally:
        language_sampler.LANGUAGE_CONFIG_PATH = original_path
        language_sampler._LANGUAGE_CONFIG = None


def test_bad_languages_entry_skipped(tmp_path: Path) -> None:
    """Individual bad entries are skipped; partial valid data still loads."""
    import language_sampler

    mixed_path = tmp_path / "mixed_languages.json"
    mixed_path.write_text(json.dumps({
        "preferred_language": "French",
        "detection_prompt": "Detect: {detectable_languages}. Text: {text}",
        "languages": [
            {"prompt_name": "English", "aliases": ["english", "en"], "detectable": True},
            "not an object",
            None,
            123,
            {"aliases": ["french"], "detectable": True},  # missing prompt_name
            {"prompt_name": "French", "aliases": ["french", "fr"], "detectable": True},
        ],
    }))

    original_path = language_sampler.LANGUAGE_CONFIG_PATH
    language_sampler.LANGUAGE_CONFIG_PATH = mixed_path
    language_sampler._LANGUAGE_CONFIG = None
    try:
        config = language_sampler._load_language_config()
        # Should have loaded English and French successfully
        assert len(config["languages"]) == 2
        names = [lang["prompt_name"] for lang in config["languages"]]
        assert "English" in names
        assert "French" in names
        # preferred_language normalizes through alias map
        assert config["preferred_language"] == "French"
    finally:
        language_sampler.LANGUAGE_CONFIG_PATH = original_path
        language_sampler._LANGUAGE_CONFIG = None


# ============================================================================
# Detection prompt building
# ============================================================================

def test_build_detection_prompt_fills_placeholders() -> None:
    """_build_detection_prompt fills in {detectable_languages}."""
    _reset_language_cache()
    from language_sampler import _build_detection_prompt

    prompt = _build_detection_prompt(detectable_only=True)
    assert "{detectable_languages}" not in prompt
    # Should contain some language names
    assert "English" in prompt
    assert "French" in prompt
    assert "{text}" in prompt  # text placeholder preserved for later injection


def test_detection_prompt_full_vs_detectable() -> None:
    """detectable_only=False includes all languages, True only detectable ones."""
    _reset_language_cache()
    from language_sampler import _build_detection_prompt

    config = _load_language_config()
    prompt_detectable = _build_detection_prompt(detectable_only=True)
    prompt_all = _build_detection_prompt(detectable_only=False)

    # Both should have the same content since all 28 are detectable
    assert prompt_detectable == prompt_all


def test_detection_sample_injection() -> None:
    """_inject_detection_sample replaces {text} placeholder."""
    from language_sampler import _inject_detection_sample

    template = "Detect: {detectable_languages}. Text: {text}"
    result = _inject_detection_sample(template, "Hello world")
    assert "{text}" not in result
    assert "Hello world" in result
    assert "{detectable_languages}" in result  # preserved for later fill


def test_detect_language_returns_normalized_name() -> None:
    """_default_detect_language returns lowercase prompt_name for supported languages."""
    _reset_language_cache()
    import threading
    import json as _json
    from http.server import HTTPServer, BaseHTTPRequestHandler

    from language_sampler import _default_detect_language

    class _Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            content_len = int(self.headers.get("Content-Length", 0))
            body = self.rfile.read(content_len)
            payload = _json.loads(body)
            system_msg = payload["messages"][0]["content"]
            response_text = ""
            # Simulate: the model responds with "French"
            if "French" in system_msg or "french" in system_msg:
                response_text = "French"
            elif "German" in system_msg or "german" in system_msg:
                response_text = "German"
            else:
                response_text = "English"

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for char in response_text:
                chunk = _json.dumps({"choices": [{"delta": {"content": char}}]})
                self.wfile.write(f"data: {chunk}\n\n".encode())
            self.wfile.write(b"data: [DONE]\n\n")

    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        host = f"http://127.0.0.1:{server.server_port}"
        result = _default_detect_language("Ceci est un texte en français.", host=host)
        # Should return lowercase prompt name
        assert isinstance(result, str)
        assert result.lower() == result  # always lowercase
    finally:
        server.shutdown()
