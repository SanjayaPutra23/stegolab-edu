"""Comprehensive Phase 1 automated pytest suite for StegoLab Edu."""

from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from PIL import Image

from app import create_app
from stego import (
    AES_OVERHEAD_BYTES,
    HEADER_SIZE,
    INVALID_EXTRACTION_MESSAGE,
    ZWC_BOUND,
    ZWC_ONE,
    ZWC_ZERO,
    CapacityError,
    ExtractionError,
    calculate_dct_capacity,
    calculate_lsb_capacity,
    calculate_mse,
    calculate_psnr,
    compute_fidelity_metrics,
    embed_dct,
    embed_lsb,
    embed_text_zwc,
    extract_dct,
    extract_lsb,
    extract_text_zwc,
    generate_lsb_bitplane,
    simulate_jpeg_attack,
)
from stego.crypto_layer import decrypt_payload, encrypt_payload


def _make_test_image(width: int = 256, height: int = 256, mode: str = "RGB") -> Image.Image:
    """Generate a deterministic gradient + texture test image."""
    rng = np.random.default_rng(2026)
    y_grid, x_grid = np.mgrid[0:height, 0:width]
    r = (120 + 55 * np.sin(x_grid / 15.0) + rng.integers(-10, 11, size=(height, width))).clip(20, 235)
    g = (128 + 50 * np.cos(y_grid / 18.0) + rng.integers(-10, 11, size=(height, width))).clip(20, 235)
    b = (130 + 40 * np.sin((x_grid + y_grid) / 22.0) + rng.integers(-10, 11, size=(height, width))).clip(20, 235)

    if mode == "RGBA":
        alpha = np.full((height, width), 180, dtype=np.uint8)
        arr = np.stack([r, g, b, alpha], axis=-1).astype(np.uint8)
        return Image.fromarray(arr, mode="RGBA")

    arr = np.stack([r, g, b], axis=-1).astype(np.uint8)
    return Image.fromarray(arr, mode="RGB")


def _to_png_stream(img: Image.Image) -> io.BytesIO:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return buf


@pytest.fixture()
def client():
    app = create_app()
    app.config["TESTING"] = True
    with app.test_client() as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# 1. Image LSB Round-Trip (Plain, Key-Shuffled, Key-Shuffled + AES-256-GCM)
# ---------------------------------------------------------------------------
def test_lsb_roundtrip_plain_keyed_and_aes_encrypted():
    cover = _make_test_image(128, 128, mode="RGBA")
    secret = "Rahasia Kriptografi ITB/Edu 🔐 2026!"

    # Plain sequential
    stego_plain = embed_lsb(cover, secret, key=None, encrypt=False)
    assert stego_plain.mode == "RGB"
    assert extract_lsb(stego_plain, key=None) == secret

    # Key-shuffled only
    stego_keyed = embed_lsb(cover, secret, key="kunci-permutasi", encrypt=False)
    assert extract_lsb(stego_keyed, key="kunci-permutasi") == secret

    # Key-shuffled + AES-256-GCM
    stego_aes = embed_lsb(cover, secret, key="kunci-aes-kuat", encrypt=True)
    assert extract_lsb(stego_aes, key="kunci-aes-kuat") == secret


