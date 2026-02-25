"""
Zenbot — 3-step image hatching tool for Dobot robot arm.
Step 1: Load image
Step 2: Tune tones (curve editor) + configure hatch geometry
Step 3: Draw on robot (rectangle, circle, or hatched image)
"""

import base64
import math
import os
import re
import sys
import threading
from time import sleep

import io
import numpy as np
import cv2
from PIL import Image, ImageOps
from flask import Flask, request, jsonify, render_template, session

# Dobot SDK
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "TCP-IP-4Axis-Python"))
from dobot_api import DobotApiDashboard, DobotApi, DobotApiMove, MyType

app = Flask(__name__)
app.secret_key = "zenbot-hatch-dev"

# In-memory store (single-user dev server)
_store = {}  # session_id -> {"gray": np.array, "adjusted": np.array, "last_hatch": dict}

IMG_W, IMG_H = 640, 480

# ---------------------------------------------------------------------------
# Robot connection state (single-user dev server)
# ---------------------------------------------------------------------------

_robot = {
    "dashboard": None,
    "move": None,
    "feed": None,
    "feed_thread": None,
    "connected": False,
    "ip": "192.168.1.6",
    "current_actual": None,
    "drawing": False,
    "draw_progress": {"current": 0, "total": 0, "status": "idle"},
    "log": [],  # list of log message strings
}
_robot_lock = threading.Lock()
MAX_LOG = 200


def _log(msg):
    """Append a message to the robot log (thread-safe)."""
    import datetime
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    with _robot_lock:
        _robot["log"].append(f"[{ts}] {msg}")
        if len(_robot["log"]) > MAX_LOG:
            _robot["log"] = _robot["log"][-MAX_LOG:]


def _feed_reader(feed):
    """Background daemon: reads real-time feedback from robot feed port."""
    has_read = 0
    while True:
        try:
            data = bytes()
            while has_read < 1440:
                temp = feed.socket_dobot.recv(1440 - has_read)
                if len(temp) > 0:
                    has_read += len(temp)
                    data += temp
            has_read = 0
            info = np.frombuffer(data, dtype=MyType)
            if hex(info["test_value"][0]) == "0x123456789abcdef":
                with _robot_lock:
                    _robot["current_actual"] = info["tool_vector_actual"][0]
        except Exception:
            break
        sleep(0.001)


def _update_progress(current):
    with _robot_lock:
        _robot["draw_progress"]["current"] = current


def _current_pos():
    """Return current (x, y, z, r) from feed thread, or None."""
    with _robot_lock:
        pos = _robot["current_actual"]
    if pos is None:
        return None
    return (float(pos[0]), float(pos[1]), float(pos[2]), float(pos[3]))


def _lift_z(move_api, z_retract, r):
    """Lift Z to retract height at current XY position (Z first, no XY movement)."""
    pos = _current_pos()
    if pos is None:
        return
    cx, cy, _, _ = pos
    _log(f"Lift Z to {z_retract} at ({cx:.1f},{cy:.1f})")
    move_api.MovL(cx, cy, z_retract, r)
    _wait_arrive((cx, cy, z_retract, r))


def _wait_arrive(target, tolerance=1.0, timeout=30):
    """Block until the TCP is within tolerance mm of target (x,y,z,r). Uses feed thread data."""
    import time
    deadline = time.time() + timeout
    last_pos = None
    while time.time() < deadline:
        with _robot_lock:
            pos = _robot["current_actual"]
            if not _robot["drawing"] and not _robot["connected"]:
                raise RuntimeError("Robot disconnected while waiting for move to complete")
        if pos is not None:
            last_pos = pos
            if all(abs(float(pos[i]) - target[i]) < tolerance for i in range(len(target))):
                return
        sleep(0.02)

    # Timeout — check for robot alarms and build a readable error
    tx, ty, tz, _ = target
    alarm_info = ""
    try:
        dashboard = _robot.get("dashboard")
        if dashboard:
            err = dashboard.GetErrorID()
            alarm_info = f" Alarms: {err}"
    except Exception:
        pass

    if last_pos is not None:
        cx, cy, cz, _ = [round(float(last_pos[i]), 1) for i in range(4)]
        diff = [round(abs(float(last_pos[i]) - target[i]), 1) for i in range(4)]
        msg = (f"Timed out after {timeout}s waiting to reach "
               f"({tx:.1f}, {ty:.1f}, {tz:.1f}). "
               f"Current pos: ({cx}, {cy}, {cz}). "
               f"Distance: X={diff[0]} Y={diff[1]} Z={diff[2]}mm.{alarm_info}")
    else:
        msg = (f"Timed out after {timeout}s — no position data from feed. "
               f"Target was ({tx:.1f}, {ty:.1f}, {tz:.1f}).{alarm_info}")
    _log(msg)
    raise RuntimeError(msg)


