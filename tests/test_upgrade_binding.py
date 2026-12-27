"""An explicit upgrade PID must own the page loaded after the swap."""

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_install_lifecycle import BridgeRunner, healthy_dependencies, resolved_install
from test_receipt_owned_upgrade import _legacy_bridge_identity

from dcc_mcp_aftereffects import install_verification as verification
from dcc_mcp_aftereffects.host_identity import derive_profile_id
from dcc_mcp_aftereffects.install_contract import EXIT_OK, EXIT_PREFLIGHT, EXIT_VERIFY
from dcc_mcp_aftereffects.install_io import file_manifest, read_receipt, write_receipt
from dcc_mcp_aftereffects.install_models import InstallRequest
from dcc_mcp_aftereffects.install_service import run_lifecycle


def _prior(tmp_path):
    target = resolved_install(tmp_path)
    deps = healthy_dependencies(BridgeRunner())
    _, code = run_lifecycle(InstallRequest("install", yes=True), resolved=target, dependencies=deps)
    assert code == EXIT_OK
    receipt = read_receipt(target.receipt_path)
    receipt["bridge"] = receipt["bridge_identity"] = _legacy_bridge_identity(tmp_path, "0.14.2")
    write_receipt(target.receipt_path, receipt)
    return target, deps


def test_upgrade_pid_preview_observes_process_before_staging(tmp_path):
    target, deps = _prior(tmp_path)
    before = target.receipt_path.read_bytes()
    for pid, expected in [(41001, EXIT_OK), (999, EXIT_PREFLIGHT)]:
        _, code = run_lifecycle(
            InstallRequest("upgrade", dry_run=True, pid=pid), resolved=target, dependencies=deps
        )
        assert code == expected
    assert target.receipt_path.read_bytes() == before
    assert len(deps.bridge_runner.calls) == 1


@pytest.mark.parametrize(
    "case",
    [
        "reload",
        "first-open",
        "just-in-time",
        "at-deadline",
        "past-deadline",
        "old",
        "wrong-profile",
        "switched",
        "old-payload",
        "018-payload",
        "wrong-pid",
        "broker-restart",
    ],
)
def test_upgrade_requires_fresh_bound_page(tmp_path, monkeypatch, case):
    target, deps = _prior(tmp_path)
    original = target.receipt_path.read_bytes()
    manifest = file_manifest(target.extension_path)
    status = deps.readiness_probe(target)
    profile = derive_profile_id(target.extension_path)
    connection_ids = []
    probes = []
    arrivals = {"just-in-time": 899.9, "at-deadline": 900.0, "past-deadline": 900.206}
    clock = SimpleNamespace(now=0.0)

    def sleep(_seconds):
        clock.now += 899.8 if case in arrivals else 300.0

    def capabilities():
        # Both generations can share a millisecond. An old page can remain connected.
        generation = 7 if len(connection_ids) < 2 or case == "old" else 8
        connection_ids.append(generation)
        if generation == 8 and case in arrivals:
            # The final request began within the window but may return too late.
            assert clock.now == 899.8
            clock.now = arrivals[case]
        if case == "first-open" and generation == 7:
            return []
        return [
            {
                "target": target.target,
                "connectionId": generation,
                "connectedAtEpochMs": status.identity["connected_at_epoch_ms"],
                "capabilities": {
                    "host": "after-effects",
                    "bridgeKind": "cep",
                    "methods": {
                        "layer": [] if case == "old-payload" else ["getKeyframes"],
                        "text": [] if case == "018-payload" else ["setSourceTextStyle"],
                    },
                },
            }
        ]

    client = SimpleNamespace(
        capabilities=capabilities,
        broker_identity=lambda: SimpleNamespace(
            instance_id="previous"
            if case == "broker-restart"
            else status.identity["broker"]["instance_id"]
        ),
    )
    monkeypatch.setattr(verification, "BrokerClient", lambda **kw: client, raising=False)
    monkeypatch.setattr(
        verification,
        "time",
        SimpleNamespace(monotonic=lambda: clock.now, sleep=sleep),
        raising=False,
    )

    def probe(resolved):
        probes.append(list(connection_ids))
        return replace(
            status,
            identity=dict(
                status.identity,
                connection_id=9 if case == "switched" else 8,
                host_pid=41003 if case == "wrong-pid" else 41001,
                profile_id="wrong" if case == "wrong-profile" else profile,
            ),
        )

    deps.readiness_probe = probe
    report, code = run_lifecycle(
        InstallRequest("upgrade", yes=True, pid=41001), resolved=target, dependencies=deps
    )
    assert target.token not in json.dumps(report)
    if case in arrivals:
        assert clock.now == arrivals[case]
    if case in ("reload", "first-open", "just-in-time"):
        assert code == EXIT_OK
        assert probes == [[7, 7, 8]]
        js = (target.extension_path / "adobepy.config.js").read_text(encoding="utf-8")
        assert target.token in js
        binding = json.JSONDecoder().raw_decode(js.split("__ADOBEPY_HOST_IDENTITY=")[1])[0]
        assert binding == {
            "pid": 41001,
            "processStartIdentity": status.identity["process_start_identity"],
            "executablePath": target.host_path.as_posix(),
            "profileId": profile,
        }
        assert read_receipt(target.receipt_path)["files"] == file_manifest(target.extension_path)
    else:
        assert code == EXIT_VERIFY
        assert report["previous_install_restored"] is True
        assert target.receipt_path.read_bytes() == original
        assert file_manifest(target.extension_path) == manifest
        if case in ("old", "at-deadline", "past-deadline"):
            assert len(connection_ids) >= 2 and not probes
            assert "Timed out" in report["verify"]["failure_reason"]
        if case == "018-payload":
            assert not probes
            assert "text.setSourceTextStyle" in report["verify"]["failure_reason"]
