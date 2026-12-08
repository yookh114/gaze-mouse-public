"""Local target-test state; stores outcomes and elapsed time, never gaze or screen contents."""

import hashlib
import json
import math
import random
from enum import StrEnum
from pathlib import Path
from statistics import median
from uuid import UUID

from .core import ClickPath

RELEASE_POSITION_HIT_TEST = "release_position_instead_of_press_receiver"
CLICK_ATTRIBUTION = "win32_mouse_release_with_matching_run_tag"
QT_GEOMETRY_MEASUREMENT = "qt_geometry_times_dpr_not_independent_uia"
NATIVE_PIXEL_MEASUREMENT = "per_monitor_aware_win32_client_size_matches_qt_pixels"


class ClickRunTags:
    """Opaque markers for one consenting desktop test run."""

    def __init__(self, run_id: UUID):
        if not isinstance(run_id, UUID) or run_id.version != 4:
            raise ValueError("Use a new random UUID (version 4) as the click run ID")
        digest = hashlib.sha256(b"gaze-mouse:trial-click:" + run_id.bytes).digest()
        # Keep the value positive as LPARAM and reserve the bottom two bits for the path.
        self.prefix = (int.from_bytes(digest[:8], "little") & 0x3FFF_FFFF_FFFF_FFFC) | (1 << 62)
        self.paths = tuple(ClickPath)

    def tag(self, path: ClickPath) -> int:
        return self.prefix | self.paths.index(path)

    def path(self, tag: int) -> ClickPath | None:
        return self.paths[tag & 3] if tag & ~3 == self.prefix else None


class TargetingMethod(StrEnum):
    DIRECT = "direct"
    MAGNIFY = "magnify"
    SEMANTIC = "semantic"


class BenchmarkSource(StrEnum):
    MANUAL = "manual"
    GAZE_DECLARED = "gaze-declared"


