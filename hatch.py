"""
Hatch generation engine — strategy registry, clipping, toolpath generation.

Strategies are registered with the @register_strategy decorator and must return:
    {"geometry": {...}, "segments": [...], "stats": {...}}

See examples/circle_hatch.py for how to add a custom strategy.
"""

import math

import numpy as np

# ---------------------------------------------------------------------------
# Strategy registry
# ---------------------------------------------------------------------------

STRATEGIES = {}


def register_strategy(name):
    """Decorator to register a hatch strategy function."""
    def decorator(fn):
        STRATEGIES[name] = fn
        return fn
    return decorator


# ---------------------------------------------------------------------------
# Clipping helpers
# ---------------------------------------------------------------------------

def clip_line_to_rect(x1, y1, x2, y2, w, h):
    """Clip a line segment to a rectangle [0,0]-[w,h] using Cohen-Sutherland."""
    INSIDE, LEFT, RIGHT, BOTTOM, TOP = 0, 1, 2, 4, 8

    def code(x, y):
        c = INSIDE
        if x < 0: c |= LEFT
        elif x > w: c |= RIGHT
        if y < 0: c |= BOTTOM
        elif y > h: c |= TOP
        return c

    c1, c2 = code(x1, y1), code(x2, y2)
    for _ in range(20):
        if not (c1 | c2):
            return x1, y1, x2, y2
        if c1 & c2:
            return None
        c = c1 or c2
        if c & TOP:
            x = x1 + (x2 - x1) * (h - y1) / (y2 - y1); y = h
        elif c & BOTTOM:
            x = x1 + (x2 - x1) * (0 - y1) / (y2 - y1); y = 0
        elif c & RIGHT:
            y = y1 + (y2 - y1) * (w - x1) / (x2 - x1); x = w
        elif c & LEFT:
            y = y1 + (y2 - y1) * (0 - x1) / (x2 - x1); x = 0
        if c == c1:
            x1, y1, c1 = x, y, code(x, y)
        else:
            x2, y2, c2 = x, y, code(x, y)
    return None


def clip_line_to_circle(x1, y1, x2, y2, cx, cy, r):
    """Clip a line segment to a circle. Returns clipped (x1,y1,x2,y2) or None."""
    dx, dy = x2 - x1, y2 - y1
    fx, fy = x1 - cx, y1 - cy
    a = dx * dx + dy * dy
    if a < 1e-12:
        return None
    b = 2 * (fx * dx + fy * dy)
    c = fx * fx + fy * fy - r * r
    disc = b * b - 4 * a * c
    if disc < 0:
        return None
    disc = math.sqrt(disc)
    t1 = (-b - disc) / (2 * a)
    t2 = (-b + disc) / (2 * a)
    t1 = max(0, t1)
    t2 = min(1, t2)
    if t1 >= t2:
        return None
    return (x1 + t1 * dx, y1 + t1 * dy, x1 + t2 * dx, y1 + t2 * dy)


# ---------------------------------------------------------------------------
# Gap post-processing
# ---------------------------------------------------------------------------

def _seg_len(seg):
    """Length of a segment in mm."""
    return math.sqrt((seg["x2_mm"] - seg["x1_mm"]) ** 2 +
                     (seg["y2_mm"] - seg["y1_mm"]) ** 2)


