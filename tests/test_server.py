from unittest import mock

import pytest
from adobe.runtime import BrokerHandle

from dcc_mcp_aftereffects.config import AfterEffectsConfig
from dcc_mcp_aftereffects.runtime import AfterEffectsStatus
from dcc_mcp_aftereffects.server import AfterEffectsMcpServer


def test_server_uses_host_rpc_for_readiness_and_owned_broker_lifecycle():
    broker = BrokerHandle("http://127.0.0.1:47391", "token")
    broker.stop = mock.Mock()
    broker_factory = mock.Mock(return_value=broker)
    readiness_probe = mock.Mock(
        return_value=AfterEffectsStatus(True, version="24.6", target="default")
    )
    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(timeout=1.0, poll_interval=60.0),
        broker_factory=broker_factory,
        readiness_probe=readiness_probe,
        # Explicit fresh profile: no adapter-owned receipt exists. This keeps the
        # test independent of the host CEP path resolution on each CI platform.
        receipt_binding_provider=lambda: None,
    )

    with mock.patch("dcc_mcp_aftereffects.server.DccServerBase.start", return_value=object()):
        server.start(install_atexit_hook=False)

    assert server.bridge_status.ready is True
    broker_factory.assert_called_once_with(broker_url=None, token=None, timeout=1.0)
    readiness_probe.assert_called_once_with(
        broker_url=broker.url,
        token=broker.token,
        target="default",
        timeout=1.0,
    )
    assert server._readiness.probe.report()["dcc"] is True

    with mock.patch("dcc_mcp_aftereffects.server.DccServerBase.stop"):
        server.stop()
    broker.stop.assert_called_once_with()


def test_unready_host_keeps_dcc_readiness_red():
    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        readiness_probe=mock.Mock(
            return_value=AfterEffectsStatus(False, "after-effects bridge session is not connected")
        ),
    )

    status = server._sample_bridge()

    assert status.ready is False
    assert server._readiness.probe.report()["dcc"] is False


def test_startup_captures_bootstrap_errors_without_leaking_the_token(monkeypatch, tmp_path):
    secret = "bootstrap-token-must-be-redacted"
    monkeypatch.setenv("DCC_MCP_AFTEREFFECTS_STATE_DIR", str(tmp_path / "state"))
    broker = BrokerHandle("http://127.0.0.1:47391", secret)
    broker.stop = mock.Mock()

    def fail_readiness(**_kwargs):
        raise RuntimeError(f"bridge rejected {secret}")

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(token=secret),
        broker_factory=mock.Mock(return_value=broker),
        readiness_probe=fail_readiness,
    )

    with pytest.raises(RuntimeError, match="bridge rejected"):
        server.start(install_atexit_hook=False)

    diagnostics = tmp_path / "state" / "bootstrap-errors.json"
    text = diagnostics.read_text(encoding="utf-8")
    assert secret not in text
    assert "<redacted>" in text
    assert "startup" in text
    broker.stop.assert_called_once_with()


@pytest.mark.parametrize(
    ("sdk_version", "broker_version", "expected_ready"),
    [
        ("0.23.0", "0.19.0", False),
        ("0.19.0", "0.23.0", False),
        ("0.23.0", "0.23.0", True),
    ],
)
def test_server_receiptless_bridge_enforces_matching_sdk_and_broker_versions(
    monkeypatch, sdk_version, broker_version, expected_ready
):
    import importlib.metadata
    from types import SimpleNamespace

    from adobe.core.runtime_identity import RuntimeIdentityAttestation
    from test_adobepy_compat import identity_wire
    from test_runtime import capability_payload

    from dcc_mcp_aftereffects.runtime import probe_aftereffects

    monkeypatch.setattr(importlib.metadata, "version", lambda name: sdk_version)
    wire = identity_wire()
    wire["broker"]["runtimeVersion"] = broker_version
    client = SimpleNamespace(capabilities=lambda: capability_payload())

    def real_probe(**_kwargs):
        return probe_aftereffects(
            client=client,
            app_factory=lambda **_kw: SimpleNamespace(
                version="24.6.2",
                runtime_identity=RuntimeIdentityAttestation.from_broker(wire),
            ),
        )

    server = AfterEffectsMcpServer(
        gateway_port=0,
        config=AfterEffectsConfig(),
        readiness_probe=real_probe,
        receipt_binding_provider=lambda: None,
    )
    status = server._sample_bridge()
    assert status.ready is expected_ready
    assert server._readiness.probe.report()["dcc"] is expected_ready
    if not expected_ready:
        assert status.error_type == "runtime_version_mismatch"
