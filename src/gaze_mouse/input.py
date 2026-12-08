from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from typing import Protocol

from .benchmark import ClickRunTags
from .core import ClickPath, ControlMode, GestureEvent
from .performance import MovementKind, PerformanceRecorder

_INPUT_OBSERVATION_MAX_AGE = 0.25


class InputBackend(Protocol):
    def move(self, x: float, y: float) -> None: ...
    def button(self, button: str, down: bool) -> None: ...
    def release_click(self, button: str, path: ClickPath) -> None: ...
    def wheel(self, amount: int) -> None: ...


class RecordingBackend:
    """Preview backend: never sends native events."""

    def __init__(self):
        self.events: list[tuple] = []

    def _record(self, event: tuple) -> None:
        self.events.append(event)
        del self.events[:-100]

    def move(self, x: float, y: float) -> None:
        self._record(("move", round(x), round(y)))

    def button(self, button: str, down: bool) -> None:
        self._record((button, down))

    def release_click(self, button: str, path: ClickPath) -> None:
        self.button(button, False)

    def wheel(self, amount: int) -> None:
        self._record(("wheel", amount))


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("data",)
    _fields_ = [("type", wintypes.DWORD), ("data", INPUTUNION)]


def enable_dpi_awareness() -> None:
    if sys.platform == "win32":
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))


class WindowsInput:
    def __init__(self, *, click_tags: ClickRunTags | None = None):
        if sys.platform != "win32":
            raise RuntimeError("실제 입력은 Windows에서만 지원합니다.")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
        self.user32.SendInput.restype = wintypes.UINT
        self.click_tags = click_tags

    def _send(
        self, flags: int, x: int = 0, y: int = 0, data: int = 0, *, extra_info: int = 0
    ) -> None:
        value = INPUT(type=0, mi=MOUSEINPUT(x, y, data & 0xFFFFFFFF, flags, 0, extra_info))
        if self.user32.SendInput(1, ctypes.byref(value), ctypes.sizeof(INPUT)) != 1:
            raise OSError(ctypes.get_last_error(), "Windows 입력이 차단되었습니다.")

    def move(self, x: float, y: float) -> None:
        width, height = self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1)
        nx = round(min(max(x, 0), width - 1) * 65535 / max(width - 1, 1))
        ny = round(min(max(y, 0), height - 1) * 65535 / max(height - 1, 1))
        self._send(0x8001, nx, ny)

    def button(self, button: str, down: bool) -> None:
        self._send(
            {("left", True): 2, ("left", False): 4, ("right", True): 8, ("right", False): 16}[
                button, down
            ]
        )

    def release_click(self, button: str, path: ClickPath) -> None:
        if self.click_tags is not None and button == "left":
            self._send(4, extra_info=self.click_tags.tag(path))
        else:
            self.button(button, False)

    def wheel(self, amount: int) -> None:
        self._send(0x0800, data=amount)


