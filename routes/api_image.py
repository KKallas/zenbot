"""
Image API routes — upload, tone curve, hatch generation.
"""

import io

import cv2
import numpy as np
from PIL import Image, ImageOps
from flask import Blueprint, request, jsonify

from config import IMG_W, IMG_H
from store import get_store
from imaging import gray_to_base64, build_lut
from hatch import generate_hatch

api_image_bp = Blueprint("api_image", __name__)


@api_image_bp.route("/upload", methods=["POST"])
def upload():
    file = request.files.get("image")
    if not file:
        return "No file uploaded", 400

    raw_bytes = file.read()

    # Use Pillow to handle EXIF orientation (phone cameras embed rotation)
    try:
        pil_img = Image.open(io.BytesIO(raw_bytes))
        pil_img = ImageOps.exif_transpose(pil_img)
        pil_img = pil_img.convert("RGB")
        img = cv2.cvtColor(np.array(pil_img), cv2.COLOR_RGB2BGR)
    except Exception:
        data = np.frombuffer(raw_bytes, np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)

    if img is None:
        return "Invalid image", 400

    h, w = img.shape[:2]
    scale = min(IMG_W / w, IMG_H / h)
    new_w = int(w * scale)
    new_h = int(h * scale)
    img = cv2.resize(img, (new_w, new_h))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    store = get_store(create=True)
    store["gray"] = gray
    store["adjusted"] = gray.copy()

    return jsonify({
        "original": gray_to_base64(img),
        "adjusted": gray_to_base64(gray),
        "width": new_w,
        "height": new_h,
    })


@api_image_bp.route("/api/tune", methods=["POST"])
def tune():
    store = get_store(create=False)
    if not store or "gray" not in store:
        return jsonify({"error": "No image uploaded"}), 400

    gray = store["gray"]
    params = request.get_json(force=True)
    curve_points = params.get("curve_points", [[0, 0], [255, 255]])

    lut = build_lut(curve_points)
    adjusted = lut[gray]
    store["adjusted"] = adjusted

    return jsonify({"adjusted": gray_to_base64(adjusted)})


@api_image_bp.route("/api/hatch", methods=["POST"])
def hatch():
    store = get_store(create=False)
    if not store or "adjusted" not in store:
        return jsonify({"error": "No image uploaded"}), 400

    adjusted = store["adjusted"]
    p = request.get_json(force=True)

    result = generate_hatch(
        adjusted,
        geo_type=p.get("geo_type", "rect"),
        angle_deg=float(p.get("angle_deg", 33)),
        step_mm=max(0.1, float(p.get("step_mm", 5))),
        threshold=int(p.get("threshold", 128)),
        rect_w=float(p.get("rect_w", 200)),
        rect_h=float(p.get("rect_h", 130)),
        circle_cx=float(p.get("circle_cx", 100)),
        circle_cy=float(p.get("circle_cy", 75)),
        circle_r=float(p.get("circle_r", 75)),
        offset_mm=float(p.get("offset_mm", 0)),
        min_gap_mm=float(p.get("min_gap_mm", 5)),
        target_gap_mm=float(p.get("target_gap_mm", 8)),
    )

    store["last_hatch"] = result

    return jsonify(result)
