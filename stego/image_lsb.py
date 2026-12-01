"""Spatial-domain RGB Least Significant Bit (LSB) image steganography (text & files)."""

from __future__ import annotations

import base64
import mimetypes
import os
import re
import struct
from typing import Optional

import numpy as np
from PIL import Image

from .crypto_layer import (
    FLAG_ENCRYPTED,
    FLAG_FILE_PAYLOAD,
    FLAG_KEY_SHUFFLED,
    HEADER_BITS,
    HEADER_SIZE,
    INVALID_EXTRACTION_MESSAGE,
    CapacityError,
    ExtractionError,
    get_position_permutation,
    normalize_key,
    pack_packet_bits,
    pack_raw_packet_bits,
    parse_header_bits,
    unpack_payload_bits,
    unpack_raw_payload_bits,
)

MAX_FILE_PAYLOAD_BYTES = 2 * 1024 * 1024  # 2 MB limit for hidden files
_FILENAME_LEN_STRUCT = struct.Struct(">H")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]")


def sanitize_filename(filename: str) -> str:
    """Sanitize a filename to prevent path traversal and unsafe characters."""
    normalized = (filename or "").replace("\\", "/")
    base = os.path.basename(normalized).strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", base).lstrip(".")
    if not cleaned:
        cleaned = "secret_file.bin"
    # Truncate cleanly while keeping valid UTF-8 and extension if possible
    encoded = cleaned.encode("utf-8")[:255]
    return encoded.decode("utf-8", errors="ignore") or "secret_file.bin"


