"""Basic LSB steganalysis: multi-plane bit visualization & Chi-Square Pair-of-Values test."""

from __future__ import annotations

import numpy as np
from PIL import Image
from scipy.stats import chisquare

from .metrics import image_to_png_data_uri


def _pov_chi_square(region_arr: np.ndarray) -> float:
    """Compute Westfeld-Pfitzmann Pair-of-Values (2k, 2k+1) Chi-Square p-value safely."""
    counts = np.bincount(region_arr.ravel(), minlength=256)
    even = counts[0::2].astype(np.float64)
    odd = counts[1::2].astype(np.float64)
    pair_sum = even + odd

    mask = pair_sum >= 10.0
    if int(np.sum(mask)) < 2:
        mask = pair_sum >= 2.0
    num_pairs = int(np.sum(mask))
    if num_pairs < 2:
        return 0.0

    expected_half = pair_sum[mask] * 0.5
    f_obs = np.concatenate([even[mask], odd[mask]])
    f_exp = np.concatenate([expected_half, expected_half])

    _, p_value = chisquare(f_obs=f_obs, f_exp=f_exp, ddof=num_pairs)
    if np.isnan(p_value):
        return 0.0
    return float(np.clip(p_value, 0.0, 1.0))


def analyze_lsb_steganalysis(image: Image.Image) -> dict[str, object]:
    """Perform LSB bit-plane extraction and top-region vs full-image PoV Chi-Square test."""
    rgb_image = image.convert("RGB")
    arr = np.asarray(rgb_image, dtype=np.uint8)
    height, width, _ = arr.shape

    # Combined & per-channel LSB bit-planes (0 -> 0, 1 -> 255)
    combined_bp = (arr & np.uint8(1)) * np.uint8(255)
    red_bp = (arr[:, :, 0] & np.uint8(1)) * np.uint8(255)
    green_bp = (arr[:, :, 1] & np.uint8(1)) * np.uint8(255)
    blue_bp = (arr[:, :, 2] & np.uint8(1)) * np.uint8(255)

    bitplanes = {
        "combined": image_to_png_data_uri(Image.fromarray(combined_bp, mode="RGB")),
        "red": image_to_png_data_uri(Image.fromarray(red_bp, mode="L")),
        "green": image_to_png_data_uri(Image.fromarray(green_bp, mode="L")),
        "blue": image_to_png_data_uri(Image.fromarray(blue_bp, mode="L")),
    }

    top_rows = max(1, int(round(height * 0.15)))
    top_region = arr[:top_rows, :, :]

    top_p_value = round(_pov_chi_square(top_region), 6)
    full_p_value = round(_pov_chi_square(arr), 6)

    top_lsb_ratio = round(float(np.mean(top_region & np.uint8(1))), 4)
    full_lsb_ratio = round(float(np.mean(arr & np.uint8(1))), 4)

    ratio_shift = abs(top_lsb_ratio - full_lsb_ratio)
    top_bias = abs(top_lsb_ratio - 0.5)

    if top_p_value >= 0.70 and (top_p_value - full_p_value >= 0.20 or top_p_value >= 0.90):
        verdict = "Indikasi Kuat LSB Berurutan"
        severity = "danger"
        explanation = (
            "Nilai p-value Pair-of-Values (PoV) pada 15% baris teratas sangat tinggi, "
            "menunjukkan pemerataan pasangan nilai (2k, 2k+1) khas penyisipan LSB berurutan (tanpa acak kunci). "
            "Periksa pita visual pada bit-plane bagian atas."
        )
    elif ratio_shift >= 0.03 and top_bias >= 0.025:
        verdict = "Indikasi Kuat LSB Berurutan"
        severity = "danger"
        explanation = (
            "Terdeteksi pergeseran rasio bit-0 yang signifikan pada 15% baris teratas dibandingkan rata-rata "
            "keseluruhan gambar (khas penyisipan teks ASCII berurutan tanpa acak kunci). "
            "Periksa pita visual pada bit-plane bagian atas."
        )
    elif top_p_value >= 0.30 or full_p_value >= 0.50 or ratio_shift >= 0.015:
        verdict = "Mencurigakan / Perlu Inspeksi"
        severity = "warning"
        explanation = (
            "Terdapat kecenderungan pemerataan histogram PoV pada sebagian wilayah gambar. "
            "Bisa disebabkan oleh penyisipan LSB berkapasitas rendah-menengah atau pola tekstur datar."
        )
    else:
        verdict = "Normal / Tidak Terdeteksi Anomali LSB Berurutan"
        severity = "safe"
        explanation = (
            "Tidak ditemukan konsentrasi anomali PoV pada baris teratas. Catatan keamanan: "
            "penyisipan LSB yang diacak dengan kunci (SHA-256 PRNG) menyebar merata ke seluruh piksel "
            "sehingga mampu menghindari deteksi konsentrasi spasial sederhana ini."
        )

    return {
        "width": width,
        "height": height,
        "top_rows_analyzed": top_rows,
        "top_p_value": top_p_value,
        "full_p_value": full_p_value,
        "top_lsb_ratio": top_lsb_ratio,
        "full_lsb_ratio": full_lsb_ratio,
        "verdict": verdict,
        "severity": severity,
        "explanation": explanation,
        "bitplanes": bitplanes,
    }
