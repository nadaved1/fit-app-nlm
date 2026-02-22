"""Exercise tracking logic for push-ups, pull-ups, and plank holds.

Uses skeletal keypoints from pose estimation to detect exercise repetitions
and plank hold duration via joint-angle heuristics.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Dict, Literal, Optional, Tuple

ExerciseMode = Literal["pullup", "pushup", "plank"]

# Type alias for a single pixel-coordinate keypoint
Point = Tuple[int, int]


@dataclass
class ExerciseMetrics:
    """Snapshot of current exercise metrics."""

    mode: ExerciseMode = "pushup"
    pushup_count: int = 0
    pullup_count: int = 0
    plank_elapsed_seconds: float = 0.0
    state_label: str = "idle"
    last_update_ts: float = field(default_factory=time.time)


class ExerciseTracker:
    """State-machine tracker that converts keypoints into rep counts / timers."""

    def __init__(self) -> None:
        self.metrics = ExerciseMetrics()
        self._pushup_stage = "up"
        self._pullup_stage = "down"
        self._plank_active = False
        self._plank_start_ts = 0.0

    # -- public API ---------------------------------------------------------

    def set_mode(self, mode: ExerciseMode) -> None:
        """Reset all counters and switch to *mode*."""
        if mode not in ("pullup", "pushup", "plank"):
            return
        self.metrics = ExerciseMetrics(mode=mode)
        self._pushup_stage = "up"
        self._pullup_stage = "down"
        self._plank_active = False
        self._plank_start_ts = 0.0

    def update(self, keypoints: Dict[str, Point]) -> ExerciseMetrics:
        """Feed a new set of keypoints and return updated metrics."""
        now = time.time()
        mode = self.metrics.mode

        if mode == "pushup":
            self._update_pushup(keypoints)
        elif mode == "pullup":
            self._update_pullup(keypoints)
        else:
            self._update_plank(keypoints, now)

        self.metrics.last_update_ts = now
        return self.metrics

    def no_person(self) -> ExerciseMetrics:
        """Called when no person is detected – pauses plank timer."""
        now = time.time()
        if self.metrics.mode == "plank" and self._plank_active:
            self.metrics.plank_elapsed_seconds += max(
                0.0, now - self._plank_start_ts
            )
            self._plank_active = False
            self._plank_start_ts = 0.0
        self.metrics.state_label = "no_person"
        self.metrics.last_update_ts = now
        return self.metrics

    # -- helpers ------------------------------------------------------------

    @staticmethod
    def _angle(a: Point, b: Point, c: Point) -> float:
        """Return the angle (degrees) at vertex *b* formed by segments ba and bc."""
        ab = (a[0] - b[0], a[1] - b[1])
        cb = (c[0] - b[0], c[1] - b[1])
        dot = ab[0] * cb[0] + ab[1] * cb[1]
        mag_ab = math.hypot(*ab)
        mag_cb = math.hypot(*cb)
        if mag_ab < 1e-6 or mag_cb < 1e-6:
            return 180.0
        cosine = max(-1.0, min(1.0, dot / (mag_ab * mag_cb)))
        return math.degrees(math.acos(cosine))

    @staticmethod
    def _mean(values: list[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    # -- per-exercise update methods ----------------------------------------

    def _update_pushup(self, kp: Dict[str, Point]) -> None:
        left = self._angle(kp["left_shoulder"], kp["left_elbow"], kp["left_wrist"])
        right = self._angle(
            kp["right_shoulder"], kp["right_elbow"], kp["right_wrist"]
        )
        elbow_angle = self._mean([left, right])

        if elbow_angle < 95:
            self._pushup_stage = "down"
            self.metrics.state_label = "down"
        elif elbow_angle > 155 and self._pushup_stage == "down":
            self._pushup_stage = "up"
            self.metrics.pushup_count += 1
            self.metrics.state_label = "up"
        else:
            self.metrics.state_label = self._pushup_stage

    def _update_pullup(self, kp: Dict[str, Point]) -> None:
        left = self._angle(kp["left_shoulder"], kp["left_elbow"], kp["left_wrist"])
        right = self._angle(
            kp["right_shoulder"], kp["right_elbow"], kp["right_wrist"]
        )
        elbow_angle = self._mean([left, right])

        wrist_y = self._mean([kp["left_wrist"][1], kp["right_wrist"][1]])
        nose_y = kp["nose"][1]
        chin_up = nose_y < wrist_y

        if elbow_angle < 85 and chin_up:
            self._pullup_stage = "up"
            self.metrics.state_label = "up"
        elif elbow_angle > 155 and self._pullup_stage == "up":
            self._pullup_stage = "down"
            self.metrics.pullup_count += 1
            self.metrics.state_label = "down"
        else:
            self.metrics.state_label = self._pullup_stage

    def _update_plank(self, kp: Dict[str, Point], now: float) -> None:
        left_line = self._angle(
            kp["left_shoulder"], kp["left_hip"], kp["left_ankle"]
        )
        right_line = self._angle(
            kp["right_shoulder"], kp["right_hip"], kp["right_ankle"]
        )
        line_angle = self._mean([left_line, right_line])

        plank_valid = 150 <= line_angle <= 195

        if plank_valid:
            if not self._plank_active:
                self._plank_active = True
                self._plank_start_ts = now
            self.metrics.plank_elapsed_seconds += now - self._plank_start_ts
            self._plank_start_ts = now
            self.metrics.state_label = "holding"
        else:
            if self._plank_active:
                self.metrics.plank_elapsed_seconds += max(
                    0.0, now - self._plank_start_ts
                )
            self._plank_active = False
            self._plank_start_ts = 0.0
            self.metrics.state_label = "break"
