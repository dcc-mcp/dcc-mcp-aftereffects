from __future__ import annotations

import errno
import os
import struct
import threading
import time
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest
from adobe.core.errors import HostScriptError

from dcc_mcp_aftereffects import operations
from dcc_mcp_aftereffects._preview_png import (
    PNG_SIGNATURE,
    PngFormatError,
    _decode_png,
    compensate_sdr_preview_png,
    validate_png,
)


def png_chunk(kind: bytes, body: bytes) -> bytes:
    checksum = zlib.crc32(kind + body) & 0xFFFFFFFF
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", checksum)


def make_png(width, height, pixels, *, bit_depth=16, color_type=6):
    channels = 4 if color_type == 6 else 3
    sample = "H" if bit_depth == 16 else "B"
    rows = []
    for row in pixels:
        raw = b"".join(struct.pack(">" + sample * channels, *pixel) for pixel in row)
        rows.append(b"\x00" + raw)
    header = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    return (
        PNG_SIGNATURE
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(b"".join(rows)))
        + png_chunk(b"IEND", b"")
    )


RGBA16 = [
    [(1311, 3277, 5243, 65535), (2949, 1311, 328, 32768)],
    [(16384, 9830, 3277, 65535), (12345, 22222, 33333, 0)],
]
PNG16 = make_png(2, 2, RGBA16)


class FakeRaw:
    def __init__(self, on_save, settings, composition_ids, item_ids):
        self.on_save = on_save
        self.settings = settings
        self.composition_ids = composition_ids
        self.item_ids = item_ids
        self.calls = []

    def eval_extend_script(self, source, *args, timeout_ms=None):
        self.calls.append(
            {"method": "evalExtendScript", "source": source, "args": args, "timeout_ms": timeout_ms}
        )
        if args[0] not in self.item_ids:
            raise HostScriptError(f"After Effects composition was not found: {args[0]}")
        if args[0] not in self.composition_ids:
            raise HostScriptError(f"After Effects item is not a composition: {args[0]}")
        if "new File(outputPath)" in source:
            self.on_save(*args, timeout_ms=timeout_ms)
            return None
        return dict(self.settings)

    @property
    def save_calls(self):
        return [
            call
            for call in self.calls
            if call["method"] == "evalExtendScript" and "new File(outputPath)" in call["source"]
        ]

    @property
    def saved_paths(self):
        return [call["args"][2] for call in self.save_calls]


def default_writer(png_bytes, threads=None):
    def write(composition_id, time_seconds, output_path, *, timeout_ms=None):
        assert timeout_ms is not None
        Path(output_path).write_bytes(png_bytes)

    return write


def make_app(
    tmp_path,
    png_bytes=PNG16,
    *,
    on_save=None,
    items=None,
    width=2,
    height=2,
    duration=2.0,
    frame_duration=1.0 / 24.0,
    bits_per_channel=32,
    working_space="Rec.709 Gamma 2.4",
    linearize_working_space=False,
):
    settings = {
        "bitsPerChannel": bits_per_channel,
        "workingSpace": working_space,
        "linearizeWorkingSpace": linearize_working_space,
        "frameDuration": frame_duration,
        "duration": duration,
        "width": width,
        "height": height,
    }
    if items is None:
        items = {
            14: SimpleNamespace(id=14, item_type="composition", width=width, height=height),
        }
    composition_ids = {
        item_id
        for item_id, item in items.items()
        if getattr(item, "item_type", None) == "composition"
    }
    raw = FakeRaw(on_save or default_writer(png_bytes), settings, composition_ids, set(items))
    app = SimpleNamespace(raw=raw)
    return app, raw


