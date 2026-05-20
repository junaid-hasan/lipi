"""Tests for scripts/serve.py and server lifecycle in pipeline scripts."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ============================================================================
# PID file helpers
# ============================================================================

def test_read_pid_none_when_file_missing(tmp_path: Path) -> None:
    """_read_pid returns None when PID file doesn't exist."""
    import serve
    with patch.object(serve, "PID_FILE", tmp_path / "nonexistent.pid"):
        assert serve._read_pid() is None


def test_read_pid_returns_int(tmp_path: Path) -> None:
    """_read_pid returns the PID as int."""
    import serve
    pid_file = tmp_path / "llama-server.pid"
    pid_file.write_text("12345\n")
    with patch.object(serve, "PID_FILE", pid_file):
        assert serve._read_pid() == 12345


def test_read_pid_returns_none_for_garbage(tmp_path: Path) -> None:
    """_read_pid returns None for unparseable PID file."""
    import serve
    pid_file = tmp_path / "llama-server.pid"
    pid_file.write_text("not-a-number")
    with patch.object(serve, "PID_FILE", pid_file):
        assert serve._read_pid() is None


def test_write_and_remove_pid(tmp_path: Path) -> None:
    """_write_pid creates file, _remove_pid deletes it."""
    import serve
    pid_file = tmp_path / "llama-server.pid"
    with patch.object(serve, "PID_FILE", pid_file):
        serve._write_pid(42)
        assert pid_file.exists()
        assert pid_file.read_text().strip() == "42"

        serve._remove_pid()
        assert not pid_file.exists()


def test_is_process_running_self(tmp_path: Path) -> None:
    """_is_process_running returns True for our own PID."""
    import os
    import serve

    assert serve._is_process_running(os.getpid()) is True


def test_is_process_running_nonexistent(tmp_path: Path) -> None:
    """_is_process_running returns False for a high PID that doesn't exist."""
    import serve

    # PID 999999 is extremely unlikely to exist
    assert serve._is_process_running(999999) is False


# ============================================================================
# Health checks — check_server
# ============================================================================

def test_check_server_returns_true_when_reachable() -> None:
    """check_server returns True when /v1/models returns 200."""
    import serve

    class _FakeResponse:
        status_code = 200

    with patch("requests.get", return_value=_FakeResponse()):
        assert serve.check_server() is True


def test_check_server_returns_false_on_connection_error() -> None:
    """check_server returns False on connection error."""
    import serve
    import requests as rq

    with patch("requests.get", side_effect=rq.ConnectionError("refused")):
        assert serve.check_server() is False


def test_check_server_returns_false_on_500() -> None:
    """check_server returns False when server returns 500."""
    import serve

    class _FakeResponse:
        status_code = 500

    with patch("requests.get", return_value=_FakeResponse()):
        assert serve.check_server() is False


# ============================================================================
# _maybe_start_server — pipeline lifecycle contract
# ============================================================================

def test_auto_start_false_never_starts(tmp_path: Path, monkeypatch) -> None:
    """When auto_start_server=False, no server is started."""
    from run_translate import _maybe_start_server

    start_called = []

    def fake_start_server(**kwargs):
        start_called.append(1)

    monkeypatch.setattr("run_translate.start_server", fake_start_server)
    monkeypatch.setattr("run_translate.check_server", lambda host: False)

    result = _maybe_start_server("http://127.0.0.1:8080", auto_start=False)
    assert result is False
    assert len(start_called) == 0


def test_server_already_running_does_not_start(tmp_path: Path, monkeypatch) -> None:
    """When server is already reachable and model is healthy, don't start a new one."""
    from run_translate import _maybe_start_server

    start_called = []

    def fake_start_server(**kwargs):
        start_called.append(1)

    monkeypatch.setattr("run_translate.start_server", fake_start_server)
    monkeypatch.setattr("run_translate.check_server", lambda host: True)
    monkeypatch.setattr("run_translate.check_model_ready", lambda model, host=None, timeout=None: True)

    result = _maybe_start_server("http://127.0.0.1:8080", auto_start=True)
    assert result is False  # Did not start → caller will NOT stop
    assert len(start_called) == 0


