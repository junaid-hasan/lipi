"""Tests for scripts/utils.py."""

from __future__ import annotations

import sys
from pathlib import Path

LIPI_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = LIPI_ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))


def test_nested_dict_traversal() -> None:
    from utils import _get_nested

    d = {"a": {"b": {"c": 42}}}
    assert _get_nested(d, "a", "b", "c") == 42


def test_nested_list_traversal() -> None:
    from utils import _get_nested

    d = {"a": [10, 20, 30]}
    assert _get_nested(d, "a", 1) == 20


def test_missing_key_returns_none() -> None:
    from utils import _get_nested

    d = {"a": 1}
    assert _get_nested(d, "x") is None


def test_missing_nested_key_returns_none() -> None:
    from utils import _get_nested

    d = {"a": {"b": 1}}
    assert _get_nested(d, "a", "c") is None


def test_list_index_out_of_range_returns_none() -> None:
    from utils import _get_nested

    d = {"a": [1, 2]}
    assert _get_nested(d, "a", 5) is None


def test_mixed_dict_list_path() -> None:
    from utils import _get_nested

    d = {"items": [{"name": "Alice"}, {"name": "Bob"}]}
    assert _get_nested(d, "items", 1, "name") == "Bob"


def test_empty_input() -> None:
    from utils import _get_nested

    # No keys provided — returns the input unchanged
    assert _get_nested({}) == {}
    # Missing key in empty dict
    assert _get_nested({}, "x") is None


def test_top_level_key() -> None:
    from utils import _get_nested

    d = {"key": "value"}
    assert _get_nested(d, "key") == "value"


def test_non_dict_intermediate_returns_none() -> None:
    from utils import _get_nested

    d = {"a": 42}
    # 42 is not a dict/list, so further traversal should return None
    assert _get_nested(d, "a", "b") is None


def test_deeply_nested() -> None:
    from utils import _get_nested

    d = {"level1": [{"level2": {"level3": [{"level4": "found"}]}}]}
    assert _get_nested(d, "level1", 0, "level2", "level3", 0, "level4") == "found"
