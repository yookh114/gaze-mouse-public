"""Bounded UIA sampling in a child process: no full-desktop text harvesting."""

from __future__ import annotations

import ctypes
import math
import multiprocessing as mp
import os
import queue
import time
from collections import deque

from .core import ALLOWED_ROLES, Rect, TargetCandidate, ToggleState, eligible
from .input import enable_dpi_awareness


def foreground_id() -> int:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    return int(user32.GetForegroundWindow() or 0)


def _selection_state(control, role, auto) -> tuple[bool, ToggleState | None]:
    # Read state only. Never invoke/select/toggle a control or read an input value.
    state = None
    if role in {"Button", "CheckBox", "MenuItem", "TreeItem"}:
        pattern = control.GetPattern(auto.PatternId.TogglePattern)
        if pattern is not None:
            value = pattern.ToggleState
            if type(value) is not int:
                raise ValueError("invalid_control_toggle_state")
            state = ToggleState(value)
    selected = state is ToggleState.ON
    if role in {"ListItem", "TabItem", "RadioButton", "TreeItem", "MenuItem"}:
        pattern = control.GetPattern(auto.PatternId.SelectionItemPattern)
        if pattern is not None:
            selected = pattern.IsSelected
            if type(selected) is not bool:
                raise ValueError("invalid_control_selection_state")
    return selected, state


def _nearby_candidates(
    auto,
    gaze: tuple[float, float],
    screen: Rect,
    own_pid: int,
    started: float,
    *,
    window: int,
) -> list[TargetCandidate]:
    # Reserve part of the existing 150ms budget for names and state of only the
    # closest eight choices. Geometry traversal never reads document/input text.
    scan_deadline, deadline = started + 0.1, started + 0.15
    choices, seeds = {}, {}
    containers = {
        "Pane",
        "Group",
        "Document",
        "Window",
        "ToolBar",
        "Menu",
        "MenuBar",
        "List",
        "Tree",
        "Tab",
        "Custom",
        "DataGrid",
        "Table",
        "TreeItem",
        "ListItem",
        "MenuItem",
    }

    def inspect(control):
        if control is None:
            return None
        pid = control.ProcessId
        if pid <= 0 or pid == own_pid or control.IsPassword:
            return None
        role = control.ControlTypeName.removesuffix("Control")
        if role == "Edit" or not control.IsEnabled or control.IsOffscreen:
            return None
        box = control.BoundingRectangle
        rect = Rect(box.left, box.top, box.right, box.bottom)
        if (
            not all(
                math.isfinite(value) for value in (rect.left, rect.top, rect.right, rect.bottom)
            )
            or rect.right <= rect.left
            or rect.bottom <= rect.top
            or rect.distance(gaze) > 140
        ):
            return None
        runtime = control.GetRuntimeId()
        if (
            not isinstance(runtime, (list, tuple))
            or not runtime
            or any(type(value) is not int for value in runtime)
        ):
            raise ValueError("invalid_control_runtime_id")
        token = str(pid) + ":" + ":".join(map(str, runtime))
        if role in ALLOWED_ROLES and screen.contains(rect.center):
            choices[token] = (control, role, rect)
        return token, role

    for dx, dy in (
        (0, 0),
        (-70, 0),
        (70, 0),
        (0, -70),
        (0, 70),
        (-100, -100),
        (100, -100),
        (-100, 100),
        (100, 100),
    ):
        if time.monotonic() >= scan_deadline:
            break
        point = gaze[0] + dx, gaze[1] + dy
        if not screen.contains(point):
            continue
        control = auto.ControlFromPoint(int(point[0]), int(point[1]))
        for _ in range(4):
            if time.monotonic() >= scan_deadline:
                break
            item = inspect(control)
            if item is None:
                break
            token, role = item
            if role in containers:
                seeds[token] = control
                break
            if role in ALLOWED_ROLES:
                parent = control.GetParentControl()
                item = inspect(parent) if time.monotonic() < scan_deadline else None
                if item is not None and item[1] in containers:
                    seeds[item[0]] = parent
                break
            control = control.GetParentControl()

    # A transparent gaze overlay can still appear in UIA point lookup. Seed the
    # known foreground window too, without hiding windows or harvesting its text.
    if time.monotonic() < scan_deadline:
        root = auto.ControlFromHandle(window)
        item = inspect(root)
        if item is not None and item[1] in containers:
            seeds[item[0]] = root

    pending = deque((token, control, 0) for token, control in seeds.items())
    expanded, inspected = set(), 0
    while pending and inspected < 96 and time.monotonic() < scan_deadline:
        token, parent, depth = pending.popleft()
        if token in expanded:
            continue
        expanded.add(token)
        child = parent.GetFirstChildControl()
        while child is not None and inspected < 96 and time.monotonic() < scan_deadline:
            inspected += 1
            item = inspect(child)
            if item is not None and item[1] in containers and depth < 6:
                pending.append((item[0], child, depth + 1))
            if inspected >= 96 or time.monotonic() >= scan_deadline:
                break
            child = child.GetNextSiblingControl()

    nearest = sorted(choices.items(), key=lambda item: math.dist(item[1][2].center, gaze))[:8]
    result = []
    for token, (control, role, rect) in nearest:
        if time.monotonic() >= deadline:
            break
        # Runtime IDs stay local. The API adapter replaces them with c0..c7.
        selected, toggle_state = _selection_state(control, role, auto)
        if time.monotonic() >= deadline:
            break
        name = control.Name[:160]
        if time.monotonic() >= deadline:
            break
        result.append(
            TargetCandidate(
                token,
                name,
                role,
                rect,
                selected=selected,
                toggle_state=toggle_state,
            )
        )
    return eligible(result, gaze, screen)