def test_raw_export_returns_original_bytes_and_budgets_time(tmp_path):
    app, raw = make_app(tmp_path)
    target = tmp_path / "frame.png"
    original_validate = operations.validate_png
    with (
        mock.patch.object(operations, "validate_png", wraps=original_validate) as validate,
        mock.patch.object(
            operations,
            "compensate_sdr_preview_png",
            side_effect=AssertionError("raw path must not process pixels"),
        ),
    ):
        result = operations.save_frame_png(
            14, 0, str(target), timeout_seconds=2.0, app_factory=lambda: app
        )

    assert result == {
        "saved": True,
        "output_path": str(target),
        "composition_id": 14,
        "frame": 0,
        "time_seconds": 0.0,
        "width": 2,
        "height": 2,
        "bytes": len(PNG16),
        "bits_per_channel": 32,
        "compensated": False,
        "highlights_clipped": None,
    }
    assert target.read_bytes() == PNG16
    assert validate.call_count == 1
    assert len(raw.calls) == 2
    assert len(raw.save_calls) == 1
    # Host calls share half of the two-second budget; waiting stops at 75% and 25% is reserved.
    assert all(call["method"] == "evalExtendScript" for call in raw.calls)
    assert all(0 < call["timeout_ms"] <= 1000 for call in raw.calls)
    settings_call = raw.calls[0]
    assert settings_call["args"] == (14,)
    assert "bitsPerChannel" in settings_call["source"]
    saved_call = raw.save_calls[0]
    assert raw.calls[1] is saved_call
    assert saved_call["args"][:2] == (14, 0.0)
    staging = Path(raw.saved_paths[0])
    assert staging != target and staging.parent == target.parent
    assert staging.name.endswith(".png")
    assert not staging.exists()
    assert list(tmp_path.iterdir()) == [target]
    assert "new File(outputPath)" in saved_call["source"]
    assert "saveFrameToPng(timeSeconds" in saved_call["source"]


def test_default_raw_mode_preserves_unsupported_color_projects_and_byte_values(tmp_path):
    app, raw = make_app(
        tmp_path,
        bits_per_channel=16,
        working_space="ACEScg",
        linearize_working_space=True,
    )
    target = tmp_path / "raw.png"
    result = operations.save_frame_png(14, 1, str(target), app_factory=lambda: app)
    assert result["compensated"] is False
    assert result["bits_per_channel"] == 16
    assert target.read_bytes() == PNG16
    assert len(raw.save_calls) == 1


def test_waits_for_asynchronous_chunk_growth_before_validation(tmp_path):
    app_box = {}
    threads = []

    def delayed_write(composition_id, time_seconds, output_path, *, timeout_ms=None):
        staging = Path(output_path)
        staging.write_bytes(b"")

        def finish():
            time.sleep(0.03)
            midpoint = len(PNG16) // 2
            staging.write_bytes(PNG16[:midpoint])
            time.sleep(0.03)
            staging.write_bytes(PNG16)

        thread = threading.Thread(target=finish)
        threads.append(thread)
        thread.start()

    app, _raw = make_app(tmp_path, on_save=delayed_write)
    app_box["app"] = app
    target = tmp_path / "async.png"
    result = operations.save_frame_png(
        14, 0, str(target), timeout_seconds=2.0, app_factory=lambda: app_box["app"]
    )
    for thread in threads:
        thread.join(timeout=2.0)
    assert result["saved"] is True
    assert target.read_bytes() == PNG16


def test_timeout_on_partial_file_leaves_no_target_or_stage(tmp_path):
    def partial_only(composition_id, time_seconds, output_path, *, timeout_ms=None):
        Path(output_path).write_bytes(PNG_SIGNATURE + b"\x00" * 24)

    app, _raw = make_app(tmp_path, on_save=partial_only)
    target = tmp_path / "never.png"
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="Timed out waiting for a complete PNG"):
        operations.save_frame_png(14, 0, str(target), timeout_seconds=0.2, app_factory=lambda: app)
    assert time.monotonic() - started < 1.0
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_staging_name_stays_short_for_long_output_stems(tmp_path):
    app, raw = make_app(tmp_path)
    target = tmp_path / ("a" * 220 + ".png")
    operations.save_frame_png(14, 0, str(target), app_factory=lambda: app)
    staging_name = Path(raw.saved_paths[0]).name
    assert staging_name.startswith(".ae3.")
    assert staging_name.endswith(".tmp.png")
    assert len(staging_name) < 80
    assert target.read_bytes() == PNG16
    assert list(tmp_path.iterdir()) == [target]


