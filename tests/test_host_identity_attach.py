from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from test_adobepy_compat import identity_wire
from test_install_lifecycle import BridgeRunner, healthy_dependencies, resolved_install

from dcc_mcp_aftereffects import cli, install_discovery
from dcc_mcp_aftereffects.host_identity import (
    HOST_IDENTITY_END,
    HOST_IDENTITY_START,
    HostIdentityError,
    build_host_identity_payload,
    derive_profile_id,
    inject_host_identity_js,
    read_owned_config,
    resolve_target_host_process,
)
from dcc_mcp_aftereffects.install_contract import EXIT_INSTALL, EXIT_OK, EXIT_PREFLIGHT
from dcc_mcp_aftereffects.install_discovery import host_process_executable
from dcc_mcp_aftereffects.install_io import read_receipt, write_receipt
from dcc_mcp_aftereffects.install_models import InstallRequest
from dcc_mcp_aftereffects.install_reporting import retry_command
from dcc_mcp_aftereffects.install_service import run_lifecycle
from dcc_mcp_aftereffects.install_verification import (
    _same_path,
    _validate_runtime_identity,
    installation_state,
    receipt_bound_runtime_identity_valid,
    receipt_runtime_binding,
)
from dcc_mcp_aftereffects.runtime import AfterEffectsStatus


def _install_fresh(tmp_path: Path):
    resolved = resolved_install(tmp_path)
    dependencies = healthy_dependencies(BridgeRunner())
    report, code = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert code == EXIT_OK
    assert report["status"] == "ok"
    return resolved, dependencies


def test_cli_parses_attach_and_pid():
    args = cli.build_parser().parse_args(
        ["attach", "--json", "--yes", "--dry-run", "--pid", "4242"]
    )
    assert args.command == "attach"
    assert args.pid == 4242
    assert args.yes is True
    assert args.dry_run is True
    assert args.json is True


def test_retry_command_preserves_pid():
    request = InstallRequest(
        "attach", as_json=True, yes=True, dcc_path="C:/AE/AfterFX.exe", pid=4242
    )
    assert retry_command(request) == [
        "dcc-mcp-aftereffects",
        "attach",
        "--json",
        "--dcc-path",
        "C:/AE/AfterFX.exe",
        "--pid",
        "4242",
        "--yes",
    ]


def test_build_host_identity_payload_normalizes_and_validates():
    payload = build_host_identity_payload(
        pid=4242,
        process_start_identity="windows-filetime:133700000000000000",
        executable_path=r"C:\Program Files\Adobe\Adobe After Effects 2025\Support Files\AfterFX.exe",
        profile_id="cep-profile-0123456789abcdef",
    )
    assert payload == {
        "executablePath": "C:/Program Files/Adobe/Adobe After Effects 2025/Support Files/AfterFX.exe",
        "pid": 4242,
        "processStartIdentity": "windows-filetime:133700000000000000",
        "profileId": "cep-profile-0123456789abcdef",
    }

    for bad_kwargs in (
        {"pid": 0},
        {"pid": -1},
        {"pid": True},
        {"process_start_identity": "bad value with space"},
        {"executable_path": "relative/AfterFX.exe"},
        {"executable_path": "C:/AE/../AfterFX.exe"},
        {"profile_id": ""},
        {"profile_id": "bad\nprofile"},
    ):
        kwargs = {
            "pid": 4242,
            "process_start_identity": "windows-filetime:1337",
            "executable_path": "C:/AE/AfterFX.exe",
            "profile_id": "cep-profile-abc",
        }
        kwargs.update(bad_kwargs)
        with pytest.raises(HostIdentityError):
            build_host_identity_payload(**kwargs)


def test_derive_profile_id_is_deterministic_and_privacy_safe(tmp_path: Path):
    ext = tmp_path / "private-user-home" / "dcc-mcp-aftereffects"
    first = derive_profile_id(ext)
    second = derive_profile_id(ext)
    assert first == second
    assert first.startswith("cep-profile-")
    assert "private-user-home" not in first


