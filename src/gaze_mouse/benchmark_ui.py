"""Separate, opt-in target window. Receives clicks but never generates native input."""

import argparse
import ctypes
import math
import os
import sys
import time
import uuid
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QTimer
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .benchmark import (
    BenchmarkSource,
    ClickRunTags,
    TargetingMethod,
    TargetTest,
    new_report_path,
    save_report,
)
from .core import ClickPath
from .input import enable_dpi_awareness
from .widgets import apply_theme

METHOD_LABELS = {
    TargetingMethod.DIRECT: "직접 시선 포인터",
    TargetingMethod.MAGNIFY: "확대 정밀 모드",
    TargetingMethod.SEMANTIC: "UI Automation + Jev",
}

TARGET_STYLE = """
QPushButton#testTarget { padding: 0; min-height: 0; border-radius: 6px;
                        border: 1px solid #626262; font-weight: 600; }
QPushButton#testTarget[current="true"] { background: #202020; color: #ffffff; }
QPushButton#testTarget:focus { border: 3px solid #626262; padding: 0; }
"""


def native_client_geometry(hwnd: int) -> tuple[int, int, int] | None:
    """Read the client dimensions only when Windows is using per-monitor coordinates."""
    user32 = ctypes.WinDLL("user32")
    window_context = user32.GetWindowDpiAwarenessContext
    window_context.argtypes = [wintypes.HWND]
    window_context.restype = wintypes.HANDLE
    thread_context = user32.GetThreadDpiAwarenessContext
    thread_context.argtypes = []
    thread_context.restype = wintypes.HANDLE
    awareness = user32.GetAwarenessFromDpiAwarenessContext
    awareness.argtypes = [wintypes.HANDLE]
    awareness.restype = ctypes.c_int
    per_monitor_aware = 2
    if any(
        awareness(context) != per_monitor_aware
        for context in (window_context(hwnd), thread_context())
    ):
        return None

    client_rect = user32.GetClientRect
    client_rect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    client_rect.restype = wintypes.BOOL
    window_dpi = user32.GetDpiForWindow
    window_dpi.argtypes = [wintypes.HWND]
    window_dpi.restype = wintypes.UINT
    rectangle = wintypes.RECT()
    dpi = window_dpi(hwnd)
    if not dpi or not client_rect(hwnd, ctypes.byref(rectangle)):
        return None
    return rectangle.right - rectangle.left, rectangle.bottom - rectangle.top, dpi


