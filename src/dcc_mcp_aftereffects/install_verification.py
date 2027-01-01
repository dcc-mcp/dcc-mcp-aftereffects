"""Receipt state and verify-to-usable ownership."""

from __future__ import annotations

import ctypes
import os
import re
import stat
import subprocess
import sys
import time
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from adobe.core import BrokerClient
from adobe.core.capabilities import normalize_capability_sessions

from .host_identity import list_host_process_pids
from .install_contract import EXIT_OK, EXIT_VERIFY, SCHEMA_VERSION
from .install_discovery import (
    MIN_ADOBEPY_VERSION,
    PreflightError,
    _version_key,
    host_process_executable,
    inspect_python_distributions,
    published_adobepy_release,
    recapture_host_attestation,
    recapture_python_modules,
    trusted_host_attestation,
)
from .install_io import (
    read_receipt,
    receipt_files_match,
    write_bootstrap_error,
    write_receipt,
)
from .install_models import InstallRequest, ResolvedInstall
from .install_reporting import build_report, next_step, retry_command
from .runtime import AfterEffectsStatus, probe_aftereffects


def _same_path(left: Any, right: Any) -> bool:
    try:
        if os.name == "nt" and any(
            os.path.normcase(os.fspath(p)).startswith("\\\\.\\") for p in (left, right)
        ):
            return False
        a = os.path.normcase(str(Path(left).resolve()))
        b = os.path.normcase(str(Path(right).resolve()))
        if a == b:
            return True
        # Rust canonicalizes the broker to a verbatim Windows drive path. Only
        # accept that spelling for the very same file at the same drive path.
        prefix = "\\\\?\\"
        if os.name == "nt" and a.startswith(prefix):
            a, b = b, a
        return bool(
            os.name == "nt"
            and re.match(r"^[a-z]:\\", a)
            and b == prefix + a
            and os.path.samefile(a, b)
        )
    except (OSError, TypeError, ValueError):
        return False


def _host_version_matches(runtime: str, product: str, host_identity: Mapping[str, Any]) -> bool:
    """After Effects app.version can append x and the signed Windows build number."""
    if runtime == product:
        return True
    if not isinstance(runtime, str) or not isinstance(host_identity, Mapping):
        return False
    build = host_identity.get("windows_build")
    if (
        host_identity.get("platform") != "win32"
        or host_identity.get("version") != product
        or type(build) is not int
        or not 0 <= build <= 65535
    ):
        return False
    # ProductVersion may include a zero patch omitted by app.version (25.6x101).
    return runtime == f"{product}x{build}" or (
        product.count(".") == 2 and product.endswith(".0") and runtime == f"{product[:-2]}x{build}"
    )


def _bounded_text(value: Any, maximum: int) -> bool:
    return isinstance(value, str) and 0 < len(value) <= maximum and "\0" not in value


def _receipt_is_adapter_owned(receipt_path: Path) -> bool:
    """Whether a receipt artifact is a single regular file owned by the adapter.

    The installer rejects symlink and multi-link receipts so a foreign profile
    cannot masquerade as an adapter-owned install. Runtime readiness must apply
    the exact same ownership rule; otherwise a linked receipt can be followed to
    a valid payload and reported ready even though installation_state rejects it.
    """
    try:
        details = receipt_path.lstat()
    except OSError:
        return False
    return not stat.S_ISLNK(details.st_mode) and int(details.st_nlink) == 1


def _process_executable_path(pid: int) -> Path | None:
    if pid <= 0 or pid > 2_147_483_647:
        return None
    if sys.platform == "win32":
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            buffer = ctypes.create_unicode_buffer(32_768)
            size = wintypes.DWORD(len(buffer))
            if not kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return None
            return Path(buffer.value).resolve()
        finally:
            kernel32.CloseHandle(handle)
    if sys.platform == "darwin":
        buffer = ctypes.create_string_buffer(4096)
        try:
            libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
            length = int(libproc.proc_pidpath(int(pid), buffer, len(buffer)))
        except (OSError, AttributeError):
            return None
        return Path(buffer.value.decode("utf-8")).resolve() if length > 0 else None
    try:
        return Path(f"/proc/{pid}/exe").resolve(strict=True)
    except OSError:
        return None


