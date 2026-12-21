"""Standard-library PNG helpers for single-frame After Effects preview exports."""

from __future__ import annotations

import struct
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_IEND_CHUNK = b"\x00\x00\x00\x00IEND\xaeB`\x82"
_MAX_INFLATED_BYTES = 512 * 1024 * 1024
_PROCESSING_CHECK_INTERVAL = 4096


class PngFormatError(ValueError):
    """The output is not a complete PNG layout supported by this tool."""


def check_deadline(deadline: float | None) -> None:
    if deadline is not None and time.monotonic() >= deadline:
        raise TimeoutError("After Effects frame export exceeded its end-to-end time budget")


@dataclass(frozen=True)
class PngInfo:
    width: int
    height: int
    bit_depth: int
    color_type: int

    @property
    def channels(self) -> int:
        return 4 if self.color_type == 6 else 3

    @property
    def bytes_per_channel(self) -> int:
        return 2 if self.bit_depth == 16 else 1

    @property
    def row_bytes(self) -> int:
        return self.width * self.channels * self.bytes_per_channel

    @property
    def format_label(self) -> str:
        return f"{self.bit_depth}-bit {'RGBA' if self.color_type == 6 else 'RGB'}"


def png_file_looks_finished(path: Path) -> bool:
    """Cheap completion probe: a non-empty PNG signature followed by IEND."""
    try:
        if path.stat().st_size < 45:
            return False
        with path.open("rb") as handle:
            if handle.read(len(PNG_SIGNATURE)) != PNG_SIGNATURE:
                return False
            handle.seek(-len(PNG_IEND_CHUNK), 2)
            return handle.read(len(PNG_IEND_CHUNK)) == PNG_IEND_CHUNK
    except OSError:
        return False


def _chunk(kind: bytes, body: bytes) -> bytes:
    checksum = zlib.crc32(kind + body) & 0xFFFFFFFF
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", checksum)