def test_inject_host_identity_js_is_idempotent_and_preserves_base_config():
    base = "globalThis.__ADOBEPY_TOKEN='secret-tok';\n"
    first_payload = {
        "executablePath": "C:/AE/AfterFX.exe",
        "pid": 1001,
        "processStartIdentity": "windows-filetime:111",
        "profileId": "cep-profile-1",
    }
    second_payload = {
        "executablePath": "C:/AE/</script>/AfterFX.exe",
        "pid": 2002,
        "processStartIdentity": "windows-filetime:222",
        "profileId": "cep-profile-1",
    }
    once = inject_host_identity_js(base, first_payload)
    assert once.startswith(base)
    assert once.count(HOST_IDENTITY_START) == 1
    assert once.count(HOST_IDENTITY_END) == 1
    assert '"pid":1001' in once

    twice = inject_host_identity_js(once, second_payload)
    assert twice.startswith(base)
    assert twice.count(HOST_IDENTITY_START) == 1
    assert twice.count(HOST_IDENTITY_END) == 1
    assert '"pid":1001' not in twice
    assert '"pid":2002' in twice
    assert "</script>" not in twice
    assert "<\\/script>" in twice


@pytest.mark.parametrize(
    "corrupt",
    [
        f"base\n{HOST_IDENTITY_START}\nno-end\n",
        f"base\n{HOST_IDENTITY_END}\nno-start\n",
        f"base\n{HOST_IDENTITY_END}\n{HOST_IDENTITY_START}\n",
        f"base\n{HOST_IDENTITY_START}\n{HOST_IDENTITY_END}\ntrailing();\n",
        f"base\n{HOST_IDENTITY_START}\n{HOST_IDENTITY_END}\n{HOST_IDENTITY_START}\n{HOST_IDENTITY_END}\n",
    ],
)
def test_inject_host_identity_js_rejects_malformed_markers(corrupt: str):
    with pytest.raises(HostIdentityError):
        inject_host_identity_js(
            corrupt,
            {
                "executablePath": "C:/AE/AfterFX.exe",
                "pid": 1001,
                "processStartIdentity": "windows-filetime:111",
                "profileId": "cep-profile-1",
            },
        )


def test_resolve_target_host_process_handles_explicit_auto_and_ambiguity(tmp_path: Path):
    host = tmp_path / "AfterFX.exe"
    host.write_bytes(b"MZ")
    expected = host_process_executable(host)
    other = tmp_path / "Other.exe"

    def probe_factory(table):
        def probe(pid):
            return table.get(pid, {"ok": False})

        return probe

    table = {
        111: {
            "ok": True,
            "executable": str(expected),
            "process_start_identity": "windows-filetime:111",
        },
        222: {
            "ok": True,
            "executable": str(expected),
            "process_start_identity": "windows-filetime:222",
        },
        333: {
            "ok": True,
            "executable": str(other),
            "process_start_identity": "windows-filetime:333",
        },
    }

    # Explicit matching PID succeeds.
    assert resolve_target_host_process(host, pid=111, process_probe=probe_factory(table))[0] == 111

    # Explicit foreign PID fails closed.
    with pytest.raises(HostIdentityError, match="not a running instance"):
        resolve_target_host_process(host, pid=333, process_probe=probe_factory(table))

    # Zero matching processes fails closed.
    with pytest.raises(HostIdentityError, match="No running After Effects process"):
        resolve_target_host_process(
            host,
            pid=None,
            process_probe=probe_factory(table),
            process_lister=lambda _exe: [333],
        )

    # Multiple matching processes fail closed as ambiguous.
    with pytest.raises(HostIdentityError, match="Multiple matching After Effects processes"):
        resolve_target_host_process(
            host,
            pid=None,
            process_probe=probe_factory(table),
            process_lister=lambda _exe: [111, 222, 333],
        )

    # Single matching process auto-resolves.
    assert (
        resolve_target_host_process(
            host,
            pid=None,
            process_probe=probe_factory(table),
            process_lister=lambda _exe: [222, 333],
        )[0]
        == 222
    )

    # Unstable observation (before != after) fails closed.
    calls = {"count": 0}

    def flaky_probe(_pid):
        calls["count"] += 1
        return {
            "ok": True,
            "executable": str(expected),
            "process_start_identity": f"windows-filetime:{calls['count']}",
        }

    with pytest.raises(HostIdentityError):
        resolve_target_host_process(host, pid=111, process_probe=flaky_probe)


