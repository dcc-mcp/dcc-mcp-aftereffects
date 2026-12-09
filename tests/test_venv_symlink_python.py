"""Regression tests for interpreter paths that are symlinks inside a venv."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

import dcc_mcp_aftereffects.install_discovery as install_discovery
from dcc_mcp_aftereffects.install_discovery import (
    PreflightError,
    _path_uses_link,
    _path_uses_link_above_leaf,
    _venv_safe_python_path,
    resolve_install,
)
from dcc_mcp_aftereffects.install_models import InstallRequest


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


def test_dotdot_cannot_hide_a_linked_parent_from_the_guard(tmp_path: Path) -> None:
    """Normalizing before the guard would collapse ``alias/..`` and hide the link.

    A caller can spell the interpreter as ``alias/../python`` where ``alias`` is
    a directory symlink. ``_venv_safe_python_path`` drops that link during
    normalization, so the check must see the raw input first.
    """
    real_dir = tmp_path / "venv" / ("Scripts" if os.name == "nt" else "bin")
    real_dir.mkdir(parents=True)
    alias = tmp_path / "alias"
    try:
        os.symlink(real_dir, alias)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"directory symlinks are unavailable on this host: {exc}")

    raw = alias / ".." / "python"
    # The raw path still contains the linked parent, so the guard sees it.
    assert _path_uses_link_above_leaf(raw) is True
    # Normalizing first erases the link: this is why resolve_install must check
    # the raw path before calling _venv_safe_python_path.
    assert _path_uses_link_above_leaf(_venv_safe_python_path(raw)) is False


def test_resolve_install_rejects_dotdot_hidden_linked_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Preflight must reject ``alias/../python`` when ``alias`` is a dir link.

    Without the pre-normalization check, the selected interpreter silently
    becomes ``<parent>/python`` -- a different file from the one the caller
    asked for -- and the inspection runs against the wrong Python.
    """
    real_dir = tmp_path / "venv" / ("Scripts" if os.name == "nt" else "bin")
    real_dir.mkdir(parents=True)
    alias = tmp_path / "alias"
    try:
        os.symlink(real_dir, alias)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"directory symlinks are unavailable on this host: {exc}")

    # Stub host attestation so resolution reaches the Python safety check.
    monkeypatch.setattr(
        install_discovery,
        "trusted_host_attestation",
        lambda *_args, **_kwargs: {"version": "24.0"},
    )
    monkeypatch.setattr(
        install_discovery,
        "_resolve_host",
        lambda *_args, **_kwargs: (
            tmp_path / "AfterFX.exe",
            "24.0",
            {"version": "24.0"},
        ),
    )
    called = []
    monkeypatch.setattr(
        install_discovery,
        "_python_metadata",
        lambda path: called.append(path) or {},
    )

    crafted = alias / ".." / "python"
    with pytest.raises(PreflightError, match="link|reparse"):
        resolve_install(
            InstallRequest("install", dcc_path=str(tmp_path / "AfterFX.exe"), python=str(crafted)),
            environ={},
        )
    assert called == []