class TargetTestWindow(QWidget):
    def __init__(
        self, test: TargetTest, report_path: Path, *, clock=time.monotonic, native_pixels=False
    ):
        super().__init__()
        self.test, self.report_path, self.clock = test, new_report_path(report_path), clock
        self.running = False
        self.begun = False
        self.saved = False
        self.trial_generation = 0
        self.native_pixels = native_pixels
        self.message_extra_info = None
        if test.click_tags is not None:
            if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8:
                raise RuntimeError("Click attribution requires 64-bit Windows")
            read_extra = ctypes.WinDLL("user32").GetMessageExtraInfo
            read_extra.argtypes = []
            read_extra.restype = wintypes.LPARAM
            self.message_extra_info = read_extra
        self.setWindowTitle("Gaze Mouse · 표적 선택 시험")
        self.setMinimumSize(480, 480)
        self.resize(560, 580)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 24, 32, 24)
        layout.setSpacing(16)
        title = QLabel("표적 선택 시험")
        title.setObjectName("headline")
        layout.addWidget(title)
        source = (
            "마우스·키보드 점검"
            if test.source is BenchmarkSource.MANUAL
            else "시선 시험 · 사용자 지정"
        )
        self.subtitle = QLabel(f"{METHOD_LABELS[test.method]} · {source}")
        self.subtitle.setWordWrap(True)
        layout.addWidget(self.subtitle)
        self.instructions = QLabel(
            "표시된 번호를 한 번 선택하세요. 첫 선택이 빗나가거나 10초가 지나면 실패로 기록됩니다.\n"
            "이 창은 카메라·Jev·마우스 제어를 시작하지 않습니다. 방식 변경은 Gaze Mouse에서 합니다."
        )
        self.instructions.setWordWrap(True)
        layout.addWidget(self.instructions)
        self.progress = QLabel(f"준비 · 총 {len(test.sequence)}회 · Esc로 중단")
        self.progress.setObjectName("sectionTitle")
        layout.addWidget(self.progress)
        # Keep all nine UIA buttons stable. Only paint changes when the intended target changes.
        self.canvas = QWidget()
        self.canvas.setMinimumSize(240, 200)
        layout.addWidget(self.canvas, 1)
        self.targets = []
        dpr = self.devicePixelRatioF()
        size = round(44 / dpr)
        step = round(60 / dpr)
        self.cluster = QWidget(self.canvas)
        self.cluster.setFixedSize(step * 2 + size, step * 2 + size)
        self.cluster.setStyleSheet(TARGET_STYLE)
        for index in range(9):
            button = QPushButton(str(index + 1), self.cluster)
            button.setObjectName("testTarget")
            button.setAccessibleName(f"표적 {index + 1}")
            button.setGeometry(index % 3 * step, index // 3 * step, size, size)
            button.clicked.connect(lambda checked=False, i=index: self.select(i, keyboard=True))
            button.setEnabled(False)
            self.targets.append(button)
        self.status = QLabel(
            "측정 전입니다. 시선 시험에는 별도의 촬영·입력 승인과 개인정보 검증이 필요합니다."
        )
        self.status.setWordWrap(True)
        self.status.setObjectName("muted")
        self.status.setFixedHeight(self.status.fontMetrics().height() * 5)
        layout.addWidget(self.status)
        actions = QHBoxLayout()
        self.start_button = QPushButton("시험 시작")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.start_test)
        self.close_button = QPushButton("닫기")
        self.close_button.clicked.connect(self.close)
        actions.addWidget(self.start_button)
        actions.addWidget(self.close_button)
        layout.addLayout(actions)
        for widget in (self, *self.findChildren(QWidget)):
            widget.installEventFilter(self)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(20)
        QApplication.instance().screenAdded.connect(self.invalidate_layout)
        QApplication.instance().screenRemoved.connect(self.invalidate_layout)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "cluster"):
            # QRect's integer center avoids a 1px bias when dimension parity differs.
            self.cluster.move(self.canvas.rect().center() - self.cluster.rect().center())
        self.invalidate_layout()

    def moveEvent(self, event):
        super().moveEvent(event)
        self.invalidate_layout()

    def invalidate_layout(self, *args):
        if getattr(self, "begun", False) and not self.test.complete and not self.test.aborted:
            self.test.abort(layout_changed=True)
            self.finish("창 위치·크기·화면 배율 변경으로 중단했습니다. 새 시험을 시작하세요.")

    def eventFilter(self, watched, event):
        if watched is self.canvas and event.type() == QEvent.Type.Resize:
            self.cluster.move(self.canvas.rect().center() - self.cluster.rect().center())
            self.invalidate_layout()
        if self.running and event.type() == QEvent.Type.MouseButtonRelease:
            if event.button() == Qt.MouseButton.LeftButton and watched is not self.close_button:
                # Qt's implicit grab can deliver a release to the press widget.
                position = self.cluster.mapFromGlobal(event.globalPosition())
                if isinstance(watched, QPushButton):
                    watched.setDown(False)
                self.select_pointer_at(position)
                return True
        return super().eventFilter(watched, event)

    def nativeEvent(self, event_type, message):
        if (
            self.begun
            and event_type == b"windows_generic_MSG"
            and (self.native_pixels or self.message_extra_info is not None)
        ):
            msg = wintypes.MSG.from_address(int(message))
            if msg.hWnd != int(self.winId()):
                return False, 0
            if msg.message == 0x02E0:  # WM_DPICHANGED, even when Qt uses unit scale.
                self.invalidate_layout()
            if (
                self.running and self.message_extra_info is not None and msg.message == 0x0202
            ):  # WM_LBUTTONUP
                path = self.test.click_tags.path(self.message_extra_info())
                if path is not None:
                    dpr = self.devicePixelRatioF()
                    x = ctypes.c_short(msg.lParam & 0xFFFF).value / dpr
                    y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value / dpr
                    point = QPoint(math.floor(x), math.floor(y))
                    close_pos = self.close_button.mapFrom(self, point)
                    if not self.close_button.rect().contains(close_pos):
                        origin = QPointF(self.cluster.mapTo(self, QPoint()))
                        self.select_pointer_at(QPointF(x, y) - origin, path=path)
        # Let Qt finish processing the mouse release and its implicit grab.
        return False, 0

    def select_pointer_at(self, position: QPointF, *, path: ClickPath | None = None) -> None:
        pixel = QPoint(math.floor(position.x()), math.floor(position.y()))
        index = next(
            (i for i, button in enumerate(self.targets) if button.geometry().contains(pixel)), None
        )
        self.select(index, click_path=path)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def start_test(self):
        if self.begun:
            if not self.saved:
                self.report_path = self.report_path.with_name(
                    f"target-test-{uuid.uuid4().hex}.json"
                )
                self.write_result()
            return
        dpr = self.devicePixelRatioF()
        native_dpi = None
        if self.native_pixels:
            geometry = native_client_geometry(int(self.winId()))
            if dpr != 1 or geometry is None or geometry[:2] != (self.width(), self.height()):
                self.status.setText(
                    "시험 창의 물리 픽셀 크기를 확인하지 못했습니다. 시험 창을 다시 열어 주세요."
                )
                return
            native_dpi = geometry[2]
        self.begun = True
        self.start_button.setEnabled(False)
        rectangles = []
        for button in self.targets:
            point = button.mapToGlobal(button.rect().topLeft())
            rectangles.append(
                [point.x() * dpr, point.y() * dpr, button.width() * dpr, button.height() * dpr]
            )
        self.test.set_layout(rectangles, dpr, native_dpi=native_dpi)
        self.next_trial()

    def next_trial(self):
        if self.test.complete or self.test.aborted:
            return
        self.trial_generation += 1
        self.running = True
        for index, button in enumerate(self.targets):
            button.setEnabled(True)
            button.setProperty("current", index == self.test.target)
            button.style().unpolish(button)
            button.style().polish(button)
        self.progress.setText(
            f"{len(self.test.trials) + 1} / {len(self.test.sequence)} · 현재 표적 {self.test.target + 1}"
        )
        self.status.setText(
            "강조된 번호를 선택하세요. 배경이나 다른 번호 선택도 실패로 기록됩니다."
        )
        # Repaint before starting the UI-ready clock; this is not a photon/display latency measurement.
        self.repaint()
        self.test.begin(self.clock())

    def select(self, index, *, keyboard=False, click_path: ClickPath | None = None):
        if self.running and self.test.select(
            index, self.clock(), keyboard=keyboard, click_path=click_path
        ):
            self.end_trial()

    def end_trial(self):
        self.running = False
        for button in self.targets:
            button.setEnabled(False)
        last = self.test.trials[-1]
        self.status.setText(
            {
                "correct": "정확히 선택했습니다.",
                "miss": "빗나갔습니다.",
                "timeout": "10초 시간 초과입니다.",
            }[last["outcome"]]
        )
        if self.test.complete:
            self.finish("시험 완료 · 결과는 출시 합격 판정이 아닌 로컬 관찰 기록입니다.")
        else:
            generation = self.trial_generation
            QTimer.singleShot(
                700, lambda: self.next_trial() if generation == self.trial_generation else None
            )

    def tick(self):
        if self.running and self.test.expire(self.clock()):
            self.end_trial()
        if self.begun and self.test.layout:
            if self.devicePixelRatioF() != self.test.layout["device_pixel_ratio"]:
                self.invalidate_layout()

    def finish(self, message):
        self.running = False
        self.trial_generation += 1
        for button in self.targets:
            button.setEnabled(False)
        self.progress.setText(f"종료 · {len(self.test.trials)} / {len(self.test.sequence)}회 기록")
        self.status.setText(message)
        self.write_result()

    def write_result(self):
        if self.saved:
            return True
        try:
            save_report(self.test, self.report_path)
        except OSError, ValueError:
            self.status.setText(
                "결과 저장 실패 · 기존 파일은 유지합니다. ‘다른 파일로 저장’을 누르세요."
            )
            self.start_button.setText("다른 파일로 저장")
            self.start_button.setEnabled(True)
            return False
        self.saved = True
        self.status.setText(f"{self.status.text()}\n저장: {self.report_path.name}")
        self.status.setToolTip(str(self.report_path))
        return True

    def closeEvent(self, event):
        if self.begun and not self.saved:
            if not self.test.complete:
                self.test.abort()
            self.running = False
            self.trial_generation += 1
            if not self.write_result():
                event.ignore()
                return
        self.timer.stop()
        event.accept()


