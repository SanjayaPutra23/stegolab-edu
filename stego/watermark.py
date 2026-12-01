"""Digital watermarking: Patchwork statistical 1-bit watermark & invisible binary logo."""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
from PIL import Image, ImageDraw

from .crypto_layer import derive_prng, get_position_permutation, normalize_key
from .metrics import compute_fidelity_metrics, image_to_png_data_uri

DEFAULT_PATCH_PAIRS = 10_000
DEFAULT_PATCH_DELTA = 3
LOGO_SIZE = 48
LOGO_BITS = LOGO_SIZE * LOGO_SIZE  # 2,304 bits


# ---------------------------------------------------------------------------
# A. Patchwork Statistical Watermark
# ---------------------------------------------------------------------------
def _select_patchwork_pairs(
    width: int, height: int, key: str, num_pairs: int
) -> tuple[np.ndarray, np.ndarray, int]:
    """Select distinct pixel coordinate pairs (A_i, B_i) deterministically from key."""
    norm_key = normalize_key(key)
    if norm_key is None:
        raise ValueError("Kata sandi/kunci wajib diisi untuk watermarking metode Patchwork.")

    total_pixels = width * height
    max_pairs = total_pixels // 4
    if max_pairs < 10:
        raise ValueError("Dimensi gambar terlalu kecil untuk metode Patchwork.")

    actual_pairs = min(int(num_pairs), max_pairs)
    rng = derive_prng(norm_key)
    chosen = rng.choice(total_pixels, size=2 * actual_pairs, replace=False)
    return chosen[:actual_pairs], chosen[actual_pairs:], actual_pairs


