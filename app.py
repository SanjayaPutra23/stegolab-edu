"""StegoLab Edu (Phase 1, 2 & 3) — Flask entry point and REST API routes."""

from __future__ import annotations

import io
from typing import Any, Optional, Tuple

from flask import Flask, Response, jsonify, render_template, request
from PIL import Image, UnidentifiedImageError
from werkzeug.exceptions import RequestEntityTooLarge

from stego import (
    AES_OVERHEAD_BYTES,
    DEFAULT_PATCH_DELTA,
    DEFAULT_PATCH_PAIRS,
    MAX_FILE_PAYLOAD_BYTES,
    ZWC_BOUND,
    ZWC_ONE,
    ZWC_ZERO,
    CapacityError,
    ExtractionError,
    analyze_lsb_steganalysis,
    avi_bytes_to_data_uri,
    calculate_dct_capacity,
    calculate_lsb_capacity,
    compute_fidelity_metrics,
    embed_audio_lsb,
    embed_dct,
    embed_file_lsb,
    embed_logo_watermark,
    embed_lsb,
    embed_patchwork,
    embed_text_zwc,
    embed_video_lsb,
    extract_audio_lsb,
    extract_dct,
    extract_file_lsb,
    extract_logo_watermark,
    extract_lsb,
    extract_text_zwc,
    extract_video_lsb,
    generate_lsb_bitplane,
    generate_sample_logo,
    generate_sample_video,
    generate_sample_wav,
    get_video_info,
    get_wav_info,
    image_to_png_data_uri,
    simulate_brightness_attack,
    simulate_gaussian_noise_attack,
    simulate_jpeg_attack,
    simulate_resize_attack,
    verify_patchwork,
    wav_bytes_to_data_uri,
)

MAX_IMAGE_BYTES = 5 * 1024 * 1024    # 5 MB for images
MAX_UPLOAD_BYTES = 20 * 1024 * 1024  # 20 MB for audio/video clips
ALLOWED_IMAGE_FORMATS = {"PNG", "JPEG", "BMP", "WEBP", "TIFF", "GIF"}
VALID_IMAGE_METHODS = {"lsb", "dct"}
VALID_ATTACK_TYPES = {"jpeg", "noise", "brightness", "resize"}
VALID_ATTACK_METHODS = {"lsb", "dct", "patchwork", "logo"}

Image.MAX_IMAGE_PIXELS = 25_000_000