def _process_gaps(raw_segs, min_gap, target_gap):
    """
    Post-process a single hatch line's segments:
    - Gaps (pen_up segments) shorter than min_gap: merge with neighbours
      (draw straight through the gap).
    - Gaps >= min_gap: extend both neighbouring draw segments so the gap
      widens to target_gap (each side shrinks by (gap - target_gap) / 2,
      but since we *extend* the draw segments into the gap the remaining
      travel shrinks).
    """
    if len(raw_segs) < 2:
        return raw_segs

    # Pass 1: merge small gaps — iterate and build a new list where
    # pen_up segments < min_gap are converted to pen_down and then
    # adjacent pen_down segments are fused.
    merged = []
    for seg in raw_segs:
        if not seg["pen_down"] and _seg_len(seg) < min_gap:
            # Convert to draw — will fuse with neighbours below
            seg = dict(seg, pen_down=True)
        merged.append(seg)

    # Fuse consecutive pen_down segments
    fused = [merged[0]]
    for seg in merged[1:]:
        prev = fused[-1]
        if seg["pen_down"] and prev["pen_down"]:
            # Extend previous segment's endpoint to this segment's endpoint
            prev["x2_mm"] = seg["x2_mm"]
            prev["y2_mm"] = seg["y2_mm"]
        else:
            fused.append(seg)

    # Pass 2: widen gaps that are between min_gap and target_gap to
    # target_gap by extending draw segments on each side. Gaps already
    # larger than target_gap are kept as-is.
    result = []
    for idx, seg in enumerate(fused):
        if not seg["pen_down"]:
            gap_len = _seg_len(seg)
            if gap_len < target_gap:
                # Gap is between min_gap and target_gap — widen to target_gap
                ext = (target_gap - gap_len) / 2
                dx = seg["x2_mm"] - seg["x1_mm"]
                dy = seg["y2_mm"] - seg["y1_mm"]
                ux, uy = dx / gap_len, dy / gap_len  # unit vector along gap

                # Extend previous draw segment's end forward into the gap
                if result and result[-1]["pen_down"]:
                    result[-1]["x2_mm"] -= ux * ext
                    result[-1]["y2_mm"] -= uy * ext

                # Widen the gap: move start backward, move end forward
                new_start_x = seg["x1_mm"] - ux * ext
                new_start_y = seg["y1_mm"] - uy * ext
                new_end_x = seg["x2_mm"] + ux * ext
                new_end_y = seg["y2_mm"] + uy * ext

                result.append({
                    "x1_mm": new_start_x, "y1_mm": new_start_y,
                    "x2_mm": new_end_x, "y2_mm": new_end_y,
                    "pen_down": False,
                })

                # Pull back next draw segment's start
                if idx + 1 < len(fused) and fused[idx + 1]["pen_down"]:
                    fused[idx + 1]["x1_mm"] += ux * ext
                    fused[idx + 1]["y1_mm"] += uy * ext
            else:
                # Gap is already >= target_gap — keep as-is
                result.append(seg)
        else:
            result.append(seg)

    return result


# ---------------------------------------------------------------------------
# Built-in "lines" strategy
# ---------------------------------------------------------------------------