# ---------------------------------------------------------------------------
# Drawing execution (background thread)
# ---------------------------------------------------------------------------

def _execute_draw(mode, params, store_data):
    """Background thread: executes drawing commands on the robot."""
    move_api = _robot["move"]
    dashboard = _robot["dashboard"]

    # Center point from UI inputs
    ox = float(params.get("center_x", 200))
    oy = float(params.get("center_y", 0))
    oz = float(params.get("center_z", 0))
    r0 = 0

    # Z levels are relative to center Z
    z_offset = float(params.get("z_offset", 0))
    z_pullaway = float(params.get("z_pullaway", 10))
    abs_z_draw = oz + z_offset
    abs_z_retract = oz + z_pullaway

    _log(f"Draw start: mode={mode} center=({ox},{oy},{oz}) z_draw={abs_z_draw} (offset={z_offset}) z_retract={abs_z_retract} (pullaway={z_pullaway})")

    # Check robot mode and errors before starting
    try:
        mode_resp = dashboard.RobotMode()
        _log(f"RobotMode: {mode_resp}")
        err_resp = dashboard.GetErrorID()
        _log(f"GetErrorID: {err_resp}")
    except Exception as e:
        _log(f"Pre-check failed: {e}")

    try:
        # Lift Z first, then move XY to center at pullaway height
        _lift_z(move_api, abs_z_retract, r0)
        _log(f"Moving to home ({ox},{oy},{abs_z_retract})...")
        move_api.MovJ(ox, oy, abs_z_retract, r0)
        _wait_arrive((ox, oy, abs_z_retract, r0))
        _log("At home.")

        if mode == "line":
            _draw_line(move_api, ox, oy, abs_z_draw, abs_z_retract, r0, params)
        elif mode == "rect":
            _draw_rectangle(move_api, ox, oy, abs_z_draw, abs_z_retract, r0, params)
        elif mode == "circle":
            _draw_circle(move_api, ox, oy, abs_z_draw, abs_z_retract, r0, params)
        elif mode == "hatch":
            _draw_hatch(move_api, ox, oy, abs_z_draw, abs_z_retract, r0, store_data)

        # Return to home: lift Z first, then move XY
        _log("Returning to home...")
        _lift_z(move_api, abs_z_retract, r0)
        move_api.MovJ(ox, oy, abs_z_retract, r0)
        _wait_arrive((ox, oy, abs_z_retract, r0))

        _log("Draw complete")
        with _robot_lock:
            _robot["draw_progress"]["status"] = "done"
    except Exception as e:
        _log(f"Draw error: {e}")
        with _robot_lock:
            _robot["draw_progress"]["status"] = f"error: {e}"
    finally:
        with _robot_lock:
            _robot["drawing"] = False