def test_attach_requires_complete_installed_receipt(tmp_path: Path):
    resolved = resolved_install(tmp_path)
    dependencies = healthy_dependencies(BridgeRunner())
    report, code = run_lifecycle(
        InstallRequest("attach", as_json=True, yes=True, pid=1234),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert code == EXIT_PREFLIGHT
    assert report["status"] == "failed"
    assert report["verify"]["failure_stage"] == "receipt"


def test_attach_dry_run_yes_idempotent_and_keeps_receipt_valid(tmp_path: Path):
    resolved, dependencies = _install_fresh(tmp_path)
    expected_host = host_process_executable(resolved.host_path)
    config_path = resolved.extension_path / "adobepy.config.js"
    original_config = config_path.read_text(encoding="utf-8")

    dependencies.process_lister = lambda _exe: [5001]
    base_probe = dependencies.process_probe

    def probe(pid):
        if pid == 5001:
            return {
                "ok": True,
                "executable": str(expected_host),
                "process_start_identity": "windows-filetime:5001",
            }
        if pid == 6002:
            return {
                "ok": True,
                "executable": str(expected_host),
                "process_start_identity": "windows-filetime:6002",
            }
        return base_probe(pid)

    dependencies.process_probe = probe

    # Dry-run does not modify disk.
    dry_report, dry_code = run_lifecycle(
        InstallRequest("attach", as_json=True, dry_run=True),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert dry_code == EXIT_OK
    assert dry_report["status"] == "planned"
    assert dry_report["host_identity_binding"]["pid"] == 5001
    assert resolved.token not in json.dumps(dry_report)
    assert config_path.read_text(encoding="utf-8") == original_config

    # Apply with --yes.
    report, code = run_lifecycle(
        InstallRequest("attach", as_json=True, yes=True),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert code == EXIT_OK
    assert report["status"] == "ok"
    assert report["verify"]["directly_usable"] is False
    assert report["verify"]["failure_stage"] == "panel_reload_required"
    assert report["host_identity_binding"]["pid"] == 5001
    assert report["next_steps"][0]["command"][1] == "verify"
    assert resolved.token not in json.dumps(report)

    updated_config = config_path.read_text(encoding="utf-8")
    assert updated_config.startswith(original_config)
    assert '"pid":5001' in updated_config
    assert '"processStartIdentity":"windows-filetime:5001"' in updated_config
    assert installation_state(resolved, require_current_python=True)[0] == "installed"
    assert receipt_runtime_binding(resolved.extension_path, resolved.receipt_path) is not None

    # Re-attaching a new PID replaces the block idempotently and updates the receipt.
    report2, code2 = run_lifecycle(
        InstallRequest("attach", as_json=True, yes=True, pid=6002),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert code2 == EXIT_OK
    reattached_config = config_path.read_text(encoding="utf-8")
    assert reattached_config.count(HOST_IDENTITY_START) == 1
    assert '"pid":5001' not in reattached_config
    assert '"pid":6002' in reattached_config
    assert installation_state(resolved, require_current_python=True)[0] == "installed"
    assert report2["host_identity_binding"]["pid"] == 6002


def test_install_attach_verify_end_to_end(tmp_path: Path):
    class RunnerWithModule(BridgeRunner):
        def __call__(self, command, **kwargs):
            result = super().__call__(command, **kwargs)
            destination = Path(list(command)[list(command).index("--dest") + 1])
            module = destination / "dist" / "main.js"
            module.parent.mkdir(parents=True, exist_ok=True)
            module.write_text("// cep bundle", encoding="utf-8")
            return result

    resolved = resolved_install(tmp_path)
    dependencies = healthy_dependencies(RunnerWithModule())
    report, code = run_lifecycle(
        InstallRequest("install", as_json=True, yes=True),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert code == EXIT_OK
    assert report["status"] == "ok"

    expected_host = host_process_executable(resolved.host_path)
    base_probe = dependencies.process_probe
    dependencies.process_probe = lambda pid: (
        {
            "ok": True,
            "executable": str(expected_host),
            "process_start_identity": "windows-filetime:8888",
        }
        if pid == 8888
        else base_probe(pid)
    )

    attach_report, attach_code = run_lifecycle(
        InstallRequest("attach", as_json=True, yes=True, pid=8888),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert attach_code == EXIT_OK
    binding = attach_report["host_identity_binding"]
    module = resolved.extension_path / "dist" / "main.js"
    wire = identity_wire()
    broker_pid = 41_002
    broker_obs = base_probe(broker_pid)
    dependencies.readiness_probe = lambda _resolved: AfterEffectsStatus(
        True,
        version=resolved.host_version,
        target=resolved.target,
        identity={
            "host": "after-effects",
            "host_pid": binding["pid"],
            "process_start_identity": binding["process_start_identity"],
            "process_executable": binding["executable_path"],
            "host_version": resolved.host_version,
            "profile_id": binding["profile_id"],
            "target": resolved.target,
            "bridge_kind": "cep",
            "bridge_version": "0.1.0",
            "instance_id": wire["bridge"]["instanceId"],
            "plugin_root": str(resolved.extension_path),
            "plugin_module_origin": str(module),
            "connected_at_epoch_ms": wire["bridge"]["connectedAtEpochMs"],
            "broker": {
                "pid": broker_pid,
                "process_start_identity": broker_obs["process_start_identity"],
                "executable": str(resolved.adobepy_cli),
                "version": resolved.bridge_identity["version"],
                "instance_id": wire["broker"]["instanceId"],
            },
        },
    )

    verify_report, verify_code = run_lifecycle(
        InstallRequest("verify", as_json=True),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert verify_code == EXIT_OK
    assert verify_report["status"] == "ok"
    assert verify_report["verify"]["directly_usable"] is True


def test_attach_does_not_require_token_env_but_requires_cli(tmp_path: Path, monkeypatch):
    from dcc_mcp_aftereffects.install_contract import (
        EXIT_ACQUIRE,
        INSTALL_SOP_SCHEMA_ID,
        INSTALL_SOP_SCHEMA_SHA256,
        INSTALL_SOP_SCHEMA_SIZE,
    )
    from dcc_mcp_aftereffects.install_discovery import PreflightError, resolve_install

    fake_host = tmp_path / "AfterFX.exe"
    fake_host.write_bytes(b"MZ")
    fake_py = tmp_path / "python.exe"
    fake_py.write_bytes(b"py")
    fake_mod = tmp_path / "mod.py"
    fake_mod.write_text("# mod", encoding="utf-8")
    fake_modules = {
        key: {
            "distribution": dist,
            "version": ver,
            "module_path": str(fake_mod),
            "metadata_path": str(tmp_path),
        }
        for key, dist, ver in (
            ("adapter", "dcc-mcp-aftereffects", "0.10.0"),
            ("core", "dcc-mcp-core", "0.22.6"),
            ("adobepy", "adobepy", "0.23.0"),
        )
    }
    fake_attestation = {
        "platform": sys.platform,
        "version": "25.6.4",
        "host": {"path": str(fake_host), "bytes": 2, "sha256": "0" * 64, "physical": {}},
        "signature_helper": {},
    }
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery.trusted_host_attestation",
        lambda *_args, **_kwargs: fake_attestation,
    )
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery._resolve_host",
        lambda *_args, **_kwargs: (fake_host, "25.6.4", fake_attestation),
    )
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery._python_metadata",
        lambda _py: {
            "python_executable": str(fake_py),
            "python": "3.12.0",
            "modules": fake_modules,
            "core_schema": {
                "id": INSTALL_SOP_SCHEMA_ID,
                "size": INSTALL_SOP_SCHEMA_SIZE,
                "sha256": INSTALL_SOP_SCHEMA_SHA256,
                "record_owned": True,
            },
        },
    )
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery.capture_python_modules",
        lambda modules: modules,
    )
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery.default_extension_path",
        lambda **_kwargs: tmp_path / "ext",
    )
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery.default_state_dir",
        lambda **_kwargs: tmp_path / "state",
    )
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery.capture_mutation_roots",
        lambda _ext, _rec: {},
    )

    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery._bridge_cli_identity",
        lambda _env: None,
    )
    with pytest.raises(PreflightError) as exc_info:
        resolve_install(
            InstallRequest("attach", dcc_path=str(fake_host), python=str(fake_py)),
            environ={},
        )
    assert exc_info.value.exit_code == EXIT_ACQUIRE

    # Mixed SDK (0.23.0) and legacy CLI (0.19.0) must fail closed with EXIT_ACQUIRE.
    cli_path = tmp_path / "adobepy.exe"
    cli_path.write_bytes(b"cli")
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery._bridge_cli_identity",
        lambda _env: {"executable": str(cli_path), "version": "0.19.0"},
    )
    with pytest.raises(PreflightError) as mixed_exc:
        resolve_install(
            InstallRequest("attach", dcc_path=str(fake_host), python=str(fake_py)),
            environ={},
        )
    assert mixed_exc.value.exit_code == EXIT_ACQUIRE
    assert "does not match" in str(mixed_exc.value)

    # With a valid pinned CLI identity, attach succeeds without ADOBEPY_TOKEN.
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_discovery._bridge_cli_identity",
        lambda _env: {"executable": str(cli_path), "version": "0.23.0"},
    )
    resolved = resolve_install(
        InstallRequest("attach", dcc_path=str(fake_host), python=str(fake_py)),
        environ={},
    )
    assert resolved.token is None
    assert resolved.adobepy_cli == cli_path


