"""Comprehensive Phase 3 automated pytest suite (Watermarking, Steganalysis, File-in-Image, Attack Lab)."""

from __future__ import annotations

import base64
import io

import numpy as np
import pytest
from PIL import Image

from app import create_app
from stego import (
    HEADER_SIZE,
    INVALID_EXTRACTION_MESSAGE,
    CapacityError,
    ExtractionError,
    analyze_lsb_steganalysis,
    calculate_lsb_capacity,
    embed_file_lsb,
    embed_logo_watermark,
    embed_lsb,
    embed_patchwork,
    extract_file_lsb,
    extract_logo_watermark,
    generate_sample_logo,
    sanitize_filename,
    simulate_brightness_attack,
    simulate_gaussian_noise_attack,
    simulate_jpeg_attack,
    simulate_resize_attack,
    verify_patchwork,
)


def _make_natural_image(width: int = 256, height: int = 256) -> Image.Image:
    """Create a deterministic smooth-gradient + mild texture image suitable for steganalysis & watermarking."""
    rng = np.random.default_rng(777)
    y_grid, x_grid = np.mgrid[0:height, 0:width]
    r = (120 + 45 * np.sin(x_grid / 18.0) + rng.integers(-8, 9, size=(height, width))).clip(25, 230)
    g = (128 + 40 * np.cos(y_grid / 20.0) + rng.integers(-8, 9, size=(height, width))).clip(25, 230)
    b = (130 + 35 * np.sin((x_grid + y_grid) / 24.0) + rng.integers(-8, 9, size=(height, width))).clip(25, 230)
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
# 1. Patchwork Statistical Watermark
# ---------------------------------------------------------------------------
def test_patchwork_embed_verify_and_attack_survival():
    cover = _make_natural_image(256, 256)
    key = "patchwork-secret-2026"

    watermarked, info = embed_patchwork(cover, key=key, num_pairs=10_000, delta=3)
    assert info["psnr"] > 35.0
    assert info["pairs_used"] == 10_000
    assert info["patch_overlay"].startswith("data:image/png;base64,")

    # True key -> detected=True
    res_ok = verify_patchwork(watermarked, key=key, num_pairs=10_000, delta=3)
    assert res_ok["detected"] is True
    assert res_ok["score"] >= res_ok["threshold"]

    # Wrong key -> detected=False
    res_wrong = verify_patchwork(watermarked, key="wrong-key", num_pairs=10_000, delta=3)
    assert res_wrong["detected"] is False

    # Unwatermarked image -> detected=False
    res_clean = verify_patchwork(cover, key=key, num_pairs=10_000, delta=3)
    assert res_clean["detected"] is False

    # Survives uniform brightness shift (+20) and moderate JPEG (Q=85)
    brightened = simulate_brightness_attack(watermarked, shift=20)
    assert verify_patchwork(brightened, key=key)["detected"] is True

    jpeged = simulate_jpeg_attack(watermarked, quality=85)
    assert verify_patchwork(jpeged, key=key)["detected"] is True


# ---------------------------------------------------------------------------
# 2. Invisible Binary Logo Watermark (48x48)
# ---------------------------------------------------------------------------
def test_invisible_logo_watermark_roundtrip_and_mild_noise():
    cover = _make_natural_image(256, 256)
    sample_logo = generate_sample_logo()
    assert sample_logo.size == (48, 48)

    # Lossless PNG round-trip (BER == 0.0, NC == 1.0)
    wm_img, info = embed_logo_watermark(cover, logo_image=sample_logo, key="logo-key")
    assert info["psnr"] > 45.0
    assert info["logo_bits"] == 2304

    ext_exact = extract_logo_watermark(wm_img, key="logo-key", reference_logo=sample_logo)
    assert ext_exact["logo_image"].startswith("data:image/png;base64,")
    assert ext_exact["ber"] == 0.0
    assert ext_exact["nc"] == 1.0

    # Mild localized distortion (e.g., partial tampering on 15% of rows) flips some LSBs,
    # yet the extracted 48x48 logo remains clearly recognizable (NC > 0.70)
    distorted_arr = np.asarray(wm_img, dtype=np.uint8).copy()
    distorted_arr[:36, :, :] ^= 1  # flip LSB in top ~14% of rows
    distorted_img = Image.fromarray(distorted_arr, mode="RGB")
    ext_distorted = extract_logo_watermark(distorted_img, key="logo-key", reference_logo=sample_logo)
    assert ext_distorted["ber"] > 0.0
    assert ext_distorted["nc"] is not None and ext_distorted["nc"] > 0.70