def _draw_lines(move_api, points, z_draw, z_retract, r,
                label="shape", pen_down=True, pen_up=True):
    """
    Draw connected line segments through a list of (x,y) points.
    pen_down=True: approach first point at retract height then lower to draw height.
    pen_up=True:   lift to retract height after last point.
    Set either to False when chaining multiple calls (e.g. hatch segments).
    """
    n = len(points)
    if n < 2:
        raise ValueError(f"Need at least 2 points, got {n}")

    x0, y0 = points[0]

    # 1) Approach + pen down: lift Z at current pos, move XY, lower Z
    if pen_down:
        _lift_z(move_api, z_retract, r)
        _log(f"Move to ({x0:.1f},{y0:.1f}) at z={z_retract}")
        move_api.MovJ(x0, y0, z_retract, r)
        _wait_arrive((x0, y0, z_retract, r))
        _log(f"Pen down to z={z_draw}")
        move_api.MovL(x0, y0, z_draw, r)
        _wait_arrive((x0, y0, z_draw, r))

    # 2) Draw each segment
    for idx, (px, py) in enumerate(points[1:], 1):
        _log(f"{label} seg {idx}/{n-1}: -> ({px:.1f},{py:.1f})")
        move_api.MovL(px, py, z_draw, r)
        _wait_arrive((px, py, z_draw, r))

    # 3) Pen up
    if pen_up:
        lx, ly = points[-1]
        _log(f"Pen up at ({lx:.1f},{ly:.1f}) to z={z_retract}")
        move_api.MovL(lx, ly, z_retract, r)
        _wait_arrive((lx, ly, z_retract, r))


def _draw_line(move_api, ox, oy, z_draw, z_retract, r, params):
    x1 = ox + float(params.get("line_x1", 0))
    y1 = oy + float(params.get("line_y1", 0))
    x2 = ox + float(params.get("line_x2", 50))
    y2 = oy + float(params.get("line_y2", 0))
    points = [(x1, y1), (x2, y2)]
    _log(f"Line: ({x1},{y1}) -> ({x2},{y2})")
    _draw_lines(move_api, points, z_draw, z_retract, r, label="line")


def _draw_rectangle(move_api, ox, oy, z_draw, z_retract, r, params):
    w = float(params.get("rect_w", 200))
    h = float(params.get("rect_h", 130))

    # 4 corners centered on (ox, oy), closed back to start = 5 points
    points = [
        (ox - w/2, oy - h/2),
        (ox + w/2, oy - h/2),
        (ox + w/2, oy + h/2),
        (ox - w/2, oy + h/2),
        (ox - w/2, oy - h/2),  # close
    ]
    _log(f"Rectangle: {w}x{h}mm centered on ({ox},{oy})")
    _draw_lines(move_api, points, z_draw, z_retract, r, label="rectangle")


def _draw_circle(move_api, ox, oy, z_draw, z_retract, r, params):
    radius = float(params.get("circle_r", 75))
    n_segments = 32

    # 32 points around the circle + close back to start = 33 points
    points = []
    for i in range(n_segments + 1):
        angle = 2 * math.pi * i / n_segments
        px = ox + radius * math.cos(angle)
        py = oy + radius * math.sin(angle)
        points.append((px, py))

    _log(f"Circle: r={radius}mm, {n_segments} segments, centered on ({ox},{oy})")
    _draw_lines(move_api, points, z_draw, z_retract, r, label="circle")


def _draw_hatch(move_api, ox, oy, z_draw, z_retract, r, store_data):
    hatch_result = store_data.get("last_hatch")
    if not hatch_result:
        raise ValueError("No hatch data. Generate hatch first in Panel 2.")

    segments = hatch_result.get("segments", [])
    total = len(segments)
    if total == 0:
        raise ValueError("Hatch has 0 segments. Check threshold / image.")

    # Hatch segments are in local coords (0,0 = bottom-left of geometry).
    # Center point is the center, so offset by -w/2, -h/2.
    geo = hatch_result.get("geometry", {})
    hw = geo.get("w_mm", 0) / 2
    hh = geo.get("h_mm", 0) / 2
    base_x = ox - hw
    base_y = oy - hh

    with _robot_lock:
        _robot["draw_progress"] = {"current": 0, "total": total, "status": "drawing hatch"}

    _log(f"Hatch: {total} segments, base=({base_x:.1f},{base_y:.1f})")

    for i, seg in enumerate(segments):
        with _robot_lock:
            if not _robot["drawing"]:
                break

        p1 = (base_x + seg["x1_mm"], base_y + seg["y1_mm"])
        p2 = (base_x + seg["x2_mm"], base_y + seg["y2_mm"])

        if seg["pen_down"]:
            # Draw: approach start, draw to end, don't retract (next seg handles it)
            _draw_lines(move_api, [p1, p2], z_draw, z_retract, r,
                        pen_down=True, pen_up=False)
        else:
            # Travel: lift, move at retract height, don't pen down
            _draw_lines(move_api, [p1, p2], z_retract, z_retract, r,
                        pen_down=True, pen_up=False)

        _update_progress(i + 1)

    # Final pen up + retract to center
    _log("Hatch done, retracting to center")
    move_api.MovL(ox, oy, z_retract, r)
    _wait_arrive((ox, oy, z_retract, r))