def test_attach_rolls_back_config_when_receipt_update_fails(tmp_path: Path):
    resolved, dependencies = _install_fresh(tmp_path)
    expected_host = host_process_executable(resolved.host_path)
    config_path = resolved.extension_path / "adobepy.config.js"
    original_bytes = config_path.read_bytes()

    base_probe = dependencies.process_probe
    dependencies.process_probe = lambda pid: (
        {
            "ok": True,
            "executable": str(expected_host),
            "process_start_identity": "windows-filetime:7777",
        }
        if pid == 7777
        else base_probe(pid)
    )

    def fail_writer(_path, _payload):
        raise OSError("disk full")

    dependencies.receipt_writer = fail_writer

    report, code = run_lifecycle(
        InstallRequest("attach", as_json=True, yes=True, pid=7777),
        resolved=resolved,
        dependencies=dependencies,
    )
    assert code == EXIT_INSTALL
    assert report["status"] == "failed"
    assert report["previous_install_restored"] is True
    assert config_path.read_bytes() == original_bytes
    assert installation_state(resolved, require_current_python=True)[0] == "installed"


def test_read_owned_config_rejects_oversized_and_symlink(tmp_path: Path):
    big = tmp_path / "adobepy.config.js"
    big.write_bytes(b"a" * (1_048_576 + 1))
    with pytest.raises(HostIdentityError, match="exclusively owned"):
        read_owned_config(big)

    if sys.platform != "win32":
        target = tmp_path / "target.js"
        target.write_text("ok", encoding="utf-8")
        link = tmp_path / "link.js"
        link.symlink_to(target)
        with pytest.raises(HostIdentityError, match="link or reparse"):
            read_owned_config(link)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows verbatim drive paths")