# ---------------------------------------------------------------------------
# 3. Basic LSB Steganalysis (Bit-Plane & Chi-Square PoV)
# ---------------------------------------------------------------------------
def test_steganalysis_chi_square_and_bitplanes():
    # Clean natural-like image (smooth shading + subtle Gaussian texture so PoV bins aren't artificially flat)
    rng = np.random.default_rng(7)
    y_grid, x_grid = np.mgrid[0:256, 0:256]
    clean_arr = np.stack(
        [
            np.clip(128 + 60 * np.sin(x_grid / 40.0) * np.cos(y_grid / 40.0) + rng.normal(0, 4, (256, 256)), 0, 255),
            np.clip(120 + 55 * np.cos(x_grid / 35.0) + rng.normal(0, 4, (256, 256)), 0, 255),
            np.clip(140 + 50 * np.sin(y_grid / 30.0) + rng.normal(0, 4, (256, 256)), 0, 255),
        ],
        axis=-1,
    ).astype(np.uint8)
    clean_img = Image.fromarray(clean_arr, mode="RGB")

    res_clean = analyze_lsb_steganalysis(clean_img)
    assert not np.isnan(res_clean["top_p_value"])
    assert not np.isnan(res_clean["full_p_value"])
    assert res_clean["top_p_value"] < 0.30
    for plane in ("combined", "red", "green", "blue"):
        assert res_clean["bitplanes"][plane].startswith("data:image/png;base64,")

    # Heavy sequential high-entropy LSB payload saturates top 15% rows -> PoV equalization (high top_p_value)
    random_bytes = np.random.default_rng(2026).integers(0, 256, size=3650, dtype=np.uint8).tobytes()
    seq_bin_stego = embed_file_lsb(clean_img, filename="payload.bin", file_bytes=random_bytes, key=None, encrypt=False)

    res_seq_bin = analyze_lsb_steganalysis(seq_bin_stego)
    assert res_seq_bin["top_p_value"] > res_clean["top_p_value"]
    assert res_seq_bin["top_p_value"] >= 0.70
    assert "LSB Berurutan" in res_seq_bin["verdict"]

    # Heavy sequential ASCII text payload also flagged via top-row LSB ratio shift
    seq_txt_stego = embed_lsb(clean_img, "Rahasia Kriptografi " * 180, key=None, encrypt=False)
    res_seq_txt = analyze_lsb_steganalysis(seq_txt_stego)
    assert "LSB Berurutan" in res_seq_txt["verdict"]

    # Solid single-color edge case must never produce NaN
    solid = Image.new("RGB", (64, 64), color=(120, 120, 120))
    res_solid = analyze_lsb_steganalysis(solid)
    assert not np.isnan(res_solid["top_p_value"])
    assert not np.isnan(res_solid["full_p_value"])


