"""Production lifecycle for the adobepy-backed After Effects adapter."""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from adobe.runtime import BrokerHandle, ensure_broker
from dcc_mcp_core import DccServerOptions
from dcc_mcp_core.readiness import AdapterReadinessBinder
from dcc_mcp_core.server_base import DccServerBase

from .__version__ import __version__
from .capabilities import aftereffects_capabilities
from .config import AfterEffectsConfig
from .context import collect_context
from .install_discovery import (
    default_state_dir,
    runtime_receipt_paths,
)
from .install_io import capture_bootstrap_errors
from .install_verification import (
    observe_process_identity,
    receipt_artifact_present,
    receipt_bound_runtime_identity_valid,
    receipt_runtime_binding,
)
from .runtime import AfterEffectsStatus, probe_aftereffects, runtime_version_mismatch_reason

logger = logging.getLogger(__name__)
DEFAULT_PORT = 0
_server: Optional["AfterEffectsMcpServer"] = None
_server_lock = threading.Lock()


class AfterEffectsMcpServer(DccServerBase):
    """MCP server that becomes ready only after a real After Effects RPC."""

    def __init__(
        self,
        port: int | None = None,
        *,
        gateway_port: int | None = None,
        config: AfterEffectsConfig | None = None,
        broker_factory: Callable[..., BrokerHandle] = ensure_broker,
        readiness_probe: Callable[..., AfterEffectsStatus] = probe_aftereffects,
        receipt_binding_provider: Callable[[], dict[str, Any] | None] | None = None,
        process_probe: Callable[[int], dict[str, Any]] = observe_process_identity,
    ) -> None:
        self.adapter_config = config or AfterEffectsConfig.from_env()
        self.broker: BrokerHandle | None = None
        self._broker_factory = broker_factory
        self._readiness_probe = readiness_probe
        self._receipt_binding_provider = receipt_binding_provider
        self._process_probe = process_probe
        self._bridge_status = AfterEffectsStatus(False, "bridge has not been checked")
        self._watch_stop = threading.Event()
        self._watch_thread: threading.Thread | None = None

        options = DccServerOptions.from_env(
            "aftereffects",
            Path(__file__).resolve().parent / "skills",
            port=port,
            gateway_port=gateway_port,
            server_name="dcc-mcp-aftereffects",
            server_version=__version__,
            instance_type="gui",
        )
        super().__init__(options=options)
        self._readiness = AdapterReadinessBinder(self)
        self._readiness.mark_dispatcher_ready(
            True,
            host_execution_bridge_ready=True,
            main_thread_executor_ready=True,
            dcc_ready=False,
        )
        self.set_context_snapshot_provider(self._context_snapshot)

    @property
    def bridge_status(self) -> AfterEffectsStatus:
        return self._bridge_status

    def _active_connection(self) -> tuple[str | None, str | None]:
        if self.broker is not None:
            return self.broker.url, self.broker.token
        return self.adapter_config.broker_url, self.adapter_config.token

    def _receipt_binding(self) -> tuple[dict[str, Any] | None, bool]:
        """Resolve the adapter-owned receipt binding and whether a receipt artifact exists."""
        if self._receipt_binding_provider is not None:
            binding = self._receipt_binding_provider()
            return binding, binding is not None
        try:
            extension_path, receipt_path = runtime_receipt_paths()
            binding = receipt_runtime_binding(extension_path, receipt_path)
            return binding, receipt_artifact_present(receipt_path)
        except Exception:  # noqa: BLE001 - readiness must stay queryable on profile errors
            # The CEP profile could not be resolved (or the receipt is unreadable).
            # Treat this as an invalid receipt artifact instead of a fresh profile:
            # a ready RPC must never restore readiness without a verified receipt.
            return None, True

    def _sample_bridge(self) -> AfterEffectsStatus:
        broker_url, token = self._active_connection()
        status = self._readiness_probe(
            broker_url=broker_url,
            token=token,
            target=self.adapter_config.target,
            timeout=self.adapter_config.timeout,
        )
        binding, artifact_present = self._receipt_binding()
        version_mismatch = None
        if binding is None:
            receipt_bound = not artifact_present
            if status.ready and receipt_bound and status.identity is not None:
                version_mismatch = runtime_version_mismatch_reason(status.identity)
        else:
            receipt_bound = receipt_bound_runtime_identity_valid(
                binding, status, self._process_probe
            )
        ready = status.ready and receipt_bound and version_mismatch is None
        if ready:
            effective = status
        elif version_mismatch is not None:
            effective = AfterEffectsStatus(
                False,
                version_mismatch,
                version=status.version,
                target=status.target,
                error_type="runtime_version_mismatch",
                rejection=status.rejection,
            )
        else:
            effective = AfterEffectsStatus(
                False,
                (
                    status.reason
                    if not status.ready
                    else "The ready CEP session does not match the adapter-owned install receipt"
                ),
                version=status.version,
                target=status.target,
                error_type=status.error_type,
                rejection=status.rejection,
            )
        changed = effective != self._bridge_status
        self._bridge_status = effective
        self._readiness.probe.set_dcc_ready(ready)
        if changed:
            if ready:
                logger.info("After Effects bridge is ready (version %s)", status.version)
            else:
                logger.warning("After Effects bridge is not ready: %s", effective.reason)
            if self.is_running:
                self.update_gateway_metadata(
                    scene="bridge_ready" if ready else "bridge_waiting",
                    version=status.version or "",
                )
        return effective

    def _watch_bridge(self) -> None:
        while not self._watch_stop.wait(self.adapter_config.poll_interval):
            try:
                self._sample_bridge()
            except Exception as exc:  # noqa: BLE001 - watchdog must remain alive
                logger.warning("After Effects readiness check failed: %s", exc)
                self._readiness.probe.set_dcc_ready(False)

    def _start_watchdog(self) -> None:
        if self._watch_thread is not None and self._watch_thread.is_alive():
            return
        self._watch_stop.clear()
        self._watch_thread = threading.Thread(
            target=self._watch_bridge,
            name="aftereffects-bridge-watchdog",
            daemon=True,
        )
        self._watch_thread.start()

    def _stop_watchdog(self) -> None:
        self._watch_stop.set()
        if self._watch_thread is not None:
            self._watch_thread.join(timeout=max(1.0, self.adapter_config.poll_interval + 0.5))
            self._watch_thread = None

    def _context_snapshot(self):
        broker_url, token = self._active_connection()
        return collect_context(
            broker_url=broker_url,
            token=token,
            target=self.adapter_config.target,
            timeout=self.adapter_config.timeout,
        )

    def get_capabilities(self):
        return aftereffects_capabilities()

    def start(self, *, install_atexit_hook: bool = True) -> Any:
        if self.is_running:
            return super().start(install_atexit_hook=install_atexit_hook)
        self.broker = self._broker_factory(
            broker_url=self.adapter_config.broker_url,
            token=self.adapter_config.token,
            timeout=self.adapter_config.timeout,
        )
        try:
            with capture_bootstrap_errors(
                default_state_dir() / "bootstrap-errors.json",
                "startup",
                self.adapter_config.token,
            ):
                self._sample_bridge()
            handle = super().start(install_atexit_hook=install_atexit_hook)
            self._start_watchdog()
            return handle
        except Exception:
            self._stop_watchdog()
            self.broker.stop()
            self.broker = None
            raise

    def stop(self) -> None:
        self._stop_watchdog()
        try:
            super().stop()
        finally:
            if self.broker is not None:
                self.broker.stop()
                self.broker = None


def start_server(
    port: int | None = None,
    *,
    broker_url: str | None = None,
    gateway_port: int | None = None,
    extra_skill_paths: list[str] | None = None,
    include_bundled: bool = True,
) -> AfterEffectsMcpServer:
    global _server
    with _server_lock:
        if _server is None or not _server.is_running:
            config = AfterEffectsConfig.from_env()
            if broker_url is not None:
                config = AfterEffectsConfig(
                    broker_url=broker_url,
                    token=config.token,
                    target=config.target,
                    timeout=config.timeout,
                    poll_interval=config.poll_interval,
                )
            _server = AfterEffectsMcpServer(
                port,
                gateway_port=gateway_port,
                config=config,
            )
            _server.run_registration(
                extra_skill_paths=extra_skill_paths,
                include_bundled=include_bundled,
            )
            _server.start()
        return _server


def stop_server() -> None:
    global _server
    with _server_lock:
        if _server is not None:
            _server.stop()
            _server = None


__all__ = ["AfterEffectsMcpServer", "start_server", "stop_server"]
