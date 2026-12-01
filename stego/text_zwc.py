"""Text steganography using Zero-Width Unicode characters (ZWC)."""

from __future__ import annotations

import re
from typing import Optional

import numpy as np

from .crypto_layer import (
    HEADER_BITS,
    INVALID_EXTRACTION_MESSAGE,
    ExtractionError,
    pack_packet_bits,
    parse_header_bits,
    unpack_payload_bits,
)

ZWC_ZERO = "\u200B"  # ZERO WIDTH SPACE -> bit 0
ZWC_ONE = "\u200C"   # ZERO WIDTH NON-JOINER -> bit 1
ZWC_BOUND = "\u200D"  # ZERO WIDTH JOINER -> start/end frame marker

_ZWC_BLOCK_RE = re.compile(r"\u200D([\u200B\u200C]+)\u200D")


def embed_text_zwc(
    cover_text: str,
    secret_message: str,
    key: Optional[str] = None,
    encrypt: bool = False,
) -> str:
    """Hide a secret message (optionally AES-256-GCM encrypted) inside normal cover text."""
    if not cover_text or not cover_text.strip():
        raise ValueError("Teks cover tidak boleh kosong.")
    if not secret_message:
        raise ValueError("Pesan rahasia tidak boleh kosong.")

    # Strip any accidental ZWC markers from cover text so extraction stays unambiguous
    clean_cover = cover_text.replace(ZWC_ZERO, "").replace(ZWC_ONE, "").replace(ZWC_BOUND, "")
    if not clean_cover:
        raise ValueError("Teks cover harus mengandung karakter terlihat.")

    packet_bits, _ = pack_packet_bits(
        secret_message,
        key=key,
        encrypt=encrypt,
        shuffle_positions=False,
    )

    encoded_bits = "".join(ZWC_ONE if bit == 1 else ZWC_ZERO for bit in packet_bits)
    zwc_payload = f"{ZWC_BOUND}{encoded_bits}{ZWC_BOUND}"

    # Insert invisibly right after the first visible character
    return f"{clean_cover[0]}{zwc_payload}{clean_cover[1:]}"


def extract_text_zwc(stego_text: str, key: Optional[str] = None) -> str:
    """Extract and verify a Zero-Width Unicode hidden message from stego text."""
    if not stego_text:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    match = _ZWC_BLOCK_RE.search(stego_text)
    if not match:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    zwc_stream = match.group(1)
    if len(zwc_stream) < HEADER_BITS or (len(zwc_stream) % 8) != 0:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    bits = np.fromiter(
        (1 if ch == ZWC_ONE else 0 for ch in zwc_stream),
        dtype=np.uint8,
        count=len(zwc_stream),
    )

    max_possible_bytes = (bits.size - HEADER_BITS) // 8
    header_bits = bits[:HEADER_BITS]
    flags, payload_len, expected_crc = parse_header_bits(
        header_bits,
        expected_shuffled=False,
        max_payload_bytes=max_possible_bytes,
    )

    total_needed = HEADER_BITS + payload_len * 8
    if total_needed > bits.size:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    payload_bits = bits[HEADER_BITS:total_needed]
    return unpack_payload_bits(payload_bits, flags, expected_crc, key=key)