def test_late_native_write_after_timeout_is_swept_by_next_export(tmp_path):
    writes = []
    threads = []

    def late_writer(composition_id, time_seconds, output_path, *, timeout_ms=None):
        staging = Path(output_path)
        writes.append(staging)
        if len(writes) == 1:
            # Simulate a native writer that outlives the timeout and creates the stage late.
            def finish_late():
                time.sleep(0.25)
                staging.write_bytes(PNG16)

            thread = threading.Thread(target=finish_late)
            threads.append(thread)
            thread.start()
        else:
            staging.write_bytes(PNG16)

    app, raw = make_app(tmp_path, on_save=late_writer)
    target = tmp_path / "frame.png"
    with pytest.raises(TimeoutError, match="Timed out waiting for a complete PNG"):
        operations.save_frame_png(14, 0, str(target), timeout_seconds=0.2, app_factory=lambda: app)

    for thread in threads:
        thread.join(timeout=1.0)
    assert writes[0].exists()
    os.utime(writes[0], (time.time() - 1.0, time.time() - 1.0))

    result = operations.save_frame_png(
        14, 0, str(target), timeout_seconds=0.2, app_factory=lambda: app
    )
    assert result["saved"] is True
    assert target.read_bytes() == PNG16
    assert not writes[0].exists()
    assert len(raw.save_calls) == 2
    assert list(tmp_path.iterdir()) == [target]


def test_locked_staging_is_swept_after_lock_release(tmp_path):
    writes = []
    handles = []
    threads = []

    def locked_writer(composition_id, time_seconds, output_path, *, timeout_ms=None):
        staging = Path(output_path)
        writes.append(staging)
        if len(writes) == 1:
            staging.write_bytes(PNG_SIGNATURE + b"\x00" * 24)
            handle = staging.open("ab")
            handles.append(handle)

            def release_later():
                # Exceeds the 0.15 s file-wait budget so the export times out with the handle open.
                time.sleep(0.25)
                handle.close()

            thread = threading.Thread(target=release_later)
            threads.append(thread)
            thread.start()
        else:
            staging.write_bytes(PNG16)

    app, _raw = make_app(tmp_path, on_save=locked_writer)
    target = tmp_path / "locked.png"
    with pytest.raises(TimeoutError, match="Timed out waiting for a complete PNG"):
        operations.save_frame_png(14, 0, str(target), timeout_seconds=0.2, app_factory=lambda: app)
    assert writes[0].exists()

    for thread in threads:
        thread.join(timeout=1.0)
    os.utime(writes[0], (time.time() - 1.0, time.time() - 1.0))
    result = operations.save_frame_png(
        14, 0, str(target), timeout_seconds=0.2, app_factory=lambda: app
    )
    assert result["saved"] is True
    assert target.read_bytes() == PNG16
    assert not writes[0].exists()
    assert list(tmp_path.iterdir()) == [target]


def test_corrupt_png_fails_after_one_validation_without_waiting_for_timeout(tmp_path):
    broken = bytearray(PNG16)
    broken[30] ^= 0xFF  # inside the IHDR CRC, while signature and trailing IEND remain intact
    app, raw = make_app(tmp_path, png_bytes=bytes(broken))
    target = tmp_path / "broken.png"
    original_validate = operations.validate_png
    started = time.monotonic()
    with mock.patch.object(operations, "validate_png", wraps=original_validate) as validate:
        with pytest.raises(PngFormatError, match="CRC"):
            operations.save_frame_png(
                14, 0, str(target), timeout_seconds=3.0, app_factory=lambda: app
            )
    assert validate.call_count == 1
    assert time.monotonic() - started < 1.0
    assert len(raw.save_calls) == 1
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_competing_target_created_while_waiting_is_preserved(tmp_path):
    target = tmp_path / "race.png"
    sentinel = b"another process owns this path"
    threads = []

    def competing_writer(composition_id, time_seconds, output_path, *, timeout_ms=None):
        staging = Path(output_path)
        midpoint = len(PNG16) // 2
        staging.write_bytes(PNG16[:midpoint])

        def finish():
            time.sleep(0.04)
            target.write_bytes(sentinel)
            with staging.open("ab") as handle:
                handle.write(PNG16[midpoint:])

        thread = threading.Thread(target=finish)
        threads.append(thread)
        thread.start()

    app, raw = make_app(tmp_path, on_save=competing_writer)
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        operations.save_frame_png(14, 0, str(target), timeout_seconds=2.0, app_factory=lambda: app)
    for thread in threads:
        thread.join(timeout=2.0)
    assert target.read_bytes() == sentinel
    assert len(raw.save_calls) == 1
    assert [entry.name for entry in tmp_path.iterdir()] == ["race.png"]


