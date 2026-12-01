"""Lossless multi-frame Video LSB steganography using OpenCV."""

from __future__ import annotations

import base64
import math
import os
import tempfile
from typing import Optional

import cv2
import numpy as np

from .crypto_layer import (
    HEADER_BITS,
    HEADER_SIZE,
    INVALID_EXTRACTION_MESSAGE,
    CapacityError,
    ExtractionError,
    derive_prng,
    normalize_key,
    pack_packet_bits,
    parse_header_bits,
    unpack_payload_bits,
)

INVALID_VIDEO_MESSAGE = (
    "Berkas video tidak valid, rusak, atau tidak dapat dibaca oleh OpenCV."
)

# Ordered by compression efficiency & lossless reliability
LOSSLESS_CODEC_CANDIDATES = ("FFV1", "HFYU", "PNG ", "RGBA")
_CACHED_LOSSLESS_CODEC: Optional[str] = None


def get_available_lossless_codec() -> str:
    """Probe and cache a verified lossless AVI codec supported by the OpenCV build."""
    global _CACHED_LOSSLESS_CODEC
    if _CACHED_LOSSLESS_CODEC is not None:
        return _CACHED_LOSSLESS_CODEC

    probe_frame = np.arange(16 * 16 * 3, dtype=np.uint8).reshape(16, 16, 3)
    with tempfile.TemporaryDirectory() as tmpdir:
        for codec in LOSSLESS_CODEC_CANDIDATES:
            test_path = os.path.join(tmpdir, f"probe_{codec.strip()}.avi")
            writer = cv2.VideoWriter(
                test_path,
                cv2.VideoWriter_fourcc(*codec),
                15.0,
                (16, 16),
            )
            if not writer.isOpened():
                writer.release()
                continue

            writer.write(probe_frame)
            writer.release()

            if not os.path.exists(test_path) or os.path.getsize(test_path) == 0:
                continue

            cap = cv2.VideoCapture(test_path)
            ret, decoded = cap.read()
            cap.release()
            if ret and decoded is not None and np.array_equal(probe_frame, decoded):
                _CACHED_LOSSLESS_CODEC = codec
                return codec

    raise RuntimeError(
        "Tidak ada codec video lossless (FFV1/HFYU/PNG) yang tersedia pada build OpenCV ini."
    )


def _frame_indices(total_slots: int, frame_idx: int, key: Optional[str]) -> np.ndarray:
    """Return deterministic slot permutation for a single video frame when key is provided."""
    if key is None:
        return np.arange(total_slots)
    frame_rng = derive_prng(f"{key}:frame:{frame_idx}")
    return frame_rng.permutation(total_slots)