# ---------------------------------------------------------------------------
# 4. Hide File in Image (Text, Binary, AES-256-GCM, Sanitization, Capacity)
# ---------------------------------------------------------------------------
def test_hide_file_in_image_roundtrip_sanitization_and_rejection():
    cover = _make_natural_image(256, 256)

    # Path traversal filename must be sanitized safely
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename(r"C:\secret\..\my report?.pdf") == "my_report_.pdf"

    # Text file round-trip with AES-256-GCM + key shuffle
    txt_bytes = "Laporan Kriptografi\nBaris kedua dengan UTF-8 🔐".encode("utf-8")
    stego_txt = embed_file_lsb(
        cover,
        filename="../../docs/rahasia.txt",
        file_bytes=txt_bytes,
        key="file-key",
        encrypt=True,
    )
    ext_txt = extract_file_lsb(stego_txt, key="file-key")
    assert ext_txt["filename"] == "rahasia.txt"
    assert ext_txt["file_bytes"] == txt_bytes
    assert ext_txt["file_size"] == len(txt_bytes)
    assert ext_txt["encrypted"] is True
    assert ext_txt["key_shuffled"] is True

    # Binary bytes (simulated ZIP/binary payload)
    bin_bytes = bytes(range(256)) * 4
    stego_bin = embed_file_lsb(cover, filename="archive.zip", file_bytes=bin_bytes, key="zip-pw", encrypt=True)
    ext_bin = extract_file_lsb(stego_bin, key="zip-pw")
    assert ext_bin["filename"] == "archive.zip"
    assert ext_bin["file_bytes"] == bin_bytes

    # Wrong password rejected cleanly
    with pytest.raises(ExtractionError) as exc_wrong:
        extract_file_lsb(stego_bin, key="salah")
    assert INVALID_EXTRACTION_MESSAGE in str(exc_wrong.value)

    # Oversized file rejected cleanly
    small = _make_natural_image(32, 32)
    cap = calculate_lsb_capacity(small)
    with pytest.raises(CapacityError):
        embed_file_lsb(small, filename="big.bin", file_bytes=b"A" * (cap + 10))


