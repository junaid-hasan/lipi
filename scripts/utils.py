#!/usr/bin/env python3
"""Shared utilities used across lipi scripts."""

from __future__ import annotations

from typing import Any


def _get_nested(d: dict | list, *keys: Any) -> Any:
    """Safely traverse a nested dict/list structure.

    Returns ``None`` if any key or index is missing.

    Examples:
        >>> _get_nested({"a": {"b": 1}}, "a", "b")
        1
        >>> _get_nested([10, 20], 0)
        10
        >>> _get_nested({"a": 1}, "x")
        None
        >>> _get_nested({"a": [{"b": 2}]}, "a", 0, "b")
        2
    """
    current: Any = d
    for key in keys:
        if isinstance(current, dict):
            current = current.get(key)
        elif isinstance(current, list) and isinstance(key, int) and key < len(current):
            current = current[key]
        else:
            return None
    return current
