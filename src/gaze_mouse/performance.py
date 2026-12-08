"""Opt-in, bounded local timing aggregates. No positions, features, credentials or UI labels."""

import json
import math
import threading
from enum import StrEnum
from pathlib import Path
from statistics import median

from .benchmark import TargetingMethod, new_report_path
from .core import CameraPipelineSample, ClickPath


class PerformanceBackend(StrEnum):
    PREVIEW = "preview-recording"
    NATIVE = "windows-sendinput"


class MovementKind(StrEnum):
    DIRECT = "direct"
    SNAP = "snap"
    MAGNIFIED = "magnified"
    FROZEN = "frozen"


def _time(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


class _Durations:
    def __init__(self):
        self.values = []
        self.count = 0
        self.minimum = self.maximum = None

    def add(self, seconds):
        value = seconds * 1000
        self.count += 1
        self.minimum = value if self.minimum is None else min(self.minimum, value)
        self.maximum = value if self.maximum is None else max(self.maximum, value)
        if len(self.values) < 36000:
            self.values.append(value)

    def report(self):
        return {
            "count": self.count,
            "retained_count": len(self.values),
            "distribution_complete": self.count == len(self.values),
            "distribution_scope": "first_36000_values",
            "median_ms": round(median(self.values), 3) if self.values else None,
            "minimum_ms": round(self.minimum, 3) if self.minimum is not None else None,
            "maximum_ms": round(self.maximum, 3) if self.maximum is not None else None,
        }


class PerformanceRecorder:
    """One bounded interval starts at the first armed, valid sample outside the control window."""

    def __init__(self, backend: PerformanceBackend, targeting: TargetingMethod, *, duration=600):
        if not isinstance(backend, PerformanceBackend) or not isinstance(
            targeting, TargetingMethod
        ):
            raise ValueError("invalid_performance_context")
        if (
            type(duration) not in (int, float)
            or not math.isfinite(duration)
            or not 1 <= duration <= 600
        ):
            raise ValueError("invalid_performance_duration")
        self.backend, self.targeting, self.duration = backend, targeting, float(duration)
        self.lock = threading.Lock()
        self.started = None
        self.input_tracking_through: float | None = None
        self.input_tracking_interrupted = False
        self.last_event = None
        self.received = self.usable = self.gui_received = self.rejected_timing = 0
        self.input_errors = 0
        self.late_input_completions = 0
        self.camera_age = _Durations()
        self.capture_to_callback = _Durations()
        self.callback_to_reader = _Durations()
        self.pipeline_spans: dict[object, tuple[CameraPipelineSample, CameraPipelineSample]] = {}
        self.gui_age = _Durations()
        self.movement = {kind: _Durations() for kind in MovementKind}
        self.submissions = dict.fromkeys(MovementKind, 0)
        self.button_counts = {
            path: {button: {"attempted": 0, "submitted": 0} for button in ("left", "right")}
            for path in ClickPath
        }
        self.jev_started = self.jev_finished = self.jev_succeeded = 0
        self.jev_candidates = dict.fromkeys(range(9), 0)
        self.jev_duration = _Durations()

    def start(self, now, *, tracking_valid_until=None):
        if not _time(now):
            raise ValueError("invalid_performance_start")
        if tracking_valid_until is not None and (
            not _time(tracking_valid_until) or tracking_valid_until < now
        ):
            raise ValueError("invalid_tracking_deadline")
        with self.lock:
            if self.started is None:
                self.started = now
                self.input_tracking_through = tracking_valid_until

    def extend_input_tracking(self, now: float, *, valid_until: float) -> None:
        with self.lock:
            through = self.input_tracking_through
            if through is not None and not self.input_tracking_interrupted and now <= through:
                self.input_tracking_through = max(through, valid_until)

    def interrupt_input_tracking(self, now: float) -> None:
        with self.lock:
            if self.input_tracking_through is not None and not self.input_tracking_interrupted:
                self.input_tracking_through = min(self.input_tracking_through, now)
                self.input_tracking_interrupted = True

    def _inside(self, now):
        if not _time(now):
            self.rejected_timing += 1
            return False
        inside = self.started is not None and 0 <= now - self.started <= self.duration
        if inside:
            self.last_event = now if self.last_event is None else max(self.last_event, now)
        return inside

    def camera_observation(
        self,
        source_timestamp,
        arrived,
        *,
        usable,
        pipeline: CameraPipelineSample | None = None,
        stream: object | None = None,
    ):
        if type(usable) is not bool:
            raise ValueError("invalid_performance_quality")
        with self.lock:
            if not self._inside(arrived):
                return
            self.received += 1
            self.usable += usable
            if not _time(source_timestamp) or source_timestamp > arrived:
                self.rejected_timing += 1
                return
            self.camera_age.add(arrived - source_timestamp)
            if pipeline is None:
                return
            callback = pipeline.callback_at
            if not _time(callback) or not source_timestamp <= callback <= arrived or stream is None:
                self.rejected_timing += 1
                return
            if callback < self.started:
                return
            first, previous = self.pipeline_spans.get(stream, (pipeline, None))
            if previous is not None and (
                pipeline.completed <= previous.completed
                or pipeline.offered < previous.offered
                or callback <= previous.callback_at
            ):
                self.rejected_timing += 1
                return
            self.pipeline_spans[stream] = (first, pipeline)
            self.capture_to_callback.add(callback - source_timestamp)
            self.callback_to_reader.add(arrived - callback)

    def _pipeline_report(self) -> dict:
        seconds = sum(
            last.callback_at - first.callback_at for first, last in self.pipeline_spans.values()
        )
        offered = sum(last.offered - first.offered for first, last in self.pipeline_spans.values())
        completed = sum(
            last.completed - first.completed for first, last in self.pipeline_spans.values()
        )
        return {
            "streams_observed": len(self.pipeline_spans),
            "sampled_span_seconds": round(seconds, 3),
            "offered_between_samples": offered,
            "completed_between_samples": completed,
            "offered_rate_hz": round(offered / seconds, 3) if seconds else None,
            "completed_rate_hz": round(completed / seconds, 3) if seconds else None,
            "capture_timestamp_to_callback": self.capture_to_callback.report(),
            "callback_to_reader": self.callback_to_reader.report(),
            "rate_scope": "counter_differences_between_sampled_callbacks_per_camera_stream",
        }

    def gui_observation(self, source_timestamp, arrived):
        with self.lock:
            if not self._inside(arrived):
                return
            self.gui_received += 1
            if not _time(source_timestamp) or source_timestamp > arrived:
                self.rejected_timing += 1
                return
            self.gui_age.add(arrived - source_timestamp)

    def move_completed(self, source_timestamp, *, attempted_at, finished_at, kind: MovementKind):
        if not isinstance(kind, MovementKind):
            raise ValueError("invalid_performance_movement")
        with self.lock:
            if not self._inside(attempted_at):
                return
            self.submissions[kind] += 1
            if (
                not _time(source_timestamp)
                or not _time(finished_at)
                or source_timestamp > finished_at
                or finished_at < attempted_at
            ):
                self.rejected_timing += 1
                return
            self.last_event = max(self.last_event, finished_at)
            if finished_at > self.started + self.duration:
                self.late_input_completions += 1
            self.movement[kind].add(finished_at - source_timestamp)

    def input_failed(self, now):
        with self.lock:
            if self._inside(now):
                self.input_errors += 1

    def button_down_completed(
        self, button: str, *, path: ClickPath, attempted_at: float, submitted: bool
    ) -> None:
        with self.lock:
            if not self._inside(attempted_at):
                return
            counts = self.button_counts[path][button]
            counts["attempted"] += 1
            counts["submitted"] += submitted

    def jev_job_started(self, now):
        with self.lock:
            if self._inside(now):
                self.jev_started += 1

    def jev_job_finished(self, *, attempted_at, finished_at, candidate_count, succeeded):
        with self.lock:
            if not self._inside(attempted_at):
                return
            self.jev_finished += 1
            if (
                type(candidate_count) is not int
                or not 0 <= candidate_count <= 8
                or type(succeeded) is not bool
                or not _time(finished_at)
                or finished_at < attempted_at
            ):
                self.rejected_timing += 1
                return
            self.last_event = max(self.last_event, finished_at)
            self.jev_succeeded += succeeded
            self.jev_candidates[candidate_count] += 1
            self.jev_duration.add(finished_at - attempted_at)

    def report(self, now):
        if not _time(now):
            raise ValueError("invalid_performance_finish")
        with self.lock:
            if (self.started is not None and now < self.started) or (
                self.last_event is not None and now < self.last_event
            ):
                raise ValueError("performance_report_clock_regressed")
            elapsed = 0 if self.started is None else min(self.duration, max(0, now - self.started))
            window_complete = self.started is not None and now - self.started >= self.duration
            continuous_tracking_seconds = None
            if self.started is not None and self.input_tracking_through is not None:
                continuous_tracking_seconds = min(
                    elapsed, max(0.0, self.input_tracking_through - self.started)
                )
            return {
                "version": 1,
                "check_kind": "local-pipeline-performance",
                "input_backend": self.backend.value,
                "targeting_method": self.targeting.value,
                "started": self.started is not None,
                "requested_seconds": self.duration,
                "observed_seconds": round(elapsed, 3),
                "window_complete": window_complete,
                "input_tracking_continuity": {
                    "seconds_from_window_start": round(continuous_tracking_seconds, 3)
                    if continuous_tracking_seconds is not None
                    else None,
                    "full_window": window_complete and continuous_tracking_seconds == self.duration,
                },
                "release_acceptance_verified": False,
                "network_privacy_verified": False,
                "received_observations": self.received,
                "usable_received_observations": self.usable,
                "camera_ipc_rate_hz": round(self.received / elapsed, 3) if elapsed else None,
                "gui_observations": self.gui_received,
                "gui_rate_hz": round(self.gui_received / elapsed, 3) if elapsed else None,
                "camera_ipc_sample_age": self.camera_age.report(),
                "camera_pipeline": self._pipeline_report(),
                "gui_handler_sample_age": self.gui_age.report(),
                "source_to_input_submission": {
                    kind.value: series.report() for kind, series in self.movement.items()
                },
                "input_submission_errors": self.input_errors,
                "movement_submissions": {
                    kind.value: count for kind, count in self.submissions.items()
                },
                "button_down": {
                    button: {
                        key: sum(stats[button][key] for stats in self.button_counts.values())
                        for key in ("attempted", "submitted")
                    }
                    for button in ("left", "right")
                },
                "button_down_by_click_path": {
                    path.value: {button: dict(counts) for button, counts in stats.items()}
                    for path, stats in self.button_counts.items()
                },
                "late_input_completions": self.late_input_completions,
                "jev_jobs_started": self.jev_started,
                "jev_jobs_finished": self.jev_finished,
                "jev_jobs_pending_at_report": max(0, self.jev_started - self.jev_finished),
                "jev_choice_contract_successes": self.jev_succeeded,
                "jev_candidate_count_distribution": {
                    str(count): total for count, total in self.jev_candidates.items()
                },
                "jev_job_duration": self.jev_duration.report(),
                "rejected_timing": self.rejected_timing,
                "source_boundary": "observation_timestamp_after_capture_read_not_sensor_exposure",
                "input_boundary": "backend_move_return_not_os_application_or_display_confirmation",
                "rate_boundary": "received_callback_messages_before_latest_only_mailbox_not_sensor_fps",
                "jev_boundary": "choose_job_submission_to_completion_not_http_only_or_target_selection_time",
            }

    def save(self, path: Path, now):
        path = new_report_path(path)
        report = self.report(now)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2, allow_nan=False)