# ---------------------------------------------------------------------------
# Tone curve
# ---------------------------------------------------------------------------

def build_lut(curve_points):
    """Build a 256-entry LUT from control points [[in, out], ...]."""
    pts = sorted(curve_points, key=lambda p: p[0])
    xs = np.array([p[0] for p in pts], dtype=np.float64)
    ys = np.array([p[1] for p in pts], dtype=np.float64)
    lut = np.interp(np.arange(256), xs, ys)
    return np.clip(lut, 0, 255).astype(np.uint8)


# ---------------------------------------------------------------------------
# Hatch generation
# ---------------------------------------------------------------------------

def compute_rect_mm(img_w, img_h, max_w=200, max_h=150, offset=0):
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


def generate_hatch(adjusted, geo_type="rect", angle_deg=33, step_mm=5,
                   threshold=128, rect_w=200, rect_h=130,
                   circle_cx=100, circle_cy=75,
                   circle_r=75, offset_mm=0):
    """
    Generate hatch toolpath from an adjusted grayscale image.

    Returns dict with 'segments' list and 'stats'.
    Each segment: {x1_mm, y1_mm, x2_mm, y2_mm, z_mm, pen_down}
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
                    segments.append({
                        "x1_mm": round(seg_start_x, 2),
                        "y1_mm": round(seg_start_y, 2),
                        "x2_mm": round(seg_end_x, 2),
                        "y2_mm": round(seg_end_y, 2),
                        "pen_down": pen_is_down,
                    })
                    if pen_is_down:
                        draw_count += 1
                    else:
                        retract_count += 1
                pen_is_down = should_draw
                seg_start_x, seg_start_y = sx_mm, sy_mm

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
# Routes — Image processing
# ---------------------------------------------------------------------------

def gray_to_base64(gray):
    """Encode a grayscale numpy array as a base64 PNG data URI."""
    _, buf = cv2.imencode(".png", gray)
    b64 = base64.b64encode(buf).decode("ascii")
    return f"data:image/png;base64,{b64}"


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/upload", methods=["POST"])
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
        # Fallback to raw OpenCV decode
        data = np.frombuffer(raw_bytes, np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)

    if img is None:
        return "Invalid image", 400

    # Resize to fit within IMG_W x IMG_H while preserving aspect ratio
    h, w = img.shape[:2]
    scale = min(IMG_W / w, IMG_H / h)
    new_w = int(w * scale)
    new_h = int(h * scale)
    img = cv2.resize(img, (new_w, new_h))
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    sid = session.setdefault("sid", str(id(session)))
    _store[sid] = {"gray": gray, "adjusted": gray.copy()}

    return jsonify({
        "original": gray_to_base64(img),
        "adjusted": gray_to_base64(gray),
        "width": new_w,
        "height": new_h,
    })


@app.route("/api/tune", methods=["POST"])
def tune():
    sid = session.get("sid")
    if not sid or sid not in _store:
        return jsonify({"error": "No image uploaded"}), 400

    gray = _store[sid]["gray"]
    params = request.get_json(force=True)
    curve_points = params.get("curve_points", [[0, 0], [255, 255]])

    lut = build_lut(curve_points)
    adjusted = lut[gray]
    _store[sid]["adjusted"] = adjusted

    return jsonify({"adjusted": gray_to_base64(adjusted)})


@app.route("/api/hatch", methods=["POST"])
def hatch():
    sid = session.get("sid")
    if not sid or sid not in _store:
        return jsonify({"error": "No image uploaded"}), 400

    adjusted = _store[sid]["adjusted"]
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
    )

    # Store for later robot drawing
    _store[sid]["last_hatch"] = result

    return jsonify(result)


# ---------------------------------------------------------------------------
# Routes — Robot control
# ---------------------------------------------------------------------------

@app.route("/api/robot/connect", methods=["POST"])
def robot_connect():
    with _robot_lock:
        if _robot["connected"]:
            return jsonify({"error": "Already connected"}), 409

    p = request.get_json(force=True)
    ip = p.get("ip", "192.168.1.6")

    _log(f"Connecting to {ip}...")
    try:
        dashboard = DobotApiDashboard(ip, 29999)
        move_api = DobotApiMove(ip, 30003)
        feed = DobotApi(ip, 30004)
        _log("Sockets connected")
    except Exception as e:
        _log(f"Connection failed: {e}")
        return jsonify({"error": f"Connection failed: {e}"}), 502

    # Start feed reader
    t = threading.Thread(target=_feed_reader, args=(feed,), daemon=True)
    t.start()

    # Initialize robot (matching hello_dobot.py sequence)
    try:
        resp = dashboard.ResetRobot()
        _log(f"ResetRobot: {resp}")
        sleep(1)
        resp = dashboard.ClearError()
        _log(f"ClearError(1): {resp}")
        sleep(0.5)
        resp = dashboard.ClearError()
        _log(f"ClearError(2): {resp}")
        sleep(0.5)
        resp = dashboard.EnableRobot()
        _log(f"EnableRobot: {resp}")
        sleep(3)
        mode_resp = dashboard.RobotMode()
        _log(f"RobotMode: {mode_resp}")
        resp = dashboard.SpeedFactor(25)
        _log(f"SpeedFactor(25): {resp}")
        _log("Ready.")
    except Exception as e:
        for conn in [dashboard, move_api, feed]:
            try:
                conn.close()
            except Exception:
                pass
        return jsonify({"error": f"Robot init failed: {e}"}), 502

    with _robot_lock:
        _robot.update({
            "dashboard": dashboard,
            "move": move_api,
            "feed": feed,
            "feed_thread": t,
            "connected": True,
            "ip": ip,
            "drawing": False,
            "draw_progress": {"current": 0, "total": 0, "status": "idle"},
        })

    return jsonify({"ok": True, "ip": ip})


@app.route("/api/robot/disconnect", methods=["POST"])
def robot_disconnect():
    with _robot_lock:
        if not _robot["connected"]:
            return jsonify({"error": "Not connected"}), 409
        if _robot["drawing"]:
            return jsonify({"error": "Cannot disconnect while drawing"}), 409

    dashboard = _robot["dashboard"]
    move_api = _robot["move"]
    feed = _robot["feed"]

    try:
        dashboard.DisableRobot()
        sleep(0.5)
    except Exception:
        pass

    for conn in [dashboard, move_api, feed]:
        try:
            conn.close()
        except Exception:
            pass

    with _robot_lock:
        _robot.update({
            "dashboard": None, "move": None, "feed": None,
            "feed_thread": None, "connected": False,
            "current_actual": None,
            "drawing": False,
            "draw_progress": {"current": 0, "total": 0, "status": "idle"},
        })

    return jsonify({"ok": True})


@app.route("/api/robot/status")
def robot_status():
    since = request.args.get("log_since", 0, type=int)
    with _robot_lock:
        connected = _robot["connected"]
        pos = None
        if _robot["current_actual"] is not None:
            p = _robot["current_actual"]
            pos = {
                "x": round(float(p[0]), 2),
                "y": round(float(p[1]), 2),
                "z": round(float(p[2]), 2),
                "r": round(float(p[3]), 2),
            }
        progress = dict(_robot["draw_progress"])
        drawing = _robot["drawing"]
        log = _robot["log"][since:]
        log_total = len(_robot["log"])

    return jsonify({
        "connected": connected,
        "ip": _robot["ip"],
        "position": pos,
        "drawing": drawing,
        "progress": progress,
        "log": log,
        "log_total": log_total,
    })


@app.route("/api/robot/read_position", methods=["POST"])
def robot_read_position():
    with _robot_lock:
        if not _robot["connected"]:
            return jsonify({"error": "Not connected"}), 409
        dashboard = _robot["dashboard"]

    try:
        raw = dashboard.GetPose()
        _log(f"GetPose raw: {raw}")
        # Response: "0,{x},{y},{z},{r},{j1},{j2},{j3},{j4}}"
        numbers = re.findall(r'-?[\d.]+', str(raw))
        if len(numbers) < 5:
            _log(f"GetPose unexpected: {raw}")
            return jsonify({"error": f"Unexpected GetPose response: {raw}"}), 500
        pose = {
            "x": round(float(numbers[1]), 2),
            "y": round(float(numbers[2]), 2),
            "z": round(float(numbers[3]), 2),
            "r": round(float(numbers[4]), 2),
        }
    except Exception as e:
        return jsonify({"error": f"GetPose failed: {e}"}), 500

    return jsonify({"origin": pose})


@app.route("/api/robot/draw", methods=["POST"])
def robot_draw():
    with _robot_lock:
        if not _robot["connected"]:
            return jsonify({"error": "Not connected"}), 409
        if _robot["drawing"]:
            return jsonify({"error": "Already drawing"}), 409
    p = request.get_json(force=True)
    mode = p.get("mode", "hatch")

    # Get stored hatch data for the current session
    sid = session.get("sid")
    store_data = _store.get(sid, {}) if sid else {}

    if mode == "hatch" and not store_data.get("last_hatch"):
        return jsonify({"error": "No hatch data. Generate hatch first."}), 400

    # Gather params — center + offsets come from UI, geometry from last hatch
    draw_params = dict(p)
    if sid and sid in _store:
        last = _store[sid].get("last_hatch", {})
        geo = last.get("geometry", {})
        draw_params.setdefault("rect_w", geo.get("w_mm", 200))
        draw_params.setdefault("rect_h", geo.get("h_mm", 150))

    with _robot_lock:
        _robot["drawing"] = True
        _robot["draw_progress"] = {"current": 0, "total": 0, "status": "starting"}

    t = threading.Thread(
        target=_execute_draw,
        args=(mode, draw_params, store_data),
        daemon=True,
    )
    t.start()

    return jsonify({"ok": True, "mode": mode})


@app.route("/api/robot/stop", methods=["POST"])
def robot_stop():
    with _robot_lock:
        if not _robot["connected"]:
            return jsonify({"error": "Not connected"}), 409
        dashboard = _robot["dashboard"]

    try:
        dashboard.ResetRobot()
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    with _robot_lock:
        _robot["drawing"] = False
        _robot["draw_progress"]["status"] = "stopped"

    return jsonify({"ok": True})


@app.route("/api/robot/speed", methods=["POST"])
def robot_speed():
    with _robot_lock:
        if not _robot["connected"]:
            return jsonify({"error": "Not connected"}), 409
        dashboard = _robot["dashboard"]

    p = request.get_json(force=True)
    speed = max(1, min(100, int(p.get("speed", 25))))

    try:
        dashboard.SpeedFactor(speed)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

    return jsonify({"ok": True, "speed": speed})


@app.route("/api/robot/goto", methods=["POST"])
def robot_goto():
    with _robot_lock:
        if not _robot["connected"]:
            return jsonify({"error": "Not connected"}), 409
        if _robot["drawing"]:
            return jsonify({"error": "Cannot move while drawing"}), 409
        move_api = _robot["move"]

    p = request.get_json(force=True)
    x = float(p.get("x", 200))
    y = float(p.get("y", 0))
    z = float(p.get("z", 0))
    r = float(p.get("r", 0))

    _log(f"GoTo: ({x},{y},{z},{r})")
    try:
        move_api.MovJ(x, y, z, r)
    except Exception as e:
        _log(f"GoTo failed: {e}")
        return jsonify({"error": str(e)}), 500

    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(debug=True, port=5000)