def test_broker_verbatim_path_requires_the_same_drive_path_and_file(tmp_path):
    broker = tmp_path / "adobepy.exe"
    broker.write_bytes(b"broker")
    verbatim = "\\\\?\\" + str(broker)
    assert _same_path(verbatim, broker)
    assert _same_path(broker, verbatim)
    other = tmp_path / "other.exe"
    other.write_bytes(b"broker")
    assert not _same_path(verbatim, other)
    assert not _same_path("\\\\.\\" + str(broker), broker)


@pytest.mark.parametrize(
    ("product", "build", "runtime", "matches"),
    [
        ("25.6.4", 3, "25.6.4x3", True),
        ("25.6.0", 101, "25.6x101", True),
        ("25.6.4", 4, "25.6.4x3", False),
        ("25.6.4", 3, "25.6x3", False),
        ("25.6.4", 3, "25.6.4x03", False),
        ("25.6.4", 3, "25.6.4x3rc", False),
        ("25.6.4", None, "25.6.4x3", False),
    ],
)
def test_signed_build_matches_both_verify_and_receipt_readiness(
    tmp_path, monkeypatch, product, build, runtime, matches
):
    resolved = resolved_install(tmp_path)
    evidence = {**resolved.host_identity, "version": product}
    if build is not None:
        evidence["windows_build"] = build
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_verification.trusted_host_attestation",
        lambda path, platform: (
            evidence if path == resolved.host_path and platform == "win32" else None
        ),
    )
    resolved = replace(resolved, host_version=product, host_identity=evidence)
    dependencies = healthy_dependencies(BridgeRunner())
    status = dependencies.readiness_probe(resolved)
    resolved.extension_path.mkdir(parents=True)
    (resolved.extension_path / "manifest.xml").write_bytes(b"<test/>")
    status = replace(status, version=runtime, identity={**status.identity, "host_version": runtime})
    binding = {
        "host_path": resolved.host_path,
        "host_version": product,
        "host_identity": evidence,
        "target": resolved.target,
        "extension_path": resolved.extension_path,
        "bridge": resolved.bridge_identity,
    }
    probe = dependencies.process_probe
    assert _validate_runtime_identity(status, resolved, probe)[0] is matches
    assert receipt_bound_runtime_identity_valid(binding, status, probe) is matches
    mismatched = replace(status, version=product)
    assert not _validate_runtime_identity(mismatched, resolved, probe)[0]
    assert not receipt_bound_runtime_identity_valid(binding, mismatched, probe)