def _build_patch_overlay(
    rgb_image: Image.Image,
    coords_a: np.ndarray,
    coords_b: np.ndarray,
    max_markers: int = 250,
) -> str:
    """Create an educational overlay highlighting Patch A (green) and Patch B (red)."""
    width, height = rgb_image.size
    dimmed = (np.asarray(rgb_image, dtype=np.float64) * 0.55).astype(np.uint8)
    step = max(1, len(coords_a) // max_markers)

    for idx in coords_a[::step][:max_markers]:
        y, x = divmod(int(idx), width)
        y0, y1 = max(0, y - 1), min(height, y + 2)
        x0, x1 = max(0, x - 1), min(width, x + 2)
        dimmed[y0:y1, x0:x1] = (34, 197, 94)  # Green for Patch A (+delta)

    for idx in coords_b[::step][:max_markers]:
        y, x = divmod(int(idx), width)
        y0, y1 = max(0, y - 1), min(height, y + 2)
        x0, x1 = max(0, x - 1), min(width, x + 2)
        dimmed[y0:y1, x0:x1] = (239, 68, 68)  # Red for Patch B (-delta)

    overlay_img = Image.fromarray(dimmed, mode="RGB")
    return image_to_png_data_uri(overlay_img)


def embed_patchwork(
    cover_image: Image.Image,
    key: str,
    num_pairs: int = DEFAULT_PATCH_PAIRS,
    delta: int = DEFAULT_PATCH_DELTA,
) -> tuple[Image.Image, dict[str, float | int | str]]:
    """Embed a 1-bit statistical Patchwork watermark (+delta to A, -delta to B)."""
    rgb_image = cover_image.convert("RGB")
    width, height = rgb_image.size
    coords_a, coords_b, actual_pairs = _select_patchwork_pairs(
        width, height, key, num_pairs
    )

    arr = np.asarray(rgb_image, dtype=np.int16).copy()
    flat = arr.reshape(-1, 3)
    flat[coords_a] += int(delta)
    flat[coords_b] -= int(delta)
    np.clip(flat, 0, 255, out=flat)

    watermarked = Image.fromarray(arr.astype(np.uint8), mode="RGB")
    metrics = compute_fidelity_metrics(rgb_image, watermarked)
    overlay_uri = _build_patch_overlay(rgb_image, coords_a, coords_b)

    return watermarked, {
        "mse": metrics["mse"],
        "psnr": metrics["psnr"],
        "pairs_used": actual_pairs,
        "delta": int(delta),
        "patch_overlay": overlay_uri,
    }


def verify_patchwork(
    image: Image.Image,
    key: str,
    num_pairs: int = DEFAULT_PATCH_PAIRS,
    delta: int = DEFAULT_PATCH_DELTA,
) -> dict[str, float | int | bool | str]:
    """Verify Patchwork watermark presence by comparing mean(A - B) against threshold."""
    rgb_image = image.convert("RGB")
    width, height = rgb_image.size
    coords_a, coords_b, actual_pairs = _select_patchwork_pairs(
        width, height, key, num_pairs
    )

    flat_vals = np.asarray(rgb_image, dtype=np.float64).reshape(-1, 3).mean(axis=1)
    mean_diff = float(np.mean(flat_vals[coords_a] - flat_vals[coords_b]))
    threshold = round(float(delta) * 0.85, 4)
    detected = bool(mean_diff >= threshold)
    overlay_uri = _build_patch_overlay(rgb_image, coords_a, coords_b)

    return {
        "detected": detected,
        "score": round(mean_diff, 4),
        "threshold": threshold,
        "pairs_used": actual_pairs,
        "delta": int(delta),
        "patch_overlay": overlay_uri,
    }


# ---------------------------------------------------------------------------
# B. Invisible Binary Logo Watermark (48x48 Monochrome Emblem)
# ---------------------------------------------------------------------------
def generate_sample_logo() -> Image.Image:
    """Generate a crisp 48x48 binary monochrome 'W' emblem watermark logo."""
    img = Image.new("L", (LOGO_SIZE, LOGO_SIZE), color=0)
    draw = ImageDraw.Draw(img)

    # Outer border frame
    draw.rectangle([2, 2, LOGO_SIZE - 3, LOGO_SIZE - 3], outline=255, width=2)

    # Bold geometric 'W' emblem
    points = [
        (8, 12),
        (14, 36),
        (19, 36),
        (24, 21),
        (29, 36),
        (34, 36),
        (40, 12),
        (35, 12),
        (31, 29),
        (26, 15),
        (22, 15),
        (17, 29),
        (13, 12),
    ]
    draw.polygon(points, fill=255)
    return img


def _binarize_logo(logo_image: Image.Image) -> np.ndarray:
    """Resize any logo image to 48x48 grayscale and threshold to 1-D {0, 1} bits."""
    resized = logo_image.convert("L").resize(
        (LOGO_SIZE, LOGO_SIZE), Image.Resampling.BILINEAR
    )
    arr = np.asarray(resized, dtype=np.uint8)
    return (arr > 127).astype(np.uint8).reshape(-1)


def embed_logo_watermark(
    cover_image: Image.Image,
    logo_image: Optional[Image.Image] = None,
    key: Optional[str] = None,
) -> tuple[Image.Image, dict[str, float | int | bool | str]]:
    """Embed a 48x48 binary logo (2,304 bits) into cover image LSBs."""
    rgb_image = cover_image.convert("RGB")
    width, height = rgb_image.size
    total_channels = width * height * 3
    if total_channels < LOGO_BITS:
        raise ValueError(
            "Dimensi gambar terlalu kecil untuk menyisipkan watermark logo 48x48 (2.304 bit)."
        )

    logo = logo_image if logo_image is not None else generate_sample_logo()
    logo_bits = _binarize_logo(logo)

    arr = np.asarray(rgb_image, dtype=np.uint8).copy()
    flat = arr.reshape(-1)
    norm_key = normalize_key(key)
    perm = get_position_permutation(total_channels, norm_key)
    indices = perm[:LOGO_BITS] if perm is not None else np.arange(LOGO_BITS)

    flat[indices] = (flat[indices] & np.uint8(0xFE)) | logo_bits
    watermarked = Image.fromarray(arr, mode="RGB")
    metrics = compute_fidelity_metrics(rgb_image, watermarked)

    binary_preview = Image.fromarray(
        (logo_bits.reshape(LOGO_SIZE, LOGO_SIZE) * 255).astype(np.uint8), mode="L"
    )
    return watermarked, {
        "mse": metrics["mse"],
        "psnr": metrics["psnr"],
        "logo_size": f"{LOGO_SIZE}x{LOGO_SIZE}",
        "logo_bits": LOGO_BITS,
        "key_shuffled": norm_key is not None,
        "reference_logo": image_to_png_data_uri(binary_preview),
    }


def extract_logo_watermark(
    watermarked_image: Image.Image,
    key: Optional[str] = None,
    reference_logo: Optional[Image.Image] = None,
) -> dict[str, float | int | bool | str | None]:
    """Extract the 48x48 binary logo from LSBs and optionally compute BER & NC."""
    rgb_image = watermarked_image.convert("RGB")
    width, height = rgb_image.size
    total_channels = width * height * 3
    if total_channels < LOGO_BITS:
        raise ValueError("Dimensi gambar terlalu kecil untuk mengekstrak logo 48x48.")

    flat = np.asarray(rgb_image, dtype=np.uint8).reshape(-1)
    norm_key = normalize_key(key)
    perm = get_position_permutation(total_channels, norm_key)
    indices = perm[:LOGO_BITS] if perm is not None else np.arange(LOGO_BITS)

    extracted_bits = (flat[indices] & np.uint8(1)).astype(np.uint8)
    extracted_img = Image.fromarray(
        (extracted_bits.reshape(LOGO_SIZE, LOGO_SIZE) * 255).astype(np.uint8), mode="L"
    )

    ber: Optional[float] = None
    nc: Optional[float] = None
    if reference_logo is not None:
        ref_bits = _binarize_logo(reference_logo)
        ber = round(float(np.mean(extracted_bits != ref_bits)), 4)
        ext_f = extracted_bits.astype(np.float64)
        ref_f = ref_bits.astype(np.float64)
        denom = math.sqrt(float(np.sum(ext_f ** 2)) * float(np.sum(ref_f ** 2)))
        nc = round(float(np.sum(ext_f * ref_f)) / denom, 4) if denom > 0.0 else 0.0

    return {
        "logo_image": image_to_png_data_uri(extracted_img),
        "logo_size": f"{LOGO_SIZE}x{LOGO_SIZE}",
        "key_shuffled": norm_key is not None,
        "ber": ber,
        "nc": nc,
    }
