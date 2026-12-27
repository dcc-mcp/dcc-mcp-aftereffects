"""Adapter-owned host identity binding for manually launched After Effects sessions.

``adobepy``'s After Effects CEP bridge builds its runtime-identity claim from
``globalThis.__ADOBEPY_HOST_IDENTITY`` inside ``adobepy.config.js`` when the
panel loads. ``adobepy install-bridge`` intentionally omits that object because
it does not own a running host process, so attaching a manually launched After
Effects instance fails closed with JSON-RPC ``-32010`` listing missing
``host.pid``, ``host.processStartIdentity``, ``host.executablePath``, and
``host.profileId`` fields.

This module implements the minimal adapter-owned binding step:

- Observe a single unambiguous After Effects process matching the receipt's
  verified executable path (either explicit ``--pid`` or unique auto-discovery).
- Serialize a bounded, secret-free ``__ADOBEPY_HOST_IDENTITY`` block and append
  it idempotently to the receipt-owned ``adobepy.config.js`` without echoing or
  altering the configured broker token.
- Update the install receipt manifest and digest atomically (rolling back
  ``adobepy.config.js`` on failure) so ``status``, ``verify``, ``upgrade``, and
  ``uninstall`` remain consistent and fail closed.
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any, Callable, Mapping
from uuid import uuid4

from .install_discovery import _path_uses_link, host_process_executable

HOST_IDENTITY_START = "/* dcc-mcp-aftereffects:host-identity:start */"
HOST_IDENTITY_END = "/* dcc-mcp-aftereffects:host-identity:end */"

_MAX_PID = 2_147_483_647
_MAX_CONFIG_BYTES = 1_048_576
_MAX_START_IDENTITY_BYTES = 256
_MAX_PROFILE_ID_BYTES = 256
_MAX_EXECUTABLE_BYTES = 32_768
_START_IDENTITY_RE = re.compile(r"^[A-Za-z0-9:_.-]+$")


class HostIdentityError(RuntimeError):
    """Structured error raised when host identity binding cannot proceed safely."""

    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage


def _same_path(left: Any, right: Any) -> bool:
    try:
        return os.path.normcase(str(Path(left).resolve())) == os.path.normcase(
            str(Path(right).resolve())
        )
    except (OSError, TypeError, ValueError):
        return False


def _is_bounded_text(
    value: Any, max_utf8_bytes: int, pattern: re.Pattern[str] | None = None
) -> bool:
    if (
        not isinstance(value, str)
        or not value
        or value != value.strip()
        or len(value.encode("utf-8")) > max_utf8_bytes
        or any(unicodedata.category(ch).startswith("C") for ch in value)
    ):
        return False
    return pattern is None or pattern.fullmatch(value) is not None


def _normalize_executable_path(value: str) -> str:
    """Normalize an absolute executable path to match adobepy's CEP contract."""
    if not _is_bounded_text(value, _MAX_EXECUTABLE_BYTES):
        raise HostIdentityError("host_process", "Observed host executable path is invalid")
    normalized = value.replace("\\", "/").rstrip("/")
    absolute = normalized.startswith("/") or bool(re.match(r"^[A-Za-z]:/", normalized))
    if not absolute or any(part in {".", ".."} for part in normalized.split("/")):
        raise HostIdentityError(
            "host_process", "Observed host executable path is not a canonical absolute path"
        )
    return normalized


def derive_profile_id(extension_path: Path) -> str:
    """Return a deterministic, privacy-safe profile ID bound to the CEP extension root."""
    canonical = os.path.normcase(str(extension_path.resolve())).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()[:16]
    return f"cep-profile-{digest}"


def build_host_identity_payload(
    *,
    pid: int,
    process_start_identity: str,
    executable_path: str,
    profile_id: str,
) -> dict[str, Any]:
    """Validate and build the secret-free ``__ADOBEPY_HOST_IDENTITY`` object."""
    if isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid <= _MAX_PID:
        raise HostIdentityError("host_process", "Host PID must be a positive 32-bit integer")
    if not _is_bounded_text(process_start_identity, _MAX_START_IDENTITY_BYTES, _START_IDENTITY_RE):
        raise HostIdentityError("host_process", "Observed process start identity is invalid")
    normalized_exe = _normalize_executable_path(executable_path)
    if not _is_bounded_text(profile_id, _MAX_PROFILE_ID_BYTES):
        raise HostIdentityError("host_process", "Derived CEP profile ID is invalid")
    return {
        "executablePath": normalized_exe,
        "pid": pid,
        "processStartIdentity": process_start_identity,
        "profileId": profile_id,
    }