def _unfilter(info: PngInfo, filtered: bytes, *, deadline: float | None = None) -> bytes:
    row_bytes = info.row_bytes
    stride = info.channels * info.bytes_per_channel
    pixels = bytearray()
    previous = bytearray(row_bytes)
    offset = 0
    for _ in range(info.height):
        check_deadline(deadline)
        filter_type = filtered[offset]
        scanline = filtered[offset + 1 : offset + 1 + row_bytes]
        offset += 1 + row_bytes
        if filter_type == 0:
            current = bytearray(scanline)
        elif filter_type == 1:
            current = bytearray(row_bytes)
            for index in range(row_bytes):
                left = current[index - stride] if index >= stride else 0
                current[index] = (scanline[index] + left) & 0xFF
        elif filter_type == 2:
            current = bytearray(row_bytes)
            for index in range(row_bytes):
                current[index] = (scanline[index] + previous[index]) & 0xFF
        elif filter_type == 3:
            current = bytearray(row_bytes)
            for index in range(row_bytes):
                left = current[index - stride] if index >= stride else 0
                current[index] = (scanline[index] + ((left + previous[index]) // 2)) & 0xFF
        elif filter_type == 4:
            current = bytearray(row_bytes)
            for index in range(row_bytes):
                left = current[index - stride] if index >= stride else 0
                up = previous[index]
                upper_left = previous[index - stride] if index >= stride else 0
                estimate = left + up - upper_left
                distance_left = abs(estimate - left)
                distance_up = abs(estimate - up)
                distance_upper_left = abs(estimate - upper_left)
                if distance_left <= distance_up and distance_left <= distance_upper_left:
                    predictor = left
                elif distance_up <= distance_upper_left:
                    predictor = up
                else:
                    predictor = upper_left
                current[index] = (scanline[index] + predictor) & 0xFF
        else:
            raise PngFormatError(f"Unsupported PNG scanline filter: {filter_type}")
        pixels.extend(current)
        previous = current
    return bytes(pixels)


def _decode_png(
    data: bytes,
    *,
    deadline: float | None = None,
    expected_size: tuple[int, int] | None = None,
) -> tuple[PngInfo, bytes, set[bytes]]:
    """Fully validate the PNG stream and return metadata, unfiltered pixels and chunk types."""
    if not isinstance(data, (bytes, bytearray)):
        raise PngFormatError("PNG output must be bytes")
    data = bytes(data)
    check_deadline(deadline)
    if len(data) < 45 or data[: len(PNG_SIGNATURE)] != PNG_SIGNATURE:
        raise PngFormatError("Invalid or incomplete PNG signature")

    info: PngInfo | None = None
    idat_parts: list[bytes] = []
    chunk_types: set[bytes] = set()
    seen_idat = False
    idat_finished = False
    offset = len(PNG_SIGNATURE)
    ended = False
    while offset < len(data):
        if offset + 12 > len(data):
            raise PngFormatError("Truncated PNG chunk header")
        length = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4 : offset + 8]
        end = offset + 12 + length
        if length > 0x7FFFFFFF or end > len(data):
            raise PngFormatError("Truncated PNG chunk data")
        body = data[offset + 8 : offset + 8 + length]
        checksum = struct.unpack_from(">I", data, offset + 8 + length)[0]
        expected_checksum = zlib.crc32(kind + body) & 0xFFFFFFFF
        if checksum != expected_checksum:
            label = kind.decode("ascii", "replace")
            raise PngFormatError(f"PNG CRC mismatch in {label} chunk")
        if offset == len(PNG_SIGNATURE) and kind != b"IHDR":
            raise PngFormatError("PNG must start with an IHDR chunk")
        chunk_types.add(kind)
        if kind == b"IHDR":
            if info is not None or length != 13:
                raise PngFormatError("Invalid or repeated PNG IHDR chunk")
            width, height, bit_depth, color_type, compression, filter_method, interlace = (
                struct.unpack(">IIBBBBB", body)
            )
            if not (1 <= width <= 0x7FFFFFFF and 1 <= height <= 0x7FFFFFFF):
                raise PngFormatError("Invalid PNG dimensions")
            if compression != 0 or filter_method != 0 or interlace != 0:
                raise PngFormatError("Only non-interlaced standard PNG output is supported")
            if (color_type, bit_depth) not in {(2, 8), (2, 16), (6, 8), (6, 16)}:
                raise PngFormatError(
                    f"Unsupported PNG layout: color type {color_type}, bit depth {bit_depth}"
                )
            info = PngInfo(width, height, bit_depth, color_type)
            if expected_size is not None and (width, height) != tuple(expected_size):
                raise PngFormatError(
                    f"PNG dimensions {width}x{height} do not match composition "
                    f"{expected_size[0]}x{expected_size[1]}"
                )
        elif kind == b"IDAT":
            if info is None or idat_finished:
                raise PngFormatError("Invalid PNG IDAT ordering")
            seen_idat = True
            idat_parts.append(body)
        else:
            if seen_idat:
                idat_finished = True
            if kind == b"IEND":
                if length != 0 or info is None:
                    raise PngFormatError("Invalid PNG IEND chunk")
                ended = True
                offset = end
                break
            if (kind[0] & 0x20) == 0:
                raise PngFormatError(f"Unsupported critical PNG chunk: {kind!r}")
        offset = end
    if not ended or info is None or not idat_parts:
        raise PngFormatError("Incomplete PNG: missing IHDR, IDAT or IEND")
    if offset != len(data):
        raise PngFormatError("Unexpected data after PNG IEND")

    inflated_size = info.height * (info.row_bytes + 1)
    if inflated_size > _MAX_INFLATED_BYTES:
        raise PngFormatError(
            f"PNG image data is too large to validate (limit {_MAX_INFLATED_BYTES} bytes)"
        )
    check_deadline(deadline)
    try:
        decompressor = zlib.decompressobj()
        filtered = decompressor.decompress(b"".join(idat_parts), inflated_size + 1)
    except zlib.error as exc:
        raise PngFormatError(f"Invalid PNG image stream: {exc}") from exc
    if (
        len(filtered) != inflated_size
        or not decompressor.eof
        or decompressor.unused_data
        or decompressor.unconsumed_tail
    ):
        raise PngFormatError("PNG image data size does not match its dimensions")
    check_deadline(deadline)
    return info, _unfilter(info, filtered, deadline=deadline), chunk_types


def validate_png(
    data: bytes,
    *,
    deadline: float | None = None,
    expected_size: tuple[int, int] | None = None,
) -> PngInfo:
    """Validate a complete PNG once (signature, CRCs, image stream, filters and size)."""
    info, _pixels, _chunks = _decode_png(data, deadline=deadline, expected_size=expected_size)
    return info
