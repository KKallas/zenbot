"""
Robot API routes — connect, disconnect, draw, stop, speed, position.
"""

import threading

from flask import Blueprint, request, jsonify, session

import robot
from store import get_store

api_robot_bp = Blueprint("api_robot", __name__)


@api_robot_bp.route("/api/robot/connect", methods=["POST"])
def robot_connect():
    p = request.get_json(force=True)
    ip = p.get("ip", "192.168.1.6")

    ok, err = robot.connect(ip)
    if not ok:
        return jsonify({"error": err}), 409 if "Already" in err else 502
    return jsonify({"ok": True, "ip": ip})


@api_robot_bp.route("/api/robot/disconnect", methods=["POST"])
def robot_disconnect():
    ok, err = robot.disconnect()
    if not ok:
        return jsonify({"error": err}), 409
    return jsonify({"ok": True})


@api_robot_bp.route("/api/robot/status")
def robot_status():
    since = request.args.get("log_since", 0, type=int)
    return jsonify(robot.get_status(log_since=since))


@api_robot_bp.route("/api/robot/read_position", methods=["POST"])
def robot_read_position():
    pose, err = robot.read_position()
    if err:
        code = 409 if "Not connected" in err else 500
        return jsonify({"error": err}), code
    return jsonify({"origin": pose})


@api_robot_bp.route("/api/robot/draw", methods=["POST"])
def robot_draw():
    p = request.get_json(force=True)
    mode = p.get("mode", "hatch")

    store = get_store(create=False)

    if mode == "hatch" and (not store or not store.get("last_hatch")):
        return jsonify({"error": "No hatch data. Generate hatch first."}), 400

    draw_params = dict(p)
    if store:
        last = store.get("last_hatch", {})
        geo = last.get("geometry", {})
        draw_params.setdefault("rect_w", geo.get("w_mm", 200))
        draw_params.setdefault("rect_h", geo.get("h_mm", 150))

    ok, err = robot.start_draw(mode, draw_params, store or {})
    if not ok:
        return jsonify({"error": err}), 409
    return jsonify({"ok": True, "mode": mode})


@api_robot_bp.route("/api/robot/stop", methods=["POST"])
def robot_stop():
    ok, err = robot.stop_draw()
    if not ok:
        code = 409 if "Not connected" in err else 500
        return jsonify({"error": err}), code
    return jsonify({"ok": True})


@api_robot_bp.route("/api/robot/speed", methods=["POST"])
def robot_speed():
    p = request.get_json(force=True)
    speed = p.get("speed", 25)

    ok, err = robot.set_speed(speed)
    if not ok:
        code = 409 if "Not connected" in err else 500
        return jsonify({"error": err}), code
    return jsonify({"ok": True, "speed": max(1, min(100, int(speed)))})


@api_robot_bp.route("/api/robot/goto", methods=["POST"])
def robot_goto():
    p = request.get_json(force=True)
    x = float(p.get("x", 200))
    y = float(p.get("y", 0))
    z = float(p.get("z", 0))
    r = float(p.get("r", 0))

    ok, err = robot.goto_position(x, y, z, r)
    if not ok:
        code = 409 if "Not connected" in err or "Cannot" in err else 500
        return jsonify({"error": err}), code
    return jsonify({"ok": True})
