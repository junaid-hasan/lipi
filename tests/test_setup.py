"""Tests for scripts/setup.py — verify-katex subcommand."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


# ============================================================================
# Helper: create a minimal pandoc.html template for testing
# ============================================================================

MINIMAL_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.22/dist/katex.min.css"
      integrity="sha384-WRONGHASH1" crossorigin="anonymous">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.22/dist/katex.min.js"
        integrity="sha384-WRONGHASH2" crossorigin="anonymous"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.22/dist/contrib/auto-render.min.js"
        integrity="sha384-WRONGHASH3" crossorigin="anonymous">
</script>
</head>
<body></body>
</html>"""

# Known-good content for computing sha384
CSS_CONTENT = b"/* katex css content */"
JS_CONTENT = b"/* katex js content */"
AUTORENDER_CONTENT = b"/* auto-render js content */"


# ============================================================================
# verify_katex
# ============================================================================

def mocked_requests_get(url, *args, **kwargs):
    """Return known content based on URL."""
    m = MagicMock()
    m.status_code = 200
    if "katex.min.css" in url:
        m.content = CSS_CONTENT
    elif "auto-render" in url:
        m.content = AUTORENDER_CONTENT
    else:
        m.content = JS_CONTENT
    return m


def test_verify_katex_detects_mismatch(tmp_path: Path) -> None:
    """verify_katex returns (False, report) when hashes don't match."""
    from setup import verify_katex

    template_path = tmp_path / "pandoc.html"
    template_path.write_text(MINIMAL_TEMPLATE)

    with patch("setup.requests.get", side_effect=mocked_requests_get):
        ok, report = verify_katex(str(template_path))
    assert ok is False
    assert "katex.min.css" in report
    assert "katex.min.js" in report
    assert "auto-render.min.js" in report


def test_verify_katex_all_pass(tmp_path: Path) -> None:
    """verify_katex returns (True, report) when all hashes match."""
    from setup import verify_katex

    # Template with correct hashes for the mock content
    good_template = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.22/dist/katex.min.css"
      integrity="sha384-V86zq14MhyOLgJUzIoiH9sTKqpWk69MxMEeJoJJdwCgm3jnvURHrlyIX76o07VFr" crossorigin="anonymous">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.22/dist/katex.min.js"
        integrity="sha384-vgGYVJ0lVJbuVIjRAAFOWxKqz4HQxOu4KzbqI8NScbPIHf42LkKyD29rMrY87Pcg" crossorigin="anonymous"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.22/dist/contrib/auto-render.min.js"
        integrity="sha384-rTTs1xw0v4mql4ovgNGrkQsV/i63b9wHTk6foz0px0tCNU7LsXj3M22Evat6ct2T" crossorigin="anonymous">
</script>
</head>
<body></body>
</html>"""

    template_path = tmp_path / "pandoc.html"
    template_path.write_text(good_template)

    with patch("setup.requests.get", side_effect=mocked_requests_get):
        ok, report = verify_katex(str(template_path))
    assert ok is True
    assert "All hashes match" in report
    assert "PASS katex.min.css" in report
    assert "PASS katex.min.js" in report
    assert "PASS auto-render.min.js" in report


def test_verify_katex_fix_corrects_hashes(tmp_path: Path) -> None:
    """verify_katex --fix updates template with correct hashes."""
    from setup import verify_katex

    template_path = tmp_path / "pandoc.html"
    template_path.write_text(MINIMAL_TEMPLATE)

    with patch("setup.requests.get", side_effect=mocked_requests_get):
        ok, report = verify_katex(str(template_path), fix=True)
    assert ok is False  # First run still reports mismatch (fix happens after)
    assert "Fixed" in report

    # Verify the file was updated with correct hashes
    fixed = template_path.read_text()
    assert "WRONGHASH" not in fixed
    assert "sha384-V86zq14MhyOLgJUzIoiH9sTKqpWk69MxMEeJoJJdwCgm3jnvURHrlyIX76o07VFr" in fixed  # css
    assert "sha384-vgGYVJ0lVJbuVIjRAAFOWxKqz4HQxOu4KzbqI8NScbPIHf42LkKyD29rMrY87Pcg" in fixed  # js
    assert "sha384-rTTs1xw0v4mql4ovgNGrkQsV/i63b9wHTk6foz0px0tCNU7LsXj3M22Evat6ct2T" in fixed  # auto-render

    # Subsequent verify should pass
    with patch("setup.requests.get", side_effect=mocked_requests_get):
        ok2, report2 = verify_katex(str(template_path))
    assert ok2 is True
    assert "All hashes match" in report2


def test_fix_does_not_touch_non_katex_integrity(tmp_path: Path) -> None:
    """Non-KaTeX integrity attributes are left unchanged."""
    from setup import verify_katex

    template = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<script src="https://other.cdn.example/lib.js"
        integrity="sha384-KEEP-THIS-HASH" crossorigin="anonymous"></script>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.22/dist/katex.min.css"
      integrity="sha384-WRONGHASH1" crossorigin="anonymous">
</head>
<body></body>
</html>"""

    template_path = tmp_path / "pandoc.html"
    template_path.write_text(template)

    with patch("setup.requests.get", side_effect=mocked_requests_get):
        ok, report = verify_katex(str(template_path), fix=True)

    fixed = template_path.read_text()
    # Non-KaTeX hash preserved
    assert 'integrity="sha384-KEEP-THIS-HASH"' in fixed
    # KaTeX hash was fixed
    assert 'sha384-V86zq14MhyOLgJUzIoiH9sTKqpWk69MxMEeJoJJdwCgm3jnvURHrlyIX76o07VFr' in fixed


def test_network_failure_reports_error(tmp_path: Path) -> None:
    """Network failure produces a clear error message."""
    from setup import verify_katex

    template_path = tmp_path / "pandoc.html"
    template_path.write_text(MINIMAL_TEMPLATE)

    def failing_get(url, *args, **kwargs):
        import requests as rq
        raise rq.ConnectionError("Connection refused")

    with patch("setup.requests.get", side_effect=failing_get):
        ok, report = verify_katex(str(template_path))
    assert ok is False
    assert "network error" in report
    assert "All hashes" not in report


# ============================================================================
# CLI integration
# ============================================================================

def test_cli_verify_katex_function_interface(tmp_path: Path) -> None:
    """verify_katex function returns (bool, str) with standard interface."""
    from setup import verify_katex

    template_path = tmp_path / "pandoc.html"
    template_path.write_text(MINIMAL_TEMPLATE)

    with patch("setup.requests.get", side_effect=mocked_requests_get):
        ok, report = verify_katex(str(template_path))
    assert isinstance(ok, bool)
    assert isinstance(report, str)
    assert len(report) > 0
