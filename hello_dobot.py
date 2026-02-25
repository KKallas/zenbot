"""
Hello World for Dobot MG400 / M1Pro
- Connects to the robot
- Enables and clears errors
- Moves to a home position
- Moves 2cm (20mm) to the left (Y+ direction)
- Disables and disconnects
"""

import sys
import os
import threading
from time import sleep
import numpy as np

# Add the Dobot SDK to the path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "TCP-IP-4Axis-Python"))
from dobot_api import DobotApiDashboard, DobotApi, DobotApiMove, MyType

# --- Configuration ---
ROBOT_IP = "192.168.1.6"
DASHBOARD_PORT = 29999
MOVE_PORT = 30003
FEED_PORT = 30004

# Home position (safe default for MG400 — adjust to your setup)
HOME = (200.0, 0.0, 0.0, 0.0)  # x, y, z, r in mm/degrees

# Global state from the feed thread
current_actual = None
feed_lock = threading.Lock()


def start_feed(feed: DobotApi):
    """Background thread that reads real-time feedback from the robot."""
    global current_actual
    has_read = 0
    while True:
        data = bytes()
        while has_read < 1440:
            temp = feed.socket_dobot.recv(1440 - has_read)
            if len(temp) > 0:
                has_read += len(temp)
                data += temp
        has_read = 0
        info = np.frombuffer(data, dtype=MyType)
        if hex(info["test_value"][0]) == "0x123456789abcdef":
            with feed_lock:
                current_actual = info["tool_vector_actual"][0]
        sleep(0.001)


def wait_arrive(target, tolerance=1.0):
    """Block until the TCP is within `tolerance` mm of the target [x,y,z,r]."""
    while True:
        with feed_lock:
            pos = current_actual
        if pos is not None:
            if all(abs(pos[i] - target[i]) < tolerance for i in range(4)):
                return
        sleep(0.01)


def main():
    # ---- Connect ----
    print(f"Connecting to robot at {ROBOT_IP} ...")
    dashboard = DobotApiDashboard(ROBOT_IP, DASHBOARD_PORT)
    move = DobotApiMove(ROBOT_IP, MOVE_PORT)
    feed = DobotApi(ROBOT_IP, FEED_PORT)
    print("Connected!")

    # Start the real-time feed reader
    t = threading.Thread(target=start_feed, args=(feed,), daemon=True)
    t.start()

    try:
        # ---- Reset from previous bad state ----
        print("Resetting robot ...")
        dashboard.ResetRobot()
        sleep(1)

        # Clear any lingering alarms (may need multiple attempts)
        print("Clearing errors ...")
        dashboard.ClearError()
        sleep(0.5)
        dashboard.ClearError()
        sleep(0.5)

        print("Enabling robot ...")
        dashboard.EnableRobot()
        print("Waiting for robot to be ready ...")
        sleep(3)

        # Check robot mode (should be idle = 5 when ready)
        mode = dashboard.RobotMode()
        print(f"Robot mode: {mode}")

        # Set a gentle speed (25 %)
        dashboard.SpeedFactor(25)

        # ---- Move home ----
        print(f"Moving to home position {HOME} ...")
        move.MovJ(*HOME)
        wait_arrive(HOME)
        print("At home.")

        # ---- Move 2 cm left (Y+ direction) ----
        offset_y = 20.0  # 20 mm = 2 cm
        target = (HOME[0], HOME[1] + offset_y, HOME[2], HOME[3])
        print(f"Moving 2 cm left to {target} ...")
        move.RelMovL(0, offset_y, 0, 0)
        wait_arrive(target)
        print("Move complete!")

        sleep(1)

    finally:
        # ---- Shut down ----
        print("Disabling robot ...")
        dashboard.DisableRobot()
        sleep(0.5)

        print("Closing connections ...")
        dashboard.close()
        move.close()
        feed.close()
        print("Done. Goodbye!")


if __name__ == "__main__":
    main()