def run_test(test: TargetTest, report: Path, *, smoke=False):
    if sys.platform == "win32":
        # The separate measurement process needs one Qt unit per physical pixel.
        os.environ["QT_ENABLE_HIGHDPI_SCALING"] = "0"
        os.environ["QT_SCALE_FACTOR"] = "1"
        os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
    app = QApplication(sys.argv[:1])
    if len(app.screens()) != 1:
        raise RuntimeError("This test supports one monitor only")
    apply_theme(app)
    window = TargetTestWindow(test, report, native_pixels=app.platformName() == "windows")
    window.show()
    if smoke:
        QTimer.singleShot(2000, window.close)
    app.exec()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--method", required=True, type=TargetingMethod, choices=list(TargetingMethod)
    )
    parser.add_argument(
        "--source",
        type=BenchmarkSource,
        choices=list(BenchmarkSource),
        default=BenchmarkSource.MANUAL,
    )
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--repeats", type=int, default=4)
    parser.add_argument("--click-run-id", type=uuid.UUID)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    try:
        tags = ClickRunTags(args.click_run_id) if args.click_run_id is not None else None
        test = TargetTest(
            args.method, args.source, seed=args.seed, repeats=args.repeats, click_tags=tags
        )
        report = new_report_path(args.report)
    except ValueError as error:
        parser.error(str(error))
    enable_dpi_awareness()
    run_test(test, report)


if __name__ == "__main__":
    main()
