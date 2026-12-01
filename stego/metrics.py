"""Quantitative image fidelity metrics, expanded attack simulations, and LSB visualizer."""

from __future__ import annotations

import base64
import io
import math

import numpy as np
from PIL import Image


def calculate_mse(original: Image.Image, modified: Image.Image) -> float:
    """Compute Mean Squared Error (MSE) across RGB channels."""
    orig_rgb = original.convert("RGB")
    mod_rgb = modified.convert("RGB")
    if orig_rgb.size != mod_rgb.size:
        raise ValueError("Dimensi gambar asli dan gambar hasil tidak sama.")

    arr1 = np.asarray(orig_rgb, dtype=np.float64)
    arr2 = np.asarray(mod_rgb, dtype=np.float64)
    return float(np.mean((arr1 - arr2) ** 2))


def calculate_psnr(original: Image.Image, modified: Image.Image) -> float:
    """Compute Peak Signal-to-Noise Ratio (PSNR) in dB (float('inf') if MSE == 0)."""
    mse = calculate_mse(original, modified)
    if mse == 0.0:
        return float("inf")
    return float(10.0 * math.log10((255.0 ** 2) / mse))


def compute_fidelity_metrics(original: Image.Image, modified: Image.Image) -> dict[str, float | str]:
    """Return JSON-serializable MSE and PSNR metrics ('Infinity' when MSE == 0)."""
    mse = calculate_mse(original, modified)
    if mse == 0.0:
        return {"mse": 0.0, "psnr": "Infinity"}
    psnr = 10.0 * math.log10((255.0 ** 2) / mse)
    return {
        "mse": round(mse, 6),
        "psnr": round(psnr, 2),
    }


def simulate_jpeg_attack(image: Image.Image, quality: int) -> Image.Image:
    """Re-encode an image in memory as JPEG at the given quality (10-95)."""
    if not (1 <= quality <= 100):
        raise ValueError("Kualitas JPEG harus berada di antara 1 hingga 100.")

    rgb_image = image.convert("RGB")
    buf = io.BytesIO()
    rgb_image.save(buf, format="JPEG", quality=int(quality))
    buf.seek(0)
    with Image.open(buf) as degraded:
        return degraded.convert("RGB")


def simulate_gaussian_noise_attack(image: Image.Image, sigma: float) -> Image.Image:
    """Add zero-mean Gaussian noise (sigma 1-25) to RGB pixel intensities."""
    if not (1.0 <= float(sigma) <= 25.0):
        raise ValueError("Sigma derau Gaussian harus berada di rentang 1 hingga 25.")

    arr = np.asarray(image.convert("RGB"), dtype=np.float64)
    rng = np.random.default_rng(42)
    noisy = arr + rng.normal(loc=0.0, scale=float(sigma), size=arr.shape)
    clipped = np.clip(np.rint(noisy), 0, 255).astype(np.uint8)
    return Image.fromarray(clipped, mode="RGB")


def simulate_brightness_attack(image: Image.Image, shift: int) -> Image.Image:
    """Shift RGB pixel intensities uniformly by [-50, +50]."""
    if not (-50 <= int(shift) <= 50):
        raise ValueError("Pergeseran kecerahan harus berada di rentang -50 hingga +50.")

    arr = np.asarray(image.convert("RGB"), dtype=np.int16)
    shifted = np.clip(arr + int(shift), 0, 255).astype(np.uint8)
    return Image.fromarray(shifted, mode="RGB")


def simulate_resize_attack(image: Image.Image, scale_percent: int) -> Image.Image:
    """Downscale image to scale_percent (50-95%) and restore to original dimensions."""
    if not (50 <= int(scale_percent) <= 95):
        raise ValueError("Skala resize harus berada di rentang 50% hingga 95%.")

    rgb_image = image.convert("RGB")
    orig_w, orig_h = rgb_image.size
    scaled_w = max(8, int(round(orig_w * (scale_percent / 100.0))))
    scaled_h = max(8, int(round(orig_h * (scale_percent / 100.0))))

    downscaled = rgb_image.resize((scaled_w, scaled_h), Image.Resampling.BILINEAR)
    restored = downscaled.resize((orig_w, orig_h), Image.Resampling.BILINEAR)
    return restored


def generate_lsb_bitplane(image: Image.Image) -> Image.Image:
    """Generate an RGB LSB bit-plane visualization image (bit 0 scaled to 0/255)."""
    arr = np.asarray(image.convert("RGB"), dtype=np.uint8)
    bitplane = (arr & np.uint8(1)) * np.uint8(255)
    return Image.fromarray(bitplane, mode="RGB")


def image_to_png_data_uri(image: Image.Image) -> str:
    """Encode an image strictly as lossless PNG and return a base64 data URI."""
    buf = io.BytesIO()
    image.convert("RGB").save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"