def test_existing_target_is_rejected_before_any_host_call(tmp_path):
    target = tmp_path / "already.png"
    target.write_bytes(b"keep me")
    app, raw = make_app(tmp_path)
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        operations.save_frame_png(14, 0, str(target), app_factory=lambda: app)
    assert raw.calls == []
    assert target.read_bytes() == b"keep me"


def test_exact_composition_id_without_index_or_name_fallback(tmp_path):
    items = {
        77: SimpleNamespace(id=77, item_type="composition", width=2, height=2),
        2: SimpleNamespace(id=2, item_type="composition", width=2, height=2),
        15: SimpleNamespace(id=15, item_type="footage", width=2, height=2),
    }
    app, raw = make_app(tmp_path, items=items)
    target = tmp_path / "exact.png"
    result = operations.save_frame_png(2, 0, str(target), app_factory=lambda: app)
    assert result["composition_id"] == 2
    assert raw.save_calls[0]["args"][0] == 2

    before_saves = len(raw.save_calls)
    before_calls = len(raw.calls)
    for invalid_id, error in (
        ("2", ValueError),
        ("Main", ValueError),
        (99, HostScriptError),
        (15, HostScriptError),
    ):
        destination = tmp_path / f"missing-{invalid_id}.png"
        with pytest.raises(error):
            operations.save_frame_png(invalid_id, 0, str(destination), app_factory=lambda: app)
        assert len(raw.save_calls) == before_saves
        assert not destination.exists()
    # Only the two numeric invalid IDs reach the fixed settings script; neither requests a save.
    assert len(raw.calls) - before_calls == 2


def test_frame_conversion_and_range_validation(tmp_path):
    app, raw = make_app(tmp_path)
    target = tmp_path / "one-second.png"
    result = operations.save_frame_png(14, 24, str(target), app_factory=lambda: app)
    assert result["frame"] == 24
    assert result["time_seconds"] == pytest.approx(1.0)
    assert raw.save_calls[0]["args"][1] == pytest.approx(1.0)

    before = len(raw.calls)
    with pytest.raises(ValueError, match="outside the composition duration"):
        operations.save_frame_png(14, 48, str(tmp_path / "past-end.png"), app_factory=lambda: app)
    assert len(raw.calls) == before + 1  # settings read only; no save request
    assert len(raw.save_calls) == 1
    assert not (tmp_path / "past-end.png").exists()
    for bad_frame in (True, -1, 1.5, "0"):
        with pytest.raises(ValueError, match="non-negative integer"):
            operations.save_frame_png(
                14, bad_frame, str(tmp_path / "bad.png"), app_factory=lambda: app
            )


@pytest.mark.parametrize(
    "bad_id, bad_frame, timeout",
    [
        (True, 0, 1.0),
        (0, 0, 1.0),
        ("14", 0, 1.0),
        (14, True, 1.0),
        (14, -1, 1.0),
        (14, 0, 0),
        (14, 0, -1.0),
        (14, 0, float("nan")),
        (14, 0, float("inf")),
        (14, 0, 121.0),
        (14, 0, True),
        (14, 0, "30"),
    ],
)
def test_argument_validation_precedes_host_calls(tmp_path, bad_id, bad_frame, timeout):
    app, raw = make_app(tmp_path)
    with pytest.raises(ValueError):
        operations.save_frame_png(
            bad_id,
            bad_frame,
            str(tmp_path / "out.png"),
            timeout_seconds=timeout,
            app_factory=lambda: app,
        )
    assert raw.calls == []
    assert list(tmp_path.iterdir()) == []


def test_output_path_validation(tmp_path):
    app, raw = make_app(tmp_path)
    with pytest.raises(ValueError, match="absolute"):
        operations.save_frame_png(14, 0, "relative.png", app_factory=lambda: app)
    with pytest.raises(ValueError, match=r"\.png"):
        operations.save_frame_png(14, 0, str(tmp_path / "frame.jpg"), app_factory=lambda: app)
    with pytest.raises(FileNotFoundError, match="Output directory"):
        operations.save_frame_png(
            14, 0, str(tmp_path / "missing" / "frame.png"), app_factory=lambda: app
        )
    assert raw.calls == []


