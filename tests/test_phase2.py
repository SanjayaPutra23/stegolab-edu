"""Comprehensive Phase 2 automated pytest suite (Audio WAV & Video Frame LSB)."""

from __future__ import annotations

import base64
import io
import os
import tempfile
import wave

import cv2
import numpy as np
import pytest

from app import create_app
from stego import (
    AES_OVERHEAD_BYTES,
    HEADER_SIZE,
    INVALID_EXTRACTION_MESSAGE,
    CapacityError,
    ExtractionError,
    embed_audio_lsb,
    embed_video_lsb,
    extract_audio_lsb,
    extract_video_lsb,
    generate_sample_video,
    generate_sample_wav,
    get_available_lossless_codec,
    get_video_info,
    get_wav_info,
)


@pytest.fixture()
def client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# 1. Audio WAV LSB Round-Trip (Plain, Key-Shuffled, Key-Shuffled + AES-256-GCM)
# ---------------------------------------------------------------------------
def test_audio_wav_roundtrip_plain_keyed_and_aes():
    sample_wav = generate_sample_wav(duration_sec=1.0, sample_rate=22050)
    secret = "Rahasia Audio PCM 16-bit 🎧 2026!"

    # Plain sequential
    stego_plain, meta_plain = embed_audio_lsb(sample_wav, secret, key=None, encrypt=False)
    msg_plain, _ = extract_audio_lsb(stego_plain, key=None)
    assert msg_plain == secret
    assert meta_plain["encrypted"] is False
    assert meta_plain["key_shuffled"] is False

    # Key-shuffled only
    stego_keyed, meta_keyed = embed_audio_lsb(sample_wav, secret, key="audio-key", encrypt=False)
    msg_keyed, _ = extract_audio_lsb(stego_keyed, key="audio-key")
    assert msg_keyed == secret
    assert meta_keyed["key_shuffled"] is True

    # Key-shuffled + AES-256-GCM
    stego_aes, meta_aes = embed_audio_lsb(sample_wav, secret, key="audio-aes-key", encrypt=True)
    msg_aes, _ = extract_audio_lsb(stego_aes, key="audio-aes-key")
    assert msg_aes == secret
    assert meta_aes["encrypted"] is True
    assert meta_aes["payload_bytes"] == len(secret.encode("utf-8")) + AES_OVERHEAD_BYTES