def _process_start_identity(pid: int) -> str | None:
    if pid <= 0 or pid > 2_147_483_647:
        return None
    if sys.platform == "win32":
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
            ctypes.POINTER(wintypes.FILETIME),
        ]
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            creation = wintypes.FILETIME()
            exit_time = wintypes.FILETIME()
            kernel = wintypes.FILETIME()
            user = wintypes.FILETIME()
            if not kernel32.GetProcessTimes(
                handle,
                ctypes.byref(creation),
                ctypes.byref(exit_time),
                ctypes.byref(kernel),
                ctypes.byref(user),
            ):
                return None
            value = (int(creation.dwHighDateTime) << 32) | int(creation.dwLowDateTime)
            return f"windows-filetime:{value}"
        finally:
            kernel32.CloseHandle(handle)
    if sys.platform == "darwin":
        # Mirror the broker's canonical macOS start token (ADR 0002): read
        # pbi_start_tvsec/pbi_start_tvusec from proc_pidinfo(PROC_PIDTBSDINFO)
        # and format as macos:{seconds}:{microseconds:06}. This is byte-identical
        # to what the broker reports for its own process, so a PID can be matched
        # across the broker/adapter boundary. The struct layout follows XNU
        # <sys/proc_info.h>: 12 uint32 fields, pbi_comm[MAXCOMLEN=16],
        # pbi_name[2*MAXCOMLEN=32], five uint32, one int32, two uint64.
        class ProcBsdInfo(ctypes.Structure):
            _fields_ = [
                ("flags", ctypes.c_uint32),
                ("status", ctypes.c_uint32),
                ("xstatus", ctypes.c_uint32),
                ("pid", ctypes.c_uint32),
                ("ppid", ctypes.c_uint32),
                ("uid", ctypes.c_uint32),
                ("gid", ctypes.c_uint32),
                ("ruid", ctypes.c_uint32),
                ("rgid", ctypes.c_uint32),
                ("svuid", ctypes.c_uint32),
                ("svgid", ctypes.c_uint32),
                ("reserved", ctypes.c_uint32),
                ("command", ctypes.c_char * 16),
                ("name", ctypes.c_char * 32),
                ("nfiles", ctypes.c_uint32),
                ("pgid", ctypes.c_uint32),
                ("pjobc", ctypes.c_uint32),
                ("controlling_tty", ctypes.c_uint32),
                ("foreground_pgid", ctypes.c_uint32),
                ("nice", ctypes.c_int32),
                ("start_seconds", ctypes.c_uint64),
                ("start_microseconds", ctypes.c_uint64),
            ]

        try:
            libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        except (OSError, AttributeError):
            return None
        try:
            libproc.proc_pidinfo.argtypes = [
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint64,
                ctypes.c_void_p,
                ctypes.c_int,
            ]
            libproc.proc_pidinfo.restype = ctypes.c_int
            info = ProcBsdInfo()
            size = ctypes.sizeof(info)
            read = libproc.proc_pidinfo(int(pid), 3, 0, ctypes.byref(info), size)
            if read != size or info.start_seconds == 0 or info.start_microseconds >= 1_000_000:
                return None
        except (OSError, AttributeError):
            return None
        return f"macos:{info.start_seconds}:{info.start_microseconds:06}"
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        closing = stat.rfind(") ")
        start_ticks = stat[closing + 2 :].split()[19]
        boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except (IndexError, OSError, ValueError):
        return None
    return f"linux:{boot_id}:{start_ticks}"


def observe_process_identity(pid: int) -> dict[str, Any]:
    path = _process_executable_path(pid)
    start = _process_start_identity(pid)
    if path is None or start is None:
        return {"ok": False}
    return {"ok": True, "executable": str(path), "process_start_identity": start}


