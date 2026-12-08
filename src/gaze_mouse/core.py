from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum
from itertools import combinations


class GestureEvent(Enum):
    LEFT = "left"
    RIGHT = "right"
    TOGGLE_PAUSE = "toggle_pause"


class ClickPath(StrEnum):
    DIRECT = "direct"
    MAGNIFIED = "magnified"
    LOCAL = "local_uia"
    JEV = "jev"


class ControlMode(Enum):
    NORMAL = "일반"
    DOUBLE = "더블클릭"
    DRAG = "드래그"
    SCROLL = "스크롤"
    PRECISION = "정밀 선택"


class ToggleState(IntEnum):
    OFF = 0
    ON = 1
    INDETERMINATE = 2


@dataclass(frozen=True)
class CameraPipelineSample:
    offered: int
    completed: int
    callback_at: float


@dataclass(frozen=True)
class FrameObservation:
    timestamp: float
    confidence: float
    features: tuple[float, ...] = ()
    eye_open: float = 1.0
    mouth_open: float = 0.0
    # Anatomical left/right of the user, independent of preview mirroring.
    left_eye_open: float | None = None
    right_eye_open: float | None = None
    # Midpoint of outer eye corners in the camera image, normalized to [0, 1].
    # Not physical translation in cm. None identifies older camera workers.
    face_center: tuple[float, float] | None = None
    pipeline: CameraPipelineSample | None = None


@dataclass(frozen=True)
class GazeEstimate:
    timestamp: float
    x: float
    y: float
    confidence: float
    tracked: bool


@dataclass(frozen=True)
class Rect:
    left: float
    top: float
    right: float
    bottom: float

    @property
    def center(self) -> tuple[float, float]:
        return ((self.left + self.right) / 2, (self.top + self.bottom) / 2)

    def contains(self, p: tuple[float, float]) -> bool:
        return self.left <= p[0] <= self.right and self.top <= p[1] <= self.bottom

    def distance(self, p: tuple[float, float]) -> float:
        return math.hypot(
            max(self.left - p[0], 0, p[0] - self.right), max(self.top - p[1], 0, p[1] - self.bottom)
        )


@dataclass(frozen=True)
class TargetCandidate:
    id: str
    name: str
    role: str
    rect: Rect
    enabled: bool = True
    protected: bool = False
    visible: bool = True
    selected: bool = False
    dwell: float = 0.0
    toggle_state: ToggleState | None = None

    def ui_identity(
        self,
    ) -> tuple[str, Rect, str, str, bool, bool, bool, bool, ToggleState | None]:
        """Control snapshot identity; elapsed dwell is not a UI mutation."""
        return (
            self.id,
            self.rect,
            self.name,
            self.role,
            self.enabled,
            self.visible,
            self.protected,
            self.selected,
            self.toggle_state,
        )

    def score(self, gaze: tuple[float, float]) -> float:
        return 1 / (1 + math.dist(self.rect.center, gaze) / 40)


@dataclass(frozen=True)
class TargetDecision:
    candidate_id: str
    confidence: float
    timestamp: float


ALLOWED_ROLES = frozenset(
    {
        "Button",
        "Hyperlink",
        "CheckBox",
        "MenuItem",
        "TabItem",
        "RadioButton",
        "ListItem",
        "TreeItem",
    }
)


def eligible(
    candidates: list[TargetCandidate], gaze: tuple[float, float], screen: Rect
) -> list[TargetCandidate]:
    items = [
        c
        for c in candidates
        if c.role in ALLOWED_ROLES
        and c.enabled
        and c.visible
        and not c.protected
        and c.rect.right > c.rect.left
        and c.rect.bottom > c.rect.top
        and screen.contains(c.rect.center)
        and c.rect.distance(gaze) <= 140
    ]
    return sorted(items, key=lambda c: c.score(gaze), reverse=True)[:8]