def test_attach_refreshes_old_receipt_build_only_for_unchanged_binary(tmp_path, monkeypatch):
    resolved, dependencies = _install_fresh(tmp_path)
    evidence = {**resolved.host_identity, "windows_build": 3}
    current = replace(resolved, host_identity=evidence)
    assert installation_state(current)[0] == "installed"
    foreign = {**evidence, "host": {**evidence["host"], "sha256": "0" * 64}}
    assert installation_state(replace(current, host_identity=foreign))[0] == "partial"
    status = dependencies.readiness_probe(current)
    version = current.host_version + "x3"
    status = replace(status, version=version, identity={**status.identity, "host_version": version})
    monkeypatch.setattr(
        "dcc_mcp_aftereffects.install_verification.trusted_host_attestation",
        lambda path, platform: evidence,
    )
    old = receipt_runtime_binding(current.extension_path, current.receipt_path)
    assert not receipt_bound_runtime_identity_valid(old, status, dependencies.process_probe)
    _, code = run_lifecycle(
        InstallRequest("attach", as_json=True, yes=True, pid=41001),
        resolved=current,
        dependencies=dependencies,
    )
    assert code == EXIT_OK
    binding = receipt_runtime_binding(current.extension_path, current.receipt_path)
    assert binding["host_identity"]["windows_build"] == 3
    assert receipt_bound_runtime_identity_valid(binding, status, dependencies.process_probe)
    assert (
        installation_state(replace(current, host_identity={**evidence, "windows_build": 4}))[0]
        == "partial"
    )


def test_receipt_build_requires_current_signed_files(tmp_path, monkeypatch):
    resolved, deps = _install_fresh(tmp_path)
    host = resolved.host_path
    helper = Path(resolved.host_identity["signature_helper"]["path"])
    monkeypatch.setattr(install_discovery, "_windows_directory", lambda: tmp_path / "Windows")
    monkeypatch.setattr(install_discovery, "_win_verify_trust", lambda path: path == helper)
    monkeypatch.setattr(
        install_discovery, "_verified_host_evidence", lambda *_: (resolved.host_version, {}, 3)
    )
    signed = install_discovery.trusted_host_attestation(host, "win32")
    assert signed is not None
    receipt = read_receipt(resolved.receipt_path)
    status = deps.readiness_probe(resolved)

    def ready(evidence, version="24.6x3", product="24.6"):
        write_receipt(
            resolved.receipt_path, dict(receipt, host_identity=evidence, host_version=product)
        )
        binding = receipt_runtime_binding(resolved.extension_path, resolved.receipt_path)
        live = replace(
            status, version=version, identity={**status.identity, "host_version": version}
        )
        return binding is not None and receipt_bound_runtime_identity_valid(
            binding, live, deps.process_probe
        )

    assert ready(signed)
    assert not ready({**signed, "windows_build": 4}, "24.6x4")
    assert not ready(signed, "24.6x4", "24.6x4")
    for field in ("host", "signature_helper"):
        assert not ready({k: v for k, v in signed.items() if k != field})
        assert not ready({**signed, field: {**signed[field], "sha256": "0" * 64}})
    with monkeypatch.context() as unavailable:
        unavailable.setattr(install_discovery, "_windows_directory", lambda: None)
        assert not ready(signed)
        assert ready(signed, "24.6")
    host.write_bytes(b"changed")
    assert not ready(signed)