def test_fixed_script_calls_avoid_dom_undo_queue_and_project_setters(tmp_path):
    app, raw = make_app(tmp_path)
    operations.save_frame_png(14, 0, str(tmp_path / "safe.png"), app_factory=lambda: app)
    assert not hasattr(app, "render_queue") and not hasattr(app, "dom")
    assert len(raw.calls) == 2
    settings_source = raw.calls[0]["source"]
    save_source = raw.save_calls[0]["source"]
    assert "numLayers" in settings_source and "frameDuration" in settings_source
    assert (
        "new File(outputPath)" in save_source and "comp.saveFrameToPng(timeSeconds" in save_source
    )
    for source in (settings_source, save_source):
        assert not any(
            word in source
            for word in (
                "renderQueue",
                "beginUndoGroup",
                ".setValue",
                "bitsPerChannel =",
                "workingSpace =",
                "linearizeWorkingSpace =",
            )
        )


@pytest.mark.parametrize(
    "frame_duration, duration, last_frame",
    [(1.0 / 24.0, 5.0 / 24.0, 4), (0.03333333333333, 1.0, 29)],
)
def test_frame_boundary_uses_tolerant_frame_count(tmp_path, frame_duration, duration, last_frame):
    app, raw = make_app(tmp_path, frame_duration=frame_duration, duration=duration)
    last_path = tmp_path / f"frame-{last_frame}.png"
    result = operations.save_frame_png(14, last_frame, str(last_path), app_factory=lambda: app)
    assert result["composition_id"] == 14
    assert result["frame"] == last_frame
    assert result["time_seconds"] == pytest.approx(last_frame * frame_duration)
    assert result["saved"] is True and last_path.is_file()
    assert len(raw.save_calls) == 1
    saves_before = len(raw.save_calls)
    calls_before = len(raw.calls)
    rejected_path = tmp_path / f"frame-{last_frame + 1}.png"
    with pytest.raises(ValueError, match="outside the composition duration"):
        operations.save_frame_png(14, last_frame + 1, str(rejected_path), app_factory=lambda: app)
    assert len(raw.save_calls) == saves_before  # settings read only; no save request
    assert len(raw.calls) == calls_before + 1
    assert not rejected_path.exists()
    assert list(tmp_path.iterdir()) == [last_path]


def test_integer_frame_boundary_is_not_allowed_by_float_rounding(tmp_path):
    frame_duration = 1.0 / 24.0
    duration = 5 * frame_duration * (1.0 - 1e-14)
    app, raw = make_app(tmp_path, frame_duration=frame_duration, duration=duration)
    with pytest.raises(ValueError, match="outside the composition duration"):
        operations.save_frame_png(
            14, 5, str(tmp_path / "rounded-past-end.png"), app_factory=lambda: app
        )
    assert raw.save_calls == []
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows atomic rename branch")
def test_windows_rename_publish_exposes_only_the_complete_file(tmp_path, monkeypatch):
    staging = tmp_path / "staging.png"
    target = tmp_path / "published.png"
    staging.write_bytes(PNG16)
    real_rename = os.rename
    observations = []

    def observed_rename(source, destination):
        assert not Path(destination).exists()
        real_rename(source, destination)
        observations.append(Path(destination).read_bytes())

    monkeypatch.setattr(operations, "_PUBLISH_WITH_WINDOWS_RENAME", True)
    monkeypatch.setattr(operations.os, "rename", observed_rename)
    operations._publish_without_overwrite(staging, target)
    assert observations == [PNG16]
    assert validate_png(target.read_bytes()).width == 2
    assert not staging.exists()


def test_unsupported_atomic_publish_fails_without_exposing_target(tmp_path, monkeypatch):
    staging = tmp_path / "staging.png"
    target = tmp_path / "published.png"
    staging.write_bytes(PNG16)
    observed = []

    def unsupported_link(source, destination):
        observed.append(Path(destination).exists())
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    # Exercise the hard-link branch even on Windows; it must never fall back to copying.
    monkeypatch.setattr(operations, "_PUBLISH_WITH_WINDOWS_RENAME", False)
    monkeypatch.setattr(operations.os, "link", unsupported_link)
    with pytest.raises(OSError, match="Atomic PNG publish without overwriting failed") as caught:
        operations._publish_without_overwrite(staging, target)
    assert caught.value.errno == errno.EOPNOTSUPP
    assert observed == [False]
    assert not target.exists()
    assert staging.read_bytes() == PNG16