class GestureDetector:
    """Monotonic-time state machine; loss cancels gestures, never fabricates a blink."""

    def __init__(
        self,
        eye_threshold: float = 0.19,
        mouth_threshold: float = 0.55,
        *,
        wink_enabled: bool = False,
    ):
        self.eye_threshold = eye_threshold
        self.mouth_threshold = mouth_threshold
        self.closed_at: float | None = None
        self.first_blink: float | None = None
        self.mouth_at: float | None = None
        self.mouth_latched = False
        self.lock_until = 0.0
        self.previous_time: float | None = None
        self.wink_enabled = wink_enabled
        self.wink_eye: str | None = None
        self.wink_started: float | None = None
        self.wink_blocked = False

    def reset(self) -> None:
        self.cancel_click_candidates()
        self.mouth_at = None
        self.mouth_latched = False

    def cancel_click_candidates(self) -> None:
        """Discard pending clicks without rearming mouth toggles or shortening cooldown."""
        self.closed_at = self.first_blink = None
        self.wink_eye = self.wink_started = None
        self.wink_blocked = False

    def _wink(self, obs: FrameObservation) -> GestureEvent | None:
        left, right = obs.left_eye_open, obs.right_eye_open
        if not self.wink_enabled or left is None or right is None:
            self.wink_eye = self.wink_started = None
            self.wink_blocked = False
            return None
        threshold = self.eye_threshold
        left_open, right_open = left >= threshold * 1.1, right >= threshold * 1.1
        if left_open and right_open:
            eye, started, blocked = self.wink_eye, self.wink_started, self.wink_blocked
            self.wink_eye = self.wink_started = None
            self.wink_blocked = False
            if (
                eye
                and started is not None
                and not blocked
                and 0.12 <= obs.timestamp - started <= 0.8
            ):
                return GestureEvent.LEFT if eye == "left" else GestureEvent.RIGHT
            return None
        if left < threshold and right_open:
            eye = "left"
        elif right < threshold and left_open:
            eye = "right"
        else:
            self.wink_blocked = True
            self.wink_eye = self.wink_started = None
            return None
        if self.wink_eye is None and not self.wink_blocked:
            self.wink_eye, self.wink_started = eye, obs.timestamp
        elif self.wink_eye != eye:
            self.wink_blocked = True
        return None

    def update(self, obs: FrameObservation) -> list[GestureEvent]:
        now = obs.timestamp
        if self.previous_time is not None and (
            now <= self.previous_time or now - self.previous_time > 0.3
        ):
            self.reset()
        self.previous_time = now
        if obs.confidence < 0.6:
            self.reset()
            return []
        if obs.mouth_open >= self.mouth_threshold:
            if self.mouth_at is None:
                self.mouth_at = now
            if now - self.mouth_at >= 1 and not self.mouth_latched:
                self.mouth_latched = True
                self.closed_at = self.first_blink = None
                self.wink_eye = self.wink_started = None
                self.wink_blocked = True
                self.lock_until = now + 0.6
                return [GestureEvent.TOGGLE_PAUSE]
        else:
            self.mouth_at = None
            self.mouth_latched = False
        if now < self.lock_until or self.mouth_latched:
            self.closed_at = self.first_blink = None
            self.wink_eye = self.wink_started = None
            self.wink_blocked = True
            return []
        wink = self._wink(obs)
        if wink is not None:
            self.closed_at = self.first_blink = None
            self.lock_until = now + 0.6
            return [wink]
        if self.first_blink is not None and now - self.first_blink > 0.7:
            self.first_blink = None
        if obs.eye_open < self.eye_threshold:
            if self.closed_at is None:
                self.closed_at = now
            if now - self.closed_at > 0.45:
                self.first_blink = None
            return []
        if self.closed_at is None:
            return []
        duration = now - self.closed_at
        self.closed_at = None
        if duration >= 1.2:
            self.first_blink = None
            self.lock_until = now + 0.6
            return [GestureEvent.RIGHT]
        if 0.08 <= duration <= 0.45:
            if self.first_blink is not None and now - self.first_blink <= 0.7:
                self.first_blink = None
                self.lock_until = now + 0.6
                return [GestureEvent.LEFT]
            self.first_blink = now
        else:
            self.first_blink = None
        return []


