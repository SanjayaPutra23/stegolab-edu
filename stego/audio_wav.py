"""Uncompressed 16-bit PCM WAV Least Significant Bit (LSB) steganography."""

from __future__ import annotations

import base64
import io
import math
import wave
from typing import Optional

import numpy as np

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

UNSUPPORTED_WAV_MESSAGE = (
    "Format audio tidak didukung atau rusak. Gunakan berkas WAV PCM 16-bit tanpa kompresi."
)


def _read_pcm16_wav(wav_bytes: bytes) -> tuple[np.ndarray, dict[str, float | int]]:
    """Validate and decode uncompressed 16-bit PCM WAV bytes into int16 samples + metadata."""
    if not wav_bytes:
        raise ValueError(UNSUPPORTED_WAV_MESSAGE)

    buf = io.BytesIO(wav_bytes)
    try:
        with wave.open(buf, "rb") as wf:
            nchannels = wf.getnchannels()
            sampwidth = wf.getsampwidth()
            framerate = wf.getframerate()
            nframes = wf.getnframes()
            comptype = wf.getcomptype()

            if comptype != "NONE" or sampwidth != 2 or nchannels < 1 or nframes <= 0 or framerate <= 0:
                raise ValueError(UNSUPPORTED_WAV_MESSAGE)

            raw_frames = wf.readframes(nframes)
    except (wave.Error, EOFError, OSError) as exc:
        raise ValueError(UNSUPPORTED_WAV_MESSAGE) from exc

    expected_bytes = nframes * nchannels * 2
    if len(raw_frames) < expected_bytes:
        raise ValueError(UNSUPPORTED_WAV_MESSAGE)

    samples = np.frombuffer(raw_frames[:expected_bytes], dtype="<i2").copy()
    total_samples = int(samples.size)
    max_payload_bytes = max(0, total_samples // 8 - HEADER_SIZE)
    duration_sec = round(float(nframes) / float(framerate), 3)

    meta: dict[str, float | int] = {
        "channels": nchannels,
        "sample_rate": framerate,
        "sample_width": sampwidth,
        "frame_count": nframes,
        "total_samples": total_samples,
        "duration_sec": duration_sec,
        "max_payload_bytes": max_payload_bytes,
    }
    return samples, meta


def _write_pcm16_wav(samples: np.ndarray, nchannels: int, framerate: int) -> bytes:
    """Encode int16 samples as an uncompressed 16-bit PCM WAV in memory."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(int(nchannels))
        wf.setsampwidth(2)
        wf.setframerate(int(framerate))
        wf.writeframes(samples.astype("<i2", copy=False).tobytes())
    return buf.getvalue()


def get_wav_info(wav_bytes: bytes) -> dict[str, float | int]:
    """Return metadata and payload capacity for a 16-bit PCM WAV file."""
    _, meta = _read_pcm16_wav(wav_bytes)
    return meta


def calculate_audio_capacity(total_samples: int) -> int:
    """Return maximum UTF-8/encrypted payload bytes for 1-bit audio LSB."""
    return max(0, total_samples // 8 - HEADER_SIZE)


def compute_audio_fidelity(
    cover_samples: np.ndarray, stego_samples: np.ndarray
) -> dict[str, float | str]:
    """Compute sample MSE and Signal-to-Noise Ratio (SNR in dB)."""
    cover_f = cover_samples.astype(np.float64)
    stego_f = stego_samples.astype(np.float64)
    diff = cover_f - stego_f

    mse = float(np.mean(diff ** 2))
    if mse == 0.0:
        return {"mse": 0.0, "snr_db": "Infinity"}

    signal_power = float(np.sum(cover_f ** 2))
    noise_power = float(np.sum(diff ** 2))
    if signal_power == 0.0:
        snr_db = 0.0
    else:
        snr_db = round(float(10.0 * math.log10(signal_power / noise_power)), 2)

    return {"mse": round(mse, 6), "snr_db": snr_db}


def embed_audio_lsb(
    wav_bytes: bytes,
    message: str,
    key: Optional[str] = None,
    encrypt: bool = False,
) -> tuple[bytes, dict[str, float | int | str | bool]]:
    """Embed a secret message into 16-bit PCM WAV LSBs and return (stego_wav_bytes, info)."""
    if not message:
        raise ValueError("Pesan rahasia tidak boleh kosong.")

    cover_samples, meta = _read_pcm16_wav(wav_bytes)
    max_bytes = int(meta["max_payload_bytes"])
    packet_bits, payload_len = pack_packet_bits(
        message,
        key=key,
        encrypt=encrypt,
        shuffle_positions=True,
    )

    if payload_len > max_bytes:
        raise CapacityError(
            f"Kapasitas audio tidak mencukupi: ukuran payload {payload_len} byte "
            f"melebihi batas maksimal {max_bytes} byte."
        )

    stego_u16 = cover_samples.view(np.uint16).copy()
    perm = get_position_permutation(stego_u16.size, key)
    indices = perm[: packet_bits.size] if perm is not None else np.arange(packet_bits.size)

    stego_u16[indices] = (stego_u16[indices] & np.uint16(0xFFFE)) | packet_bits.astype(np.uint16)
    stego_samples = stego_u16.view(np.int16)

    fidelity = compute_audio_fidelity(cover_samples, stego_samples)
    stego_wav = _write_pcm16_wav(
        stego_samples,
        nchannels=int(meta["channels"]),
        framerate=int(meta["sample_rate"]),
    )

    result_meta: dict[str, float | int | str | bool] = {
        **meta,
        "mse": fidelity["mse"],
        "snr_db": fidelity["snr_db"],
        "payload_bytes": payload_len,
        "plaintext_bytes": len(message.encode("utf-8")),
        "encrypted": encrypt,
        "key_shuffled": normalize_key(key) is not None,
    }
    return stego_wav, result_meta


def extract_audio_lsb(
    wav_bytes: bytes, key: Optional[str] = None
) -> tuple[str, dict[str, float | int]]:
    """Extract and verify a hidden message from a 16-bit PCM WAV file."""
    samples, meta = _read_pcm16_wav(wav_bytes)
    total_samples = samples.size
    if total_samples < HEADER_BITS:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    max_bytes = int(meta["max_payload_bytes"])
    norm_key = normalize_key(key)
    expected_shuffled = norm_key is not None
    perm = get_position_permutation(total_samples, norm_key)

    samples_u16 = samples.view(np.uint16)
    header_indices = perm[:HEADER_BITS] if perm is not None else np.arange(HEADER_BITS)
    header_bits = (samples_u16[header_indices] & np.uint16(1)).astype(np.uint8)

    flags, payload_len, expected_crc = parse_header_bits(
        header_bits,
        expected_shuffled=expected_shuffled,
        max_payload_bytes=max_bytes,
    )

    total_needed = HEADER_BITS + payload_len * 8
    if total_needed > total_samples:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    if payload_len == 0:
        payload_bits = np.empty(0, dtype=np.uint8)
    elif perm is not None:
        payload_bits = (samples_u16[perm[HEADER_BITS:total_needed]] & np.uint16(1)).astype(np.uint8)
    else:
        payload_bits = (samples_u16[HEADER_BITS:total_needed] & np.uint16(1)).astype(np.uint8)

    message = unpack_payload_bits(payload_bits, flags, expected_crc, key=norm_key)
    return message, meta


def generate_sample_wav(duration_sec: float = 3.0, sample_rate: int = 22050) -> bytes:
    """Generate a clean 16-bit PCM dual-tone WAV sample in memory for classroom demos."""
    num_samples = max(1, int(duration_sec * sample_rate))
    t = np.linspace(0.0, duration_sec, num_samples, endpoint=False, dtype=np.float64)

    # Pleasant C5 + E5 harmonic dual-tone with smooth 50ms fade-in/out
    signal = 0.55 * np.sin(2.0 * np.pi * 523.25 * t) + 0.45 * np.sin(2.0 * np.pi * 659.25 * t)
    fade_len = min(num_samples // 10, int(0.05 * sample_rate))
    if fade_len > 0:
        envelope = np.ones(num_samples, dtype=np.float64)
        envelope[:fade_len] = np.linspace(0.0, 1.0, fade_len)
        envelope[-fade_len:] = np.linspace(1.0, 0.0, fade_len)
        signal *= envelope

    pcm_samples = np.clip(np.rint(signal * 14000.0), -32767, 32767).astype("<i2")
    return _write_pcm16_wav(pcm_samples, nchannels=1, framerate=sample_rate)


def wav_bytes_to_data_uri(wav_bytes: bytes) -> str:
    """Encode raw WAV bytes as a base64 audio/wav data URI."""
    encoded = base64.b64encode(wav_bytes).decode("ascii")
    return f"data:audio/wav;base64,{encoded}"
