"""Receipt-owned upgrade and runtime readiness binding regressions."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

import pytest
from test_install_lifecycle import BridgeRunner, healthy_dependencies, resolved_install

from dcc_mcp_aftereffects.config import AfterEffectsConfig
from dcc_mcp_aftereffects.install_contract import EXIT_OK, EXIT_VERIFY
from dcc_mcp_aftereffects.install_discovery import published_adobepy_release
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


def _legacy_bridge_identity(tmp_path: Path, version: str = "0.12.0") -> dict:
    """A verified official CLI attestation from an older receipt."""
    release = published_adobepy_release(version, "windows-x64")
    assert release is not None
    cli = tmp_path / f"adobepy-{version}-windows-x64" / "bin" / "adobepy.exe"
    cli.parent.mkdir(parents=True)
    cli.write_bytes(b"legacy-cli")
    manifest = cli.parent.parent / "package-manifest.json"
    manifest.write_text(
        json.dumps({"name": "adobepy", "version": version, "runtime": "windows-x64"}),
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
        "version": version,
        "runtime": "windows-x64",
        "bytes": int(release["cli_bytes"]),
        "sha256": release["cli_sha256"],
        "physical": dict(physical),
        "manifest_path": str(manifest),
        "manifest_bytes": int(release["manifest_bytes"]),
        "manifest_sha256": release["manifest_sha256"],
        "manifest_physical": dict(physical),
        "provenance": "official_checksum_release",
        "source": {
            "repository": "https://github.com/dcc-mcp/adobepy",
            "release_tag": release["release_tag"],
            "asset": release["asset"],
            "archive_sha256": release["archive_sha256"],
        },
    }


@pytest.mark.parametrize("version", ["0.12.0", "0.14.2", "0.18.0", "0.19.0"])
def test_legacy_receipt_is_validated_independently_and_upgrades(
    tmp_path: Path, version: str
) -> None:
    """Keep the previous receipt valid for upgrade with the current CLI."""
    resolved = resolved_install(tmp_path)
    install, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK

    receipt = _read_receipt(resolved.receipt_path)
    legacy_bridge = _legacy_bridge_identity(tmp_path, version)
    receipt["bridge"] = dict(legacy_bridge)
    receipt["bridge_identity"] = dict(legacy_bridge)
    _write_receipt(resolved.receipt_path, receipt)

    # The receipt is owned and complete even though this run selected a different CLI.
    state, _ = installation_state(resolved)
    assert state == "installed"
    assert installation_state(resolved, require_current_python=True)[0] == "partial"
    assert receipt_runtime_binding(resolved.extension_path, resolved.receipt_path) is None

    upgraded, upgrade_exit = run_lifecycle(
        InstallRequest("upgrade", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert upgrade_exit == EXIT_OK
    assert upgraded["plan"]["mode"] == "upgrade"
    new_receipt = _read_receipt(resolved.receipt_path)
    assert new_receipt["bridge"]["version"] == "0.23.0"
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


@pytest.mark.parametrize("version", ["0.12.0", "0.14.2", "0.18.0", "0.19.0"])
def test_legacy_receipt_with_unverified_digests_is_partial(tmp_path: Path, version: str) -> None:
    """A self-consistent but self-forged snapshot must not migrate."""
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    receipt = _read_receipt(resolved.receipt_path)
    forged = _legacy_bridge_identity(tmp_path, version)
    forged["sha256"] = hashlib.sha256(b"forged-cli").hexdigest()
    forged["bytes"] = len(b"forged-cli")
    receipt["bridge"] = dict(forged)
    receipt["bridge_identity"] = dict(forged)
    _write_receipt(resolved.receipt_path, receipt)

    state, _ = installation_state(resolved)
    assert state == "partial"


@pytest.mark.parametrize(
    "tampered",
    ["sha256", "bytes", "manifest_sha256", "manifest_bytes"],
)
def test_same_version_receipt_must_match_selected_cli_digests(
    tmp_path: Path, tampered: str
) -> None:
    """The legacy-version exception must not relax same-version ownership evidence."""
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    receipt = _read_receipt(resolved.receipt_path)
    assert installation_state(resolved)[0] == "installed"

    # Change only one digest/size field while keeping the same version string.
    receipt["bridge_identity"][tampered] = "changed"
    receipt["bridge"][tampered] = "changed"
    _write_receipt(resolved.receipt_path, receipt)

    assert installation_state(resolved)[0] == "partial"
    status_report, _ = run_lifecycle(
        InstallRequest("status", as_json=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert status_report["installation_state"] == "partial"


@pytest.mark.parametrize("version", ["0.12.0", "0.14.2", "0.18.0"])
def test_legacy_receipt_upgrade_rollback_preserves_old_receipt(
    tmp_path: Path, version: str
) -> None:
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    receipt = _read_receipt(resolved.receipt_path)
    receipt["bridge"] = dict(_legacy_bridge_identity(tmp_path, version))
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
    assert binding["bridge"]["version"] == "0.23.0"


def _installed_receipt_bytes(tmp_path: Path) -> tuple[object, bytes]:
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    return resolved, resolved.receipt_path.read_bytes()


def test_receipt_ownership_is_shared_between_install_and_runtime(tmp_path: Path) -> None:
    """Ordinary and hard-linked receipts are judged identically by both layers."""
    resolved, original = _installed_receipt_bytes(tmp_path)

    # Ordinary single-link receipt: both layers accept it.
    assert installation_state(resolved)[0] == "installed"
    assert receipt_runtime_binding(resolved.extension_path, resolved.receipt_path) is not None

    # Hard-linked receipt: both layers reject the extra link, on every platform.
    resolved.receipt_path.unlink()
    source = tmp_path / "receipt-hardlink-source.json"
    source.write_bytes(original)
    os.link(source, resolved.receipt_path)
    assert installation_state(resolved)[0] == "partial"
    assert receipt_runtime_binding(resolved.extension_path, resolved.receipt_path) is None


@pytest.mark.skipif(os.name == "nt", reason="Windows runners may not allow symlinks")
def test_symlinked_receipt_is_rejected_by_both_layers(tmp_path: Path) -> None:
    """A symlink to a valid receipt must not yield a runtime binding."""
    resolved, original = _installed_receipt_bytes(tmp_path)

    linked = tmp_path / "receipt-symlink.json"
    resolved.receipt_path.unlink()
    resolved.receipt_path.symlink_to(linked)
    linked.write_bytes(original)
    assert installation_state(resolved)[0] == "partial"
    assert receipt_runtime_binding(resolved.extension_path, resolved.receipt_path) is None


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

    def process_probe(pid: int) -> dict:
        if pid == matching.identity["host_pid"]:
            return {
                "ok": True,
                "executable": str(resolved.host_path),
                "process_start_identity": matching.identity["process_start_identity"],
            }
        if pid == matching.identity["broker"]["pid"]:
            return {
                "ok": True,
                "executable": str(resolved.adobepy_cli),
                "process_start_identity": matching.identity["broker"]["process_start_identity"],
            }
        return {"ok": False}

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        receipt_binding_provider=lambda: binding,
        readiness_probe=lambda **_kwargs: matching,
        process_probe=process_probe,
    )
    assert server._sample_bridge().ready is True
    assert server._readiness.probe.report()["dcc"] is True

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        receipt_binding_provider=lambda: binding,
        readiness_probe=lambda **_kwargs: foreign,
        process_probe=process_probe,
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


def _readiness_with_process_probe(resolved, *, broker_executable=None, host_start=None):
    """Build a matching ready session plus its independent process observer."""
    status = _ready_status(resolved)
    broker_exe = str(broker_executable or resolved.adobepy_cli)
    status.identity["broker"]["executable"] = broker_exe

    def process_probe(pid: int) -> dict:
        if pid == status.identity["host_pid"]:
            return {
                "ok": True,
                "executable": str(resolved.host_path),
                "process_start_identity": host_start or status.identity["process_start_identity"],
            }
        if pid == status.identity["broker"]["pid"]:
            return {
                "ok": True,
                "executable": broker_exe,
                "process_start_identity": status.identity["broker"]["process_start_identity"],
            }
        return {"ok": False}

    return status, process_probe


@pytest.mark.parametrize("version", ["0.12.0", "0.14.2", "0.18.0"])
def test_server_requires_both_receipt_and_broker_upgrade(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, version: str
) -> None:
    resolved, _ = _installed_receipt_bytes(tmp_path)
    legacy = _legacy_bridge_identity(tmp_path, version)
    receipt = _read_receipt(resolved.receipt_path)
    receipt.update(bridge=legacy, bridge_identity=legacy)
    _write_receipt(resolved.receipt_path, receipt)

    # Let the server resolve and read the on-disk receipt on every sample.
    monkeypatch.setenv("DCC_MCP_AFTEREFFECTS_STATE_DIR", str(resolved.receipt_path.parent.parent))
    monkeypatch.setenv("DCC_MCP_AFTEREFFECTS_EXTENSION_DIR", str(resolved.extension_path))
    status, observe = _readiness_with_process_probe(
        resolved, broker_executable=legacy["executable"]
    )
    status.identity["broker"]["version"] = version
    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        readiness_probe=lambda **_kwargs: status,
        process_probe=lambda pid: observe(pid),
    )

    # The old broker matches the old receipt, but neither matches this adapter.
    assert server._sample_bridge().ready is False
    assert server._readiness.probe.report()["dcc"] is False
    assert server._receipt_binding() == (None, True)

    _, upgrade_exit = run_lifecycle(
        InstallRequest("upgrade", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert upgrade_exit == EXIT_OK
    assert server._sample_bridge().ready is False

    status, observe = _readiness_with_process_probe(resolved)
    assert server._sample_bridge().ready is True
    assert server._readiness.probe.report()["dcc"] is True


def test_server_rejects_stale_process_identity(tmp_path: Path) -> None:
    """A ready RPC whose PID identity cannot be independently observed must stay red."""
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    binding = receipt_runtime_binding(resolved.extension_path, resolved.receipt_path)
    assert binding is not None

    # The probe reports the old start token but the independent observer sees a new one.
    _, failing_probe = _readiness_with_process_probe(resolved, host_start="host-restarted")
    failing_status, _ = _readiness_with_process_probe(resolved)
    failing_status.identity["process_start_identity"] = "host-old-token"

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        receipt_binding_provider=lambda: binding,
        readiness_probe=lambda **_kwargs: failing_status,
        process_probe=failing_probe,
    )
    assert server._sample_bridge().ready is False
    assert server._readiness.probe.report()["dcc"] is False


def test_server_rejects_foreign_broker_executable(tmp_path: Path) -> None:
    """A broker executable differing from the receipted CLI must stay red."""
    resolved = resolved_install(tmp_path)
    _, install_exit = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=healthy_dependencies(BridgeRunner()),
    )
    assert install_exit == EXIT_OK
    binding = receipt_runtime_binding(resolved.extension_path, resolved.receipt_path)
    assert binding is not None

    foreign_cli = tmp_path / "foreign" / "bin" / "adobepy.exe"
    foreign_cli.parent.mkdir(parents=True)
    foreign_cli.write_bytes(b"foreign")
    status, process_probe = _readiness_with_process_probe(resolved, broker_executable=foreign_cli)

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        receipt_binding_provider=lambda: binding,
        readiness_probe=lambda **_kwargs: status,
        process_probe=process_probe,
    )
    assert server._sample_bridge().ready is False
    assert server._readiness.probe.report()["dcc"] is False


def test_server_honours_extension_override_and_fails_closed_on_resolution_error(
    monkeypatch, tmp_path: Path
) -> None:
    """Readiness must use the installer's extension override and stay red on path errors."""
    state_dir = tmp_path / "state"
    extension = tmp_path / "custom-CEP" / "extensions" / "dcc-mcp-aftereffects"
    receipt = state_dir / "receipts" / "aftereffects.json"
    receipt.parent.mkdir(parents=True)
    monkeypatch.setenv("DCC_MCP_AFTEREFFECTS_STATE_DIR", str(state_dir))
    monkeypatch.setenv("DCC_MCP_AFTEREFFECTS_EXTENSION_DIR", str(extension))
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))

    # The receipt artifact exists but is invalid; the installer resolved the custom
    # extension path. A fresh-profile fallback would incorrectly restore readiness.
    receipt.write_text("{not json", encoding="utf-8")
    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        readiness_probe=lambda **_kwargs: AfterEffectsStatus(
            True, version="24.6", target="default"
        ),
    )
    assert server._sample_bridge().ready is False

    # When the CEP profile cannot be resolved at all (e.g. Linux without APPDATA),
    # readiness must still stay red rather than treating it as a fresh profile.
    monkeypatch.delenv("APPDATA", raising=False)
    monkeypatch.delenv("DCC_MCP_AFTEREFFECTS_EXTENSION_DIR", raising=False)
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.server.runtime_receipt_paths",
        lambda: (_ for _ in ()).throw(RuntimeError("unsupported platform")),
    )
    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        readiness_probe=lambda **_kwargs: AfterEffectsStatus(
            True, version="24.6", target="default"
        ),
    )
    assert server._sample_bridge().ready is False