# ---------------------------------------------------------------------------
# 2. Audio Wrong Password, Invalid Format & Oversized Capacity Rejection
# ---------------------------------------------------------------------------
def test_audio_wrong_password_invalid_format_and_capacity():
    sample_wav = generate_sample_wav(duration_sec=0.5, sample_rate=8000)
    info = get_wav_info(sample_wav)
    assert info["max_payload_bytes"] == (4000 // 8) - HEADER_SIZE

    stego_aes, _ = embed_audio_lsb(sample_wav, "Pesan Audio Rahasia", key="benar", encrypt=True)
    with pytest.raises(ExtractionError) as exc:
        extract_audio_lsb(stego_aes, key="salah")
    assert INVALID_EXTRACTION_MESSAGE in str(exc.value)

    with pytest.raises(ExtractionError):
        extract_audio_lsb(stego_aes, key=None)

    # Oversized payload rejected
    with pytest.raises(CapacityError):
        embed_audio_lsb(sample_wav, "X" * (int(info["max_payload_bytes"]) + 1))

    # Reject 8-bit WAV (sampwidth == 1)
    buf_8bit = io.BytesIO()
    with wave.open(buf_8bit, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(1)
        wf.setframerate(8000)
        wf.writeframes(b"\x80" * 1000)
    with pytest.raises(ValueError):
        get_wav_info(buf_8bit.getvalue())

    # Reject non-WAV bytes (e.g., MP3 header)
    with pytest.raises(ValueError):
        get_wav_info(b"ID3\x03\x00not-a-wav-file")


# ---------------------------------------------------------------------------
# 3. Audio Fidelity Check (SNR > 55 dB on generated sample WAV)
# ---------------------------------------------------------------------------
def test_audio_fidelity_snr_above_55db():
    sample_wav = generate_sample_wav(duration_sec=3.0, sample_rate=22050)
    _, meta = embed_audio_lsb(
        sample_wav,
        "Uji kualitas SNR audio pada StegoLab Edu Fase 2.",
        key="snr-key",
        encrypt=True,
    )
    assert isinstance(meta["snr_db"], float)
    assert meta["snr_db"] > 55.0
    assert 0.0 < float(meta["mse"]) <= 1.0


# ---------------------------------------------------------------------------
# 4. Video Lossless LSB Round-Trip (cv2.VideoCapture verification + Multi-frame)
# ---------------------------------------------------------------------------
def test_video_lossless_roundtrip_plain_keyed_aes_and_multiframe():
    codec = get_available_lossless_codec()
    assert codec in ("FFV1", "HFYU", "PNG ", "RGBA")

    sample_avi = generate_sample_video(duration_sec=1.0, fps=10, width=160, height=120)
    info = get_video_info(sample_avi)
    assert info["width"] == 160
    assert info["height"] == 120
    assert info["frame_count"] == 10

    # Plain sequential (single frame)
    stego_plain, meta_plain = embed_video_lsb(sample_avi, "Video Plain", encrypt=False)
    msg_plain, _ = extract_video_lsb(stego_plain)
    assert msg_plain == "Video Plain"
    assert meta_plain["modified_frames"] == 1

    # Key-shuffled only
    stego_keyed, _ = embed_video_lsb(sample_avi, "Video Keyed", key="vid-key", encrypt=False)
    msg_keyed, _ = extract_video_lsb(stego_keyed, key="vid-key")
    assert msg_keyed == "Video Keyed"

    # Multi-frame spanning payload + AES-256-GCM (each 160x120 frame holds 7,200 bytes)
    long_secret = "MULTIFRAME_" * 900  # ~9,900 bytes -> spans 2 frames
    stego_aes, meta_aes = embed_video_lsb(sample_avi, long_secret, key="vid-aes-key", encrypt=True)
    assert int(meta_aes["modified_frames"]) >= 2

    # Explicitly read back via cv2.VideoCapture to confirm lossless AVI container integrity
    with tempfile.TemporaryDirectory() as tmpdir:
        avi_path = os.path.join(tmpdir, "verify_stego.avi")
        with open(avi_path, "wb") as f:
            f.write(stego_aes)
        cap = cv2.VideoCapture(avi_path)
        assert cap.isOpened()
        ret, first_frame = cap.read()
        cap.release()
        assert ret and first_frame is not None
        assert first_frame.shape == (120, 160, 3)

    recovered, _ = extract_video_lsb(stego_aes, key="vid-aes-key")
    assert recovered == long_secret


# ---------------------------------------------------------------------------
# 5. Video Wrong Password & Oversized Capacity Rejection
# ---------------------------------------------------------------------------
def test_video_wrong_password_and_capacity_rejection():
    tiny_avi = generate_sample_video(duration_sec=0.2, fps=10, width=64, height=64)
    info = get_video_info(tiny_avi)
    max_bytes = int(info["max_payload_bytes"])

    stego, _ = embed_video_lsb(tiny_avi, "Rahasia Video", key="benar", encrypt=True)
    with pytest.raises(ExtractionError) as exc:
        extract_video_lsb(stego, key="salah")
    assert INVALID_EXTRACTION_MESSAGE in str(exc.value)

    with pytest.raises(ExtractionError):
        extract_video_lsb(stego, key=None)

    with pytest.raises(CapacityError):
        embed_video_lsb(tiny_avi, "Z" * (max_bytes + 1))


# ---------------------------------------------------------------------------
# 6. Video Fidelity Check (PSNR > 45 dB on modified frames)
# ---------------------------------------------------------------------------
def test_video_fidelity_psnr_above_45db():
    sample_avi = generate_sample_video(duration_sec=1.0, fps=10, width=160, height=120)
    _, meta = embed_video_lsb(
        sample_avi,
        "Pengujian PSNR video frame LSB.",
        key="vid-psnr",
        encrypt=True,
    )
    assert isinstance(meta["psnr"], float)
    assert meta["psnr"] > 45.0


# ---------------------------------------------------------------------------
# 7. Flask API Integration Tests for Audio & Video Endpoints
# ---------------------------------------------------------------------------
def test_flask_api_audio_endpoints(client):
    # GET /api/audio/sample
    sample_resp = client.get("/api/audio/sample")
    assert sample_resp.status_code == 200
    assert sample_resp.mimetype == "audio/wav"
    sample_wav = sample_resp.data

    # POST /api/audio/capacity
    cap_resp = client.post(
        "/api/audio/capacity",
        data={"audio": (io.BytesIO(sample_wav), "sample.wav")},
        content_type="multipart/form-data",
    )
    assert cap_resp.status_code == 200
    cap_json = cap_resp.get_json()
    assert cap_json["sample_rate"] == 22050
    assert cap_json["channels"] == 1
    assert cap_json["max_payload_bytes"] > 5000

    # POST /api/audio/embed (AES-256-GCM)
    embed_resp = client.post(
        "/api/audio/embed",
        data={
            "audio": (io.BytesIO(sample_wav), "sample.wav"),
            "message": "Pesan Audio API + AES",
            "key": "audio-api-key",
            "encrypt": "true",
        },
        content_type="multipart/form-data",
    )
    assert embed_resp.status_code == 200
    embed_json = embed_resp.get_json()
    assert embed_json["stego_audio"].startswith("data:audio/wav;base64,")
    assert embed_json["snr_db"] > 55.0
    assert embed_json["encrypted"] is True

    stego_wav = base64.b64decode(embed_json["stego_audio"].split(",", 1)[1])

    # POST /api/audio/extract (OK + wrong key)
    ext_ok = client.post(
        "/api/audio/extract",
        data={"audio": (io.BytesIO(stego_wav), "stego.wav"), "key": "audio-api-key"},
        content_type="multipart/form-data",
    )
    assert ext_ok.status_code == 200
    assert ext_ok.get_json()["message"] == "Pesan Audio API + AES"

    ext_bad = client.post(
        "/api/audio/extract",
        data={"audio": (io.BytesIO(stego_wav), "stego.wav"), "key": "salah"},
        content_type="multipart/form-data",
    )
    assert ext_bad.status_code == 400
    assert ext_bad.get_json()["success"] is False

    # Reject invalid audio upload (MP3 fake)
    bad_audio = client.post(
        "/api/audio/capacity",
        data={"audio": (io.BytesIO(b"ID3fake-mp3"), "song.mp3")},
        content_type="multipart/form-data",
    )
    assert bad_audio.status_code == 400


def test_flask_api_video_endpoints(client):
    # GET /api/video/sample
    sample_resp = client.get("/api/video/sample")
    assert sample_resp.status_code == 200
    assert sample_resp.mimetype == "video/x-msvideo"
    sample_avi = sample_resp.data

    # POST /api/video/capacity
    cap_resp = client.post(
        "/api/video/capacity",
        data={"video": (io.BytesIO(sample_avi), "sample.avi")},
        content_type="multipart/form-data",
    )
    assert cap_resp.status_code == 200
    cap_json = cap_resp.get_json()
    assert cap_json["width"] == 320
    assert cap_json["height"] == 240
    assert cap_json["frame_count"] == 30

    # POST /api/video/embed (AES-256-GCM)
    embed_resp = client.post(
        "/api/video/embed",
        data={
            "video": (io.BytesIO(sample_avi), "sample.avi"),
            "message": "Pesan Video Lossless API + AES",
            "key": "video-api-key",
            "encrypt": "true",
        },
        content_type="multipart/form-data",
    )
    assert embed_resp.status_code == 200
    embed_json = embed_resp.get_json()
    assert embed_json["stego_video"].startswith("data:video/x-msvideo;base64,")
    assert embed_json["psnr"] > 45.0
    assert embed_json["modified_frames"] >= 1
    assert embed_json["codec_used"] in ("FFV1", "HFYU", "PNG", "RGBA")

    stego_avi = base64.b64decode(embed_json["stego_video"].split(",", 1)[1])

    # POST /api/video/extract (OK + wrong key)
    ext_ok = client.post(
        "/api/video/extract",
        data={"video": (io.BytesIO(stego_avi), "stego.avi"), "key": "video-api-key"},
        content_type="multipart/form-data",
    )
    assert ext_ok.status_code == 200
    assert ext_ok.get_json()["message"] == "Pesan Video Lossless API + AES"

    ext_bad = client.post(
        "/api/video/extract",
        data={"video": (io.BytesIO(stego_avi), "stego.avi"), "key": "salah"},
        content_type="multipart/form-data",
    )
    assert ext_bad.status_code == 400
    assert ext_bad.get_json()["success"] is False