def _worker(requests, results, own_pid: int, ready):
    import uiautomation as auto
    from comtypes import COMError

    enable_dpi_awareness()
    with auto.UIAutomationInitializerInThread():
        ready.set()
        while True:
            task = requests.get()
            if task is None:
                return
            generation, gaze, screen, window = task
            started = time.monotonic()
            candidates = []
            error = ""
            try:
                candidates = _nearby_candidates(auto, gaze, screen, own_pid, started, window=window)
                if foreground_id() != window:
                    candidates.clear()
            except COMError, LookupError, OSError, ValueError:
                candidates.clear()
                error = "UI 요소를 읽지 못했습니다. 정밀 모드를 사용하세요."
            results.put((generation, candidates, window, error))


class AccessibilityWorker:
    def __init__(self):
        ctx = mp.get_context("spawn")
        self.requests, self.results = ctx.Queue(maxsize=1), ctx.Queue(maxsize=1)
        self.ready = ctx.Event()
        self.process = ctx.Process(
            target=_worker, args=(self.requests, self.results, os.getpid(), self.ready), daemon=True
        )
        self.started_at = None
        self.pending_since = 0.0
        self.generation = 0

    def start(self):
        self.started_at = time.monotonic()
        self.process.start()

    def request(self, gaze: tuple[float, float], screen: Rect, window: int) -> int | None:
        if not self.ready.is_set() or self.pending_since:
            return None
        self.generation += 1
        try:
            self.requests.put_nowait((self.generation, gaze, screen, window))
            self.pending_since = time.monotonic()
            return self.generation
        except queue.Full:
            return None

    def poll(self):
        try:
            result = self.results.get_nowait()
            self.pending_since = 0
            return result
        except queue.Empty:
            return None

    @property
    def stuck(self) -> bool:
        if self.started_at is not None:
            if not self.process.is_alive():
                return True
            if not self.ready.is_set():
                return time.monotonic() - self.started_at > 5
        return bool(self.pending_since and time.monotonic() - self.pending_since > 1)

    def close(self):
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(timeout=1)
        self.requests.close()
        self.results.close()