def calculate_lsb_capacity(image: Image.Image) -> int:
    """Return maximum payload bytes for RGB 1-bit LSB: (width * height * 3) // 8 - 13."""
    width, height = image.size
    return max(0, (width * height * 3) // 8 - HEADER_SIZE)


def _embed_packet_bits(
    rgb_image: Image.Image,
    packet_bits: np.ndarray,
    payload_len: int,
    key: Optional[str],
) -> Image.Image:
    """Write packed header + payload bits into RGB LSB channels."""
    max_bytes = calculate_lsb_capacity(rgb_image)
    if payload_len > max_bytes:
        raise CapacityError(
            f"Kapasitas tidak mencukupi: ukuran payload {payload_len} byte "
            f"melebihi batas maksimal {max_bytes} byte untuk metode Image LSB."
        )

    arr = np.array(rgb_image, dtype=np.uint8, copy=True)
    flat = arr.reshape(-1)
    perm = get_position_permutation(flat.size, key)
    indices = perm[: packet_bits.size] if perm is not None else np.arange(packet_bits.size)

    flat[indices] = (flat[indices] & np.uint8(0xFE)) | packet_bits
    return Image.fromarray(arr, mode="RGB")


def _extract_packet_bits(
    stego_image: Image.Image, key: Optional[str]
) -> tuple[np.ndarray, int, int, Optional[str]]:
    """Read and validate STG1 header + payload bits from RGB LSB channels."""
    rgb_image = stego_image.convert("RGB")
    max_bytes = calculate_lsb_capacity(rgb_image)

    flat = np.array(rgb_image, dtype=np.uint8).reshape(-1)
    total_channels = flat.size
    if total_channels < HEADER_BITS:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    norm_key = normalize_key(key)
    expected_shuffled = norm_key is not None
    perm = get_position_permutation(total_channels, norm_key)

    header_indices = perm[:HEADER_BITS] if perm is not None else np.arange(HEADER_BITS)
    header_bits = flat[header_indices] & np.uint8(1)

    flags, payload_len, expected_crc = parse_header_bits(
        header_bits,
        expected_shuffled=expected_shuffled,
        max_payload_bytes=max_bytes,
    )

    total_needed = HEADER_BITS + payload_len * 8
    if total_needed > total_channels:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    if payload_len == 0:
        payload_bits = np.empty(0, dtype=np.uint8)
    elif perm is not None:
        payload_bits = flat[perm[HEADER_BITS:total_needed]] & np.uint8(1)
    else:
        payload_bits = flat[HEADER_BITS:total_needed] & np.uint8(1)

    return payload_bits, flags, expected_crc, norm_key


def embed_lsb(
    cover_image: Image.Image,
    message: str,
    key: Optional[str] = None,
    encrypt: bool = False,
) -> Image.Image:
    """Embed a UTF-8 secret message into the LSB of an RGB cover image."""
    rgb_image = cover_image.convert("RGB")
    packet_bits, payload_len = pack_packet_bits(
        message,
        key=key,
        encrypt=encrypt,
        shuffle_positions=True,
    )
    return _embed_packet_bits(rgb_image, packet_bits, payload_len, key)


def extract_lsb(stego_image: Image.Image, key: Optional[str] = None) -> str:
    """Extract, verify CRC32, and optionally decrypt a UTF-8 message from an RGB stego image."""
    payload_bits, flags, expected_crc, norm_key = _extract_packet_bits(stego_image, key)
    if flags & FLAG_FILE_PAYLOAD:
        raise ExtractionError(
            "Gambar ini berisi berkas tersembunyi (File Payload), bukan pesan teks. "
            "Gunakan mode Ekstrak File."
        )
    return unpack_payload_bits(payload_bits, flags, expected_crc, key=norm_key)


def embed_file_lsb(
    cover_image: Image.Image,
    filename: str,
    file_bytes: bytes,
    key: Optional[str] = None,
    encrypt: bool = False,
) -> Image.Image:
    """Embed an arbitrary secret file (max 2 MB) into the LSB of an RGB cover image."""
    if not file_bytes:
        raise ValueError("Berkas rahasia yang akan disembunyikan tidak boleh kosong.")
    if len(file_bytes) > MAX_FILE_PAYLOAD_BYTES:
        raise CapacityError(
            "Ukuran berkas rahasia melebihi batas maksimal 2 MB untuk penyisipan di gambar."
        )

    safe_name = sanitize_filename(filename)
    name_bytes = safe_name.encode("utf-8")
    framed_payload = _FILENAME_LEN_STRUCT.pack(len(name_bytes)) + name_bytes + file_bytes

    rgb_image = cover_image.convert("RGB")
    packet_bits, payload_len = pack_raw_packet_bits(
        framed_payload,
        key=key,
        encrypt=encrypt,
        shuffle_positions=True,
        extra_flags=FLAG_FILE_PAYLOAD,
    )
    return _embed_packet_bits(rgb_image, packet_bits, payload_len, key)


def extract_file_lsb(
    stego_image: Image.Image, key: Optional[str] = None
) -> dict[str, str | int | bool | bytes]:
    """Extract, verify CRC32, and optionally decrypt a hidden file from an RGB stego image."""
    payload_bits, flags, expected_crc, norm_key = _extract_packet_bits(stego_image, key)
    if not (flags & FLAG_FILE_PAYLOAD):
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    raw_payload = unpack_raw_payload_bits(payload_bits, flags, expected_crc, key=norm_key)
    if len(raw_payload) < _FILENAME_LEN_STRUCT.size:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    (name_len,) = _FILENAME_LEN_STRUCT.unpack(raw_payload[: _FILENAME_LEN_STRUCT.size])
    name_end = _FILENAME_LEN_STRUCT.size + name_len
    if name_len == 0 or name_end > len(raw_payload):
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    try:
        decoded_name = raw_payload[_FILENAME_LEN_STRUCT.size : name_end].decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE) from exc

    safe_name = sanitize_filename(decoded_name)
    file_bytes = raw_payload[name_end:]
    mime_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"

    return {
        "filename": safe_name,
        "file_bytes": file_bytes,
        "file_size": len(file_bytes),
        "file_base64": base64.b64encode(file_bytes).decode("ascii"),
        "mime_type": mime_type,
        "encrypted": bool(flags & FLAG_ENCRYPTED),
        "key_shuffled": bool(flags & FLAG_KEY_SHUFFLED),
    }
