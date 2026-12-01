"""Frequency-domain 8x8 block DCT luminance steganography (educational demo)."""

from __future__ import annotations

from typing import Optional

import numpy as np
from PIL import Image
from scipy.fft import dctn, idctn

from .crypto_layer import (
    HEADER_BITS,
    HEADER_SIZE,
    INVALID_EXTRACTION_MESSAGE,
    CapacityError,
    ExtractionError,
    get_position_permutation,
    normalize_key,
    pack_packet_bits,
    parse_header_bits,
    unpack_payload_bits,
)

COEFF_POS_1 = (4, 3)
COEFF_POS_2 = (3, 4)
DEFAULT_DELTA = 36.0


def _extract_y_channel(rgb_image: Image.Image) -> np.ndarray:
    """Convert RGB Pillow image to YCbCr and extract Y luminance channel as float64."""
    ycbcr = rgb_image.convert("YCbCr")
    y_channel, _, _ = ycbcr.split()
    return np.asarray(y_channel, dtype=np.float64)


def _extract_8x8_blocks(channel: np.ndarray) -> tuple[np.ndarray, int, int]:
    """Partition top-left multiple-of-8 area into (N, 8, 8) blocks."""
    height, width = channel.shape
    bh, bw = height // 8, width // 8
    total_blocks = bh * bw
    if total_blocks == 0:
        return np.empty((0, 8, 8), dtype=np.float64), 0, 0
    cropped = channel[: bh * 8, : bw * 8]
    blocks = (
        cropped.reshape(bh, 8, bw, 8)
        .transpose(0, 2, 1, 3)
        .reshape(total_blocks, 8, 8)
        .copy()
    )
    return blocks, bh, bw


def _reassemble_8x8_blocks(
    blocks: np.ndarray,
    bh: int,
    bw: int,
    base_channel: np.ndarray,
) -> np.ndarray:
    """Reassemble modified (N, 8, 8) blocks into the full 2-D luminance channel."""
    out = base_channel.copy()
    if bh > 0 and bw > 0:
        out[: bh * 8, : bw * 8] = (
            blocks.reshape(bh, bw, 8, 8)
            .transpose(0, 2, 1, 3)
            .reshape(bh * 8, bw * 8)
        )
    return out


def calculate_dct_capacity(image: Image.Image) -> int:
    """Return maximum payload bytes for 8x8 block DCT (1 bit per 8x8 block)."""
    width, height = image.size
    total_blocks = (width // 8) * (height // 8)
    return max(0, total_blocks // 8 - HEADER_SIZE)


def embed_dct(
    cover_image: Image.Image,
    message: str,
    key: Optional[str] = None,
    encrypt: bool = False,
    delta: float = DEFAULT_DELTA,
) -> Image.Image:
    """Embed a UTF-8 message into 8x8 DCT mid-frequency coefficients of the Y channel."""
    rgb_image = cover_image.convert("RGB")
    max_bytes = calculate_dct_capacity(rgb_image)
    packet_bits, payload_len = pack_packet_bits(
        message,
        key=key,
        encrypt=encrypt,
        shuffle_positions=True,
    )

    if payload_len > max_bytes:
        raise CapacityError(
            f"Kapasitas tidak mencukupi: ukuran payload {payload_len} byte "
            f"melebihi batas maksimal {max_bytes} byte untuk metode Image DCT 8x8."
        )

    y_channel = _extract_y_channel(rgb_image)
    blocks, bh, bw = _extract_8x8_blocks(y_channel)

    perm = get_position_permutation(blocks.shape[0], key)
    indices = perm[: packet_bits.size] if perm is not None else np.arange(packet_bits.size)

    coeffs = dctn(blocks[indices], type=2, norm="ortho", axes=(-2, -1))
    r1, c1_col = COEFF_POS_1
    r2, c2_col = COEFF_POS_2

    val1 = coeffs[:, r1, c1_col]
    val2 = coeffs[:, r2, c2_col]
    avg = 0.5 * (val1 + val2)

    bit_is_one = packet_bits == 1
    need_inc = bit_is_one & ((val1 - val2) < delta)
    need_dec = (~bit_is_one) & ((val2 - val1) < delta)

    val1[need_inc] = avg[need_inc] + 0.5 * delta
    val2[need_inc] = avg[need_inc] - 0.5 * delta

    val1[need_dec] = avg[need_dec] - 0.5 * delta
    val2[need_dec] = avg[need_dec] + 0.5 * delta

    coeffs[:, r1, c1_col] = val1
    coeffs[:, r2, c2_col] = val2

    blocks[indices] = idctn(coeffs, type=2, norm="ortho", axes=(-2, -1))
    y_modified = _reassemble_8x8_blocks(blocks, bh, bw, y_channel)

    # Apply luminance delta uniformly across RGB channels for lossless chroma preservation
    dy = y_modified - y_channel
    rgb_arr = np.asarray(rgb_image, dtype=np.float64)
    stego_rgb = np.clip(np.rint(rgb_arr + dy[:, :, np.newaxis]), 0, 255).astype(np.uint8)
    return Image.fromarray(stego_rgb, mode="RGB")


def _read_bits_from_blocks(blocks: np.ndarray, indices: np.ndarray) -> np.ndarray:
    """Decode embedded bits from selected 8x8 DCT blocks."""
    if indices.size == 0:
        return np.empty(0, dtype=np.uint8)
    coeffs = dctn(blocks[indices], type=2, norm="ortho", axes=(-2, -1))
    r1, c1_col = COEFF_POS_1
    r2, c2_col = COEFF_POS_2
    return (coeffs[:, r1, c1_col] >= coeffs[:, r2, c2_col]).astype(np.uint8)


def extract_dct(stego_image: Image.Image, key: Optional[str] = None) -> str:
    """Extract, verify CRC32, and optionally decrypt a message from 8x8 DCT Y channel."""
    rgb_image = stego_image.convert("RGB")
    max_bytes = calculate_dct_capacity(rgb_image)

    y_channel = _extract_y_channel(rgb_image)
    blocks, _, _ = _extract_8x8_blocks(y_channel)
    total_blocks = blocks.shape[0]
    if total_blocks < HEADER_BITS:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    norm_key = normalize_key(key)
    expected_shuffled = norm_key is not None
    perm = get_position_permutation(total_blocks, norm_key)

    header_indices = perm[:HEADER_BITS] if perm is not None else np.arange(HEADER_BITS)
    header_bits = _read_bits_from_blocks(blocks, header_indices)

    flags, payload_len, expected_crc = parse_header_bits(
        header_bits,
        expected_shuffled=expected_shuffled,
        max_payload_bytes=max_bytes,
    )

    total_needed = HEADER_BITS + payload_len * 8
    if total_needed > total_blocks:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    payload_indices = (
        perm[HEADER_BITS:total_needed]
        if perm is not None
        else np.arange(HEADER_BITS, total_needed)
    )
    payload_bits = _read_bits_from_blocks(blocks, payload_indices)

    return unpack_payload_bits(payload_bits, flags, expected_crc, key=norm_key)