@register_strategy("lines")
def _generate_lines(adjusted, geo_type="rect", angle_deg=33, step_mm=5,
                    threshold=128, rect_w=200, rect_h=130,
                    circle_cx=100, circle_cy=75,
                    circle_r=75, offset_mm=0,
                    min_gap_mm=5.0, target_gap_mm=8.0):
    """
    Generate parallel-line hatch toolpath from an adjusted grayscale image.

    Returns dict with 'geometry', 'segments', and 'stats'.
    Each segment: {x1_mm, y1_mm, x2_mm, y2_mm, pen_down}
    """
    h_px, w_px = adjusted.shape

    # Geometry in mm
    if geo_type == "rect":
        w_mm = max(1, rect_w + 2 * offset_mm)
        h_mm = max(1, rect_h + 2 * offset_mm)
    else:
        r_mm = max(1, circle_r + offset_mm)
        w_mm = 2 * r_mm
        h_mm = 2 * r_mm

    # Pixel-to-mm mapping
    scale_x = w_mm / w_px
    scale_y = h_mm / h_px

    angle_rad = math.radians(angle_deg)
    cos_a, sin_a = math.cos(angle_rad), math.sin(angle_rad)

    # Perpendicular direction for stepping between lines
    perp_x, perp_y = -sin_a, cos_a

    # Project bounding box onto perpendicular direction
    if geo_type == "rect":
        corners = [(0, 0), (w_mm, 0), (w_mm, h_mm), (0, h_mm)]
    else:
        cx, cy = circle_cx + offset_mm, circle_cy + offset_mm
        corners = [(cx - r_mm, cy - r_mm), (cx + r_mm, cy - r_mm),
                   (cx + r_mm, cy + r_mm), (cx - r_mm, cy + r_mm)]

    proj = [px * perp_x + py * perp_y for px, py in corners]
    p_min, p_max = min(proj), max(proj)

    segments = []
    draw_count = 0
    retract_count = 0

    # Gap handling thresholds (from parameters)
    MIN_GAP_MM = min_gap_mm
    TARGET_GAP_MM = target_gap_mm

    d = p_min
    while d <= p_max:
        base_x = d * perp_x
        base_y = d * perp_y

        diag = math.sqrt(w_mm ** 2 + h_mm ** 2)
        lx1 = base_x - diag * cos_a
        ly1 = base_y - diag * sin_a
        lx2 = base_x + diag * cos_a
        ly2 = base_y + diag * sin_a

        if geo_type == "rect":
            clipped = clip_line_to_rect(lx1, ly1, lx2, ly2, w_mm, h_mm)
        else:
            clipped = clip_line_to_circle(lx1, ly1, lx2, ly2,
                                          circle_cx, circle_cy, r_mm)
        if clipped is None:
            d += step_mm
            continue

        cx1, cy1, cx2, cy2 = clipped
        line_len = math.sqrt((cx2 - cx1) ** 2 + (cy2 - cy1) ** 2)
        if line_len < 0.1:
            d += step_mm
            continue

        n_samples = max(2, int(line_len / 0.5))
        pen_is_down = False
        seg_start_x, seg_start_y = cx1, cy1

        # Collect raw segments for this hatch line
        raw_segs = []

        for i in range(n_samples + 1):
            t = i / n_samples
            sx_mm = cx1 + t * (cx2 - cx1)
            sy_mm = cy1 + t * (cy2 - cy1)

            if geo_type == "rect":
                px_x = sx_mm / scale_x
                px_y = sy_mm / scale_y
            else:
                px_x = (sx_mm - (circle_cx - r_mm)) / (2 * r_mm) * w_px
                px_y = (sy_mm - (circle_cy - r_mm)) / (2 * r_mm) * h_px

            px_x = int(np.clip(px_x, 0, w_px - 1))
            px_y = int(np.clip(px_y, 0, h_px - 1))
            brightness = int(adjusted[px_y, px_x])
            should_draw = brightness < threshold

            if i == 0:
                pen_is_down = should_draw
                seg_start_x, seg_start_y = sx_mm, sy_mm
                continue

            if should_draw != pen_is_down or i == n_samples:
                seg_end_x, seg_end_y = sx_mm, sy_mm
                seg_len = math.sqrt((seg_end_x - seg_start_x) ** 2 +
                                    (seg_end_y - seg_start_y) ** 2)
                if seg_len > 0.05:
                    raw_segs.append({
                        "x1_mm": seg_start_x,
                        "y1_mm": seg_start_y,
                        "x2_mm": seg_end_x,
                        "y2_mm": seg_end_y,
                        "pen_down": pen_is_down,
                    })
                pen_is_down = should_draw
                seg_start_x, seg_start_y = sx_mm, sy_mm

        # Post-process: merge small gaps, widen large gaps
        processed = _process_gaps(raw_segs, MIN_GAP_MM, TARGET_GAP_MM)

        for seg in processed:
            seg["x1_mm"] = round(seg["x1_mm"], 2)
            seg["y1_mm"] = round(seg["y1_mm"], 2)
            seg["x2_mm"] = round(seg["x2_mm"], 2)
            seg["y2_mm"] = round(seg["y2_mm"], 2)
            segments.append(seg)
            if seg["pen_down"]:
                draw_count += 1
            else:
                retract_count += 1

        d += step_mm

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


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def generate_hatch(adjusted, strategy="lines", **kwargs):
    """
    Dispatch hatch generation to a registered strategy.

    All keyword arguments are forwarded to the strategy function.
    """
    fn = STRATEGIES.get(strategy)
    if fn is None:
        available = ", ".join(STRATEGIES.keys()) or "(none)"
        raise ValueError(f"Unknown hatch strategy '{strategy}'. Available: {available}")
    return fn(adjusted, **kwargs)