def _read_video_metadata(video_path: str) -> dict[str, float | int]:
    """Read width, height, fps, and exact frame count from a video file."""
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        cap.release()
        raise ValueError(INVALID_VIDEO_MESSAGE)

    try:
        width = int(round(cap.get(cv2.CAP_PROP_FRAME_WIDTH)))
        height = int(round(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        if fps <= 0.0 or math.isnan(fps):
            fps = 15.0

        reported_frames = int(round(cap.get(cv2.CAP_PROP_FRAME_COUNT)))
        if reported_frames > 0:
            frame_count = reported_frames
        else:
            frame_count = 0
            while True:
                ret, _ = cap.read()
                if not ret:
                    break
                frame_count += 1
    finally:
        cap.release()

    if width <= 0 or height <= 0 or frame_count <= 0:
        raise ValueError(INVALID_VIDEO_MESSAGE)

    max_payload_bytes = max(0, (frame_count * height * width * 3) // 8 - HEADER_SIZE)
    return {
        "width": width,
        "height": height,
        "fps": round(fps, 2),
        "frame_count": frame_count,
        "max_payload_bytes": max_payload_bytes,
    }


def get_video_info(video_bytes: bytes) -> dict[str, float | int]:
    """Inspect uploaded video bytes inside a scoped TemporaryDirectory."""
    if not video_bytes:
        raise ValueError(INVALID_VIDEO_MESSAGE)

    with tempfile.TemporaryDirectory() as tmpdir:
        in_path = os.path.join(tmpdir, "input_video.avi")
        with open(in_path, "wb") as f:
            f.write(video_bytes)
        return _read_video_metadata(in_path)


def embed_video_lsb(
    video_bytes: bytes,
    message: str,
    key: Optional[str] = None,
    encrypt: bool = False,
) -> tuple[bytes, dict[str, float | int | str | bool]]:
    """Embed a secret message across video frame LSBs and output a lossless .avi."""
    if not video_bytes:
        raise ValueError(INVALID_VIDEO_MESSAGE)
    if not message:
        raise ValueError("Pesan rahasia tidak boleh kosong.")

    norm_key = normalize_key(key)
    packet_bits, payload_len = pack_packet_bits(
        message,
        key=norm_key,
        encrypt=encrypt,
        shuffle_positions=True,
    )
    codec = get_available_lossless_codec()

    with tempfile.TemporaryDirectory() as tmpdir:
        in_path = os.path.join(tmpdir, "cover_video.bin")
        out_path = os.path.join(tmpdir, "stego_video.avi")
        with open(in_path, "wb") as f:
            f.write(video_bytes)

        meta = _read_video_metadata(in_path)
        max_bytes = int(meta["max_payload_bytes"])
        if payload_len > max_bytes:
            raise CapacityError(
                f"Kapasitas video tidak mencukupi: ukuran payload {payload_len} byte "
                f"melebihi batas maksimal {max_bytes} byte."
            )

        cap = cv2.VideoCapture(in_path)
        if not cap.isOpened():
            cap.release()
            raise ValueError(INVALID_VIDEO_MESSAGE)

        width = int(meta["width"])
        height = int(meta["height"])
        fps = float(meta["fps"])
        writer = cv2.VideoWriter(
            out_path,
            cv2.VideoWriter_fourcc(*codec),
            fps,
            (width, height),
        )
        if not writer.isOpened():
            cap.release()
            writer.release()
            raise RuntimeError(f"Gagal membuka VideoWriter dengan codec lossless {codec}.")

        bit_cursor = 0
        total_bits = int(packet_bits.size)
        modified_frames = 0
        actual_frames = 0
        mse_sum = 0.0

        try:
            frame_idx = 0
            while True:
                ret, frame = cap.read()
                if not ret or frame is None:
                    break
                actual_frames += 1

                if bit_cursor < total_bits:
                    flat = frame.reshape(-1)
                    frame_slots = flat.size
                    take = min(frame_slots, total_bits - bit_cursor)
                    chunk_bits = packet_bits[bit_cursor : bit_cursor + take]

                    orig_copy = frame.astype(np.float64)
                    perm = _frame_indices(frame_slots, frame_idx, norm_key)[:take]
                    flat[perm] = (flat[perm] & np.uint8(0xFE)) | chunk_bits

                    frame_mse = float(np.mean((orig_copy - frame.astype(np.float64)) ** 2))
                    mse_sum += frame_mse
                    modified_frames += 1
                    bit_cursor += take

                writer.write(frame)
                frame_idx += 1
        finally:
            cap.release()
            writer.release()

        if bit_cursor < total_bits:
            raise CapacityError(
                "Jumlah frame yang berhasil dibaca tidak mencukupi untuk menampung payload."
            )

        with open(out_path, "rb") as f:
            stego_avi_bytes = f.read()

    avg_mse = (mse_sum / modified_frames) if modified_frames > 0 else 0.0
    if avg_mse == 0.0:
        psnr_val: float | str = "Infinity"
    else:
        psnr_val = round(float(10.0 * math.log10((255.0 ** 2) / avg_mse)), 2)

    result_meta: dict[str, float | int | str | bool] = {
        "width": width,
        "height": height,
        "fps": fps,
        "frame_count": actual_frames,
        "max_payload_bytes": max_bytes,
        "modified_frames": modified_frames,
        "codec_used": codec.strip(),
        "mse": round(avg_mse, 6),
        "psnr": psnr_val,
        "payload_bytes": payload_len,
        "plaintext_bytes": len(message.encode("utf-8")),
        "encrypted": encrypt,
        "key_shuffled": norm_key is not None,
    }
    return stego_avi_bytes, result_meta


def extract_video_lsb(
    video_bytes: bytes, key: Optional[str] = None
) -> tuple[str, dict[str, float | int]]:
    """Extract and verify a hidden message from a lossless stego video."""
    if not video_bytes:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    norm_key = normalize_key(key)
    expected_shuffled = norm_key is not None

    with tempfile.TemporaryDirectory() as tmpdir:
        in_path = os.path.join(tmpdir, "stego_input.avi")
        with open(in_path, "wb") as f:
            f.write(video_bytes)

        try:
            meta = _read_video_metadata(in_path)
        except ValueError as exc:
            raise ExtractionError(INVALID_EXTRACTION_MESSAGE) from exc

        max_bytes = int(meta["max_payload_bytes"])
        cap = cv2.VideoCapture(in_path)
        if not cap.isOpened():
            cap.release()
            raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

        collected_bits: list[np.ndarray] = []
        collected_count = 0
        total_needed: Optional[int] = None
        flags = 0
        payload_len = 0
        expected_crc = 0

        try:
            frame_idx = 0
            while True:
                ret, frame = cap.read()
                if not ret or frame is None:
                    break

                flat = frame.reshape(-1)
                perm = _frame_indices(flat.size, frame_idx, norm_key)
                frame_bits = flat[perm] & np.uint8(1)
                collected_bits.append(frame_bits)
                collected_count += frame_bits.size

                if total_needed is None and collected_count >= HEADER_BITS:
                    all_so_far = np.concatenate(collected_bits)
                    flags, payload_len, expected_crc = parse_header_bits(
                        all_so_far[:HEADER_BITS],
                        expected_shuffled=expected_shuffled,
                        max_payload_bytes=max_bytes,
                    )
                    total_needed = HEADER_BITS + payload_len * 8

                if total_needed is not None and collected_count >= total_needed:
                    break
                frame_idx += 1
        finally:
            cap.release()

    if total_needed is None or collected_count < total_needed:
        raise ExtractionError(INVALID_EXTRACTION_MESSAGE)

    full_bits = np.concatenate(collected_bits)
    payload_bits = full_bits[HEADER_BITS:total_needed]
    message = unpack_payload_bits(payload_bits, flags, expected_crc, key=norm_key)
    return message, meta


def generate_sample_video(
    duration_sec: float = 2.0,
    fps: int = 15,
    width: int = 320,
    height: int = 240,
) -> bytes:
    """Generate a clean lossless animated .avi video clip in memory for demos."""
    codec = get_available_lossless_codec()
    total_frames = max(1, int(round(duration_sec * fps)))

    y_grid, x_grid = np.mgrid[0:height, 0:width]
    base_b = ((x_grid / max(1, width - 1)) * 180 + 40).astype(np.uint8)
    base_g = ((y_grid / max(1, height - 1)) * 160 + 40).astype(np.uint8)

    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = os.path.join(tmpdir, "sample_video.avi")
        writer = cv2.VideoWriter(
            out_path,
            cv2.VideoWriter_fourcc(*codec),
            float(fps),
            (width, height),
        )
        if not writer.isOpened():
            writer.release()
            raise RuntimeError("Gagal membuat sample video lossless.")

        try:
            for idx in range(total_frames):
                phase = int((idx / max(1, total_frames)) * 255)
                r_chan = np.full((height, width), (60 + phase // 2) % 256, dtype=np.uint8)
                frame = np.stack([base_b, base_g, r_chan], axis=-1)

                # Smoothly moving circle + label
                cx = int(40 + ((width - 80) * idx) / max(1, total_frames - 1))
                cy = height // 2 + int(35 * math.sin(2.0 * math.pi * idx / max(1, total_frames)))
                cv2.circle(frame, (cx, cy), 22, (255, 255, 255), -1)
                cv2.putText(
                    frame,
                    f"StegoLab Frame {idx + 1}/{total_frames}",
                    (14, 28),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.55,
                    (255, 255, 255),
                    1,
                    cv2.LINE_AA,
                )
                writer.write(frame)
        finally:
            writer.release()

        with open(out_path, "rb") as f:
            return f.read()


def avi_bytes_to_data_uri(avi_bytes: bytes) -> str:
    """Encode raw AVI bytes as a base64 video/x-msvideo data URI."""
    encoded = base64.b64encode(avi_bytes).decode("ascii")
    return f"data:video/x-msvideo;base64,{encoded}"