# ---------------------------------------------------------------------------
# 2. Wrong Password Rejection (Key-Shuffled LSB & AES-256-GCM)
# ---------------------------------------------------------------------------
def test_wrong_password_rejected_for_lsb_and_aes():
    cover = _make_test_image(128, 128)
    secret = "Data rahasia terenkripsi"

    # Key-shuffled without AES
    stego_shuffled = embed_lsb(cover, secret, key="kunci-benar", encrypt=False)
    with pytest.raises(ExtractionError) as exc1:
        extract_lsb(stego_shuffled, key="kunci-salah")
    assert INVALID_EXTRACTION_MESSAGE in str(exc1.value)

    with pytest.raises(ExtractionError):
        extract_lsb(stego_shuffled, key=None)

    # Key-shuffled + AES-256-GCM
    stego_aes = embed_lsb(cover, secret, key="kunci-aes-benar", encrypt=True)
    with pytest.raises(ExtractionError) as exc2:
        extract_lsb(stego_aes, key="kunci-aes-salah")
    assert INVALID_EXTRACTION_MESSAGE in str(exc2.value)

    # Direct AES-256-GCM decryption with wrong password must reject InvalidTag cleanly
    ct = encrypt_payload(b"halo dunia", "pass-1")
    assert len(ct) == len(b"halo dunia") + AES_OVERHEAD_BYTES
    assert decrypt_payload(ct, "pass-1") == b"halo dunia"
    with pytest.raises(ExtractionError) as exc3:
        decrypt_payload(ct, "pass-2")
    assert INVALID_EXTRACTION_MESSAGE in str(exc3.value)

    # Encryption enabled without key must raise ValueError
    with pytest.raises(ValueError):
        embed_lsb(cover, secret, key="", encrypt=True)


# ---------------------------------------------------------------------------
# 3. Oversized Message Capacity Rejection (Core + HTTP 400)
# ---------------------------------------------------------------------------
def test_capacity_rejection_core_and_http_400(client):
    small_cover = _make_test_image(32, 32)
    lsb_cap = calculate_lsb_capacity(small_cover)
    assert lsb_cap == (32 * 32 * 3) // 8 - HEADER_SIZE

    # Exact plain capacity works
    exact_msg = "A" * lsb_cap
    stego = embed_lsb(small_cover, exact_msg)
    assert extract_lsb(stego) == exact_msg

    # AES overhead (44 bytes) makes a near-limit message exceed capacity
    near_limit = "A" * (lsb_cap - 10)
    with pytest.raises(CapacityError):
        embed_lsb(small_cover, near_limit, key="pw", encrypt=True)

    # HTTP 400 check on /api/image/embed
    resp = client.post(
        "/api/image/embed",
        data={
            "image": (_to_png_stream(small_cover), "small.png"),
            "method": "lsb",
            "message": "B" * (lsb_cap + 1),
        },
        content_type="multipart/form-data",
    )
    assert resp.status_code == 400
    assert "error" in resp.get_json()


# ---------------------------------------------------------------------------
# 4. Image LSB Fidelity Check (PSNR > 45 dB & MSE == 0 -> Infinity)
# ---------------------------------------------------------------------------
def test_lsb_fidelity_psnr_above_45db():
    cover = _make_test_image(128, 128)
    secret = "Pengujian Fidelity PSNR dan MSE pada steganografi LSB."
    stego = embed_lsb(cover, secret, key="fidelity", encrypt=True)

    mse = calculate_mse(cover, stego)
    psnr = calculate_psnr(cover, stego)
    assert mse > 0.0
    assert psnr > 45.0

    identical = compute_fidelity_metrics(cover, cover.copy())
    assert identical["mse"] == 0.0
    assert identical["psnr"] == "Infinity"

    bitplane = generate_lsb_bitplane(stego)
    assert bitplane.mode == "RGB"
    assert bitplane.size == cover.size


# ---------------------------------------------------------------------------
# 5. JPEG Compression Attack on LSB (must fail at JPEG quality 70)
# ---------------------------------------------------------------------------
def test_lsb_fails_under_jpeg_quality_70():
    cover = _make_test_image(256, 256)
    stego = embed_lsb(cover, "Uji Robustness LSB", key="lsb-key", encrypt=True)
    degraded = simulate_jpeg_attack(stego, quality=70)

    with pytest.raises(ExtractionError):
        extract_lsb(degraded, key="lsb-key")