def test_publish_failure_leaves_no_target_or_staging(tmp_path, monkeypatch):
    app, _raw = make_app(tmp_path)
    target = tmp_path / "unsupported-fs.png"
    observed = []

    def unsupported_link(source, destination):
        observed.append(Path(destination).exists())
        raise OSError(errno.EOPNOTSUPP, "Operation not supported")

    monkeypatch.setattr(operations, "_PUBLISH_WITH_WINDOWS_RENAME", False)
    monkeypatch.setattr(operations.os, "link", unsupported_link)
    with pytest.raises(OSError, match="Atomic PNG publish without overwriting failed"):
        operations.save_frame_png(14, 0, str(target), app_factory=lambda: app)
    assert observed == [False]
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_hard_link_branch_rejects_existing_target_without_changes(tmp_path, monkeypatch):
    staging = tmp_path / "staging.png"
    target = tmp_path / "existing.png"
    staging.write_bytes(PNG16)
    target.write_bytes(b"another process")
    monkeypatch.setattr(operations, "_PUBLISH_WITH_WINDOWS_RENAME", False)
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        operations._publish_without_overwrite(staging, target)
    assert target.read_bytes() == b"another process"
    assert staging.read_bytes() == PNG16


def _paeth(left, up, upper_left):
    estimate = left + up - upper_left
    a, b, c = abs(estimate - left), abs(estimate - up), abs(estimate - upper_left)
    if a <= b and a <= c:
        return left
    return up if b <= c else upper_left


@pytest.mark.parametrize("filter_type", [0, 1, 2, 3, 4])
def test_decoder_unfilters_each_png_filter_type(filter_type):
    # Two 2x2 RGBA8 rows; the first row is unfiltered so every filter has usable neighbors.
    pixels = [[(10, 20, 30, 40), (250, 5, 100, 200)], [(50, 60, 70, 80), (90, 10, 220, 255)]]
    first = bytes(value for pixel in pixels[0] for value in pixel)
    second = bytes(value for pixel in pixels[1] for value in pixel)
    encoded_rows = []
    for row_index, raw in enumerate((first, second)):
        if row_index == 0 or filter_type == 0:
            encoded_rows.append(b"\x00" + raw)
            continue
        previous = first
        result = bytearray()
        for index, value in enumerate(raw):
            left = raw[index - 4] if index >= 4 else 0
            up = previous[index]
            upper_left = previous[index - 4] if index >= 4 else 0
            predictor = {
                1: left,
                2: up,
                3: (left + up) // 2,
                4: _paeth(left, up, upper_left),
            }[filter_type]
            result.append((value - predictor) & 0xFF)
        encoded_rows.append(bytes([filter_type]) + bytes(result))
    header = struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0)
    encoded = (
        PNG_SIGNATURE
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(b"".join(encoded_rows)))
        + png_chunk(b"IEND", b"")
    )
    info, decoded, _chunks = _decode_png(encoded)
    assert (info.width, info.height, info.bit_depth, info.color_type) == (2, 2, 8, 6)
    assert decoded == first + second
    assert validate_png(encoded) == info


def _rgba16_values(data):
    info, pixels, _chunks = _decode_png(data)
    assert (info.bit_depth, info.color_type) == (16, 6)
    return [struct.unpack_from(">HHHH", pixels, offset) for offset in range(0, len(pixels), 8)]


def test_explicit_sdr_preview_compensation_recovers_premultiplied_output(tmp_path):
    app, raw = make_app(tmp_path)
    target = tmp_path / "preview.png"
    with (
        mock.patch.object(
            operations,
            "validate_png",
            side_effect=AssertionError("compensation path should decode once"),
        ) as validate,
        mock.patch.object(
            operations, "compensate_sdr_preview_png", wraps=compensate_sdr_preview_png
        ) as compensate,
    ):
        result = operations.save_frame_png(
            14,
            0,
            str(target),
            compensate_sdr_preview=True,
            timeout_seconds=2.0,
            app_factory=lambda: app,
        )
    assert validate.call_count == 0
    assert compensate.call_count == 1
    assert result["compensated"] is True
    assert result["highlights_clipped"] is True
    assert result["bytes"] == len(target.read_bytes())
    assert target.read_bytes() != PNG16
    assert _rgba16_values(target.read_bytes()) == [
        (13110, 32770, 52430, 65535),  # opaque SDR: x10, no alpha division
        (58979, 26220, 6560, 32768),  # 50% alpha: x10, unpremultiply, keep alpha
        (65535, 65535, 32770, 65535),  # HDR: clip R/G to white, keep in-range B
        (0, 0, 0, 0),  # alpha zero: never divide, emit transparent black
    ]
    assert len(raw.save_calls) == 1


