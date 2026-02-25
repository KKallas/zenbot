"""
Robot state management and drawing execution for Dobot MG400.
"""

import datetime
import math
import re
import threading
import time
from time import sleep

import numpy as np

from config import DobotApiDashboard, DobotApi, DobotApiMove, MyType, MAX_LOG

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
    "log": [],
}
_robot_lock = threading.Lock()


def _log(msg):
    """Append a message to the robot log (thread-safe)."""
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
# Drawing primitives
# ---------------------------------------------------------------------------

def _draw_lines(move_api, points, z_draw, z_retract, r,
                label="shape", pen_down=True, pen_up=True):
    """
    Draw connected line segments through a list of (x,y) points.
    pen_down=True: approach first point at retract height then lower to draw height.
    pen_up=True:   lift to retract height after last point.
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
            _draw_lines(move_api, [p1, p2], z_draw, z_retract, r,
                        pen_down=True, pen_up=False)
        else:
            _draw_lines(move_api, [p1, p2], z_retract, z_retract, r,
                        pen_down=True, pen_up=False)

        _update_progress(i + 1)

    _log("Hatch done, retracting to center")
    move_api.MovL(ox, oy, z_retract, r)
    _wait_arrive((ox, oy, z_retract, r))


# ---------------------------------------------------------------------------
# Main draw executor (background thread)
# ---------------------------------------------------------------------------

def execute_draw(mode, params, store_data):
    """Background thread: executes drawing commands on the robot."""
    move_api = _robot["move"]
    dashboard = _robot["dashboard"]

    ox = float(params.get("center_x", 200))
    oy = float(params.get("center_y", 0))
    oz = float(params.get("center_z", 0))
    r0 = 0

    z_offset = float(params.get("z_offset", 0))
    z_pullaway = float(params.get("z_pullaway", 10))
    abs_z_draw = oz + z_offset
    abs_z_retract = oz + z_pullaway

    _log(f"Draw start: mode={mode} center=({ox},{oy},{oz}) z_draw={abs_z_draw} (offset={z_offset}) z_retract={abs_z_retract} (pullaway={z_pullaway})")

    try:
        mode_resp = dashboard.RobotMode()
        _log(f"RobotMode: {mode_resp}")
        err_resp = dashboard.GetErrorID()
        _log(f"GetErrorID: {err_resp}")
    except Exception as e:
        _log(f"Pre-check failed: {e}")

    try:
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


# ---------------------------------------------------------------------------
# Connection management (called from routes)
# ---------------------------------------------------------------------------

def connect(ip):
    """Connect to robot at given IP. Returns (ok, error_msg)."""
    with _robot_lock:
        if _robot["connected"]:
            return False, "Already connected"

    _log(f"Connecting to {ip}...")
    try:
        dashboard = DobotApiDashboard(ip, 29999)
        move_api = DobotApiMove(ip, 30003)
        feed = DobotApi(ip, 30004)
        _log("Sockets connected")
    except Exception as e:
        _log(f"Connection failed: {e}")
        return False, f"Connection failed: {e}"

    t = threading.Thread(target=_feed_reader, args=(feed,), daemon=True)
    t.start()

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
        return False, f"Robot init failed: {e}"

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

    return True, None


def disconnect():
    """Disconnect from robot. Returns (ok, error_msg)."""
    with _robot_lock:
        if not _robot["connected"]:
            return False, "Not connected"
        if _robot["drawing"]:
            return False, "Cannot disconnect while drawing"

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

    return True, None


def get_status(log_since=0):
    """Return current robot status dict."""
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
        log = _robot["log"][log_since:]
        log_total = len(_robot["log"])

    return {
        "connected": connected,
        "ip": _robot["ip"],
        "position": pos,
        "drawing": drawing,
        "progress": progress,
        "log": log,
        "log_total": log_total,
    }


def read_position():
    """Read current position via GetPose. Returns (pose_dict, error_msg)."""
    with _robot_lock:
        if not _robot["connected"]:
            return None, "Not connected"
        dashboard = _robot["dashboard"]

    try:
        raw = dashboard.GetPose()
        _log(f"GetPose raw: {raw}")
        numbers = re.findall(r'-?[\d.]+', str(raw))
        if len(numbers) < 5:
            _log(f"GetPose unexpected: {raw}")
            return None, f"Unexpected GetPose response: {raw}"
        pose = {
            "x": round(float(numbers[1]), 2),
            "y": round(float(numbers[2]), 2),
            "z": round(float(numbers[3]), 2),
            "r": round(float(numbers[4]), 2),
        }
    except Exception as e:
        return None, f"GetPose failed: {e}"

    return pose, None


def start_draw(mode, params, store_data):
    """Start a drawing in a background thread. Returns (ok, error_msg)."""
    with _robot_lock:
        if not _robot["connected"]:
            return False, "Not connected"
        if _robot["drawing"]:
            return False, "Already drawing"
        _robot["drawing"] = True
        _robot["draw_progress"] = {"current": 0, "total": 0, "status": "starting"}

    t = threading.Thread(
        target=execute_draw,
        args=(mode, params, store_data),
        daemon=True,
    )
    t.start()
    return True, None


def stop_draw():
    """Emergency stop. Returns (ok, error_msg)."""
    with _robot_lock:
        if not _robot["connected"]:
            return False, "Not connected"
        dashboard = _robot["dashboard"]

    try:
        dashboard.ResetRobot()
    except Exception as e:
        return False, str(e)

    with _robot_lock:
        _robot["drawing"] = False
        _robot["draw_progress"]["status"] = "stopped"

    return True, None


def set_speed(speed):
    """Set speed factor. Returns (ok, error_msg)."""
    with _robot_lock:
        if not _robot["connected"]:
            return False, "Not connected"
        dashboard = _robot["dashboard"]

    speed = max(1, min(100, int(speed)))
    try:
        dashboard.SpeedFactor(speed)
    except Exception as e:
        return False, str(e)

    return True, None


def goto_position(x, y, z, r=0):
    """Move to position. Returns (ok, error_msg)."""
    with _robot_lock:
        if not _robot["connected"]:
            return False, "Not connected"
        if _robot["drawing"]:
            return False, "Cannot move while drawing"
        move_api = _robot["move"]

    _log(f"GoTo: ({x},{y},{z},{r})")
    try:
        move_api.MovJ(x, y, z, r)
    except Exception as e:
        _log(f"GoTo failed: {e}")
        return False, str(e)

    return True, None