# ---------------------------------------------------------------------------
# 6. Image DCT Round-Trip & JPEG Quality 85 Survival
# ---------------------------------------------------------------------------
def test_dct_roundtrip_and_survives_jpeg_quality_85():
    cover = _make_test_image(256, 256)
    secret = "DCT Q85 OK!"

    # Plain round-trip
    stego_plain = embed_dct(cover, secret)
    assert extract_dct(stego_plain) == secret

    # Keyed + AES-256-GCM round-trip & JPEG quality 85 survival
    stego_aes = embed_dct(cover, secret, key="dct-kunci", encrypt=True)
    assert extract_dct(stego_aes, key="dct-kunci") == secret

    degraded_85 = simulate_jpeg_attack(stego_aes, quality=85)
    assert extract_dct(degraded_85, key="dct-kunci") == secret


# ---------------------------------------------------------------------------
# 7. Text Zero-Width Round-Trip (Plain & AES-256) + Wrong Password Rejection
# ---------------------------------------------------------------------------
def test_text_zwc_roundtrip_and_wrong_password_rejection():
    cover_text = "Pengumuman praktikum Kriptografi hari Rabu."
    secret = "Kunci sesi: 9481-ALPHA"

    # Plain ZWC
    stego_plain = embed_text_zwc(cover_text, secret, encrypt=False)
    assert stego_plain.replace(ZWC_ZERO, "").replace(ZWC_ONE, "").replace(ZWC_BOUND, "") == cover_text
    assert extract_text_zwc(stego_plain) == secret

    # AES-256-GCM ZWC
    stego_aes = embed_text_zwc(cover_text, secret, key="teks-rahasia", encrypt=True)
    assert extract_text_zwc(stego_aes, key="teks-rahasia") == secret

    # Wrong password or missing password rejected cleanly
    with pytest.raises(ExtractionError) as exc_wrong:
        extract_text_zwc(stego_aes, key="salah")
    assert INVALID_EXTRACTION_MESSAGE in str(exc_wrong.value)

    with pytest.raises(ExtractionError):
        extract_text_zwc(stego_aes, key=None)

    # Normal text without hidden payload fails cleanly
    with pytest.raises(ExtractionError):
        extract_text_zwc("Teks biasa tanpa steganografi.")