def test_server_not_running_starts_and_returns_true(tmp_path: Path, monkeypatch) -> None:
    """When server is down, start it → caller stops it in finally."""
    from run_translate import _maybe_start_server

    start_called = []

    def fake_start_server(**kwargs):
        start_called.append(1)

    monkeypatch.setattr("run_translate.start_server", fake_start_server)
    monkeypatch.setattr("run_translate.check_server", lambda host: False)
    monkeypatch.setattr("run_translate.wait_for_server", lambda host: True)
    monkeypatch.setattr("run_translate._wait_for_model", lambda host, model: True)
    monkeypatch.setattr("run_translate.check_model_ready", lambda model, host=None, timeout=None: True)

    result = _maybe_start_server("http://127.0.0.1:8080", auto_start=True)
    assert result is True  # We started → caller will stop
    assert len(start_called) == 1


def test_remote_host_never_starts_even_if_down(tmp_path: Path, monkeypatch) -> None:
    """Remote hosts are never auto-started (only localhost)."""
    from run_translate import _maybe_start_server

    start_called = []

    def fake_start_server(**kwargs):
        start_called.append(1)

    monkeypatch.setattr("run_translate.start_server", fake_start_server)
    monkeypatch.setattr("run_translate.check_server", lambda host: False)

    result = _maybe_start_server("http://192.168.1.100:8080", auto_start=True)
    assert result is False
    assert len(start_called) == 0


# ============================================================================
# Pipeline integration: server NOT stopped when already running
# ============================================================================

def test_pipeline_does_not_stop_already_running_server(tmp_path: Path, monkeypatch) -> None:
    """If server was already running before pipeline, it must NOT be stopped after."""
    from run_translate import run_translate_pipeline

    FIXTURES = LIPI_ROOT / "tests" / "fixtures"
    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    stop_calls = []

    def fake_stop_server():
        stop_calls.append(1)

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "Some text."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        return "english"

    # Server IS already running and model is healthy
    monkeypatch.setattr("run_translate.check_server", lambda host: True)
    monkeypatch.setattr("run_translate.check_model_ready", lambda model, host=None, timeout=None: True)
    monkeypatch.setattr("run_translate.stop_server", fake_stop_server)

    run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        source_language="English",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=True,
    )

    assert len(stop_calls) == 0, (
        "Server was already running — pipeline must NOT stop it"
    )


def test_pipeline_stops_server_it_started(tmp_path: Path, monkeypatch) -> None:
    """If pipeline started the server, it must stop it when done."""
    from run_translate import run_translate_pipeline

    FIXTURES = LIPI_ROOT / "tests" / "fixtures"
    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    start_calls = []
    stop_calls = []

    def fake_start_server(**kwargs):
        start_calls.append(1)

    def fake_stop_server():
        stop_calls.append(1)

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "Some text."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect_language(sample: str, **kwargs) -> str:
        return "english"

    # Server is NOT running → pipeline starts it
    monkeypatch.setattr("run_translate.check_server", lambda host: False)
    monkeypatch.setattr("run_translate.wait_for_server", lambda host: True)
    monkeypatch.setattr("run_translate._wait_for_model", lambda host, model: True)
    monkeypatch.setattr("run_translate.check_model_ready", lambda model, host=None, timeout=None: True)
    monkeypatch.setattr("run_translate.start_server", fake_start_server)
    monkeypatch.setattr("run_translate.stop_server", fake_stop_server)

    run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        source_language="English",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect_language,
        render_html=False,
        auto_start_server=True,
    )

    assert len(start_calls) == 1, "Server was down — pipeline must start it"
    assert len(stop_calls) == 1, "Pipeline started server — must stop it"


def test_ocr_pipeline_does_not_stop_already_running_server(tmp_path: Path, monkeypatch) -> None:
    """run_ocr.py obeys the same lifecycle contract: don't stop pre-existing server."""
    from run_ocr import run_ocr_pipeline

    FIXTURES = LIPI_ROOT / "tests" / "fixtures"
    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    stop_calls = []

    def fake_stop_server():
        stop_calls.append(1)

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "Some text."

    monkeypatch.setattr("run_ocr.check_server", lambda host: True)
    monkeypatch.setattr("run_ocr.check_model_ready", lambda model, host=None, timeout=None: True)
    monkeypatch.setattr("run_ocr.stop_server", fake_stop_server)

    run_ocr_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        ocr_fn=_mock_ocr,
        render_html=False,
        auto_start_server=True,
    )

    assert len(stop_calls) == 0, (
        "Server was already running — pipeline must NOT stop it"
    )


