"""Video perception pipeline for the dashcam demo.

The video is the source of the metrics:
- vehicle detection with YOLOv8n (ONNX, OpenCV DNN),
- IoU tracking across sampled frames,
- lead distance from the bounding-box width (pinhole model),
- TTC from the distance derivative,
- ego speed from the lane-dash period (3 m line + 10 m gap).

No PyTorch dependency: only OpenCV DNN and NumPy.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sys
import threading
import urllib.request
from pathlib import Path
from typing import Any, Callable
from urllib.parse import quote

import cv2
import numpy as np

from . import config as _vision_config

# Expose config constants as module globals (env values captured at import;
# tests may still monkeypatch them on `analyzer`).
for _name in dir(_vision_config):
    if _name.isupper() and not _name.startswith("_"):
        globals()[_name] = getattr(_vision_config, _name)

logger = logging.getLogger(__name__)


_model_lock = threading.Lock()

# Étapes publiées avec la progression : la CLI les écrit dans son fichier
# d'état et le panneau les traduit. « failed » est l'état terminal, publié
# avec le motif d'échec.
ANALYSIS_STAGES = ("model", "detect", "speed", "write")
FAILED_STAGE = "failed"


def video_identity(path: Path) -> dict[str, int] | None:
    """Taille et mtime (ns) de la vidéo : ce que son nom seul ne dit pas.

    Un fichier remplacé sous le même nom produirait sinon une timeline
    périmée servie comme valide par le routeur vision.
    """
    try:
        stat = path.stat()
    except OSError:
        return None
    return {"size_bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def cache_mismatch(data: Any, video_path: Path) -> str | None:
    """Pourquoi ce cache ne décrit plus cette vidéo ? (None s'il est utilisable)

    Le nom seul ne suffit pas : une vidéo remplacée sous le même nom ou un
    cache écrit par un ancien format doivent mener à une réanalyse, avec un
    motif distinct pour que l'interface puisse le dire à l'utilisateur.
    """
    if not isinstance(data, dict):
        return "invalid"
    video = data.get("video")
    frames = data.get("frames")
    if not isinstance(video, dict) or not isinstance(frames, list):
        return "invalid"
    if video.get("filename") != video_path.name or not isinstance(
        video.get("url"), str
    ):
        return "source_changed"
    identity = video_identity(video_path)
    if identity is None:
        return "source_changed"
    if "size_bytes" not in video or "mtime_ns" not in video:
        return "outdated"
    if (video["size_bytes"], video["mtime_ns"]) != (
        identity["size_bytes"],
        identity["mtime_ns"],
    ):
        return "video_changed"
    # Un seul parcours : un cache d'ancien format (sans validité de vitesse)
    # est « outdated », une trame illisible est « invalid ». La recherche
    # binaire de trame suppose aussi une timeline triée : un cache incohérent
    # doit être réanalysé plutôt que servir une mauvaise image.
    try:
        times = []
        for frame in frames:
            if not isinstance(frame, dict) or "speed_valid" not in frame:
                return "outdated"
            times.append(float(frame["t"]))
    except (KeyError, TypeError, ValueError):
        return "invalid"
    if any(before > after for before, after in zip(times, times[1:])):
        return "invalid"
    return None


def progress_path_for(cache_path: Path) -> Path:
    """Fichier d'état où la CLI publie sa progression pendant l'analyse."""
    return cache_path.with_name(cache_path.name + ".progress")


def write_cache_atomic(path: Path, payload: str) -> None:
    """Écrit le cache via un temporaire renommé : jamais de fichier tronqué.

    Une analyse dure plusieurs minutes ; l'interrompre (Ctrl-C, arrêt du
    processus) ne doit pas laisser un JSON partiel que le serveur rejetterait
    et qui obligerait à tout réanalyser.
    """
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise

# Constants (PROJECT_ROOT, DEFAULT_MODEL, ...) come from backend.app.vision.config.


def _sha1(path: Path) -> str:
    digest = hashlib.sha1()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_model(model_path: Path | None = None) -> Path:
    """Retourne le modèle ONNX local, en le téléchargeant si nécessaire.

    Un fichier existant mais corrompu est remplacé. Le téléchargement est
    sérialisé et passe par un fichier temporaire pour ne jamais exposer un
    modèle partiel à OpenCV.
    """
    if model_path is None:
        model_path = _vision_config.DEFAULT_MODEL
    with _model_lock:
        if model_path.is_file():
            try:
                if _sha1(model_path) == MODEL_SHA1:
                    return model_path
            except OSError:
                pass
            model_path.unlink(missing_ok=True)

        # Only the nano variant is auto-downloaded; larger variants must be
        # provided locally (e.g. models/yolov8s.onnx) for comparison.
        if YOLO_MODEL != "n":
            raise FileNotFoundError(
                f"Modèle ONNX introuvable: {model_path}. "
                "Installez-le manuellement pour comparer les variantes."
            )

        model_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = model_path.with_suffix(model_path.suffix + ".tmp")
        try:
            with urllib.request.urlopen(MODEL_URL, timeout=120) as response:
                with temporary.open("wb") as output:
                    shutil.copyfileobj(response, output)
            if _sha1(temporary) != MODEL_SHA1:
                raise RuntimeError("Téléchargement du modèle invalide (SHA1).")
            temporary.replace(model_path)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
    return model_path

# Constants now come from backend.app.vision.config (env-overridable).

# Réglages qui changent le contenu d'une timeline : un cache produit avec
# d'autres valeurs (modèle, seuils de risque, géométrie) doit être réanalysé
# au lieu d'être servi tel quel.
_FINGERPRINT_KEYS = (
    "YOLO_MODEL",
    "MODEL_SHA1",
    "IMGSZ",
    "CONFIDENCE_THRESHOLD",
    "NMS_THRESHOLD",
    "TRACK_HISTORY",
    "TRACK_HYSTERESIS",
    "TRUCK_CAR_ASPECT_RATIO_MAX",
    "TRUCK_CAR_RELATIVE_AREA_MAX",
    "D_DANGER_M",
    "D_SAFE_M",
    "TTC_AEB_S",
    "TTC_WARN_S",
    "RISK_HYSTERESIS_M",
    "RISK_HYSTERESIS_TTC_S",
    "ANALYSIS_WIDTH",
    "ANALYSIS_HEIGHT",
    "DETECTION_FPS",
    "FOCAL_PX",
    "DASH_PERIOD_M",
    "EGO_LANE_MIN_X",
    "EGO_LANE_MAX_X",
    "VEHICLE_CLASSES",
    "REAL_WIDTH_M",
)


def analysis_fingerprint() -> str:
    """Empreinte des réglages qui influencent le contenu de la timeline.

    Stockée avec l'analyse puis comparée au chargement : modifier un seuil
    (par exemple la distance d'urgence AEB) invalide les caches existants.
    """
    settings = {key: globals()[key] for key in _FINGERPRINT_KEYS}
    payload = json.dumps(
        settings, sort_keys=True, separators=(",", ":"), default=str
    )
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def _iou(a: list[float], b: list[float]) -> float:
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _correct_geometric_class(
    label: str, box_w: float, box_h: float, frame_w: int, frame_h: int
) -> str:
    """Reclassify a truck whose box geometry is typical of a car."""
    if label != "truck":
        return label
    aspect = box_w / max(1.0, box_h)
    relative_area = (box_w * box_h) / max(1.0, frame_w * frame_h)
    if (
        aspect <= TRUCK_CAR_ASPECT_RATIO_MAX
        and relative_area <= TRUCK_CAR_RELATIVE_AREA_MAX
    ):
        return "car"
    return "truck"


def _risk_level(distance: float, ttc: float | None) -> int:
    """Risk from distance and/or TTC (0 none, 2 FCW/orange, 3 AEB/red)."""
    if distance <= D_DANGER_M or (ttc is not None and ttc <= TTC_AEB_S):
        return 3
    if distance <= D_SAFE_M or (ttc is not None and ttc <= TTC_WARN_S):
        return 2
    return 1 if ttc is not None else 0


def _apply_risk_hysteresis(
    candidate: int,
    previous: int,
    distance: float,
    ttc: float | None,
) -> int:
    """Keep the previous alert level until the safe margin is crossed."""
    if candidate >= previous:
        return candidate
    if previous >= 3 and (
        distance < D_DANGER_M + RISK_HYSTERESIS_M
        or (ttc is not None and ttc < TTC_AEB_S + RISK_HYSTERESIS_TTC_S)
    ):
        return previous
    if previous == 2 and (
        distance < D_SAFE_M + RISK_HYSTERESIS_M
        or (ttc is not None and ttc < TTC_WARN_S + RISK_HYSTERESIS_TTC_S)
    ):
        return previous
    return candidate


def _stabilize_class(history: list[tuple[str, float]], current: str) -> str:
    """Weighted majority vote over the last N detections, with hysteresis."""
    if not history:
        return current
    scores: dict[str, float] = {}
    counts: dict[str, int] = {}
    for label, confidence in history:
        scores[label] = scores.get(label, 0.0) + max(0.0, float(confidence))
        counts[label] = counts.get(label, 0) + 1
    if not scores:
        return current
    best = max(scores, key=lambda key: scores[key])
    total = sum(scores.values()) or 1.0
    current_score = scores.get(current, 0.0)
    # Hystérésis : la nouvelle classe doit dominer durablement.
    if best != current and counts.get(best, 0) >= 3 and scores[best] > (
        current_score + TRACK_HYSTERESIS * total
    ):
        return best
    return current


class YoloDetector:
    """YOLOv8n ONNX detector via OpenCV DNN."""

    def __init__(self, model_path: Path | None = None) -> None:
        if model_path is None:
            model_path = _vision_config.DEFAULT_MODEL
        if not model_path.exists():
            raise FileNotFoundError(f"Modèle ONNX introuvable: {model_path}")
        self.net = cv2.dnn.readNetFromONNX(str(model_path))
        self.net.setPreferableBackend(cv2.dnn.DNN_BACKEND_OPENCV)

    def detect(self, image: np.ndarray) -> list[dict[str, Any]]:
        # Inference geometry is configurable (VAEC_YOLO_IMGSZ). The letterbox
        # keeps the aspect ratio and pads with the YOLO grey value.
        imgsz = IMGSZ
        h, w = image.shape[:2]
        ratio = min(imgsz / w, imgsz / h)
        new_w, new_h = int(round(w * ratio)), int(round(h * ratio))
        canvas = np.full((imgsz, imgsz, 3), 114, np.uint8)
        dx, dy = (imgsz - new_w) // 2, (imgsz - new_h) // 2
        canvas[dy:dy + new_h, dx:dx + new_w] = cv2.resize(image, (new_w, new_h))

        blob = cv2.dnn.blobFromImage(
            canvas, 1 / 255.0, (imgsz, imgsz), swapRB=True, crop=False
        )
        self.net.setInput(blob)
        prediction = self.net.forward()[0]
        if prediction.shape[0] < prediction.shape[1]:
            prediction = prediction.T

        scores = prediction[:, 4:].max(axis=1)
        class_ids = prediction[:, 4:].argmax(axis=1)
        candidates = np.where(
            (scores > CONFIDENCE_THRESHOLD)
            & np.isin(class_ids, list(VEHICLE_CLASSES))
        )[0]

        boxes: list[list[int]] = []
        confidences: list[float] = []
        labels: list[str] = []
        for index in candidates:
            cx, cy, bw, bh = prediction[index, :4]
            x1 = (cx - bw / 2 - dx) / ratio
            y1 = (cy - bh / 2 - dy) / ratio
            x2 = (cx + bw / 2 - dx) / ratio
            y2 = (cy + bh / 2 - dy) / ratio
            x1, y1 = max(0, int(round(x1))), max(0, int(round(y1)))
            x2, y2 = min(w - 1, int(round(x2))), min(h - 1, int(round(y2)))
            box_w, box_h = x2 - x1, y2 - y1
            if box_w < 8 or box_h < 8:
                continue
            # Le capot et la route produisent parfois une énorme "voiture".
            if box_w > 0.55 * w and box_h > 0.45 * h:
                continue
            if y1 > 0.50 * h and box_w > 0.25 * w:
                continue
            label = _correct_geometric_class(
                VEHICLE_CLASSES[int(class_ids[index])],
                box_w,
                box_h,
                w,
                h,
            )
            boxes.append([x1, y1, box_w, box_h])
            confidences.append(float(scores[index]))
            labels.append(label)

        if not boxes:
            return []

        # OpenCV 5 returns a flat array; older versions return a tuple.
        kept = np.array(
            cv2.dnn.NMSBoxes(
                boxes, confidences, CONFIDENCE_THRESHOLD, NMS_THRESHOLD
            )
        ).flatten()

        detections = []
        for index in kept:
            x, y, bw, bh = boxes[int(index)]
            detections.append(
                {
                    "class": labels[int(index)],
                    "confidence": round(float(confidences[int(index)]), 3),
                    "box": [x, y, x + bw, y + bh],
                }
            )
        return detections


class IoUTracker:
    """Greedy IoU tracker with persistent ids."""

    def __init__(self, max_age: int = 4, iou_threshold: float = 0.25) -> None:
        self.max_age = max_age
        self.iou_threshold = iou_threshold
        self.tracks: list[dict[str, Any]] = []
        self.next_id = 1

    def update(self, detections: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for track in self.tracks:
            track["age"] += 1

        unmatched = list(range(len(detections)))

        for track in sorted(
            self.tracks, key=lambda item: item["age"]
        ):
            best_index = None
            best_iou = self.iou_threshold
            for index in unmatched:
                score = _iou(track["box"], detections[index]["box"])
                if score > best_iou:
                    best_iou = score
                    best_index = index
            if best_index is None:
                continue
            detection = detections[best_index]
            history = list(track.get("class_history", []))
            history.append((detection["class"], float(detection["confidence"])))
            history = history[-TRACK_HISTORY:]
            previous_class = track["class"]
            stable_class = _stabilize_class(history, previous_class)
            if stable_class != previous_class:
                logger.debug(
                    "Track %s changed class %s -> %s",
                    track["track_id"],
                    previous_class,
                    stable_class,
                )
            track.update(
                box=detection["box"],
                **{"class": stable_class},
                confidence=detection["confidence"],
                age=0,
                class_history=history,
            )
            unmatched.remove(best_index)

        for index in unmatched:
            detection = detections[index]
            self.tracks.append(
                {
                    "track_id": self.next_id,
                    "class": detection["class"],
                    "confidence": detection["confidence"],
                    "box": detection["box"],
                    "age": 0,
                    "class_history": [(detection["class"], float(detection["confidence"]))],
                }
            )
            self.next_id += 1

        self.tracks = [track for track in self.tracks if track["age"] <= self.max_age]
        return [
            {
                "track_id": track["track_id"],
                "class": track["class"],
                "confidence": track["confidence"],
                "box": track["box"],
            }
            for track in self.tracks
            if track["age"] == 0
        ]


def _dash_sample(gray: np.ndarray) -> float:
    """Intensity along the left lane line, used for the dash-period speed."""
    values = []
    for y in range(210, 361, 2):
        x = int(513 - 0.567 * y)
        low, high = max(0, x - 35), min(ANALYSIS_WIDTH, x + 36)
        values.append(float(np.max(gray[y, low:high])))
    return float(np.mean(values)) if values else 0.0


# Au-delà de cet écart à une fenêtre réellement mesurée, la vitesse affichée
# n'est plus qu'une interpolation, ou l'extrapolation de repli.
SPEED_VALID_MAX_GAP_S = 2.5


def _speed_series(
    signal: np.ndarray, fps: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Estimate speed from the dash period over sliding 8 s windows.

    Only periods >= 0.30 s are considered, which rejects the camera-vibration
    harmonic and keeps the 3 m + 10 m motorway pattern.

    Returns (times, speeds, valid_times). `valid_times` ne contient que les
    fenêtres qui ont réellement produit une mesure : `times` porte aussi la
    valeur de repli quand il n'y en a aucune, pour que l'appelant puisse
    signaler les trames qui ne font que l'afficher.
    """
    win = int(fps * 8)
    times: list[float] = []
    speeds: list[float] = []
    for start in range(0, max(1, len(signal) - win + 1), max(1, int(fps))):
        segment = signal[start:start + win].astype(np.float32).copy()
        if len(segment) < win:
            continue
        segment -= np.convolve(segment, np.ones(13) / 13, mode="same")
        segment[:8] = 0
        segment[-8:] = 0
        autocorr = np.correlate(segment, segment, mode="full")[len(segment) - 1:]
        autocorr /= autocorr[0] + 1e-9
        low, high = int(fps * 0.30), min(int(fps * 1.0), len(autocorr) - 1)
        peaks = [
            (lag, float(autocorr[lag]))
            for lag in range(low, high)
            if autocorr[lag] > autocorr[lag - 1]
            and autocorr[lag] > autocorr[lag + 1]
        ]
        if not peaks:
            continue
        lag, score = max(peaks, key=lambda item: item[1])
        if score < 0.08:
            continue
        speed = DASH_PERIOD_M / (lag / fps) * 3.6
        if 20.0 < speed < 180.0:
            times.append((start + win / 2) / fps)
            speeds.append(speed)

    if not speeds:
        return np.array([0.0]), np.array([90.0]), np.array([], dtype=float)

    # Median smoothing over neighbouring windows.
    smoothed = []
    for index in range(len(speeds)):
        window = speeds[max(0, index - 2):index + 3]
        smoothed.append(float(np.median(window)))
    return np.array(times), np.array(smoothed), np.array(times)


def _speed_is_valid(t: float, valid_times: np.ndarray) -> bool:
    """La vitesse de cette trame vient-elle d'une fenêtre réellement mesurée ?

    `np.interp` extrapole aux extrémités et comble les fenêtres manquantes :
    sans ce contrôle, la valeur de repli serait présentée comme une mesure.
    """
    if len(valid_times) == 0:
        return False
    if t < valid_times[0] or t > valid_times[-1]:
        return False
    index = int(np.searchsorted(valid_times, t))
    # `float()` : un scalaire NumPy produirait un `np.bool_`, que `json.dumps`
    # refuse au moment d'écrire le cache.
    before = float(valid_times[max(0, index - 1)])
    after = float(valid_times[min(len(valid_times) - 1, index)])
    return min(t - before, after - t) <= SPEED_VALID_MAX_GAP_S


def _distance_m(detection: dict[str, Any]) -> float | None:
    x1, _, x2, _ = detection["box"]
    width_px = x2 - x1
    if width_px < 8:
        return None
    real_width = REAL_WIDTH_M.get(detection["class"], 1.8)
    return round(FOCAL_PX * real_width / width_px, 1)


def _select_lead(detections: list[dict[str, Any]]) -> dict[str, Any] | None:
    best = None
    for detection in detections:
        x1, y1, x2, y2 = detection["box"]
        box_w, box_h = x2 - x1, y2 - y1
        centre_x = (x1 + x2) / 2
        if not (EGO_LANE_MIN_X * ANALYSIS_WIDTH <= centre_x <= EGO_LANE_MAX_X * ANALYSIS_WIDTH):
            continue
        # Un véhicule leader est devant, pas sur le capot ni collé au pare-brise.
        if y1 < 0.10 * ANALYSIS_HEIGHT or y2 > 0.72 * ANALYSIS_HEIGHT:
            continue
        if box_w < 10 or box_w > 0.25 * ANALYSIS_WIDTH:
            continue
        if box_h < 8 or box_h > 0.35 * ANALYSIS_HEIGHT:
            continue
        distance = _distance_m(detection)
        if distance is None or not (4.0 <= distance <= 150.0):
            continue
        candidate = {**detection, "distance_m": distance}
        if best is None or distance < best["distance_m"]:
            best = candidate
    return best


def analyze(
    video_path: Path,
    output_path: Path | None = None,
    model_path: Path | None = None,
    progress_cb: Callable[[float], None] | None = None,
    stage_cb: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run the full perception pass and return a JSON-serialisable timeline.

    `stage_cb` reçoit les étapes de `ANALYSIS_STAGES` : charger le modèle et
    estimer la vitesse durent longtemps sans nouveau pourcentage, et l'appelant
    doit pouvoir le dire à l'utilisateur.
    """
    if model_path is None:
        model_path = _vision_config.DEFAULT_MODEL
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Impossible d'ouvrir la vidéo: {video_path}")

    source_fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    duration_s = frame_count / source_fps if frame_count else 0.0
    det_step = max(1, int(round(source_fps / DETECTION_FPS)))

    if stage_cb:
        stage_cb("model")
    detector = YoloDetector(ensure_model(model_path))
    if stage_cb:
        stage_cb("detect")
    tracker = IoUTracker()
    dash_signal: list[float] = []
    frames: list[dict[str, Any]] = []
    index = 0

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        small = cv2.resize(frame, (ANALYSIS_WIDTH, ANALYSIS_HEIGHT))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        dash_signal.append(_dash_sample(gray))

        if index % det_step == 0:
            detections = detector.detect(small)
            tracks = tracker.update(detections)
            frames.append(
                {
                    "t": round(index / source_fps, 3),
                    "detections": tracks,
                }
            )
            if progress_cb and len(frames) % 8 == 0:
                progress_cb(min(0.95, index / max(1, frame_count)))

        index += 1

    cap.release()

    if stage_cb:
        stage_cb("speed")
    speed_t, speed_v, speed_valid_t = _speed_series(
        np.array(dash_signal, dtype=np.float32), source_fps
    )

    lead_history: list[tuple[float, float]] = []
    previous_track_id: int | None = None
    previous_risk = 0
    relative_speed = 0.0
    max_speed = 0.0
    min_distance = None
    detection_count = 0
    aeb_frames = 0

    for frame in frames:
        speed = float(np.interp(frame["t"], speed_t, speed_v))
        speed = round(max(0.0, min(220.0, speed)), 1)
        frame["speed_kmh"] = speed
        frame["speed_valid"] = _speed_is_valid(frame["t"], speed_valid_t)
        max_speed = max(max_speed, speed)

        lead = _select_lead(frame["detections"])
        detection_count += len(frame["detections"])

        ttc = None
        risk = 0
        fcw = False
        aeb = False
        if lead is not None:
            distance = lead["distance_m"]
            if min_distance is None or distance < min_distance:
                min_distance = distance

            # Le TTC n'a de sens que sur le même véhicule suivi : un changement
            # d'identifiant (dépassement, détection instable) réinitialise
            # l'historique au lieu de produire un faux freinage d'urgence.
            if previous_track_id != lead["track_id"]:
                lead_history.clear()
                relative_speed = 0.0
            lead_history.append((frame["t"], distance))
            lead_history = lead_history[-7:]

            if len(lead_history) >= 3:
                t0, d0 = lead_history[0]
                dt = frame["t"] - t0
                if dt > 0:
                    closing = (d0 - distance) / dt
                    # Une variation irréaliste (> 90 km/h) est une erreur de suivi.
                    if -25.0 < closing < 25.0:
                        relative_speed = 0.6 * relative_speed + 0.4 * closing

            if (
                len(lead_history) >= 4
                and 0.5 < relative_speed < 20.0
                and distance > 2.0
            ):
                ttc = round(distance / relative_speed, 2)

            candidate_risk = _risk_level(distance, ttc)
            risk = (
                _apply_risk_hysteresis(candidate_risk, previous_risk, distance, ttc)
                if previous_track_id == lead["track_id"]
                else candidate_risk
            )

            fcw = risk >= 2
            aeb = risk >= 3
            if aeb:
                aeb_frames += 1

            previous_track_id = lead["track_id"]
            previous_risk = risk
        else:
            lead_history.clear()
            previous_track_id = None
            relative_speed = 0.0
            previous_risk = 0

        frame["lead"] = (
            {
                "track_id": lead["track_id"],
                "class": lead["class"],
                "box": lead["box"],
                "distance_m": lead["distance_m"],
            }
            if lead is not None
            else None
        )
        frame["lead_distance_m"] = lead["distance_m"] if lead is not None else None
        frame["relative_speed_mps"] = round(relative_speed, 2)
        frame["ttc_s"] = ttc
        frame["risk"] = risk
        frame["fcw"] = fcw
        frame["aeb"] = aeb

    result = {
        "config_fingerprint": analysis_fingerprint(),
        "video": {
            "filename": video_path.name,
            "url": f"/api/media/videos/{quote(video_path.name)}",
            "width": ANALYSIS_WIDTH,
            "height": ANALYSIS_HEIGHT,
            "duration_s": round(duration_s, 2),
            "source_fps": source_fps,
            "analysis_fps": round(source_fps / det_step, 2),
            **(video_identity(video_path) or {}),
        },
        "model": f"yolov8{YOLO_MODEL}",
        "frames": frames,
        "summary": {
            "frames": len(frames),
            "detections": detection_count,
            "max_speed_kmh": round(max_speed, 1),
            "min_lead_distance_m": min_distance,
            "aeb_frames": aeb_frames,
            "duration_s": round(duration_s, 2),
        },
    }

    if output_path is not None:
        if stage_cb:
            stage_cb("write")
        write_cache_atomic(
            output_path, json.dumps(result, separators=(",", ":"))
        )
    if progress_cb:
        progress_cb(1.0)
    return result


if __name__ == "__main__":
    video = Path(sys.argv[1]) if len(sys.argv) > 1 else PROJECT_ROOT / "media" / "test.mp4"
    output = Path(sys.argv[2]) if len(sys.argv) > 2 else video.with_suffix(".analysis.json")

    def report(progress: float) -> None:
        print(f"\rAnalyse: {progress * 100:5.1f}%", end="", flush=True)

    data = analyze(video, output, progress_cb=report)
    print()
    print(json.dumps(data["summary"], indent=2))
    print(f"Écrit: {output}")
