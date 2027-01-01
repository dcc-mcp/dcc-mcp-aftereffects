from types import SimpleNamespace

from dcc_mcp_aftereffects.runtime import REQUIRED_METHODS, probe_aftereffects


def capability_payload(host="after-effects", methods=None, target="default"):
    return [
        {
            "target": target,
            "capabilities": {
                "host": host,
                "bridgeKind": "cep",
                "bridgeVersion": "0.1.0",
                "features": ["officialDom"],
                "namespaces": list((methods or REQUIRED_METHODS).keys()),
                "methods": methods or REQUIRED_METHODS,
            },
        }
    ]


def test_probe_requires_matching_aftereffects_session():
    client = SimpleNamespace(capabilities=lambda: capability_payload(host="illustrator"))

    status = probe_aftereffects(client=client, app_factory=lambda **_kwargs: None)

    assert status.ready is False
    assert status.reason == "after-effects bridge session is not connected"


def test_probe_requires_complete_bridge_contract():
    client = SimpleNamespace(
        capabilities=lambda: capability_payload(methods={"app": ["getVersion"]})
    )

    status = probe_aftereffects(client=client, app_factory=lambda **_kwargs: None)

    assert status.ready is False
    assert "missing bridge methods" in status.reason


def test_probe_rejects_018_cep_capabilities_before_host_call():
    from unittest.mock import Mock

    methods = dict(REQUIRED_METHODS)
    methods["text"] = ("getSourceText", "setSourceText")
    client = SimpleNamespace(capabilities=lambda: capability_payload(methods=methods))
    app_factory = Mock()
    status = probe_aftereffects(client=client, app_factory=app_factory)
    assert not status.ready
    assert "text.setSourceTextStyle" in status.reason
    app_factory.assert_not_called()


def test_probe_verifies_a_real_host_call():
    from adobe.core.runtime_identity import RuntimeIdentityAttestation
    from test_adobepy_compat import identity_wire

    client = SimpleNamespace(capabilities=lambda: capability_payload())

    status = probe_aftereffects(
        client=client,
        app_factory=lambda **_kwargs: SimpleNamespace(
            version="24.6.2",
            runtime_identity=RuntimeIdentityAttestation.from_broker(identity_wire()),
        ),
    )

    assert status.ready is True
    assert status.version == "24.6.2"
    assert status.target == "default"
    assert status.identity["host"] == "after-effects"
    assert status.identity["bridge_kind"] == "cep"
    assert status.identity["broker"]["version"] == "0.23.0"


def test_probe_reports_host_call_failure_without_claiming_readiness():
    client = SimpleNamespace(capabilities=lambda: capability_payload())

    def fail(**_kwargs):
        raise RuntimeError("host unavailable")

    status = probe_aftereffects(client=client, app_factory=fail)

    assert status.ready is False
    assert status.reason == "typed After Effects runtime probe failed"
    assert status.error_type == "host_rpc_failed"


def test_probe_rejects_missing_project_readback_or_save_methods_before_host_call():
    from unittest.mock import Mock

    for namespace, dropped in (
        ("project", "getActive"),
        ("project", "save"),
        ("project", "getItems"),
    ):
        methods = dict(REQUIRED_METHODS)
        methods[namespace] = tuple(m for m in methods[namespace] if m != dropped)
        client = SimpleNamespace(capabilities=lambda m=methods: capability_payload(methods=m))
        app_factory = Mock()
        status = probe_aftereffects(client=client, app_factory=app_factory)
        assert not status.ready
        assert f"{namespace}.{dropped}" in status.reason
        app_factory.assert_not_called()


def test_probe_rejects_mixed_sdk_and_broker_versions_without_receipt(monkeypatch):
    import importlib.metadata

    from adobe.core.runtime_identity import RuntimeIdentityAttestation
    from test_adobepy_compat import identity_wire

    client = SimpleNamespace(capabilities=lambda: capability_payload())

    # SDK 0.23.0 + Broker 0.19.0
    wire_old_broker = identity_wire()
    wire_old_broker["broker"]["runtimeVersion"] = "0.19.0"
    status_old_broker = probe_aftereffects(
        client=client,
        app_factory=lambda **_kwargs: SimpleNamespace(
            version="24.6.2",
            runtime_identity=RuntimeIdentityAttestation.from_broker(wire_old_broker),
        ),
    )
    assert status_old_broker.ready is False
    assert status_old_broker.error_type == "runtime_version_mismatch"
    assert "0.23.0" in status_old_broker.reason
    assert "0.19.0" in status_old_broker.reason

    # SDK 0.19.0 + Broker 0.23.0
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "0.19.0")
    status_old_sdk = probe_aftereffects(
        client=client,
        app_factory=lambda **_kwargs: SimpleNamespace(
            version="24.6.2",
            runtime_identity=RuntimeIdentityAttestation.from_broker(identity_wire()),
        ),
    )
    assert status_old_sdk.ready is False
    assert status_old_sdk.error_type == "runtime_version_mismatch"
    assert "0.23.0" in status_old_sdk.reason
    assert "0.19.0" in status_old_sdk.reason

    # Matching 0.23.0 + 0.23.0 remains ready
    monkeypatch.setattr(importlib.metadata, "version", lambda name: "0.23.0")
    status_matched = probe_aftereffects(
        client=client,
        app_factory=lambda **_kwargs: SimpleNamespace(
            version="24.6.2",
            runtime_identity=RuntimeIdentityAttestation.from_broker(identity_wire()),
        ),
    )
    assert status_matched.ready is True
