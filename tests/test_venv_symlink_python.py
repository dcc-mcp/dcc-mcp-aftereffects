"""Regression tests for interpreter paths that are symlinks inside a venv."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from dcc_mcp_aftereffects.install_discovery import (
    _path_uses_link,
    _path_uses_link_above_leaf,
    _venv_safe_python_path,
)


def test_venv_python_symlink_stays_inside_venv(tmp_path: Path) -> None:
    bin_dir = tmp_path / "venv" / ("Scripts" if os.name == "nt" else "bin")
    bin_dir.mkdir(parents=True)
    link = bin_dir / ("python.exe" if os.name == "nt" else "python")
    try:
        os.symlink(sys.executable, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks are unavailable on this host: {exc}")

    normalized = _venv_safe_python_path(link)
    assert normalized == link
    assert normalized == _venv_safe_python_path(str(link))
    assert normalized != link.resolve()


def test_leaf_python_symlink_is_allowed_but_intermediate_links_are_not(tmp_path: Path) -> None:
    bin_dir = tmp_path / "venv" / ("Scripts" if os.name == "nt" else "bin")
    bin_dir.mkdir(parents=True)
    link = bin_dir / ("python.exe" if os.name == "nt" else "python")
    try:
        os.symlink(sys.executable, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"symlinks are unavailable on this host: {exc}")

    # The leaf is a venv Python symlink: allowed for interpreter checks only.
    assert _path_uses_link_above_leaf(link) is False
    assert _path_uses_link(link) is True

    # A link in a parent directory is still rejected by both helpers.
    linked_parent = tmp_path / "linked-venv"
    try:
        os.symlink(bin_dir, linked_parent)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable on this host")
    nested = linked_parent / link.name
    assert _path_uses_link_above_leaf(nested) is True
    assert _path_uses_link(nested) is True
