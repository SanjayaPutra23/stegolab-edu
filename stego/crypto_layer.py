"""Unified 13-byte STG1 binary packet framing, CRC32 verification, and optional AES-256-GCM layer."""

from __future__ import annotations

import hashlib
import os
import struct
import zlib
from typing import Optional

import numpy as np
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

MAGIC_BYTES = b"STG1"
HEADER_STRUCT = struct.Struct(">4sBII")
HEADER_SIZE = HEADER_STRUCT.size  # 13 bytes
HEADER_BITS = HEADER_SIZE * 8  # 104 bits

# Flag bitmask
FLAG_KEY_SHUFFLED = 0x01  # Bit 0: PRNG position permutation using key
FLAG_ENCRYPTED = 0x02     # Bit 1: AES-256-GCM encrypted payload
FLAG_FILE_PAYLOAD = 0x04  # Bit 2: File payload ([2B name_len][filename][raw_bytes])

# AES-256-GCM + PBKDF2 constants (16B salt + 12B nonce + 16B GCM tag = 44B overhead)
SALT_SIZE = 16
NONCE_SIZE = 12
TAG_SIZE = 16
AES_OVERHEAD_BYTES = SALT_SIZE + NONCE_SIZE + TAG_SIZE  # 44 bytes
PBKDF2_ITERATIONS = 100_000

INVALID_EXTRACTION_MESSAGE = (
    "Kunci salah, data rusak, atau media tidak mengandung pesan rahasia yang valid."
)


class StegoError(Exception):
    """Base exception for steganography operations."""


class CapacityError(StegoError):
    """Raised when the payload exceeds cover capacity."""


class ExtractionError(StegoError):
    """Raised when extraction fails due to wrong key, tampering, or invalid media."""


def normalize_key(key: Optional[str]) -> Optional[str]:
    """Return None if key is empty/unset, otherwise return the key verbatim."""
    if key is None or key == "":
        return None
    return key


def derive_prng(key: str) -> np.random.Generator:
    """Derive a deterministic NumPy PRNG from a UTF-8 key via SHA-256."""
    seed = hashlib.sha256(key.encode("utf-8")).digest()
    return np.random.default_rng(np.frombuffer(seed, dtype=np.uint32))


def get_position_permutation(total_slots: int, key: Optional[str]) -> Optional[np.ndarray]:
    """Return a deterministic slot permutation when key is supplied, else None."""
    norm_key = normalize_key(key)
    if norm_key is None:
        return None
    return derive_prng(norm_key).permutation(total_slots)


