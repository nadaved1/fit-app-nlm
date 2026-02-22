"""Integration with hailo_apps pose-estimation GStreamer pipeline.

Provides:
- ``FitnessUserData``: callback data object that tracks exercise metrics and
  the latest JPEG frame for streaming.
- ``FitnessPoseApp``: thin subclass of the Hailo GStreamer pose-estimation app
  that supports headless (fakesink) operation and graceful shutdown.
- ``create_pipeline_app()``: factory for wiring everything together.
"""

from __future__ import annotations

import argparse
import threading
import time
from dataclasses import asdict
from typing import Any, Dict, List, Optional, Tuple

import cv2
import gi
import hailo

from tracker import ExerciseTracker

from hailo_apps.python.core.common.buffer_utils import (
    get_caps_from_pad,
    get_numpy_from_buffer,
)
from hailo_apps.python.core.gstreamer import gstreamer_app as gstreamer_app_module
from hailo_apps.python.core.gstreamer.gstreamer_app import app_callback_class
from hailo_apps.python.core.gstreamer.gstreamer_common import disable_qos
from hailo_apps.python.pipeline_apps.pose_estimation.pose_estimation_pipeline import (
    GStreamerPoseEstimationApp,
)

gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

KEYPOINTS: Dict[str, int] = {
    "nose": 0,
    "left_eye": 1,
    "right_eye": 2,
    "left_ear": 3,
    "right_ear": 4,
    "left_shoulder": 5,
    "right_shoulder": 6,
    "left_elbow": 7,
    "right_elbow": 8,
    "left_wrist": 9,
    "right_wrist": 10,
    "left_hip": 11,
    "right_hip": 12,
    "left_knee": 13,
    "right_knee": 14,
    "left_ankle": 15,
    "right_ankle": 16,
}

REQUIRED_POINTS: List[str] = [
    "nose",
    "left_shoulder",
    "right_shoulder",
    "left_elbow",
    "right_elbow",
    "left_wrist",
    "right_wrist",
    "left_hip",
    "right_hip",
    "left_ankle",
    "right_ankle",
]

SKELETON: List[Tuple[int, int]] = [
    (5, 7),
    (7, 9),
    (6, 8),
    (8, 10),
    (5, 6),
    (5, 11),
    (6, 12),
    (11, 12),
    (11, 13),
    (13, 15),
    (12, 14),
    (14, 16),
]

KEYPOINT_NAMES: List[str] = list(KEYPOINTS.keys())


# ---------------------------------------------------------------------------
# Argument-parser shim (avoids sys.argv parsing inside the server)
# ---------------------------------------------------------------------------

class _StaticParser:
    """Wraps a pre-built ``argparse.Namespace`` so it satisfies the parser
    interface expected by ``GStreamerApp``."""

    def __init__(self, namespace: argparse.Namespace) -> None:
        self._namespace = namespace

    def parse_args(self) -> argparse.Namespace:  # noqa: D401
        return self._namespace


# ---------------------------------------------------------------------------
# Callback user-data object
# ---------------------------------------------------------------------------

class FitnessUserData(app_callback_class):
    """Extends the base Hailo callback data with exercise tracking,
    frame JPEG buffering, and thread-safe status management."""

    def __init__(self, exercise: str, overlay_enabled: bool = True) -> None:
        super().__init__()
        self.exercise_tracker = ExerciseTracker()
        self.exercise_tracker.set_mode(exercise)  # type: ignore[arg-type]
        self.latest_frame_jpeg: Optional[bytes] = None
        self.status_lock = threading.Lock()
        self.status: Dict[str, Any] = {
            "running": False,
            "exercise": exercise,
            "pushup_count": 0,
            "pullup_count": 0,
            "plank_elapsed_seconds": 0.0,
            "state_label": "idle",
            "last_update_ts": time.time(),
            "frame_count": 0,
            "overlay_enabled": overlay_enabled,
        }

    # -- thread-safe status helpers -----------------------------------------

    def set_status(self, updates: Dict[str, Any]) -> None:
        with self.status_lock:
            self.status.update(updates)

    def get_status(self) -> Dict[str, Any]:
        with self.status_lock:
            return dict(self.status)

    def is_overlay_enabled(self) -> bool:
        with self.status_lock:
            return bool(self.status.get("overlay_enabled", True))


# ---------------------------------------------------------------------------
# Pipeline subclass
# ---------------------------------------------------------------------------

class FitnessPoseApp(GStreamerPoseEstimationApp):
    """Headless variant: renders to fakesink, supports programmatic shutdown."""

    def on_eos(self):
        self.shutdown_pipeline()

    def shutdown_pipeline(self) -> None:
        if self.loop and self.loop.is_running():
            GLib.idle_add(self.loop.quit)

    def run_without_exit(self) -> None:
        """Run the GStreamer main-loop *without* calling ``sys.exit``."""
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message", self.bus_call, self.loop)

        self._connect_callback()
        disable_qos(self.pipeline)

        self.pipeline.set_state(Gst.State.PAUSED)
        self.pipeline.set_latency(self.pipeline_latency * Gst.MSECOND)
        self.pipeline.set_state(Gst.State.PLAYING)

        self.loop.run()

        self.user_data.running = False
        self.pipeline.set_state(Gst.State.NULL)


# ---------------------------------------------------------------------------
# Drawing helpers
# ---------------------------------------------------------------------------