def list_host_process_pids(executable_path: Path) -> list[int]:
    """Return candidate PIDs whose executable name may match ``executable_path``."""
    target_name = executable_path.name
    if not target_name:
        return []
    if sys.platform == "win32":
        return _list_windows_pids_by_name(target_name)
    if sys.platform == "darwin":
        return _list_macos_pids()
    return _list_procfs_pids()


def _list_windows_pids_by_name(exe_name: str) -> list[int]:
    from ctypes import wintypes

    th32cs_snapprocess = 0x00000002
    invalid_handle = ctypes.c_void_p(-1).value

    class ProcessEntry32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(ProcessEntry32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(th32cs_snapprocess, 0)
    if not snapshot or snapshot == invalid_handle:
        return []
    expected = exe_name.casefold()
    pids: list[int] = []
    try:
        entry = ProcessEntry32W()
        entry.dwSize = ctypes.sizeof(ProcessEntry32W)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            pid = int(entry.th32ProcessID)
            if 0 < pid <= _MAX_PID and entry.szExeFile.casefold() == expected:
                pids.append(pid)
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)
    return sorted(set(pids))


def _list_macos_pids() -> list[int]:
    try:
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        libproc.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
        libproc.proc_listallpids.restype = ctypes.c_int
        count = int(libproc.proc_listallpids(None, 0))
        if count <= 0:
            return []
        capacity = max(count + 64, 256)
        buffer = (ctypes.c_int * capacity)()
        returned = int(libproc.proc_listallpids(buffer, ctypes.sizeof(buffer)))
        if returned <= 0:
            return []
        return sorted(
            {int(buffer[index]) for index in range(returned) if 0 < int(buffer[index]) <= _MAX_PID}
        )
    except (OSError, AttributeError):
        return []


def _list_procfs_pids() -> list[int]:
    proc = Path("/proc")
    if not proc.is_dir():
        return []
    pids: list[int] = []
    try:
        for entry in os.scandir(proc):
            if entry.name.isdigit():
                pid = int(entry.name)
                if 0 < pid <= _MAX_PID:
                    pids.append(pid)
    except OSError:
        return []
    return sorted(set(pids))


def _observe_exact_host_process(
    pid: int,
    expected_executable: Path,
    process_probe: Callable[[int], dict[str, Any]],
) -> tuple[int, str, str] | None:
    if isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid <= _MAX_PID:
        return None
    try:
        before = process_probe(pid)
        after = process_probe(pid)
    except BaseException:
        return None
    if (
        not isinstance(before, Mapping)
        or not isinstance(after, Mapping)
        or before.get("ok") is not True
        or before != after
    ):
        return None
    observed_exe = before.get("executable")
    start_identity = before.get("process_start_identity")
    if (
        not isinstance(observed_exe, str)
        or not isinstance(start_identity, str)
        or not _same_path(observed_exe, expected_executable)
        or not _is_bounded_text(start_identity, _MAX_START_IDENTITY_BYTES, _START_IDENTITY_RE)
    ):
        return None
    return pid, start_identity, _normalize_executable_path(observed_exe)


def resolve_target_host_process(
    host_path: Path,
    *,
    pid: int | None,
    process_probe: Callable[[int], dict[str, Any]],
    process_lister: Callable[[Path], list[int]] = list_host_process_pids,
) -> tuple[int, str, str]:
    """Resolve and double-observe the single target After Effects process."""
    expected_executable = host_process_executable(host_path)
    if pid is not None:
        if isinstance(pid, bool) or not isinstance(pid, int) or not 0 < pid <= _MAX_PID:
            raise HostIdentityError("host_process", "Requested --pid must be a positive integer")
        observed = _observe_exact_host_process(pid, expected_executable, process_probe)
        if observed is None:
            raise HostIdentityError(
                "host_process",
                f"Process {pid} is not a running instance of the receipted After Effects executable",
            )
        return observed

    matches: list[tuple[int, str, str]] = []
    for candidate_pid in process_lister(expected_executable):
        observed = _observe_exact_host_process(candidate_pid, expected_executable, process_probe)
        if observed is not None:
            matches.append(observed)
    if not matches:
        raise HostIdentityError(
            "host_process",
            "No running After Effects process matches the receipted executable; "
            "launch After Effects first or pass --pid",
        )
    if len(matches) > 1:
        pid_list = ", ".join(str(item[0]) for item in matches)
        raise HostIdentityError(
            "host_process",
            f"Multiple matching After Effects processes are running ({pid_list}); "
            "pass --pid to select one explicitly",
        )
    return matches[0]