def test_ocr_pipeline_stops_server_it_started(tmp_path: Path, monkeypatch) -> None:
    """run_ocr.py stops the server it started."""
    from run_ocr import run_ocr_pipeline

    FIXTURES = LIPI_ROOT / "tests" / "fixtures"
    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    start_calls = []
    stop_calls = []

    def fake_start_server(**kwargs):
        start_calls.append(1)

    def fake_stop_server():
        stop_calls.append(1)

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "Some text."

    monkeypatch.setattr("run_ocr.check_server", lambda host: False)
    monkeypatch.setattr("run_ocr.wait_for_server", lambda host: True)
    monkeypatch.setattr("run_ocr._wait_for_model", lambda host, model: True)
    monkeypatch.setattr("run_ocr.check_model_ready", lambda model, host=None, timeout=None: True)
    monkeypatch.setattr("run_ocr.start_server", fake_start_server)
    monkeypatch.setattr("run_ocr.stop_server", fake_stop_server)

    run_ocr_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        ocr_fn=_mock_ocr,
        render_html=False,
        auto_start_server=True,
    )

    assert len(start_calls) == 1
    assert len(stop_calls) == 1


# ============================================================================
# check_model_ready — catches dead backend (router alive, model dead)
# ============================================================================

def test_check_model_ready_true_on_200() -> None:
    """check_model_ready returns True when model responds with 200."""
    import serve

    class _FakeResponse:
        status_code = 200

    with patch("requests.post", return_value=_FakeResponse()):
        assert serve.check_model_ready("TRANSLATION", timeout=5) is True


def test_check_model_ready_false_on_500() -> None:
    """check_model_ready returns False on HTTP 500 (dead backend)."""
    import serve

    class _FakeResponse:
        status_code = 500

    with patch("requests.post", return_value=_FakeResponse()):
        assert serve.check_model_ready("TRANSLATION", timeout=5) is False


def test_check_model_ready_false_on_connection_error() -> None:
    """check_model_ready returns False on connection error."""
    import serve
    import requests as rq

    with patch("requests.post", side_effect=rq.ConnectionError("refused")):
        assert serve.check_model_ready("TRANSLATION", timeout=5) is False


def test_check_model_ready_false_on_timeout() -> None:
    """check_model_ready returns False on read timeout."""
    import serve
    import requests as rq

    with patch("requests.post", side_effect=rq.ReadTimeout("timed out")):
        assert serve.check_model_ready("TRANSLATION", timeout=5) is False


def test_pipeline_restarts_when_model_dead(tmp_path: Path, monkeypatch) -> None:
    """If server is reachable but model is dead, pipeline restarts the server."""
    from run_translate import run_translate_pipeline

    FIXTURES = LIPI_ROOT / "tests" / "fixtures"
    pdf = FIXTURES / "abks.pdf"
    out_dir = tmp_path / "output"

    restart_log: list[str] = []

    def fake_stop():
        restart_log.append("stop")

    def fake_start(**kwargs):
        restart_log.append("start")

    def _mock_ocr(image_path: str, **kwargs) -> str:
        return "Some text."

    def _mock_translate(page_body: str, **kwargs) -> str:
        return page_body

    def _mock_detect(sample: str, **kwargs) -> str:
        return "english"

    # Scenario: router responds (check_server=True) but TRANSLATION is dead
    monkeypatch.setattr("run_translate.check_server", lambda host: True)
    monkeypatch.setattr("run_translate.check_model_ready", lambda model, host=None, timeout=None: False)
    monkeypatch.setattr("run_translate.wait_for_server", lambda host: True)
    monkeypatch.setattr("run_translate._wait_for_model", lambda host, model: True)
    monkeypatch.setattr("run_translate.stop_server", fake_stop)
    monkeypatch.setattr("run_translate.start_server", fake_start)

    run_translate_pipeline(
        str(pdf),
        str(out_dir),
        pages="1-1",
        dpi=72,
        source_language="English",
        ocr_fn=_mock_ocr,
        translate_fn=_mock_translate,
        detect_language_fn=_mock_detect,
        render_html=False,
        auto_start_server=True,
    )

    assert "stop" in restart_log, "Must stop old server when model is dead"
    assert "start" in restart_log, "Must start fresh server"