def test_compensation_reports_no_clipping_when_all_channels_are_in_range(tmp_path):
    in_range = make_png(2, 2, [[(6553, 6000, 5000, 65535)] * 2] * 2)
    app, _raw = make_app(tmp_path, png_bytes=in_range)
    target = tmp_path / "in-range.png"
    result = operations.save_frame_png(
        14, 0, str(target), compensate_sdr_preview=True, app_factory=lambda: app
    )
    assert result["compensated"] is True
    assert result["highlights_clipped"] is False
    values = _rgba16_values(target.read_bytes())
    assert values[0] == (65530, 60000, 50000, 65535)


@pytest.mark.parametrize(
    "bits, working_space, linearized",
    [
        (8, "Rec.709 Gamma 2.4", False),
        (16, "Rec.709 Gamma 2.4", False),
        (32, "ACEScg", False),
        (32, "", False),
        (32, "Rec.709 Gamma 2.4", True),
    ],
)
def test_compensation_rejects_unverified_configurations_before_save(
    tmp_path, bits, working_space, linearized
):
    app, raw = make_app(
        tmp_path,
        bits_per_channel=bits,
        working_space=working_space,
        linearize_working_space=linearized,
    )
    target = tmp_path / "unsupported.png"
    with pytest.raises(ValueError, match="only supports the verified 32 bpc"):
        operations.save_frame_png(
            14, 0, str(target), compensate_sdr_preview=True, app_factory=lambda: app
        )
    assert len(raw.calls) == 1 and raw.calls[0]["method"] == "evalExtendScript"
    assert raw.save_calls == []
    assert list(tmp_path.iterdir()) == []


def test_compensation_flag_must_be_a_boolean(tmp_path):
    app, raw = make_app(tmp_path)
    for invalid in (1, "yes", None):
        with pytest.raises(ValueError, match="must be a boolean"):
            operations.save_frame_png(
                14,
                0,
                str(tmp_path / "out.png"),
                compensate_sdr_preview=invalid,
                app_factory=lambda: app,
            )
    assert raw.calls == []


@pytest.mark.parametrize(
    "pixels, kwargs, message",
    [
        (
            [[(10, 20, 30, 40)] * 2] * 2,
            {"bit_depth": 8, "color_type": 6},
            "requires 16-bit RGBA",
        ),
        (
            [[(10, 20, 30)] * 2] * 2,
            {"bit_depth": 16, "color_type": 2},
            "requires 16-bit RGBA",
        ),
    ],
)
def test_compensation_rejects_png_layouts_other_than_16bit_rgba(tmp_path, pixels, kwargs, message):
    app, _raw = make_app(tmp_path, png_bytes=make_png(2, 2, pixels, **kwargs))
    target = tmp_path / "wrong-layout.png"
    with pytest.raises(PngFormatError, match=message):
        operations.save_frame_png(
            14, 0, str(target), compensate_sdr_preview=True, app_factory=lambda: app
        )
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_compensation_rejects_embedded_color_metadata(tmp_path):
    insert_at = 8 + 12 + 13  # signature + IHDR chunk + IHDR body/type/length
    with_gamma = (
        PNG16[:insert_at] + png_chunk(b"gAMA", struct.pack(">I", 45455)) + PNG16[insert_at:]
    )
    assert validate_png(with_gamma).bit_depth == 16
    app, _raw = make_app(tmp_path, png_bytes=with_gamma)
    target = tmp_path / "tagged.png"
    with pytest.raises(PngFormatError, match="color metadata: gAMA"):
        operations.save_frame_png(
            14, 0, str(target), compensate_sdr_preview=True, app_factory=lambda: app
        )
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("compensate", [False, True])
def test_png_dimensions_must_match_the_composition(tmp_path, compensate):
    app, _raw = make_app(tmp_path, width=3, height=2)
    target = tmp_path / "wrong-size.png"
    with pytest.raises(PngFormatError, match="do not match composition 3x2"):
        operations.save_frame_png(
            14, 0, str(target), compensate_sdr_preview=compensate, app_factory=lambda: app
        )
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_validate_png_rejects_trailing_bytes_and_bad_compressed_stream():
    with pytest.raises(PngFormatError, match="after PNG IEND"):
        validate_png(PNG16 + b"extra")
    compressed = zlib.compress(b"")  # a valid empty zlib stream cannot hold 2x2 RGBA16 rows
    header = struct.pack(">IIBBBBB", 2, 2, 16, 6, 0, 0, 0)
    invalid = (
        PNG_SIGNATURE
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", compressed)
        + png_chunk(b"IEND", b"")
    )
    with pytest.raises(PngFormatError, match="does not match its dimensions"):
        validate_png(invalid)