def _render_host_identity_block(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(dict(payload), ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    encoded = encoded.replace("</", "<\\/")
    return (
        f"{HOST_IDENTITY_START}\n"
        f"(function(){{globalThis.__ADOBEPY_HOST_IDENTITY={encoded};}}());\n"
        f"{HOST_IDENTITY_END}\n"
    )


def inject_host_identity_js(original: str, payload: Mapping[str, Any]) -> str:
    """Append or replace the trailing adapter-owned ``__ADOBEPY_HOST_IDENTITY`` block.

    Preserves the existing ``adobepy.config.js`` prefix verbatim so the broker
    URL, token, and target remain untouched. Fails closed if marker delimiters
    are duplicated, unpaired, or appear in the middle of the file.
    """
    start_count = original.count(HOST_IDENTITY_START)
    end_count = original.count(HOST_IDENTITY_END)
    if start_count != end_count or start_count > 1:
        raise HostIdentityError(
            "config",
            "adobepy.config.js contains malformed host-identity markers",
        )
    base = original
    if start_count == 1:
        start_idx = original.index(HOST_IDENTITY_START)
        end_idx = original.index(HOST_IDENTITY_END)
        if end_idx < start_idx:
            raise HostIdentityError(
                "config",
                "adobepy.config.js contains out-of-order host-identity markers",
            )
        trailing = original[end_idx + len(HOST_IDENTITY_END) :]
        if trailing.strip():
            raise HostIdentityError(
                "config",
                "adobepy.config.js has unexpected content after host-identity markers",
            )
        base = original[:start_idx]
    if base and not base.endswith("\n"):
        base += "\n"
    updated = base + _render_host_identity_block(payload)
    if len(updated.encode("utf-8")) > _MAX_CONFIG_BYTES:
        raise HostIdentityError(
            "config", "Updated adobepy.config.js exceeds the bounded size limit"
        )
    return updated


def _physical_identity(details: os.stat_result) -> tuple[int, int, int, int, int]:
    return (
        int(details.st_dev),
        int(details.st_ino),
        int(details.st_size),
        int(details.st_mtime_ns),
        int(details.st_nlink),
    )


def read_owned_config(config_path: Path) -> tuple[bytes, tuple[int, int, int, int, int]]:
    """Read an adapter-owned ``adobepy.config.js`` safely without following links."""
    if _path_uses_link(config_path):
        raise HostIdentityError("config", "adobepy.config.js crosses a link or reparse boundary")
    try:
        before = config_path.lstat()
        is_reparse = bool(
            getattr(before, "st_file_attributes", 0)
            & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        )
        if (
            not stat.S_ISREG(before.st_mode)
            or stat.S_ISLNK(before.st_mode)
            or is_reparse
            or int(before.st_nlink) != 1
            or before.st_size <= 0
            or before.st_size > _MAX_CONFIG_BYTES
        ):
            raise HostIdentityError(
                "config", "adobepy.config.js is not an exclusively owned regular file"
            )
        contents = config_path.read_bytes()
        after = config_path.lstat()
    except HostIdentityError:
        raise
    except OSError as exc:
        raise HostIdentityError("config", "adobepy.config.js could not be read safely") from exc
    if _physical_identity(before) != _physical_identity(after):
        raise HostIdentityError("config", "adobepy.config.js changed during inspection")
    return contents, _physical_identity(after)


def bind_staged_config(path: Path, payload: Mapping[str, Any]) -> None:
    """Edit only the unpublished file. The staging lease blocks Windows renames."""
    original, physical = read_owned_config(path)
    updated = inject_host_identity_js(original.decode("utf-8"), payload).encode("utf-8")
    with path.open("r+b") as stream:
        if (
            _physical_identity(os.fstat(stream.fileno())) != physical
            or stream.read(len(original) + 1) != original
        ):
            raise HostIdentityError("config", "Staged config changed before binding")
        stream.seek(0)
        stream.write(updated)
        stream.truncate()
    if read_owned_config(path)[0] != updated:
        raise HostIdentityError("config", "Staged config changed during binding")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Replace ``path`` atomically via a unique sibling file opened with ``O_EXCL``."""
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(str(temporary), flags, 0o600)
    try:
        try:
            view = memoryview(data)
            written = 0
            while written < len(view):
                step = os.write(fd, view[written:])
                if step <= 0:
                    raise OSError("Short write updating adobepy.config.js")
                written += step
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(temporary, path)
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


__all__ = [
    "HOST_IDENTITY_END",
    "HOST_IDENTITY_START",
    "HostIdentityError",
    "atomic_write_bytes",
    "bind_staged_config",
    "build_host_identity_payload",
    "derive_profile_id",
    "inject_host_identity_js",
    "list_host_process_pids",
    "read_owned_config",
    "resolve_target_host_process",
]