def _default_import_probe(python_path: Path) -> tuple[bool, str]:
    environment = dict(os.environ)
    environment.pop("ADOBEPY_TOKEN", None)
    try:
        completed = subprocess.run(
            [
                str(python_path),
                "-c",
                "import adobe,dcc_mcp_aftereffects; print('adapter imports passed')",
            ],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
            env=environment,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False, "Target Python import probe could not run"
    if completed.returncode != 0:
        return False, "Target Python could not import adobepy and dcc-mcp-aftereffects"
    return True, "adapter imports passed"


def _default_readiness_probe(resolved: ResolvedInstall) -> AfterEffectsStatus:
    return probe_aftereffects(
        broker_url=resolved.broker_url,
        token=resolved.token,
        target=resolved.target,
    )


@dataclass
class LifecycleDependencies:
    bridge_runner: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
    import_probe: Callable[[Path], tuple[bool, str]] = _default_import_probe
    readiness_probe: Callable[[ResolvedInstall], AfterEffectsStatus] = _default_readiness_probe
    process_probe: Callable[[int], dict[str, Any]] = observe_process_identity
    process_lister: Callable[[Path], list[int]] = list_host_process_pids
    receipt_writer: Callable[[Path, Mapping[str, Any]], None] = write_receipt
    host_attestation_probe: Callable[[Path, Mapping[str, Any]], dict[str, Any] | None] = (
        recapture_host_attestation
    )
    python_distribution_probe: Callable[[Path, Mapping[str, Any]], Mapping[str, Any]] = (
        inspect_python_distributions
    )


def recapture_resolved_host(
    resolved: ResolvedInstall, dependencies: LifecycleDependencies
) -> dict[str, Any] | None:
    """Recapture the exact resolved identity through the injected trust boundary."""
    try:
        expected = dict(resolved.host_identity)
        if not expected:
            return None
        observed = dependencies.host_attestation_probe(resolved.host_path, expected)
        current = dict(observed) if observed is not None else None
    except (KeyError, OSError, TypeError, ValueError):
        return None
    return current if current == expected else None


def recapture_resolved_python(
    resolved: ResolvedInstall,
    dependencies: LifecycleDependencies,
    *,
    recapture: Callable[[Mapping[str, Any], Mapping[str, Any] | None], dict[str, Any] | None]
    | None = None,
) -> dict[str, Any] | None:
    """Recapture exact target-interpreter distribution ownership before use."""
    try:
        expected = deepcopy(dict(resolved.python_modules))
        if not expected:
            return None
        observed = dependencies.python_distribution_probe(resolved.python_path, deepcopy(expected))
        capture = recapture if recapture is not None else recapture_python_modules
        return capture(expected, observed)
    except BaseException:
        return None


def receipt_bridge_identity(receipt: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the adapter-owned CLI identity recorded when the receipt was written.

    Older receipts only carry the generic ``bridge`` field; prefer the explicit
    ``bridge_identity`` snapshot so the receipt can be validated independently of
    whichever CLI is currently selected for staging an upgrade.
    """
    for key in ("bridge_identity", "bridge"):
        value = receipt.get(key)
        if isinstance(value, dict) and value:
            return dict(value)
    return None


def _receipt_bridge_identity_is_valid(identity: Mapping[str, Any]) -> bool:
    """Validate the bounded, adapter-owned structure of a receipt's CLI snapshot."""
    if identity.get("provenance") != "official_checksum_release":
        return False
    string_fields = (
        "executable",
        "version",
        "runtime",
        "sha256",
        "manifest_path",
        "manifest_sha256",
    )
    if any(not _bounded_text(identity.get(key), 4_096) for key in string_fields):
        return False
    if (
        re.fullmatch(r"[0-9a-f]{64}", identity["sha256"]) is None
        or re.fullmatch(r"[0-9a-f]{64}", identity["manifest_sha256"]) is None
    ):
        return False
    for key in ("bytes", "manifest_bytes"):
        value = identity.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            return False
    physical = identity.get("physical")
    manifest_physical = identity.get("manifest_physical")
    expected_physical = {
        "device",
        "inode",
        "mode",
        "links",
        "modified_ns",
        "changed_ns",
    }
    return bool(
        isinstance(physical, Mapping)
        and isinstance(manifest_physical, Mapping)
        and set(physical) == expected_physical
        and set(manifest_physical) == expected_physical
        and all(
            isinstance(value, int) and not isinstance(value, bool)
            for value in (*physical.values(), *manifest_physical.values())
        )
    )


def _legacy_receipt_bridge_identity_is_verified(identity: Mapping[str, Any]) -> bool:
    """Prove a stale receipt came from a real official release before migration.

    A receipt written by an older CLI cannot be re-attested against the CLI now
    selected for staging, because that binary is no longer present. Structural
    validity is not proof: a forged receipt can carry a self-consistent digest of
    an attacker-controlled file. The CLI/manifest digests, byte counts and release
    source must match a release pinned in the adapter's audited trust store.
    """
    release = published_adobepy_release(identity.get("version"), identity.get("runtime"))
    if release is None:
        return False
    try:
        expected_cli_bytes = int(release["cli_bytes"])
        expected_manifest_bytes = int(release["manifest_bytes"])
    except (KeyError, TypeError, ValueError):
        return False
    source = identity.get("source")
    return bool(
        isinstance(source, Mapping)
        and source.get("release_tag") == release["release_tag"]
        and source.get("asset") == release["asset"]
        and source.get("archive_sha256") == release["archive_sha256"]
        and identity.get("sha256") == release["cli_sha256"]
        and identity.get("bytes") == expected_cli_bytes
        and identity.get("manifest_sha256") == release["manifest_sha256"]
        and identity.get("manifest_bytes") == expected_manifest_bytes
    )


def _receipt_bridge_is_legacy(receipt_bridge: Mapping[str, Any], resolved: ResolvedInstall) -> bool:
    """Whether a receipt records a different CLI release than this run selected."""
    selected_version = resolved.bridge_identity.get("version") if resolved.bridge_identity else None
    return (
        isinstance(selected_version, str)
        and isinstance(receipt_bridge.get("version"), str)
        and receipt_bridge["version"] != selected_version
    )


def _same_version_receipt_bridge_matches_selected(
    receipt_bridge: Mapping[str, Any], resolved: ResolvedInstall
) -> bool:
    """A same-version receipt must carry the selected CLI's exact digest evidence.

    The legacy migration exception tolerates a different version only when the
    older identity is pinned to an official release. A receipt that claims the
    same version as the selected CLI cannot use that exception: otherwise an
    edited receipt or a different build with the same version string would be
    accepted as adapter-owned. All four digest/size fields must match here.
    """
    selected = resolved.bridge_identity
    if not selected:
        return False
    return all(
        receipt_bridge.get(key) == selected.get(key)
        for key in ("sha256", "bytes", "manifest_sha256", "manifest_bytes")
    )


def installation_state(
    resolved: ResolvedInstall,
    receipt_override: Mapping[str, Any] | None = None,
    *,
    require_current_python: bool = False,
) -> tuple[str, dict[str, Any] | None]:
    receipt = (
        dict(receipt_override)
        if receipt_override is not None
        else read_receipt(resolved.receipt_path)
    )
    exists = resolved.extension_path.is_dir()
    if receipt is None:
        receipt_exists = resolved.receipt_path.exists() or resolved.receipt_path.is_symlink()
        return ("partial" if exists or receipt_exists else "fresh"), None
    if not exists:
        return "partial", receipt
    if receipt_override is None and not _receipt_is_adapter_owned(resolved.receipt_path):
        return "partial", receipt
    receipt_bridge = receipt_bridge_identity(receipt)
    if (
        receipt.get("schema_version") != SCHEMA_VERSION
        or receipt.get("dcc_type") != "aftereffects"
        or receipt.get("extension_path") != str(resolved.extension_path)
        or not receipt_bridge
        or not _receipt_bridge_identity_is_valid(receipt_bridge)
        or (
            _receipt_bridge_is_legacy(receipt_bridge, resolved)
            and not _legacy_receipt_bridge_identity_is_verified(receipt_bridge)
        )
        or (
            not _receipt_bridge_is_legacy(receipt_bridge, resolved)
            and not _same_version_receipt_bridge_matches_selected(receipt_bridge, resolved)
        )
    ):
        return "partial", receipt
    expected_host = dict(resolved.host_identity)
    recorded_host = receipt.get("host_identity")
    if isinstance(recorded_host, dict) and "windows_build" not in recorded_host:
        # Older receipts still bind the complete signed executable and helper.
        expected_host.pop("windows_build", None)
    if (
        receipt.get("receipt_version") != 1
        or receipt.get("host_path") != str(resolved.host_path)
        or receipt.get("host_version") != resolved.host_version
        or not resolved.host_identity
        or recorded_host != expected_host
        or receipt.get("python") != str(resolved.python_path)
        or receipt.get("python_version") != resolved.python_version
        or receipt.get("target") != resolved.target
        or receipt.get("broker_url") != resolved.broker_url
        or not receipt_files_match(receipt, resolved.extension_path)
    ):
        return "partial", receipt
    # A legacy receipt proves ownership for upgrade, not compatibility for attach/verify.
    if require_current_python and (
        _receipt_bridge_is_legacy(receipt_bridge, resolved)
        or not resolved.python_modules
        or receipt.get("python_modules") != dict(resolved.python_modules)
    ):
        return "partial", receipt
    return "installed", receipt


def _runtime_identity_failure(
    stage: str, reason: str, error_type: str
) -> tuple[bool, str, str, str]:
    return False, stage, reason, error_type


def _validate_runtime_identity_checked(
    status: AfterEffectsStatus,
    resolved: ResolvedInstall,
    process_probe: Callable[[int], dict[str, Any]],
) -> tuple[bool, str | None, str | None, str | None]:
    if not status.ready:
        return _runtime_identity_failure(
            "readiness",
            status.reason or "After Effects did not answer the typed readiness probe",
            status.error_type or "host_not_ready",
        )
    identity = status.identity
    if not isinstance(identity, Mapping):
        return _runtime_identity_failure(
            "readiness_identity",
            "The typed After Effects probe omitted exact runtime identity attestation",
            "runtime_identity_unavailable",
        )
    try:
        host_pid = int(identity["host_pid"])
        broker = identity["broker"]
        broker_pid = int(broker["pid"])
        connected_at = identity["connected_at_epoch_ms"]
    except (KeyError, TypeError, ValueError):
        return _runtime_identity_failure(
            "readiness_identity",
            "The typed After Effects probe omitted bounded process identity fields",
            "invalid_identity",
        )
    if not isinstance(broker, Mapping):
        return _runtime_identity_failure(
            "readiness_identity",
            "The typed After Effects probe omitted broker identity attestation",
            "invalid_identity",
        )
    expected_host_executable = host_process_executable(resolved.host_path)
    string_fields = (
        "process_start_identity",
        "process_executable",
        "instance_id",
        "profile_id",
        "plugin_root",
        "plugin_module_origin",
        "bridge_version",
    )
    broker_fields = ("process_start_identity", "executable", "version", "instance_id")
    if (
        host_pid <= 0
        or host_pid > 2_147_483_647
        or broker_pid <= 0
        or broker_pid > 2_147_483_647
        or isinstance(connected_at, bool)
        or not isinstance(connected_at, int)
        or connected_at <= 0
        or connected_at > 9_223_372_036_854_775_807
        or any(not _bounded_text(identity.get(key), 4_096) for key in string_fields)
        or any(not _bounded_text(broker.get(key), 4_096) for key in broker_fields)
    ):
        return _runtime_identity_failure(
            "readiness_identity",
            "The typed After Effects probe returned noncanonical identity fields",
            "invalid_identity",
        )
    try:
        host_version = identity["host_version"]
        version_matches = _host_version_matches(
            host_version, resolved.host_version, resolved.host_identity
        )
        _version_key(resolved.host_version if version_matches else host_version)
        _version_key(identity["bridge_version"])
        _version_key(broker["version"])
    except (KeyError, PreflightError):
        return _runtime_identity_failure(
            "readiness_identity",
            "The typed After Effects probe returned a noncanonical version",
            "invalid_version",
        )
    if (
        identity.get("host") != "after-effects"
        or identity.get("bridge_kind") != "cep"
        or identity.get("target") != resolved.target
        or status.version != host_version
        or not version_matches
        or status.target != resolved.target
        or not _same_path(identity.get("process_executable"), expected_host_executable)
        or not _same_path(identity.get("plugin_root"), resolved.extension_path)
    ):
        return _runtime_identity_failure(
            "readiness_identity",
            "The ready CEP session does not match the selected After Effects instance",
            "identity_mismatch",
        )
    expected_broker = resolved.adobepy_cli or broker.get("executable")
    expected_broker_version = (
        resolved.bridge_identity.get("version")
        if resolved.bridge_identity
        else broker.get("version")
    )
    if (
        not _same_path(broker.get("executable"), expected_broker)
        or broker.get("version") != expected_broker_version
    ):
        return _runtime_identity_failure(
            "readiness_identity",
            "The ready broker differs from the audited adobepy runtime",
            "identity_mismatch",
        )
    try:
        module_origin = Path(identity["plugin_module_origin"]).resolve()
        module_origin.relative_to(resolved.extension_path.resolve())
    except (OSError, TypeError, ValueError):
        return _runtime_identity_failure(
            "readiness_identity",
            "The ready CEP module origin is outside the receipted extension",
            "wrong_plugin_origin",
        )
    if not module_origin.is_file():
        return _runtime_identity_failure(
            "readiness_identity",
            "The ready CEP module origin is missing from the receipted extension",
            "wrong_plugin_origin",
        )
    try:
        host_before = process_probe(host_pid)
        host_after = process_probe(host_pid)
        broker_before = process_probe(broker_pid)
        broker_after = process_probe(broker_pid)
        process_identity_matches = (
            all(
                isinstance(observed, Mapping)
                for observed in (host_before, host_after, broker_before, broker_after)
            )
            and host_before.get("ok") is True
            and host_before == host_after
            and _same_path(host_before.get("executable"), expected_host_executable)
            and host_before.get("process_start_identity") == identity["process_start_identity"]
            and broker_before.get("ok") is True
            and broker_before == broker_after
            and _same_path(broker_before.get("executable"), expected_broker)
            and broker_before.get("process_start_identity") == broker["process_start_identity"]
        )
    except BaseException:
        process_identity_matches = False
    if not process_identity_matches:
        return _runtime_identity_failure(
            "readiness_identity",
            "The reported PID/start/path identity is stale or foreign",
            "process_identity_mismatch",
        )
    return True, None, None, None


def _validate_runtime_identity(
    status: AfterEffectsStatus,
    resolved: ResolvedInstall,
    process_probe: Callable[[int], dict[str, Any]],
) -> tuple[bool, str | None, str | None, str | None]:
    """Treat all untrusted runtime-attestation access failures as one closed result."""
    try:
        return _validate_runtime_identity_checked(status, resolved, process_probe)
    except BaseException:
        return _runtime_identity_failure(
            "readiness_identity",
            "The reported PID/start/path identity is stale or foreign",
            "process_identity_mismatch",
        )


def _probe_reloaded_page(
    resolved: ResolvedInstall,
    dependencies: LifecycleDependencies,
    binding: Mapping[str, Any],
) -> AfterEffectsStatus:
    """Only a generation first observed after the swap may verify a bound upgrade."""
    client = BrokerClient(
        broker_url=resolved.broker_url, token=resolved.token, target=resolved.target, timeout=5.0
    )
    broker_id = client.broker_identity().instance_id

    def session():
        matches = [
            item
            for item in normalize_capability_sessions(client.capabilities())
            if item.host == "after-effects"
            and item.target == resolved.target
            and item.bridge_kind == "cep"
        ]
        if not matches:
            return None
        (current,) = matches
        if type(current.connection_id) is not int or current.connection_id <= 0:
            raise ValueError("Invalid CEP connection ID")
        return current

    # Connection IDs, unlike timestamps, distinguish same-millisecond reloads.
    previous = session()
    print(
        "Open or reload AdobePy Bridge in the selected After Effects process now.",
        file=sys.stderr,
        flush=True,
    )
    deadline = time.monotonic() + 15 * 60
    while time.monotonic() < deadline:
        current = session()
        if time.monotonic() >= deadline:
            break
        if current and (previous is None or current.connection_id != previous.connection_id):
            # Older pages advertise the same bridgeVersion. Require the style-only
            # capability as well as the existing keyframe capability before verifying the reload.
            if not current.supports_method("layer", "getKeyframes"):
                return AfterEffectsStatus(False, "The reloaded CEP lacks layer.getKeyframes")
            if not current.supports_method("text", "setSourceTextStyle"):
                return AfterEffectsStatus(False, "The reloaded CEP lacks text.setSourceTextStyle")
            status = dependencies.readiness_probe(resolved)
            if not status.ready:
                return status
            identity = status.identity or {}
            if (
                identity.get("connection_id") != current.connection_id
                or identity.get("broker", {}).get("instance_id") != broker_id
                or identity.get("host_pid") != binding["pid"]
                or identity.get("process_start_identity") != binding["processStartIdentity"]
                or identity.get("profile_id") != binding["profileId"]
            ):
                return AfterEffectsStatus(
                    False, "The reloaded CEP session differs from the upgrade binding"
                )
            return status
        time.sleep(1)
    return AfterEffectsStatus(False, "Timed out waiting for a new CEP connection")


def verify_install(
    request: InstallRequest,
    resolved: ResolvedInstall,
    dependencies: LifecycleDependencies,
    *,
    receipt_override: Mapping[str, Any] | None = None,
    upgrade_binding: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], int]:
    host_identity = recapture_resolved_host(resolved, dependencies)
    state, _receipt = installation_state(
        resolved,
        receipt_override,
        require_current_python=True,
    )
    steps = [{"id": "receipt", "status": "ok" if state == "installed" else "failed"}]
    if host_identity is None:
        reason = "The signed After Effects host identity could not be recaptured exactly"
        steps.append({"id": "host-attestation", "status": "failed", "message": reason})
        return (
            build_report(
                resolved,
                status="failed",
                state=state,
                steps=steps,
                failure_stage="host_attestation",
                failure_reason=reason,
                next_steps=[],
            ),
            EXIT_VERIFY,
        )
    if state != "installed":
        reason = "A complete matching install receipt is required before verification"
        return (
            build_report(
                resolved,
                status="failed",
                state=state,
                steps=steps,
                failure_stage="receipt",
                failure_reason=reason,
                next_steps=[next_step(retry_command(request), reason, "repair-install")],
            ),
            EXIT_VERIFY,
        )
    steps.append({"id": "host-attestation", "status": "ok"})
    python_modules = recapture_resolved_python(resolved, dependencies)
    if python_modules is None:
        reason = "The target Python package identities could not be recaptured exactly"
        steps.append({"id": "python-attestation", "status": "failed", "message": reason})
        return (
            build_report(
                resolved,
                status="failed",
                state=state,
                steps=steps,
                failure_stage="python_attestation",
                failure_reason=reason,
                next_steps=[],
            ),
            EXIT_VERIFY,
        )
    steps.append({"id": "python-attestation", "status": "ok"})
    import_ok, import_reason = dependencies.import_probe(resolved.python_path)
    steps.append(
        {
            "id": "target-import",
            "status": "ok" if import_ok else "failed",
            "message": import_reason,
        }
    )
    if not import_ok:
        return (
            build_report(
                resolved,
                status="failed",
                state=state,
                steps=steps,
                failure_stage="import",
                failure_reason=import_reason,
                next_steps=[next_step(retry_command(request), import_reason, "retry-import")],
            ),
            EXIT_VERIFY,
        )
    try:
        status = (
            _probe_reloaded_page(resolved, dependencies, upgrade_binding)
            if upgrade_binding is not None
            else dependencies.readiness_probe(resolved)
        )
        identity_ok, failure_stage, failure_reason, error_type = _validate_runtime_identity(
            status, resolved, dependencies.process_probe
        )
        readiness_message = status.reason or failure_reason or "exact runtime identity verified"
    except BaseException:
        identity_ok, failure_stage, failure_reason, error_type = _runtime_identity_failure(
            "readiness_identity",
            "The reported PID/start/path identity is stale or foreign",
            "process_identity_mismatch",
        )
        readiness_message = failure_reason
    steps.append(
        {
            "id": "typed-readiness",
            "status": "ok" if identity_ok else "failed",
            "message": readiness_message,
        }
    )
    if not identity_ok:
        reason = failure_reason or "After Effects exact runtime identity could not be verified"
        write_bootstrap_error(
            resolved.bootstrap_error_path,
            failure_stage or "readiness",
            reason,
            resolved.token,
        )
        report = build_report(
            resolved,
            status="failed",
            state=state,
            steps=steps,
            failure_stage=failure_stage or "readiness",
            failure_reason=reason,
            next_steps=[next_step(retry_command(request), reason, "retry-verify")],
        )
        report["verify"]["error_type"] = error_type or "host_not_ready"
        return (
            report,
            EXIT_VERIFY,
        )
    return (
        build_report(
            resolved,
            status="ok",
            state=state,
            steps=steps,
            directly_usable=True,
        ),
        EXIT_OK,
    )


def receipt_runtime_binding(
    extension_path: Path,
    receipt_path: Path,
    *,
    read: Callable[[Path], dict[str, Any] | None] = read_receipt,
) -> dict[str, Any] | None:
    """Read the trusted receipt binding used to validate a ready CEP session.

    The server runs in a separate process from the installer and cannot rely on the
    CLI selected for a new staging operation. Return the exact host path, broker
    origin, target and CLI version recorded at install time so readiness is checked
    against the same identity install verification used. Fail closed (``None``) when
    the receipt is missing, partial or not adapter-owned.
    """
    receipt = read(receipt_path)
    if receipt is None:
        return None
    # Match installation_state: a linked receipt is never adapter-owned, even
    # when read() follows it to an otherwise valid payload.
    if not _receipt_is_adapter_owned(receipt_path):
        return None
    try:
        if (
            receipt.get("schema_version") != SCHEMA_VERSION
            or receipt.get("receipt_version") != 1
            or receipt.get("dcc_type") != "aftereffects"
            or receipt.get("extension_path") != str(extension_path)
            or not receipt_files_match(receipt, extension_path)
        ):
            return None
        bridge = receipt_bridge_identity(receipt)
        if bridge is None or not _receipt_bridge_identity_is_valid(bridge):
            return None
        host_path = str(receipt["host_path"])
        host_version = str(receipt["host_version"])
        target = str(receipt.get("target", "default"))
        broker_url = receipt.get("broker_url")
        cli_version = str(bridge["version"])
        if not _bounded_text(host_path, 4_096) or not _bounded_text(host_version, 256):
            return None
        # Legacy receipts remain valid for migration but cannot establish readiness.
        if not _bounded_text(target, 128) or cli_version != str(MIN_ADOBEPY_VERSION):
            return None
        if broker_url is not None and not _bounded_text(str(broker_url), 4_096):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "extension_path": Path(str(receipt["extension_path"])),
        "host_path": Path(host_path),
        "host_version": host_version,
        "host_identity": receipt.get("host_identity", {}),
        "target": target,
        "broker_url": broker_url,
        "bridge": bridge,
    }