class TargetTest:
    """First selection ends each trial, including a miss; there is no success-only retry."""

    def __init__(
        self,
        method: TargetingMethod,
        source: BenchmarkSource,
        *,
        seed=1,
        repeats=4,
        click_tags: ClickRunTags | None = None,
    ):
        if not isinstance(method, TargetingMethod) or not isinstance(source, BenchmarkSource):
            raise ValueError("invalid_test_mode")
        if type(seed) is not int or not 0 <= seed < 2**32:
            raise ValueError("invalid_test_seed")
        if type(repeats) is not int or not 1 <= repeats <= 30:
            raise ValueError("invalid_test_repeats")
        if click_tags is not None and source is not BenchmarkSource.GAZE_DECLARED:
            raise ValueError("Click attribution requires --test-source gaze-declared")
        rng = random.Random(seed)
        self.sequence = []
        for _ in range(repeats):
            targets = list(range(9))
            rng.shuffle(targets)
            self.sequence.extend(targets)
        self.method, self.source = method, source
        self.target_set_id = hashlib.sha256(bytes(self.sequence)).hexdigest()
        self.trials: list[dict] = []
        self.started = None
        self.last_time = None
        self.aborted = False
        self.layout = None
        self.layout_changed = False
        self.click_tags = click_tags

    @property
    def complete(self):
        return len(self.trials) == len(self.sequence) and not self.aborted

    @property
    def target(self):
        return None if self.complete or self.aborted else self.sequence[len(self.trials)]

    def _time(self, now):
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
            raise ValueError("invalid_test_time")
        if self.last_time is not None and now < self.last_time:
            raise ValueError("test_clock_regressed")
        self.last_time = now

    def begin(self, now):
        if self.started is not None or self.complete or self.aborted:
            raise RuntimeError("test_not_ready")
        self._time(now)
        self.started = now

    def select(self, index, now, *, keyboard=False, click_path: ClickPath | None = None):
        if index is not None and (type(index) is not int or not 0 <= index < 9):
            raise ValueError("invalid_test_target")
        if type(keyboard) is not bool:
            raise ValueError("invalid_test_input")
        if click_path is not None and (
            not isinstance(click_path, ClickPath) or self.click_tags is None or keyboard
        ):
            raise ValueError("invalid_click_attribution")
        self._time(now)
        if self.started is None:
            return False
        elapsed = now - self.started
        outcome = "timeout" if elapsed >= 10 else "correct" if index == self.target else "miss"
        self.trials.append(
            {
                "trial": len(self.trials) + 1,
                "outcome": outcome,
                "elapsed_ms": round(min(elapsed, 10) * 1000, 3),
                "input_kind": "keyboard" if keyboard else "pointer",
            }
        )
        if self.click_tags is not None:
            self.trials[-1]["received_click_path"] = (
                click_path.value if click_path is not None and outcome != "timeout" else None
            )
        self.started = None
        return True

    def expire(self, now):
        self._time(now)
        if self.started is not None and now - self.started >= 10:
            self.select(None, now)
            self.trials[-1]["input_kind"] = "none"
            return True
        return False

    def abort(self, *, layout_changed=False):
        self.aborted = True
        self.layout_changed = self.layout_changed or layout_changed
        self.started = None

    def set_layout(self, rectangles, dpr, *, native_dpi: int | None = None):
        if self.layout is not None or self.trials or self.started is not None:
            raise RuntimeError("test_layout_already_set")
        if (
            type(dpr) not in (float, int)
            or not math.isfinite(dpr)
            or not 0.5 <= dpr <= 8
            or len(rectangles) != 9
            or any(
                len(rect) != 4
                or any(type(v) not in (float, int) or not math.isfinite(v) for v in rect)
                or rect[2] <= 0
                or rect[3] <= 0
                for rect in rectangles
            )
        ):
            raise ValueError("invalid_test_layout")
        if native_dpi is not None and (type(native_dpi) is not int or native_dpi <= 0 or dpr != 1):
            raise ValueError("invalid_native_pixel_layout")
        self.layout = {
            "id": hashlib.sha256(json.dumps(rectangles).encode()).hexdigest(),
            "device_pixel_ratio": dpr,
            "nominal_size_px": 44,
            "observed_sizes_px": [[rect[2], rect[3]] for rect in rectangles],
            "size_44px_exact": all(
                abs(rect[axis] - 44) < 0.01 for rect in rectangles for axis in (2, 3)
            ),
            "measurement": NATIVE_PIXEL_MEASUREMENT
            if native_dpi is not None
            else QT_GEOMETRY_MEASUREMENT,
        }
        if native_dpi is not None:
            self.layout["windows_dpi"] = native_dpi

    def report(self):
        correct = sum(trial["outcome"] == "correct" for trial in self.trials)
        return {
            "version": 1,
            "check_kind": "local-target-selection",
            "method_declared": self.method.value,
            "input_source_declared": self.source.value,
            "method_independently_verified": False,
            "input_source_independently_verified": False,
            "camera_opened_by_test": False,
            "real_input_sent_by_test": False,
            "network_requested_by_test": False,
            "release_acceptance_verified": False,
            "target_set_id": self.target_set_id,
            "layout": self.layout,
            "layout_changed": self.layout_changed,
            "complete": self.complete,
            "aborted": self.aborted,
            "planned_trials": len(self.sequence),
            "completed_trials": len(self.trials),
            "correct": correct,
            "misses": sum(trial["outcome"] == "miss" for trial in self.trials),
            "timeouts": sum(trial["outcome"] == "timeout" for trial in self.trials),
            "keyboard_trials": sum(trial["input_kind"] == "keyboard" for trial in self.trials),
            "success_rate": correct / len(self.trials) if self.trials else None,
            "selection_median_ms": median([t["elapsed_ms"] for t in self.trials])
            if self.trials
            else None,
            "selection_timing": "target_ui_ready_to_first_release_timeout_at_10s",
            "selection_hit_test": RELEASE_POSITION_HIT_TEST,
            **({"click_attribution": CLICK_ATTRIBUTION} if self.click_tags is not None else {}),
            "trials": [dict(trial) for trial in self.trials],
        }


def new_report_path(path: Path):
    path = path.absolute()
    if path.exists() or any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise ValueError("Use a new, unlinked report path; existing evidence is preserved")
    return path


def save_report(test: TargetTest, path: Path):
    path = new_report_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(test.report(), output, ensure_ascii=False, indent=2, allow_nan=False)
