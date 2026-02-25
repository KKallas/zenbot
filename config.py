"""
Zenbot configuration — constants and Dobot SDK imports.
"""

import os
import sys

# Dobot TCP-IP SDK (expected as sibling directory)
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "TCP-IP-4Axis-Python"))
from dobot_api import DobotApiDashboard, DobotApi, DobotApiMove, MyType  # noqa: E402, F401

# Image processing
IMG_W, IMG_H = 640, 480

# Robot defaults
DEFAULT_ROBOT_IP = "192.168.1.6"
MAX_LOG = 200