def receipt_artifact_present(
    receipt_path: Path,
    *,
    read: Callable[[Path], dict[str, Any] | None] = read_receipt,
) -> bool:
    """Whether a receipt artifact exists, regardless of whether it is valid."""
    return read(receipt_path) is not None or receipt_path.exists() or receipt_path.is_symlink()


def _receipt_host_version_matches(binding: Mapping[str, Any], runtime: str) -> bool:
    product = binding["host_version"]
    _version_key(product)  # A receipt cannot claim the suffix as part of ProductVersion.
    if runtime == product:
        return True
    recorded = binding.get("host_identity", {})
    if not _host_version_matches(runtime, product, recorded):
        return False
    # The receipt cannot vouch for its own build number or select the signature helper.
    signed = trusted_host_attestation(Path(binding["host_path"]), "win32")
    return signed is not None and signed == recorded


def receipt_binding_matches_status(binding: Mapping[str, Any], status: AfterEffectsStatus) -> bool:
    """Check a ready status against the receipt's trusted host and bridge binding.

    This is a narrower, receipt-bound form of the install-time CEP validation. It
    does not weaken that validation: all attested fields must still be present and
    exact, and the broker version must equal the version written to the receipt.
    """
    if not status.ready or not isinstance(status.identity, Mapping):
        return False
    identity = status.identity
    broker = identity.get("broker")
    if not isinstance(broker, Mapping):
        return False
    expected_host = host_process_executable(Path(str(binding["host_path"])))
    try:
        return bool(
            identity.get("host") == "after-effects"
            and identity.get("bridge_kind") == "cep"
            and identity.get("target") == binding["target"]
            and identity.get("host_version") == status.version
            and status.target == binding["target"]
            and _same_path(identity.get("process_executable"), expected_host)
            and _same_path(identity.get("plugin_root"), binding["extension_path"])
            and broker.get("version") == binding["bridge"]["version"]
            and _bounded_text(str(broker.get("executable")), 4_096)
            and _receipt_host_version_matches(binding, status.version)
        )
    except (KeyError, TypeError, ValueError, OSError, PreflightError):
        return False