# ---------------------------------------------------------------------------
# 8. Flask API Integration Tests (All Endpoints)
# ---------------------------------------------------------------------------
def test_flask_api_all_endpoints_integration(client):
    # Home page
    home = client.get("/")
    assert home.status_code == 200
    assert b"StegoLab Edu" in home.data

    cover = _make_test_image(256, 256)

    # 1) /api/image/capacity
    cap_resp = client.post(
        "/api/image/capacity",
        data={"image": (_to_png_stream(cover), "cover.png"), "method": "lsb"},
        content_type="multipart/form-data",
    )
    assert cap_resp.status_code == 200
    cap_data = cap_resp.get_json()
    assert cap_data["lsb_max_bytes"] == calculate_lsb_capacity(cover)
    assert cap_data["dct_max_bytes"] == calculate_dct_capacity(cover)
    assert cap_data["aes_overhead_bytes"] == AES_OVERHEAD_BYTES

    # 2) /api/image/embed (LSB + AES-256-GCM)
    secret_img = "Pesan rahasia Phase 1 via API + AES"
    embed_resp = client.post(
        "/api/image/embed",
        data={
            "image": (_to_png_stream(cover), "cover.png"),
            "method": "lsb",
            "message": secret_img,
            "key": "api-secret-key",
            "encrypt": "true",
        },
        content_type="multipart/form-data",
    )
    assert embed_resp.status_code == 200
    embed_data = embed_resp.get_json()
    assert embed_data["encrypted"] is True
    assert embed_data["keyed"] is True
    assert embed_data["psnr"] > 45.0
    assert embed_data["payload_bytes"] == len(secret_img.encode("utf-8")) + AES_OVERHEAD_BYTES
    assert embed_data["stego_image"].startswith("data:image/png;base64,")

    stego_png_bytes = base64.b64decode(embed_data["stego_image"].split(",", 1)[1])

    # 3) /api/image/extract (correct & wrong key)
    ext_ok = client.post(
        "/api/image/extract",
        data={
            "image": (io.BytesIO(stego_png_bytes), "stego.png"),
            "method": "lsb",
            "key": "api-secret-key",
        },
        content_type="multipart/form-data",
    )
    assert ext_ok.status_code == 200
    assert ext_ok.get_json()["message"] == secret_img

    ext_bad = client.post(
        "/api/image/extract",
        data={
            "image": (io.BytesIO(stego_png_bytes), "stego.png"),
            "method": "lsb",
            "key": "wrong-key",
        },
        content_type="multipart/form-data",
    )
    assert ext_bad.status_code == 400
    assert ext_bad.get_json()["success"] is False

    # 4) /api/attack/jpeg (LSB @ Q=70 fails; DCT @ Q=85 survives)
    atk_lsb = client.post(
        "/api/attack/jpeg",
        data={
            "image": (io.BytesIO(stego_png_bytes), "stego.png"),
            "method": "lsb",
            "quality": "70",
            "key": "api-secret-key",
        },
        content_type="multipart/form-data",
    )
    assert atk_lsb.status_code == 200
    assert atk_lsb.get_json()["survived"] is False

    dct_embed = client.post(
        "/api/image/embed",
        data={
            "image": (_to_png_stream(cover), "cover.png"),
            "method": "dct",
            "message": "DCT API",
            "key": "dct-api",
            "encrypt": "true",
        },
        content_type="multipart/form-data",
    )
    assert dct_embed.status_code == 200
    dct_png_bytes = base64.b64decode(dct_embed.get_json()["stego_image"].split(",", 1)[1])

    atk_dct = client.post(
        "/api/attack/jpeg",
        data={
            "image": (io.BytesIO(dct_png_bytes), "stego_dct.png"),
            "method": "dct",
            "quality": "85",
            "key": "dct-api",
        },
        content_type="multipart/form-data",
    )
    assert atk_dct.status_code == 200
    atk_dct_json = atk_dct.get_json()
    assert atk_dct_json["survived"] is True
    assert atk_dct_json["extracted_message"] == "DCT API"

    # 5) /api/text/embed & /api/text/extract
    txt_embed = client.post(
        "/api/text/embed",
        json={
            "cover_text": "Laporan praktikum dikirim hari ini.",
            "message": "Rahasia Teks AES",
            "key": "zwc-pw",
            "encrypt": True,
        },
    )
    assert txt_embed.status_code == 200
    stego_text = txt_embed.get_json()["stego_text"]

    txt_extract_ok = client.post(
        "/api/text/extract",
        json={"stego_text": stego_text, "key": "zwc-pw"},
    )
    assert txt_extract_ok.status_code == 200
    assert txt_extract_ok.get_json()["message"] == "Rahasia Teks AES"

    txt_extract_bad = client.post(
        "/api/text/extract",
        json={"stego_text": stego_text, "key": "wrong-zwc-pw"},
    )
    assert txt_extract_bad.status_code == 400
    assert txt_extract_bad.get_json()["success"] is False


def test_api_upload_size_and_input_validation(client):
    # > 5 MB rejected with 413
    oversized = io.BytesIO(b"\x89PNG\r\n\x1a\n" + (b"0" * (5 * 1024 * 1024 + 1024)))
    resp_413 = client.post(
        "/api/image/capacity",
        data={"image": (oversized, "huge.png")},
        content_type="multipart/form-data",
    )
    assert resp_413.status_code == 413

    # Corrupt image rejected with 400
    resp_400 = client.post(
        "/api/image/capacity",
        data={"image": (io.BytesIO(b"not-an-image"), "corrupt.png")},
        content_type="multipart/form-data",
    )
    assert resp_400.status_code == 400