def _derive_aes_key(key: str, salt: bytes) -> bytes:
    """Derive a 256-bit AES key using PBKDF2-HMAC-SHA256."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return kdf.derive(key.encode("utf-8"))


def encrypt_payload(plaintext_bytes: bytes, key: str) -> bytes:
    """Encrypt plaintext bytes with AES-256-GCM -> salt(16B) + nonce(12B) + ciphertext_with_tag."""
    salt = os.urandom(SALT_SIZE)
    nonce = os.urandom(NONCE_SIZE)
    aes_key = _derive_aes_key(key, salt)
    ct_with_tag = AESGCM(aes_key).encrypt(nonce, plaintext_bytes, None)
    return salt + nonce + ct_with_tag


def decrypt_payload(encrypted_bytes: bytes, key: str) -> bytes:
    """Decrypt salt(16B) + nonce(12B) + ciphertext_with_tag using AES-256-GCM."""
    if len(encrypted_bytes) < AES_OVERHEAD_BYTES:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    salt = encrypted_bytes[:SALT_SIZE]
    nonce = encrypted_bytes[SALT_SIZE : SALT_SIZE + NONCE_SIZE]
    ct_with_tag = encrypted_bytes[SALT_SIZE + NONCE_SIZE :]

    aes_key = _derive_aes_key(key, salt)
    try:
        return AESGCM(aes_key).decrypt(nonce, ct_with_tag, None)
    except InvalidTag as exc:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE) from exc


def bytes_to_bits(data: bytes) -> np.ndarray:
    """Convert raw bytes into a 1-D uint8 array of big-endian bits (0 or 1)."""
    if not data:
        return np.empty(0, dtype=np.uint8)
    return np.unpackbits(np.frombuffer(data, dtype=np.uint8), bitorder="big")


def bits_to_bytes(bits: np.ndarray) -> bytes:
    """Convert a 1-D array of big-endian bits into raw bytes."""
    if bits.size == 0:
        return b""
    return np.packbits(bits.astype(np.uint8, copy=False), bitorder="big").tobytes()


def pack_raw_packet_bits(
    raw_bytes: bytes,
    key: Optional[str] = None,
    encrypt: bool = False,
    shuffle_positions: bool = True,
    extra_flags: int = 0x00,
) -> tuple[np.ndarray, int]:
    """Pack raw bytes into a 13-byte STG1 header + payload bit array.

    Returns (packet_bits, payload_byte_length).
    """
    norm_key = normalize_key(key)
    if encrypt and norm_key is None:
        raise ValueError("Kata sandi/kunci wajib diisi jika enkripsi AES-256-GCM diaktifkan.")

    flags = extra_flags & (FLAG_KEY_SHUFFLED | FLAG_ENCRYPTED | FLAG_FILE_PAYLOAD)

    if shuffle_positions and norm_key is not None:
        flags |= FLAG_KEY_SHUFFLED

    if encrypt:
        flags |= FLAG_ENCRYPTED
        payload_bytes = encrypt_payload(raw_bytes, norm_key)  # type: ignore[arg-type]
    else:
        payload_bytes = raw_bytes

    crc = zlib.crc32(payload_bytes) & 0xFFFFFFFF
    header = HEADER_STRUCT.pack(MAGIC_BYTES, flags, len(payload_bytes), crc)
    return bytes_to_bits(header + payload_bytes), len(payload_bytes)


def pack_packet_bits(
    message: str,
    key: Optional[str] = None,
    encrypt: bool = False,
    shuffle_positions: bool = True,
) -> tuple[np.ndarray, int]:
    """Pack a UTF-8 message into a 13-byte STG1 header + payload bit array."""
    return pack_raw_packet_bits(
        message.encode("utf-8"),
        key=key,
        encrypt=encrypt,
        shuffle_positions=shuffle_positions,
    )


def parse_header_bits(
    header_bits: np.ndarray,
    expected_shuffled: bool,
    max_payload_bytes: int,
) -> tuple[int, int, int]:
    """Validate 104-bit STG1 header and return (flags, payload_length, expected_crc)."""
    if header_bits.size != HEADER_BITS:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    header_bytes = bits_to_bytes(header_bits)
    magic, flags, length, expected_crc = HEADER_STRUCT.unpack(header_bytes)

    if magic != MAGIC_BYTES:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    # Reject unknown flag bits
    if flags & ~(FLAG_KEY_SHUFFLED | FLAG_ENCRYPTED | FLAG_FILE_PAYLOAD):
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    has_shuffle_flag = bool(flags & FLAG_KEY_SHUFFLED)
    if has_shuffle_flag != expected_shuffled:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    if length > max_payload_bytes:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    return flags, length, expected_crc


def unpack_raw_payload_bits(
    payload_bits: np.ndarray,
    flags: int,
    expected_crc: int,
    key: Optional[str] = None,
) -> bytes:
    """Verify CRC32 and optionally decrypt AES-256-GCM payload into raw bytes."""
    payload_bytes = bits_to_bytes(payload_bits)
    actual_crc = zlib.crc32(payload_bytes) & 0xFFFFFFFF
    if actual_crc != expected_crc:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    if flags & FLAG_ENCRYPTED:
        norm_key = normalize_key(key)
        if norm_key is None:
            raise ExtractionError(INVALID_EXTRACTION_MESSAGE)
        return decrypt_payload(payload_bytes, norm_key)
    return payload_bytes


def unpack_payload_bits(
    payload_bits: np.ndarray,
    flags: int,
    expected_crc: int,
    key: Optional[str] = None,
) -> str:
    """Verify CRC32, optionally decrypt AES-256-GCM payload, and decode UTF-8."""
    plaintext_bytes = unpack_raw_payload_bits(payload_bits, flags, expected_crc, key=key)
    try:
        return plaintext_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE) from exc
