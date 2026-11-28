"""Centralised configuration for the dashcam perception pipeline.

All tunable thresholds for YOLO inference, IoU tracking, geometric class
correction and collision-risk colouring live here so they can be adjusted in
one place (or through environment variables) without touching the pipeline
code.

Environment variables (all optional, defaults shown):
    VAEC_YOLO_MODEL          n | s                          (default: n)
    VAEC_YOLO_CONF           confidence threshold           (default: 0.45)
    VAEC_YOLO_IOU            NMS IoU threshold             (default: 0.45)
    VAEC_YOLO_IMGSZ          inference image size           (default: 640)
    VAEC_TRACK_HISTORY        class-history length           (default: 12)
    VAEC_TRACK_HYSTERESIS     dominance margin              (default: 0.15)
    VAEC_TRUCK_CAR_ASPECT     max aspect ratio truck->car    (default: 1.5)
    VAEC_TRUCK_CAR_AREA       max relative area truck->car   (default: 0.12)
    VAEC_D_DANGER_M          danger distance (m)           (default: 15)
    VAEC_D_SAFE_M            safe distance (m)             (default: 40)
    VAEC_TTC_AEB_S           AEB TTC (s)                   (default: 1.2)
    VAEC_TTC_WARN_S          warning TTC (s)               (default: 2.5)
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]

# ---------------------------------------------------------------------------
# YOLO model selection
# ---------------------------------------------------------------------------
YOLO_MODEL = os.getenv("VAEC_YOLO_MODEL", "n").strip().lower()
MODEL_PATHS = {
    "n": PROJECT_ROOT / "models" / "yolov8n.onnx",
    "s": PROJECT_ROOT / "models" / "yolov8s.onnx",
}
DEFAULT_MODEL = MODEL_PATHS.get(YOLO_MODEL, MODEL_PATHS["n"])

# YOLOv8n ONNX (AGPL-3.0). Only the nano variant is auto-downloaded.
MODEL_URL = (
    "https://github.com/CVHub520/X-AnyLabeling/releases/download/"
    "v0.1.0/yolov8n.onnx"
)
MODEL_SHA1 = "68f864475d06e2ec4037181052739f268eeac38d"

# ---------------------------------------------------------------------------
# Inference thresholds (configurable, no longer hard-coded)
# ---------------------------------------------------------------------------
CONFIDENCE_THRESHOLD = float(os.getenv("VAEC_YOLO_CONF", "0.45"))
NMS_THRESHOLD = float(os.getenv("VAEC_YOLO_IOU", "0.45"))
IMGSZ = int(os.getenv("VAEC_YOLO_IMGSZ", "640"))

# COCO classes kept for the driving use-case.
VEHICLE_CLASSES = {2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
REAL_WIDTH_M = {"car": 1.8, "motorcycle": 0.8, "bus": 2.55, "truck": 2.5}

# ---------------------------------------------------------------------------
# Analysis geometry
# ---------------------------------------------------------------------------
ANALYSIS_WIDTH = 960
ANALYSIS_HEIGHT = 540
DETECTION_FPS = 6.0

FOCAL_PX = 700.0
DASH_PERIOD_M = 13.0
EGO_LANE_MIN_X = 0.38
EGO_LANE_MAX_X = 0.62

# ---------------------------------------------------------------------------
# Tracking / class stabilisation
# ---------------------------------------------------------------------------
TRACK_HISTORY = int(os.getenv("VAEC_TRACK_HISTORY", "12"))
TRACK_HYSTERESIS = float(os.getenv("VAEC_TRACK_HYSTERESIS", "0.15"))

# ---------------------------------------------------------------------------
# Geometric class correction (truck -> car)
# ---------------------------------------------------------------------------
TRUCK_CAR_ASPECT_RATIO_MAX = float(os.getenv("VAEC_TRUCK_CAR_ASPECT", "1.5"))
TRUCK_CAR_RELATIVE_AREA_MAX = float(os.getenv("VAEC_TRUCK_CAR_AREA", "0.12"))

# ---------------------------------------------------------------------------
# Collision-risk thresholds (also used by the ADAS ECU and the UI)
# ---------------------------------------------------------------------------
D_DANGER_M = float(os.getenv("VAEC_D_DANGER_M", "15.0"))
D_SAFE_M = float(os.getenv("VAEC_D_SAFE_M", "40.0"))
TTC_AEB_S = float(os.getenv("VAEC_TTC_AEB_S", "1.2"))
TTC_WARN_S = float(os.getenv("VAEC_TTC_WARN_S", "2.5"))
RISK_HYSTERESIS_M = float(os.getenv("VAEC_RISK_HYSTERESIS_M", "5.0"))
RISK_HYSTERESIS_TTC_S = float(os.getenv("VAEC_RISK_HYSTERESIS_TTC_S", "0.5"))