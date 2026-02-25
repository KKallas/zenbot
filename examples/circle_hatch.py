"""
Example custom hatch strategy: concentric circles.

Instead of parallel lines, this fills the geometry with concentric circles
whose pen-down/pen-up transitions follow the image brightness — just like
the built-in "lines" strategy does with straight lines.

Usage:
    # In your app startup or a plugin loader:
    import examples.circle_hatch  # registers "circles" strategy

    # Then call:
    from hatch import generate_hatch
    result = generate_hatch(adjusted_img, strategy="circles", ...)
"""

import math

import numpy as np

from hatch import register_strategy, clip_line_to_rect


@register_strategy("circles")
def generate_circles(adjusted, geo_type="rect", step_mm=5, threshold=128,
                     rect_w=200, rect_h=130, offset_mm=0, **_kwargs):
    """
    Generate a concentric-circles hatch toolpath.

    Circles are centered on the geometry center and spaced by step_mm.
    Each circle is sampled at ~1mm intervals; the pen goes down where the
    image is darker than the threshold, and lifts where it's lighter.

    Returns the same format as the built-in "lines" strategy:
        {"geometry": {...}, "segments": [...], "stats": {...}}
    """
    h_px, w_px = adjusted.shape

    w_mm = max(1, rect_w + 2 * offset_mm)
    h_mm = max(1, rect_h + 2 * offset_mm)

    cx_mm = w_mm / 2
    cy_mm = h_mm / 2
    max_radius = math.sqrt(cx_mm ** 2 + cy_mm ** 2)

    scale_x = w_mm / w_px
    scale_y = h_mm / h_px

    segments = []
    draw_count = 0
    retract_count = 0

    r = step_mm
    while r <= max_radius:
        # Number of sample points (roughly 1mm spacing along circumference)
        circumference = 2 * math.pi * r
        n_pts = max(16, int(circumference / 1.0))

        pen_is_down = False
        seg_start_x, seg_start_y = None, None

        for i in range(n_pts + 1):
            angle = 2 * math.pi * i / n_pts
            px_mm = cx_mm + r * math.cos(angle)
            py_mm = cy_mm + r * math.sin(angle)

            # Skip points outside the rectangle
            if px_mm < 0 or px_mm > w_mm or py_mm < 0 or py_mm > h_mm:
                # If pen was down, emit segment and lift
                if pen_is_down and seg_start_x is not None:
                    seg_len = math.sqrt((px_mm - seg_start_x) ** 2 +
                                        (py_mm - seg_start_y) ** 2)
                    if seg_len > 0.05:
                        segments.append({
                            "x1_mm": round(seg_start_x, 2),
                            "y1_mm": round(seg_start_y, 2),
                            "x2_mm": round(min(max(px_mm, 0), w_mm), 2),
                            "y2_mm": round(min(max(py_mm, 0), h_mm), 2),
                            "pen_down": True,
                        })
                        draw_count += 1
                    pen_is_down = False
                    seg_start_x, seg_start_y = None, None
                continue

            # Map mm to pixel coords
            img_x = int(np.clip(px_mm / scale_x, 0, w_px - 1))
            img_y = int(np.clip(py_mm / scale_y, 0, h_px - 1))
            brightness = int(adjusted[img_y, img_x])
            should_draw = brightness < threshold

            if seg_start_x is None:
                # First valid point on this circle
                pen_is_down = should_draw
                seg_start_x, seg_start_y = px_mm, py_mm
                continue

            if should_draw != pen_is_down:
                # Transition — emit segment
                seg_len = math.sqrt((px_mm - seg_start_x) ** 2 +
                                    (py_mm - seg_start_y) ** 2)
                if seg_len > 0.05:
                    segments.append({
                        "x1_mm": round(seg_start_x, 2),
                        "y1_mm": round(seg_start_y, 2),
                        "x2_mm": round(px_mm, 2),
                        "y2_mm": round(py_mm, 2),
                        "pen_down": pen_is_down,
                    })
                    if pen_is_down:
                        draw_count += 1
                    else:
                        retract_count += 1
                pen_is_down = should_draw
                seg_start_x, seg_start_y = px_mm, py_mm

        # Close the circle — emit final segment if needed
        if seg_start_x is not None:
            # Use the first valid point on the circle as the end
            end_angle = 0
            end_x = cx_mm + r * math.cos(end_angle)
            end_y = cy_mm + r * math.sin(end_angle)
            if 0 <= end_x <= w_mm and 0 <= end_y <= h_mm:
                seg_len = math.sqrt((end_x - seg_start_x) ** 2 +
                                    (end_y - seg_start_y) ** 2)
                if seg_len > 0.05:
                    segments.append({
                        "x1_mm": round(seg_start_x, 2),
                        "y1_mm": round(seg_start_y, 2),
                        "x2_mm": round(end_x, 2),
                        "y2_mm": round(end_y, 2),
                        "pen_down": pen_is_down,
                    })
                    if pen_is_down:
                        draw_count += 1
                    else:
                        retract_count += 1

        r += step_mm

    return {
        "geometry": {
            "type": geo_type,
            "w_mm": round(w_mm, 2),
            "h_mm": round(h_mm, 2),
        },
        "segments": segments,
        "stats": {
            "total_segments": draw_count + retract_count,
            "draw_segments": draw_count,
            "retract_segments": retract_count,
        },
    }