class InputController:
    """All OS writes are serialized with a heartbeat watchdog, including drag release."""

    def __init__(self, backend: InputBackend, clock=time.monotonic, *, performance=None):
        if performance is not None and not isinstance(performance, PerformanceRecorder):
            raise ValueError("invalid_performance_recorder")
        self.backend, self.clock = backend, clock
        self.performance = performance
        self.lock = threading.RLock()
        self.active = False
        self.dragging = False
        self.held: set[str] = set()
        self.mode = ControlMode.NORMAL
        self.last_seen = 0.0
        self.last_scroll = 0.0
        self.click_lock_until = 0.0
        self.error = ""
        self.stopped = threading.Event()
        self.hotkey = None

    def arm(self, valid: bool) -> bool:
        with self.lock:
            if self.stopped.is_set():
                self.pause()
                return False
            if valid:
                # Resolve a failed button-up before allowing any new input.
                if not self.active and self.held:
                    self.pause()
                    if self.held:
                        return False
                self.last_seen = self.clock()
                self.active = True
                self.error = ""
            return self.active

    def observe(self, timestamp: float, valid: bool) -> None:
        with self.lock:
            now = self.clock()
            if not valid or not 0 <= now - timestamp <= _INPUT_OBSERVATION_MAX_AGE:
                self.pause()
            else:
                self.last_seen = timestamp
                if self.active and self.performance is not None:
                    self.performance.extend_input_tracking(
                        now, valid_until=timestamp + _INPUT_OBSERVATION_MAX_AGE
                    )

    def start_performance(self, observation_timestamp: float) -> None:
        if self.performance is None:
            return
        with self.lock:
            now = self.clock()
            if self.active and 0 <= now - observation_timestamp <= _INPUT_OBSERVATION_MAX_AGE:
                self.performance.start(
                    now, tracking_valid_until=observation_timestamp + _INPUT_OBSERVATION_MAX_AGE
                )

    def _release(self) -> None:
        for button in tuple(self.held):
            # Keep the button recorded on failure so the watchdog retries button-up.
            self.backend.button(button, False)
            self.held.discard(button)
        self.dragging = False

    def _press(self, button: str, path: ClickPath) -> None:
        self.held.add(button)
        performance = self.performance
        if performance is None:
            self.backend.button(button, True)
            return
        attempted_at = self.clock()
        submitted = False
        try:
            self.backend.button(button, True)
            submitted = True
        finally:
            performance.button_down_completed(
                button, path=path, attempted_at=attempted_at, submitted=submitted
            )

    def pause(self) -> None:
        with self.lock:
            if self.active and self.performance is not None:
                self.performance.interrupt_input_tracking(self.clock())
            self.active = False
            self.mode = ControlMode.NORMAL
            try:
                self._release()
            except OSError as exc:
                self.error = str(exc)

    def _stop_after_error(self, error: OSError) -> None:
        self.pause()
        self.error = str(error)

    def set_mode(self, mode: ControlMode) -> None:
        with self.lock:
            try:
                self._release()
            except OSError as exc:
                self._stop_after_error(exc)
                raise
            self.mode = mode

    def tick_watchdog(self) -> None:
        with self.lock:
            if self.clock() - self.last_seen > _INPUT_OBSERVATION_MAX_AGE or (
                not self.active and self.held
            ):
                self.pause()

    def start_watchdog(self) -> None:
        def run():
            down = False
            was_active = False
            while not self.stopped.wait(0.025):
                self.tick_watchdog()
                if sys.platform == "win32":
                    pressed = bool(ctypes.windll.user32.GetAsyncKeyState(0x78) & 0x8000)
                    with self.lock:
                        if pressed and not down:
                            was_active = self.active
                            self.pause()
                            self.hotkey = "paused"
                        elif down and not pressed and not was_active:
                            self.hotkey = "resume"
                    down = pressed

        self.thread = threading.Thread(target=run, daemon=True, name="input-watchdog")
        self.thread.start()

    def move(
        self, point: tuple[float, float], *, source_timestamp=None, kind=MovementKind.DIRECT
    ) -> None:
        if not isinstance(kind, MovementKind):
            raise ValueError("invalid_movement_kind")
        with self.lock:
            self.tick_watchdog()
            if self.active:
                attempted_at = self.clock() if self.performance is not None else None
                try:
                    self.backend.move(*point)
                except OSError as exc:
                    self._stop_after_error(exc)
                    if self.performance is not None:
                        self.performance.input_failed(attempted_at)
                    raise
                if self.performance is not None:
                    self.performance.move_completed(
                        self.last_seen if source_timestamp is None else source_timestamp,
                        attempted_at=attempted_at,
                        finished_at=self.clock(),
                        kind=kind,
                    )

    def gesture(self, event: GestureEvent, *, path: ClickPath = ClickPath.DIRECT) -> None:
        if not isinstance(path, ClickPath):
            raise ValueError("invalid_click_path")
        with self.lock:
            if event not in (GestureEvent.LEFT, GestureEvent.RIGHT):
                self.pause()
                raise ValueError("invalid_input_gesture")
            self.tick_watchdog()
            if not self.active or self.clock() < self.click_lock_until:
                return
            if self.mode == ControlMode.SCROLL:
                self.set_mode(ControlMode.NORMAL)
                return
            try:
                if self.mode == ControlMode.DRAG and event == GestureEvent.LEFT:
                    if self.dragging:
                        self.backend.button("left", False)
                        self.held.discard("left")
                    else:
                        self._press("left", path)
                    self.dragging = not self.dragging
                    self.click_lock_until = self.clock() + 0.6
                    return
                self._release()
                button = "right" if event == GestureEvent.RIGHT else "left"
                count = 2 if self.mode == ControlMode.DOUBLE and button == "left" else 1
                for _ in range(count):
                    self._press(button, path)
                    self.backend.release_click(button, path)
                    self.held.discard(button)
                if self.mode == ControlMode.DOUBLE:
                    self.mode = ControlMode.NORMAL
                # UIA validation can delay dispatch after the detector's lock started.
                self.click_lock_until = self.clock() + 0.6
            except OSError as exc:
                self._stop_after_error(exc)
                raise

    def scroll(self, y: float, height: float) -> None:
        with self.lock:
            self.tick_watchdog()
            offset = (y / height - 0.5) * 2
            now = self.clock()
            if self.active and self.mode == ControlMode.SCROLL and abs(offset) > 0.2:
                if now - self.last_scroll > max(0.08, 0.4 * (1 - abs(offset))):
                    try:
                        self.backend.wheel(-120 if offset > 0 else 120)
                    except OSError as exc:
                        self._stop_after_error(exc)
                        raise
                    self.last_scroll = now

    def close(self) -> None:
        self.stopped.set()
        self.pause()
        if hasattr(self, "thread"):
            self.thread.join(timeout=0.2)