class BlinkRecovery:
    """Keep reopening estimates out of pointer filters, independently of gestures.

    An optional screen-space gate checks recent predictions for temporal
    consistency; it cannot establish that a stable estimate is the true gaze.
    """

    def __init__(self, *, stability_radius_px: float | None = None):
        if stability_radius_px is not None and (
            type(stability_radius_px) not in (int, float)
            or not math.isfinite(stability_radius_px)
            or stability_radius_px <= 0
        ):
            raise ValueError("눈감음 회복 좌표 범위가 유효하지 않습니다.")
        self.stability_radius_px = stability_radius_px
        self.recovery_points: deque[tuple[float, float]] = deque(maxlen=3)
        self.unstable_frames = 0
        self.previous_time: float | None = None
        self.recovering = False
        self.opened_at: float | None = None
        self.open_samples = 0

    def reset(self) -> None:
        self.recovering = True
        self.opened_at = None
        self.open_samples = 0
        self.recovery_points.clear()

    def update(
        self,
        obs: FrameObservation,
        eye_threshold: float,
        *,
        point: tuple[float, float] | None = None,
    ) -> bool:
        if (
            self.recovering
            and self.previous_time is not None
            and not 0 < obs.timestamp - self.previous_time <= 0.25
        ):
            self.reset()
        self.previous_time = obs.timestamp
        eyes = [
            obs.eye_open,
            *[v for v in (obs.left_eye_open, obs.right_eye_open) if v is not None],
        ]
        if obs.confidence < 0.6 or min(eyes) < eye_threshold:
            self.reset()
            return False
        if not self.recovering:
            return True
        # Hysteresis rejects partly reopened eyes; the time window also rejects
        # the first few fully open frames before landmarks have reacquired.
        if min(eyes) < eye_threshold * 1.1:
            self.opened_at = None
            self.open_samples = 0
            self.recovery_points.clear()
            return False
        if self.opened_at is None:
            self.opened_at = obs.timestamp
        self.open_samples += 1
        if self.stability_radius_px is not None:
            if point is None or len(point) != 2 or not all(math.isfinite(v) for v in point):
                self.recovery_points.clear()
                return False
            self.recovery_points.append(point)
        if obs.timestamp - self.opened_at < 0.09 or self.open_samples < 3:
            return False
        if self.stability_radius_px is not None and (
            len(self.recovery_points) < 3
            or any(
                math.dist(first, second) > self.stability_radius_px
                for first, second in combinations(self.recovery_points, 2)
            )
        ):
            self.unstable_frames += 1
            return False
        self.recovering = False
        return True


class OneEuroFilter:
    def __init__(self, min_cutoff: float = 1.0, beta: float = 0.008):
        self.min_cutoff, self.beta = min_cutoff, beta
        self.reset()

    def reset(self) -> None:
        self.t: float | None = None
        self.value = self.raw = self.derivative = 0.0

    @staticmethod
    def alpha(cutoff: float, dt: float) -> float:
        return 1 / (1 + 1 / (2 * math.pi * cutoff * dt))

    def update(self, value: float, t: float) -> float:
        if self.t is None or t <= self.t or t - self.t > 0.5:
            self.t, self.value, self.raw, self.derivative = t, value, value, 0
            return value
        dt = t - self.t
        a = self.alpha(1, dt)
        self.derivative += a * ((value - self.raw) / dt - self.derivative)
        a = self.alpha(self.min_cutoff + self.beta * abs(self.derivative), dt)
        self.value += a * (value - self.value)
        self.t, self.raw = t, value
        return self.value