def create_app() -> Flask:
    """Create and configure the StegoLab Edu Flask application."""
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES

    @app.errorhandler(413)
    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_err):
        return jsonify({"error": "Ukuran berkas melebihi batas maksimal 20 MB."}), 413

    def _parse_bool(val: Any) -> bool:
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in {"1", "true", "yes", "on"}
        return bool(val)

    def _parse_method(raw_method: str | None) -> str:
        method = (raw_method or "lsb").strip().lower()
        if method not in VALID_IMAGE_METHODS:
            raise ValueError("Metode tidak valid. Pilih 'lsb' atau 'dct'.")
        return method

    def _load_uploaded_bytes(field_name: str, max_bytes: int, label: str) -> tuple[bytes, str]:
        if field_name not in request.files:
            raise ValueError(f"Berkas {label} wajib diunggah.")
        file_storage = request.files[field_name]
        if not file_storage or not file_storage.filename:
            raise ValueError(f"Berkas {label} wajib dipilih.")

        raw_bytes = file_storage.read(max_bytes + 1)
        if not raw_bytes:
            raise ValueError(f"Berkas {label} kosong.")
        if len(raw_bytes) > max_bytes:
            raise RequestEntityTooLarge()
        return raw_bytes, file_storage.filename

    def _decode_image_bytes(raw_bytes: bytes) -> Tuple[Image.Image, str]:
        buf = io.BytesIO(raw_bytes)
        try:
            with Image.open(buf) as probe:
                img_format = (probe.format or "").upper()
                probe.verify()

            if img_format not in ALLOWED_IMAGE_FORMATS:
                raise ValueError(
                    "Format gambar tidak didukung. Gunakan PNG, JPEG, BMP, WEBP, TIFF, atau GIF."
                )

            buf.seek(0)
            with Image.open(buf) as loaded:
                rgb_image = loaded.convert("RGB")
                rgb_image.load()
                return rgb_image, img_format
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
            raise ValueError(
                "Berkas yang diunggah bukan gambar yang valid atau rusak."
            ) from exc

    def _load_uploaded_image(field_name: str = "image") -> Tuple[Image.Image, str]:
        raw_bytes, _ = _load_uploaded_bytes(field_name, MAX_IMAGE_BYTES, "gambar")
        return _decode_image_bytes(raw_bytes)

    def _load_optional_image(field_name: str) -> Optional[Image.Image]:
        file_storage = request.files.get(field_name)
        if not file_storage or not file_storage.filename:
            return None
        raw_bytes = file_storage.read(MAX_IMAGE_BYTES + 1)
        if not raw_bytes:
            return None
        if len(raw_bytes) > MAX_IMAGE_BYTES:
            raise RequestEntityTooLarge()
        img, _ = _decode_image_bytes(raw_bytes)
        return img

    def _parse_int(raw_val: Any, name: str) -> int:
        try:
            return int(raw_val)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Nilai {name} harus berupa bilangan bulat.") from exc

    def _parse_float(raw_val: Any, name: str) -> float:
        try:
            return float(raw_val)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Nilai {name} harus berupa angka yang valid.") from exc

    def _run_attack_and_evaluate(
        image: Image.Image,
        attack_type: str,
        method: str,
        key: str,
        reference_logo: Optional[Image.Image] = None,
    ) -> dict[str, Any]:
        if attack_type == "jpeg":
            raw_q = request.form.get("quality") or request.form.get("param") or "75"
            quality = _parse_int(raw_q, "kualitas JPEG")
            if not (10 <= quality <= 95):
                raise ValueError("Kualitas JPEG harus berada di rentang 10 hingga 95.")
            degraded = simulate_jpeg_attack(image, quality)
            param_value: int | float = quality
        elif attack_type == "noise":
            raw_sigma = request.form.get("sigma") or request.form.get("param") or "5"
            sigma = _parse_float(raw_sigma, "sigma noise")
            degraded = simulate_gaussian_noise_attack(image, sigma)
            param_value = sigma
        elif attack_type == "brightness":
            raw_shift = request.form.get("shift") or request.form.get("param") or "20"
            shift = _parse_int(raw_shift, "pergeseran kecerahan")
            degraded = simulate_brightness_attack(image, shift)
            param_value = shift
        elif attack_type == "resize":
            raw_scale = request.form.get("scale") or request.form.get("param") or "75"
            scale = _parse_int(raw_scale, "skala resize")
            degraded = simulate_resize_attack(image, scale)
            param_value = scale
        else:
            raise ValueError("Jenis serangan tidak valid.")

        metrics = compute_fidelity_metrics(image, degraded)
        result: dict[str, Any] = {
            "attack_type": attack_type,
            "param": param_value,
            "method": method,
            "mse": metrics["mse"],
            "psnr": metrics["psnr"],
            "degraded_image": image_to_png_data_uri(degraded),
        }

        if attack_type == "jpeg":
            result["quality"] = param_value

        if method in ("lsb", "dct"):
            survived = False
            extracted_message = None
            extraction_error = None
            try:
                if method == "lsb":
                    extracted_message = extract_lsb(degraded, key=key or None)
                else:
                    extracted_message = extract_dct(degraded, key=key or None)
                survived = True
            except ExtractionError as exc:
                extraction_error = str(exc)

            result.update(
                {
                    "survived": survived,
                    "extracted_message": extracted_message,
                    "error": extraction_error,
                }
            )
        elif method == "patchwork":
            pw_res = verify_patchwork(degraded, key=key)
            result.update(
                {
                    "survived": pw_res["detected"],
                    "detected": pw_res["detected"],
                    "score": pw_res["score"],
                    "threshold": pw_res["threshold"],
                    "error": None
                    if pw_res["detected"]
                    else "Watermark Patchwork tidak terdeteksi di bawah ambang batas.",
                }
            )
        elif method == "logo":
            logo_res = extract_logo_watermark(
                degraded, key=key or None, reference_logo=reference_logo
            )
            nc_val = logo_res["nc"]
            survived = True if nc_val is None else bool(nc_val >= 0.70)
            result.update(
                {
                    "survived": survived,
                    "logo_image": logo_res["logo_image"],
                    "ber": logo_res["ber"],
                    "nc": logo_res["nc"],
                    "error": None
                    if survived
                    else "Logo watermark mengalami degradasi berat (NC < 0.70).",
                }
            )

        return result

    @app.get("/")
    def index():
        return render_template("index.html")

    # ------------------------------------------------------------------
    # Phase 1: Image Steganography Routes (LSB & 8x8 DCT)
    # ------------------------------------------------------------------
    @app.post("/api/image/capacity")
    def api_image_capacity():
        try:
            image, img_format = _load_uploaded_image("image")
            method = _parse_method(request.form.get("method"))
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        width, height = image.size
        lsb_max = calculate_lsb_capacity(image)
        dct_max = calculate_dct_capacity(image)
        selected_max = lsb_max if method == "lsb" else dct_max

        return jsonify(
            {
                "width": width,
                "height": height,
                "format": img_format,
                "method": method,
                "lsb_max_bytes": lsb_max,
                "dct_max_bytes": dct_max,
                "max_bytes": selected_max,
                "aes_overhead_bytes": AES_OVERHEAD_BYTES,
                "max_file_bytes": min(lsb_max, MAX_FILE_PAYLOAD_BYTES),
            }
        )

    @app.post("/api/image/embed")
    def api_image_embed():
        try:
            cover_image, _ = _load_uploaded_image("image")
            method = _parse_method(request.form.get("method"))
            message = request.form.get("message", "")
            key = request.form.get("key", "")
            encrypt = _parse_bool(request.form.get("encrypt", False))

            if not message:
                return jsonify({"error": "Pesan rahasia tidak boleh kosong."}), 400

            if method == "lsb":
                stego_image = embed_lsb(
                    cover_image, message, key=key or None, encrypt=encrypt
                )
                capacity_bytes = calculate_lsb_capacity(cover_image)
            else:
                stego_image = embed_dct(
                    cover_image, message, key=key or None, encrypt=encrypt
                )
                capacity_bytes = calculate_dct_capacity(cover_image)

            metrics = compute_fidelity_metrics(cover_image, stego_image)
            plaintext_bytes = len(message.encode("utf-8"))
            payload_bytes = plaintext_bytes + (AES_OVERHEAD_BYTES if encrypt else 0)
            width, height = cover_image.size

            return jsonify(
                {
                    "stego_image": image_to_png_data_uri(stego_image),
                    "bitplane_image": image_to_png_data_uri(generate_lsb_bitplane(stego_image)),
                    "method": method,
                    "keyed": bool(key),
                    "encrypted": encrypt,
                    "plaintext_bytes": plaintext_bytes,
                    "payload_bytes": payload_bytes,
                    "capacity_bytes": capacity_bytes,
                    "mse": metrics["mse"],
                    "psnr": metrics["psnr"],
                    "width": width,
                    "height": height,
                }
            )
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except (ValueError, CapacityError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/image/extract")
    def api_image_extract():
        try:
            stego_image, _ = _load_uploaded_image("image")
            method = _parse_method(request.form.get("method"))
            key = request.form.get("key", "")

            if method == "lsb":
                extracted = extract_lsb(stego_image, key=key or None)
            else:
                extracted = extract_dct(stego_image, key=key or None)

            return jsonify(
                {
                    "success": True,
                    "message": extracted,
                    "method": method,
                    "keyed": bool(key),
                    "payload_bytes": len(extracted.encode("utf-8")),
                }
            )
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except (ValueError, ExtractionError) as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

    # ------------------------------------------------------------------
    # Phase 3: Hide File in Image Routes
    # ------------------------------------------------------------------
    @app.post("/api/file/embed")
    def api_file_embed():
        try:
            cover_image, _ = _load_uploaded_image("image")
            file_bytes, filename = _load_uploaded_bytes(
                "file", MAX_FILE_PAYLOAD_BYTES, "rahasia"
            )
            key = request.form.get("key", "")
            encrypt = _parse_bool(request.form.get("encrypt", False))

            stego_image = embed_file_lsb(
                cover_image,
                filename=filename,
                file_bytes=file_bytes,
                key=key or None,
                encrypt=encrypt,
            )
            metrics = compute_fidelity_metrics(cover_image, stego_image)
            width, height = cover_image.size

            return jsonify(
                {
                    "stego_image": image_to_png_data_uri(stego_image),
                    "bitplane_image": image_to_png_data_uri(generate_lsb_bitplane(stego_image)),
                    "method": "lsb-file",
                    "filename": filename,
                    "file_size": len(file_bytes),
                    "keyed": bool(key),
                    "encrypted": encrypt,
                    "capacity_bytes": calculate_lsb_capacity(cover_image),
                    "mse": metrics["mse"],
                    "psnr": metrics["psnr"],
                    "width": width,
                    "height": height,
                }
            )
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas melebihi batas maksimal yang diizinkan."}), 413
        except (ValueError, CapacityError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/file/extract")
    def api_file_extract():
        try:
            stego_image, _ = _load_uploaded_image("image")
            key = request.form.get("key", "")
            extracted = extract_file_lsb(stego_image, key=key or None)
            return jsonify(
                {
                    "success": True,
                    "filename": extracted["filename"],
                    "file_size": extracted["file_size"],
                    "file_base64": extracted["file_base64"],
                    "mime_type": extracted["mime_type"],
                    "encrypted": extracted["encrypted"],
                    "key_shuffled": extracted["key_shuffled"],
                }
            )
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except (ValueError, ExtractionError) as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

    # ------------------------------------------------------------------
    # Phase 1: Text Steganography Routes (Zero-Width Unicode)
    # ------------------------------------------------------------------
    @app.post("/api/text/embed")
    def api_text_embed():
        data = request.get_json(silent=True) if request.is_json else request.form
        if data is None:
            return jsonify({"error": "Data permintaan tidak valid."}), 400

        cover_text = data.get("cover_text", "")
        message = data.get("message", "")
        key = data.get("key", "")
        encrypt = _parse_bool(data.get("encrypt", False))

        try:
            stego_text = embed_text_zwc(
                cover_text=cover_text,
                secret_message=message,
                key=key or None,
                encrypt=encrypt,
            )
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        zwc_count = sum(1 for ch in stego_text if ch in (ZWC_ZERO, ZWC_ONE, ZWC_BOUND))
        return jsonify(
            {
                "stego_text": stego_text,
                "cover_length": len(cover_text),
                "stego_length": len(stego_text),
                "zwc_count": zwc_count,
                "encrypted": encrypt,
            }
        )

    @app.post("/api/text/extract")
    def api_text_extract():
        data = request.get_json(silent=True) if request.is_json else request.form
        if data is None:
            return jsonify({"success": False, "error": "Data permintaan tidak valid."}), 400

        stego_text = data.get("stego_text", "")
        key = data.get("key", "")

        try:
            extracted = extract_text_zwc(stego_text=stego_text, key=key or None)
        except ExtractionError as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

        return jsonify(
            {
                "success": True,
                "message": extracted,
                "payload_bytes": len(extracted.encode("utf-8")),
            }
        )

    # ------------------------------------------------------------------
    # Phase 2: Audio WAV LSB Steganography Routes
    # ------------------------------------------------------------------
    @app.get("/api/audio/sample")
    def api_audio_sample():
        wav_bytes = generate_sample_wav(duration_sec=3.0, sample_rate=22050)
        return Response(
            wav_bytes,
            mimetype="audio/wav",
            headers={"Content-Disposition": "attachment; filename=sample_stegolab.wav"},
        )

    @app.post("/api/audio/capacity")
    def api_audio_capacity():
        try:
            raw_wav, _ = _load_uploaded_bytes("audio", MAX_UPLOAD_BYTES, "audio")
            meta = get_wav_info(raw_wav)
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas audio melebihi batas maksimal 20 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        return jsonify({**meta, "aes_overhead_bytes": AES_OVERHEAD_BYTES})

    @app.post("/api/audio/embed")
    def api_audio_embed():
        try:
            raw_wav, _ = _load_uploaded_bytes("audio", MAX_UPLOAD_BYTES, "audio")
            message = request.form.get("message", "")
            key = request.form.get("key", "")
            encrypt = _parse_bool(request.form.get("encrypt", False))

            if not message:
                return jsonify({"error": "Pesan rahasia tidak boleh kosong."}), 400

            stego_wav, meta = embed_audio_lsb(
                raw_wav, message, key=key or None, encrypt=encrypt
            )
            return jsonify({"stego_audio": wav_bytes_to_data_uri(stego_wav), **meta})
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas audio melebihi batas maksimal 20 MB."}), 413
        except (ValueError, CapacityError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/audio/extract")
    def api_audio_extract():
        try:
            raw_wav, _ = _load_uploaded_bytes("audio", MAX_UPLOAD_BYTES, "audio")
            key = request.form.get("key", "")
            extracted, meta = extract_audio_lsb(raw_wav, key=key or None)
            return jsonify(
                {
                    "success": True,
                    "message": extracted,
                    "payload_bytes": len(extracted.encode("utf-8")),
                    "channels": meta["channels"],
                    "sample_rate": meta["sample_rate"],
                    "duration_sec": meta["duration_sec"],
                }
            )
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas audio melebihi batas maksimal 20 MB."}), 413
        except (ValueError, ExtractionError) as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

    # ------------------------------------------------------------------
    # Phase 2: Video Lossless Frame LSB Steganography Routes
    # ------------------------------------------------------------------
    @app.get("/api/video/sample")
    def api_video_sample():
        avi_bytes = generate_sample_video(duration_sec=2.0, fps=15, width=320, height=240)
        return Response(
            avi_bytes,
            mimetype="video/x-msvideo",
            headers={"Content-Disposition": "attachment; filename=sample_stegolab.avi"},
        )

    @app.post("/api/video/capacity")
    def api_video_capacity():
        try:
            raw_video, _ = _load_uploaded_bytes("video", MAX_UPLOAD_BYTES, "video")
            meta = get_video_info(raw_video)
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas video melebihi batas maksimal 20 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        return jsonify({**meta, "aes_overhead_bytes": AES_OVERHEAD_BYTES})

    @app.post("/api/video/embed")
    def api_video_embed():
        try:
            raw_video, _ = _load_uploaded_bytes("video", MAX_UPLOAD_BYTES, "video")
            message = request.form.get("message", "")
            key = request.form.get("key", "")
            encrypt = _parse_bool(request.form.get("encrypt", False))

            if not message:
                return jsonify({"error": "Pesan rahasia tidak boleh kosong."}), 400

            stego_avi, meta = embed_video_lsb(
                raw_video, message, key=key or None, encrypt=encrypt
            )
            return jsonify({"stego_video": avi_bytes_to_data_uri(stego_avi), **meta})
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas video melebihi batas maksimal 20 MB."}), 413
        except (ValueError, CapacityError) as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/video/extract")
    def api_video_extract():
        try:
            raw_video, _ = _load_uploaded_bytes("video", MAX_UPLOAD_BYTES, "video")
            key = request.form.get("key", "")
            extracted, meta = extract_video_lsb(raw_video, key=key or None)
            return jsonify(
                {
                    "success": True,
                    "message": extracted,
                    "payload_bytes": len(extracted.encode("utf-8")),
                    "width": meta["width"],
                    "height": meta["height"],
                    "fps": meta["fps"],
                    "frame_count": meta["frame_count"],
                }
            )
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas video melebihi batas maksimal 20 MB."}), 413
        except (ValueError, ExtractionError) as exc:
            return jsonify({"success": False, "error": str(exc)}), 400

    # ------------------------------------------------------------------
    # Phase 3: Watermarking Routes (Patchwork & Invisible Logo)
    # ------------------------------------------------------------------
    @app.post("/api/watermark/patchwork/embed")
    def api_watermark_patchwork_embed():
        try:
            cover_image, _ = _load_uploaded_image("image")
            key = request.form.get("key", "")
            num_pairs = _parse_int(
                request.form.get("num_pairs", DEFAULT_PATCH_PAIRS), "num_pairs"
            )
            delta = _parse_int(request.form.get("delta", DEFAULT_PATCH_DELTA), "delta")
            if not (10 <= num_pairs <= 50_000):
                raise ValueError("Jumlah pasangan Patchwork harus antara 10 hingga 50.000.")
            if not (1 <= delta <= 20):
                raise ValueError("Nilai delta Patchwork harus antara 1 hingga 20.")

            watermarked, info = embed_patchwork(
                cover_image, key=key, num_pairs=num_pairs, delta=delta
            )
            return jsonify(
                {
                    "watermarked_image": image_to_png_data_uri(watermarked),
                    **info,
                }
            )
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/watermark/patchwork/verify")
    def api_watermark_patchwork_verify():
        try:
            target_image, _ = _load_uploaded_image("image")
            key = request.form.get("key", "")
            num_pairs = _parse_int(
                request.form.get("num_pairs", DEFAULT_PATCH_PAIRS), "num_pairs"
            )
            delta = _parse_int(request.form.get("delta", DEFAULT_PATCH_DELTA), "delta")
            res = verify_patchwork(
                target_image, key=key, num_pairs=num_pairs, delta=delta
            )
            return jsonify(res)
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.get("/api/watermark/logo/sample")
    def api_watermark_logo_sample():
        logo = generate_sample_logo()
        buf = io.BytesIO()
        logo.save(buf, format="PNG")
        return Response(
            buf.getvalue(),
            mimetype="image/png",
            headers={"Content-Disposition": "inline; filename=sample_logo_48x48.png"},
        )

    @app.post("/api/watermark/logo/embed")
    def api_watermark_logo_embed():
        try:
            cover_image, _ = _load_uploaded_image("image")
            logo_image = _load_optional_image("logo")
            key = request.form.get("key", "")

            watermarked, info = embed_logo_watermark(
                cover_image, logo_image=logo_image, key=key or None
            )
            return jsonify(
                {
                    "watermarked_image": image_to_png_data_uri(watermarked),
                    **info,
                }
            )
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/watermark/logo/extract")
    def api_watermark_logo_extract():
        try:
            watermarked_image, _ = _load_uploaded_image("image")
            key = request.form.get("key", "")
            use_sample_ref = _parse_bool(request.form.get("use_sample_ref", False))
            ref_logo = _load_optional_image("reference_logo")
            if ref_logo is None and use_sample_ref:
                ref_logo = generate_sample_logo()

            res = extract_logo_watermark(
                watermarked_image, key=key or None, reference_logo=ref_logo
            )
            return jsonify(res)
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    # ------------------------------------------------------------------
    # Phase 3: Basic LSB Steganalysis Route
    # ------------------------------------------------------------------
    @app.post("/api/steganalysis/analyze")
    def api_steganalysis_analyze():
        try:
            image, _ = _load_uploaded_image("image")
            result = analyze_lsb_steganalysis(image)
            return jsonify(result)
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    # ------------------------------------------------------------------
    # Phase 1 & 3: Robustness Attack Lab Routes
    # ------------------------------------------------------------------
    @app.post("/api/attack/jpeg")
    def api_attack_jpeg():
        try:
            stego_image, _ = _load_uploaded_image("image")
            method = _parse_method(request.form.get("method"))
            key = request.form.get("key", "")
            result = _run_attack_and_evaluate(
                stego_image, attack_type="jpeg", method=method, key=key
            )
            return jsonify(result)
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    @app.post("/api/attack/run")
    def api_attack_run():
        try:
            target_image, _ = _load_uploaded_image("image")
            attack_type = (request.form.get("attack_type") or "jpeg").strip().lower()
            if attack_type not in VALID_ATTACK_TYPES:
                raise ValueError(
                    "Jenis serangan tidak valid. Pilih 'jpeg', 'noise', 'brightness', atau 'resize'."
                )
            method = (request.form.get("method") or "lsb").strip().lower()
            if method not in VALID_ATTACK_METHODS:
                raise ValueError(
                    "Metode tidak valid. Pilih 'lsb', 'dct', 'patchwork', atau 'logo'."
                )
            key = request.form.get("key", "")
            use_sample_ref = _parse_bool(request.form.get("use_sample_ref", True))
            ref_logo = _load_optional_image("reference_logo")
            if method == "logo" and ref_logo is None and use_sample_ref:
                ref_logo = generate_sample_logo()

            result = _run_attack_and_evaluate(
                target_image,
                attack_type=attack_type,
                method=method,
                key=key,
                reference_logo=ref_logo,
            )
            return jsonify(result)
        except RequestEntityTooLarge:
            return jsonify({"error": "Ukuran berkas gambar melebihi batas maksimal 5 MB."}), 413
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

    return app


app = create_app()


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