def receipt_bound_runtime_identity_valid(
    binding: Mapping[str, Any],
    status: AfterEffectsStatus,
    process_probe: Callable[[int], dict[str, Any]],
) -> bool:
    """Validate a ready CEP session against the receipt with independent process checks.

    ``receipt_binding_matches_status`` establishes that the reported fields are
    internally consistent with the receipt. A compromised broker (or a stale PID)
    can still forge those fields, so readiness additionally requires independently
    observed PID, process-start identity and exact broker executable for both the
    host and broker processes. All untrusted attestation access failures close the
    result to ``False`` rather than restoring readiness.
    """
    if not receipt_binding_matches_status(binding, status):
        return False
    try:
        identity = status.identity
        assert isinstance(identity, Mapping)
        broker = identity["broker"]
        assert isinstance(broker, Mapping)
        host_pid = int(identity["host_pid"])
        broker_pid = int(broker["pid"])
        host_start = identity["process_start_identity"]
        broker_start = broker["process_start_identity"]
        expected_host = host_process_executable(Path(str(binding["host_path"])))
        expected_broker = str(binding["bridge"]["executable"])
        if (
            host_pid <= 0
            or host_pid > 2_147_483_647
            or broker_pid <= 0
            or broker_pid > 2_147_483_647
            or not _bounded_text(host_start, 4_096)
            or not _bounded_text(broker_start, 4_096)
            # The broker path must be the exact CLI recorded at install time.
            or not _same_path(broker.get("executable"), expected_broker)
        ):
            return False
        host_before = process_probe(host_pid)
        host_after = process_probe(host_pid)
        broker_before = process_probe(broker_pid)
        broker_after = process_probe(broker_pid)
        return bool(
            all(
                isinstance(observed, Mapping)
                for observed in (host_before, host_after, broker_before, broker_after)
            )
            and host_before.get("ok") is True
            and host_before == host_after
            and _same_path(host_before.get("executable"), expected_host)
            and host_before.get("process_start_identity") == host_start
            and broker_before.get("ok") is True
            and broker_before == broker_after
            and _same_path(broker_before.get("executable"), expected_broker)
            and broker_before.get("process_start_identity") == broker_start
        )
    except BaseException:
        return False


__all__ = [
    "LifecycleDependencies",
    "installation_state",
    "receipt_artifact_present",
    "receipt_binding_matches_status",
    "receipt_bridge_identity",
    "receipt_bound_runtime_identity_valid",
    "receipt_runtime_binding",
    "recapture_resolved_host",
    "recapture_resolved_python",
    "verify_install",
]