# ---------------------------------------------------------------------------
# 5. Expanded Attack Lab & Flask API Integration Tests (All Phase 3 Routes)
# ---------------------------------------------------------------------------
def test_flask_api_phase3_file_watermark_steganalysis_and_attack_lab(client):
    cover = _make_natural_image(256, 256)

    # A) /api/file/embed & /api/file/extract
    secret_bytes = b"PDF-like secret content 12345"
    f_embed = client.post(
        "/api/file/embed",
        data={
            "image": (_to_png_stream(cover), "cover.png"),
            "file": (io.BytesIO(secret_bytes), "../notes.txt"),
            "key": "f-key",
            "encrypt": "true",
        },
        content_type="multipart/form-data",
    )
    assert f_embed.status_code == 200
    f_embed_json = f_embed.get_json()
    assert f_embed_json["psnr"] > 45.0
    stego_file_png = base64.b64decode(f_embed_json["stego_image"].split(",", 1)[1])

    f_extract_ok = client.post(
        "/api/file/extract",
        data={"image": (io.BytesIO(stego_file_png), "stego.png"), "key": "f-key"},
        content_type="multipart/form-data",
    )
    assert f_extract_ok.status_code == 200
    f_ext_json = f_extract_ok.get_json()
    assert f_ext_json["filename"] == "notes.txt"
    assert base64.b64decode(f_ext_json["file_base64"]) == secret_bytes

    f_extract_bad = client.post(
        "/api/file/extract",
        data={"image": (io.BytesIO(stego_file_png), "stego.png"), "key": "bad"},
        content_type="multipart/form-data",
    )
    assert f_extract_bad.status_code == 400

    # B) /api/watermark/patchwork/embed & /verify
    pw_embed = client.post(
        "/api/watermark/patchwork/embed",
        data={
            "image": (_to_png_stream(cover), "cover.png"),
            "key": "pw-api",
            "num_pairs": "10000",
            "delta": "3",
        },
        content_type="multipart/form-data",
    )
    assert pw_embed.status_code == 200
    pw_png = base64.b64decode(pw_embed.get_json()["watermarked_image"].split(",", 1)[1])

    pw_verify = client.post(
        "/api/watermark/patchwork/verify",
        data={"image": (io.BytesIO(pw_png), "pw.png"), "key": "pw-api"},
        content_type="multipart/form-data",
    )
    assert pw_verify.status_code == 200
    assert pw_verify.get_json()["detected"] is True

    # C) /api/watermark/logo/sample, /embed & /extract
    sample_logo_resp = client.get("/api/watermark/logo/sample")
    assert sample_logo_resp.status_code == 200
    assert sample_logo_resp.mimetype == "image/png"

    logo_embed = client.post(
        "/api/watermark/logo/embed",
        data={"image": (_to_png_stream(cover), "cover.png"), "key": "logo-api"},
        content_type="multipart/form-data",
    )
    assert logo_embed.status_code == 200
    logo_png = base64.b64decode(logo_embed.get_json()["watermarked_image"].split(",", 1)[1])

    logo_extract = client.post(
        "/api/watermark/logo/extract",
        data={
            "image": (io.BytesIO(logo_png), "logo_wm.png"),
            "key": "logo-api",
            "use_sample_ref": "true",
        },
        content_type="multipart/form-data",
    )
    assert logo_extract.status_code == 200
    logo_ext_json = logo_extract.get_json()
    assert logo_ext_json["ber"] == 0.0
    assert logo_ext_json["nc"] == 1.0

    # D) /api/steganalysis/analyze
    stega_resp = client.post(
        "/api/steganalysis/analyze",
        data={"image": (_to_png_stream(cover), "cover.png")},
        content_type="multipart/form-data",
    )
    assert stega_resp.status_code == 200
    stega_json = stega_resp.get_json()
    assert "verdict" in stega_json
    assert "top_p_value" in stega_json
    assert "combined" in stega_json["bitplanes"]

    # E) /api/attack/run across all 4 attack types (jpeg, noise, brightness, resize)
    for attack_type, param_val in [("jpeg", "85"), ("noise", "3"), ("brightness", "20"), ("resize", "80")]:
        atk_resp = client.post(
            "/api/attack/run",
            data={
                "image": (io.BytesIO(pw_png), "pw.png"),
                "attack_type": attack_type,
                "param": param_val,
                "method": "patchwork",
                "key": "pw-api",
            },
            content_type="multipart/form-data",
        )
        assert atk_resp.status_code == 200
        atk_json = atk_resp.get_json()
        assert atk_json["attack_type"] == attack_type
        assert "mse" in atk_json and "psnr" in atk_json
        assert atk_json["degraded_image"].startswith("data:image/png;base64,")

    # Brightness +20 on Patchwork specifically must survive!
    atk_bright = client.post(
        "/api/attack/run",
        data={
            "image": (io.BytesIO(pw_png), "pw.png"),
            "attack_type": "brightness",
            "shift": "20",
            "method": "patchwork",
            "key": "pw-api",
        },
        content_type="multipart/form-data",
    )
    assert atk_bright.status_code == 200
    assert atk_bright.get_json()["survived"] is True

    # Logo attack via /api/attack/run returns logo_image, ber, nc
    atk_logo = client.post(
        "/api/attack/run",
        data={
            "image": (io.BytesIO(logo_png), "logo_wm.png"),
            "attack_type": "noise",
            "sigma": "1",
            "method": "logo",
            "key": "logo-api",
            "use_sample_ref": "true",
        },
        content_type="multipart/form-data",
    )
    assert atk_logo.status_code == 200
    atk_logo_json = atk_logo.get_json()
    assert atk_logo_json["logo_image"].startswith("data:image/png;base64,")
    assert atk_logo_json["nc"] is not None

    # Resize helper direct sanity check
    resized = simulate_resize_attack(cover, 75)
    assert resized.size == cover.size


def test_phase4_sidebar_ui_and_run_bat_smoke(client):
    """Verify collapsible icon-sidebar UI, all 8 modules, and Windows run.bat launcher."""
    import os

    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")

    # Sidebar & toggle markers
    assert 'id="sidebar"' in html
    assert 'id="sidebar-toggle-btn"' in html
    assert 'id="mobile-menu-btn"' in html
    assert 'id="context-title"' in html

    # All 8 module tab buttons & labels present
    for tab_key in ("image", "text", "audio", "video", "watermark", "steganalysis", "attack", "learn"):
        assert f'data-tab="{tab_key}"' in html
        assert f'id="tab-{tab_key}"' in html

    # Launcher file exists and checks Python + Flask + app.py
    bat_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "run.bat")
    assert os.path.isfile(bat_path)
    bat_text = open(bat_path, encoding="utf-8").read()
    assert 'cd /d "%~dp0"' in bat_text
    assert "http://127.0.0.1:5000" in bat_text
    assert "app.py" in bat_text
