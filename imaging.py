"""
Image processing helpers — encoding, tone curve, geometry fitting.
"""

import base64

import cv2
import numpy as np


def gray_to_base64(gray):
    """Encode a grayscale (or BGR) numpy array as a base64 PNG data URI."""
    _, buf = cv2.imencode(".png", gray)
    b64 = base64.b64encode(buf).decode("ascii")
    return f"data:image/png;base64,{b64}"


def build_lut(curve_points):
    """Build a 256-entry LUT from control points [[in, out], ...]."""
    pts = sorted(curve_points, key=lambda p: p[0])
    xs = np.array([p[0] for p in pts], dtype=np.float64)
    ys = np.array([p[1] for p in pts], dtype=np.float64)
    lut = np.interp(np.arange(256), xs, ys)
    return np.clip(lut, 0, 255).astype(np.uint8)


def compute_rect_mm(img_w, img_h, max_w=200, max_h=130, offset=0):
    """Fit image aspect ratio into max_w x max_h mm box, apply offset."""
    aspect = img_w / img_h
    if max_w / max_h > aspect:
        h_mm = max_h
        w_mm = h_mm * aspect
    else:
        w_mm = max_w
        h_mm = w_mm / aspect
    w_mm = max(1, w_mm + 2 * offset)
    h_mm = max(1, h_mm + 2 * offset)
    return round(w_mm, 2), round(h_mm, 2)