def _draw_overlay_hud(frame_bgr, status: Dict[str, Any]) -> None:
    """Burn textual HUD (exercise mode, counts, plank time) onto *frame_bgr*."""
    exercise = str(status.get("exercise", "")).upper()
    state_label = str(status.get("state_label", "idle"))

    cv2.putText(
        frame_bgr, f"Mode: {exercise}", (20, 40),
        cv2.FONT_HERSHEY_SIMPLEX, 1.0, (255, 255, 255), 2,
    )
    cv2.putText(
        frame_bgr, f"State: {state_label}", (20, 75),
        cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2,
    )
    cv2.putText(
        frame_bgr,
        f"Push-ups: {int(status.get('pushup_count', 0))}",
        (20, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2,
    )
    cv2.putText(
        frame_bgr,
        f"Pull-ups: {int(status.get('pullup_count', 0))}",
        (20, 145), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2,
    )
    cv2.putText(
        frame_bgr,
        f"Plank: {float(status.get('plank_elapsed_seconds', 0)):.1f}s",
        (20, 180), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2,
    )


def _draw_overlay_skeleton(
    frame_bgr, keypoints: Dict[str, Tuple[int, int]]
) -> None:
    """Draw skeletal lines and joint dots onto *frame_bgr*."""
    for i, j in SKELETON:
        p1 = keypoints[KEYPOINT_NAMES[i]]
        p2 = keypoints[KEYPOINT_NAMES[j]]
        cv2.line(frame_bgr, p1, p2, (80, 220, 120), 2)
    for point in keypoints.values():
        cv2.circle(frame_bgr, point, 3, (15, 255, 255), -1)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _pick_person_detection(detections):
    """Return the highest-confidence *person* detection, or ``None``."""
    best, best_conf = None, -1.0
    for det in detections:
        if det.get_label() != "person":
            continue
        conf = float(det.get_confidence())
        if conf > best_conf:
            best, best_conf = det, conf
    return best


def _landmarks_to_pixels(
    detection, width: int, height: int
) -> Optional[Dict[str, Tuple[int, int]]]:
    """Convert Hailo landmark points to pixel coords, or ``None`` if missing."""
    landmarks = detection.get_objects_typed(hailo.HAILO_LANDMARKS)
    if not landmarks:
        return None

    points = landmarks[0].get_points()
    bbox = detection.get_bbox()

    mapped: Dict[str, Tuple[int, int]] = {}
    for name, idx in KEYPOINTS.items():
        pt = points[idx]
        x = int((pt.x() * bbox.width() + bbox.xmin()) * width)
        y = int((pt.y() * bbox.height() + bbox.ymin()) * height)
        mapped[name] = (x, y)

    if not all(n in mapped for n in REQUIRED_POINTS):
        return None
    return mapped


# ---------------------------------------------------------------------------
# GStreamer frame callback
# ---------------------------------------------------------------------------

def fitness_callback(element, buffer, user_data: FitnessUserData):
    """Called on every frame by the GStreamer pipeline.

    1. Extracts the frame as a numpy array.
    2. Parses Hailo detections / landmarks.
    3. Feeds keypoints into the ExerciseTracker.
    4. Optionally draws overlay (skeleton + HUD).
    5. JPEG-encodes and stores the frame on ``user_data``.
    """
    if buffer is None:
        return

    pad = element.get_static_pad("src")
    fmt, width, height = get_caps_from_pad(pad)
    if not (fmt and width and height):
        return

    frame_rgb = get_numpy_from_buffer(buffer, fmt, width, height)
    frame_bgr = cv2.cvtColor(frame_rgb, cv2.COLOR_RGB2BGR)

    # -- pose extraction -----------------------------------------------------
    roi = hailo.get_roi_from_buffer(buffer)
    detections = roi.get_objects_typed(hailo.HAILO_DETECTION)
    person = _pick_person_detection(detections)

    keypoints: Optional[Dict[str, Tuple[int, int]]] = None
    if person is None:
        metrics = user_data.exercise_tracker.no_person()
    else:
        keypoints = _landmarks_to_pixels(person, width, height)
        if keypoints is None:
            metrics = user_data.exercise_tracker.no_person()
        else:
            metrics = user_data.exercise_tracker.update(keypoints)

    payload = {**asdict(metrics), "frame_count": user_data.get_count(), "running": True}
    user_data.set_status(payload)

    # -- optional overlay ----------------------------------------------------
    if user_data.is_overlay_enabled():
        _draw_overlay_hud(frame_bgr, payload)
        if keypoints is not None:
            _draw_overlay_skeleton(frame_bgr, keypoints)

    # -- JPEG encode ---------------------------------------------------------
    ok, jpeg = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    if ok:
        user_data.latest_frame_jpeg = jpeg.tobytes()


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def create_pipeline_app(
    source: str,
    exercise: str,
    overlay_enabled: bool = True,
) -> Tuple[FitnessPoseApp, FitnessUserData]:
    """Build and return ``(app, user_data)`` ready to be started via
    ``app.run_without_exit()`` on a background thread."""

    options = argparse.Namespace(
        arch=None,
        input=source,
        frame_rate=30,
        use_frame=True,
        disable_sync=False,
        show_fps=False,
        dump_dot=False,
        batch_size=1,
        width=1280,
        height=720,
        hef_path=None,
        enable_watchdog=False,
        disable_callback=False,
        ui=False,
        log_level=None,
        debug=False,
        log_file=None,
        list_models=False,
    )

    # Route video to a fakesink (no display) so frames are consumed only via
    # the callback / WebSocket stream.
    gstreamer_app_module.GST_VIDEO_SINK = "fakesink"

    user_data = FitnessUserData(exercise, overlay_enabled=overlay_enabled)
    parser = _StaticParser(options)
    app = FitnessPoseApp(fitness_callback, user_data, parser=parser)
    return app, user_data
