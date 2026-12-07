"""Receipt-owned upgrade and runtime readiness binding regressions."""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path

from test_install_lifecycle import BridgeRunner, healthy_dependencies, resolved_install

from dcc_mcp_aftereffects.config import AfterEffectsConfig
from dcc_mcp_aftereffects.install_contract import EXIT_OK, EXIT_VERIFY
from dcc_mcp_aftereffects.install_models import InstallRequest
from dcc_mcp_aftereffects.install_service import run_lifecycle
from dcc_mcp_aftereffects.install_verification import (
    installation_state,
    receipt_binding_matches_status,
    receipt_runtime_binding,
)
from dcc_mcp_aftereffects.runtime import AfterEffectsStatus
from dcc_mcp_aftereffects.server import AfterEffectsMcpServer


def _read_receipt(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _write_receipt(path: Path, receipt: dict) -> None:
    path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _legacy_bridge_identity(tmp_path: Path) -> dict:
    """A structurally valid 0.12 official CLI attestation from an older receipt."""
    cli = tmp_path / "adobepy-0.12.0-windows-x64" / "bin" / "adobepy.exe"
    cli.parent.mkdir(parents=True)
    cli.write_bytes(b"legacy-cli")
    manifest = cli.parent.parent / "package-manifest.json"
    manifest.write_text(
        json.dumps({"name": "adobepy", "version": "0.12.0", "runtime": "windows-x64"}),
        encoding="utf-8",
    )
    physical = {
        "device": 1,
        "inode": 2,
        "mode": 3,
        "links": 1,
        "modified_ns": 4,
        "changed_ns": 5,
    }
    return {
        "executable": str(cli),
        "version": "0.12.0",
        "runtime": "windows-x64",
        "bytes": len(cli.read_bytes()),
        "sha256": hashlib.sha256(cli.read_bytes()).hexdigest(),
        "physical": dict(physical),
        "manifest_path": str(manifest),
        "manifest_bytes": len(manifest.read_bytes()),
        "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
        "manifest_physical": dict(physical),
        "provenance": "official_checksum_release",
    }


def test_legacy_receipt_is_validated_independently_and_upgrades(tmp_path: Path) -> None:
    """A 0.12 receipt stays installed when a 0.14 CLI is selected for staging."""
    resolved = resolved_install(tmp_path)
    install, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK

    receipt = _read_receipt(resolved.receipt_path)
    legacy_bridge = _legacy_bridge_identity(tmp_path)
    receipt["bridge"] = dict(legacy_bridge)
    receipt["bridge_identity"] = dict(legacy_bridge)
    _write_receipt(resolved.receipt_path, receipt)

    # The receipt is owned and complete even though this run selected a different CLI.
    state, _ = installation_state(resolved)
    assert state == "installed"

    upgraded, upgrade_exit = run_lifecycle(
        InstallRequest("upgrade", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert upgrade_exit == EXIT_OK
    assert upgraded["plan"]["mode"] == "upgrade"
    new_receipt = _read_receipt(resolved.receipt_path)
    assert new_receipt["bridge"]["version"] == "0.14.2"
    assert new_receipt["bridge_identity"] == new_receipt["bridge"]


def test_legacy_receipt_with_forged_bridge_identity_is_partial(tmp_path: Path) -> None:
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    receipt = _read_receipt(resolved.receipt_path)
    receipt["bridge_identity"] = {"version": "0.12.0"}
    _write_receipt(resolved.receipt_path, receipt)

    state, _ = installation_state(resolved)
    assert state == "partial"


def test_legacy_receipt_upgrade_rollback_preserves_old_receipt(tmp_path: Path) -> None:
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    receipt = _read_receipt(resolved.receipt_path)
    receipt["bridge"] = dict(_legacy_bridge_identity(tmp_path))
    receipt["bridge_identity"] = dict(receipt["bridge"])
    _write_receipt(resolved.receipt_path, receipt)
    old_receipt = resolved.receipt_path.read_bytes()
    old_manifest = (resolved.extension_path / "manifest.xml").read_bytes()

    failing = healthy_dependencies(BridgeRunner())
    failing.readiness_probe = lambda _resolved: AfterEffectsStatus(
        False, reason="new CEP bridge did not bind"
    )
    report, exit_code = run_lifecycle(
        InstallRequest("upgrade", as_json=True, yes=True),
        resolved=resolved,
        dependencies=failing,
    )
    assert exit_code == EXIT_VERIFY
    assert report["previous_install_restored"] is True
    assert resolved.receipt_path.read_bytes() == old_receipt
    assert (resolved.extension_path / "manifest.xml").read_bytes() == old_manifest


def test_runtime_binding_requires_adapter_owned_receipt(tmp_path: Path) -> None:
    resolved = resolved_install(tmp_path)
    assert receipt_runtime_binding(resolved.extension_path, resolved.receipt_path) is None

    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    binding = receipt_runtime_binding(resolved.extension_path, resolved.receipt_path)
    assert binding is not None
    assert binding["host_path"] == resolved.host_path
    assert binding["target"] == resolved.target
    assert binding["bridge"]["version"] == "0.14.2"


def _ready_status(resolved) -> AfterEffectsStatus:
    return healthy_dependencies(BridgeRunner()).readiness_probe(resolved)


def test_server_readiness_uses_receipt_binding_without_weakening_cep(tmp_path: Path) -> None:
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    binding = receipt_runtime_binding(resolved.extension_path, resolved.receipt_path)
    assert binding is not None

    matching = _ready_status(resolved)
    assert receipt_binding_matches_status(binding, matching) is True

    # A ready session from a different host/CLI must not be reported as ready.
    foreign = replace(
        matching,
        version="99.0",
        identity={
            **matching.identity,
            "broker": {**matching.identity["broker"], "version": "0.12.0"},
        },
    )
    assert receipt_binding_matches_status(binding, foreign) is False

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        receipt_binding_provider=lambda: binding,
        readiness_probe=lambda **_kwargs: matching,
    )
    assert server._sample_bridge().ready is True
    assert server._readiness.probe.report()["dcc"] is True

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        receipt_binding_provider=lambda: binding,
        readiness_probe=lambda **_kwargs: foreign,
    )
    assert server._sample_bridge().ready is False
    assert server._readiness.probe.report()["dcc"] is False


def test_server_fails_closed_when_receipt_artifact_is_invalid(monkeypatch, tmp_path: Path) -> None:
    """A present but untrusted receipt must not restore unbound readiness."""
    state_dir = tmp_path / "state"
    receipt = state_dir / "receipts" / "aftereffects.json"
    receipt.parent.mkdir(parents=True)
    receipt.write_text("{not json", encoding="utf-8")
    extension = tmp_path / "CEP" / "extensions" / "dcc-mcp-aftereffects"
    monkeypatch.setenv("DCC_MCP_AFTEREFFECTS_STATE_DIR", str(state_dir))
    monkeypatch.setenv("DCC_MCP_AFTEREFFECTS_EXTENSION_DIR", str(extension))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        readiness_probe=lambda **_kwargs: AfterEffectsStatus(
            True, version="24.6", target="default"
        ),
    )
    status = server._sample_bridge()
    assert status.ready is False
    assert server._readiness.probe.report()["dcc"] is False