def test_compensation_rejects_invalid_png_before_touching_stage(tmp_path):
    with pytest.raises(PngFormatError):
        compensate_sdr_preview_png(b"not a png")
    with pytest.raises(PngFormatError, match="16-bit RGBA"):
        compensate_sdr_preview_png(
            make_png(2, 2, [[(1, 2, 3, 4)] * 2] * 2, bit_depth=8, color_type=6)
        )
    assert not tmp_path.exists() or list(tmp_path.iterdir()) == []


def test_processing_overrun_fails_without_publishing(tmp_path):
    app, _dom = make_app(tmp_path)
    target = tmp_path / "too-slow.png"
    original_validate = operations.validate_png

    def slow_validate(data, *, deadline=None, expected_size=None):
        assert deadline is not None
        while time.monotonic() < deadline + 0.005:
            time.sleep(
                0.001
            )  # Windows sleep may wake early; keep sleeping until truly past the budget.
        return original_validate(data, deadline=deadline, expected_size=expected_size)

    started = time.monotonic()
    with mock.patch.object(operations, "validate_png", side_effect=slow_validate):
        with pytest.raises(TimeoutError, match="time budget"):
            operations.save_frame_png(
                14, 0, str(target), timeout_seconds=0.3, app_factory=lambda: app
            )
    assert time.monotonic() - started < 1.0
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []


def test_expired_processing_deadline_stops_both_validation_modes(tmp_path):
    expired = time.monotonic() - 0.001
    with pytest.raises(TimeoutError, match="time budget"):
        validate_png(PNG16, deadline=expired)
    with pytest.raises(TimeoutError, match="time budget"):
        compensate_sdr_preview_png(PNG16, deadline=expired)
    assert list(tmp_path.iterdir()) == []


def test_decoder_rejects_more_inflated_data_than_the_declared_dimensions_without_unbounded_flush():
    width = height = 256
    expected = height * (width * 8 + 1)
    header = struct.pack(">IIBBBBB", width, height, 16, 6, 0, 0, 0)
    oversized = (
        PNG_SIGNATURE
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(b"\x00" * (expected + 100)))
        + png_chunk(b"IEND", b"")
    )
    with pytest.raises(PngFormatError, match="does not match its dimensions"):
        validate_png(oversized)


def test_decoder_rejects_huge_declared_dimensions_as_png_format_error():
    header = struct.pack(">IIBBBBB", 100000, 100000, 16, 6, 0, 0, 0)
    huge = (
        PNG_SIGNATURE
        + png_chunk(b"IHDR", header)
        + png_chunk(b"IDAT", zlib.compress(b""))
        + png_chunk(b"IEND", b"")
    )
    with pytest.raises(PngFormatError, match="too large to validate"):
        validate_png(huge)
    with pytest.raises(PngFormatError, match="do not match composition 3x2"):
        validate_png(PNG16, expected_size=(3, 2))


@pytest.mark.parametrize("missing", ["absent", "none", "host_error"])
def test_compensation_rejects_missing_or_invalid_linearize_metadata_before_save(tmp_path, missing):
    app, dom = make_app(tmp_path)
    if missing == "absent":
        dom.settings.pop("linearizeWorkingSpace")
    elif missing == "none":
        dom.settings["linearizeWorkingSpace"] = None
    else:
        dom.settings["linearizeWorkingSpace"] = {"$adobepyError": "could not read property"}
    target = tmp_path / "invalid-metadata.png"
    with pytest.raises(HostScriptError, match="invalid linearizeWorkingSpace"):
        operations.save_frame_png(
            14, 0, str(target), compensate_sdr_preview=True, app_factory=lambda: app
        )
    assert dom.save_calls == []
    assert not target.exists()
    assert list(tmp_path.iterdir()) == []
