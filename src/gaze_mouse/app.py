from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing
import sys
import time
import uuid
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStyle,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from .accessibility import AccessibilityWorker, foreground_id
from .accuracy import AccuracyKind, AccuracySession, save_accuracy_report
from .benchmark import BenchmarkSource, ClickRunTags, TargetingMethod, TargetTest, new_report_path
from .calibration import CalibrationProfile, bound_to_screen
from .camera_preview_ui import CameraPreviewWindow, verify_preview_codec
from .camera_protocol import ERRORS
from .camera_session import CameraState
from .core import (
    BlinkRecovery,
    ClickPath,
    ControlMode,
    FrameObservation,
    GestureDetector,
    GestureEvent,
    OneEuroFilter,
    Rect,
    TargetCandidate,
)
from .input import InputController, RecordingBackend, WindowsInput, enable_dpi_awareness
from .offset_accuracy import OffsetAccuracySession
from .online import ConnectionTestWorker, OnlineWorker
from .package_validation import MODEL_SHA256
from .performance import MovementKind, PerformanceBackend, PerformanceRecorder
from .personal_training import PersonalTrainingSession
from .protection_session import ProtectedCameraSession as CameraSession
from .semantic import (
    AssistanceDecision,
    JevClient,
    JevError,
    SemanticTargetResolver,
    SuggestedPrecision,
)
from .session import (
    CalibrationKind,
    CalibrationSession,
    CandidateDwellTracker,
    DwellSelector,
    PendingClick,
    stable_origin,
)
from .settings import CredentialStore, Settings, data_directory
from .tracking import CAMERA_PRIVACY_BLOCK
from .widgets import Overlay, RevealFrame, SettingsDialog, apply_theme, icon_for

DISPLAY_RESTART_MESSAGE = "화면 구성이나 배율이 바뀌었습니다. 앱을 다시 시작하고 18점 보정하세요."


def model_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "models/face_landmarker.task"
    return Path(__file__).resolve().parents[2] / "models/face_landmarker.task"


def camera_package_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parents[2] / "dist/GazeMouse"


class MainWindow(QWidget):
    def __init__(
        self,
        *,
        preview=False,
        no_camera=False,
        data_dir=None,
        targeting=TargetingMethod.SEMANTIC,
        performance=None,
        click_tags: ClickRunTags | None = None,
    ):
        if not isinstance(targeting, TargetingMethod):
            raise ValueError("invalid_targeting_method")
        if click_tags is not None and preview:
            raise ValueError("Click attribution requires real-input mode")
        if performance is not None and not isinstance(performance, PerformanceRecorder):
            raise ValueError("invalid_performance_recorder")
        if performance is not None and (
            performance.backend
            is not (PerformanceBackend.PREVIEW if preview else PerformanceBackend.NATIVE)
            or performance.targeting is not targeting
        ):
            raise ValueError("performance_context_mismatch")
        super().__init__(None, Qt.WindowType.WindowStaysOnTopHint)
        self.targeting = targeting
        self.setWindowTitle("Gaze Mouse · 개발 미리보기")
        if targeting is not TargetingMethod.SEMANTIC:
            strategy = "직접 시선" if targeting is TargetingMethod.DIRECT else "확대 정밀"
            self.setWindowTitle(f"Gaze Mouse · {strategy} 비교 모드")
        self.screen = QApplication.primaryScreen()
        self.dpr = self.screen.devicePixelRatio()
        self.width_px = round(self.screen.geometry().width() * self.dpr)
        self.height_px = round(self.screen.geometry().height() * self.dpr)
        self.bounds = Rect(0, 0, self.width_px - 1, self.height_px - 1)
        self.directory = (data_dir or data_directory()).absolute()
        self.settings, warning = Settings.load(self.directory / "settings.json")
        self.preview_only = preview
        self.performance = performance
        self.input = InputController(
            RecordingBackend() if preview else WindowsInput(click_tags=click_tags),
            performance=performance,
        )
        self.input.start_watchdog()
        self.gestures = GestureDetector(wink_enabled=self.settings.wink_click)
        self.blink_recovery = BlinkRecovery(stability_radius_px=25.0)
        self.filters = [
            OneEuroFilter(self.settings.smoothing),
            OneEuroFilter(self.settings.smoothing),
        ]
        self.overlay = Overlay(self.screen)
        self.camera = None
        self.camera_blocked = False
        self.camera_isolation_consent = False
        self.camera_restart_pending = False
        self.camera_cleanup_failed = False
        self.camera_cleanup_warning_shown = False
        self.retained_camera_sessions = []
        self.accessibility = None
        self.online = OnlineWorker(performance=performance)
        self.connection_test = ConnectionTestWorker()
        self.resolver = SemanticTargetResolver()
        self.dwell = DwellSelector()
        self.candidate_dwell = CandidateDwellTracker()
        self.profile = None
        self.session_calibrated = False
        self.calibration = None
        self.calibration_notice = None
        self.accuracy = None
        self.training = None
        self.training_dialog_open = False
        self.accuracy_dialog_open = False
        self.latest = None
        self.gaze = None
        self.gaze_timestamp = None
        self.target = None
        self.target_click_path = ClickPath.LOCAL
        self.target_gaze = None
        self.candidates = []
        self.candidates_at = 0.0
        self.candidates_window = 0
        self.pending_click = None
        self.anchor = None
        self.anchor_at = 0.0
        self.zoom_pending = False
        self.zoom_generation = 0
        self.zoom_cooldown = 0.0
        self.key = ""
        self.frames = deque(maxlen=60)
        self.message = warning or "카메라 준비 → 18점 보정 → 제어 시작"
        self.f9_down = False
        self.f9_resume = False
        self.display_invalid = False
        self.settings_open = False
        self.closing = False
        self.buttons = []
        self.camera_preview = CameraPreviewWindow(self)
        self.camera_preview.stop_requested.connect(self.stop_camera)
        self.camera_preview.preview_hidden.connect(self.camera_preview_hidden)
        self.build_ui()
        self.buttons.extend((self.camera_preview.stop_button, self.camera_preview.hide_button))
        self.load_profile()
        self.load_key()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(20)
        self.overlay.show()
        self.screen.geometryChanged.connect(self.display_changed)
        self.screen.logicalDotsPerInchChanged.connect(self.display_changed)
        self.screen.physicalDotsPerInchChanged.connect(self.display_changed)
        QApplication.instance().screenAdded.connect(self.display_changed)
        QApplication.instance().screenRemoved.connect(self.display_changed)
        if not no_camera:
            QTimer.singleShot(300, self.start_camera)

    @property
    def profile_path(self):
        return (
            self.directory
            / "profiles"
            / f"camera-{self.settings.camera}-{self.width_px}x{self.height_px}.json"
        )

    def build_ui(self):
        self.setMinimumWidth(380)
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(184)
        navigation = QVBoxLayout(self.sidebar)
        navigation.setContentsMargins(16, 26, 16, 22)
        navigation.setSpacing(8)
        brand = QLabel("Gaze Mouse")
        brand.setObjectName("title")
        navigation.addWidget(brand)
        description = QLabel("시선으로 컴퓨터 조작")
        description.setObjectName("muted")
        description.setWordWrap(True)
        navigation.addWidget(description)
        navigation.addSpacing(28)
        self.control_nav = QPushButton("조작 패널")
        self.control_nav.setProperty("navigation", True)
        self.control_nav.setProperty("current", True)
        self.control_nav.setIcon(icon_for("panel"))
        self.control_nav.setIconSize(QSize(20, 20))
        self.control_nav.clicked.connect(
            lambda: self.controls_scroll.verticalScrollBar().setValue(0)
        )
        navigation.addWidget(self.control_nav)
        self.settings_nav = QPushButton("설정")
        self.settings_nav.setProperty("navigation", True)
        self.settings_nav.setIcon(icon_for("settings"))
        self.settings_nav.setIconSize(QSize(20, 20))
        self.settings_nav.clicked.connect(self.open_settings)
        navigation.addWidget(self.settings_nav)
        self.buttons.extend((self.control_nav, self.settings_nav))
        navigation.addStretch()
        release_note = QLabel("개발 미리보기\n정식 출시 전 검증 중")
        release_note.setObjectName("muted")
        release_note.setWordWrap(True)
        navigation.addWidget(release_note)
        root.addWidget(self.sidebar)
        workspace = QWidget()
        self.workspace_layout = QVBoxLayout(workspace)
        self.workspace_layout.setContentsMargins(28, 24, 28, 20)
        panel = QWidget()
        self.control_panel = panel
        panel.setMaximumWidth(560)
        self.workspace_layout.addWidget(panel, 1)
        self.workspace_layout.setAlignment(panel, Qt.AlignmentFlag.AlignHCenter)
        root.addWidget(workspace, 1)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        header = QHBoxLayout()
        self.workspace_title = QLabel("시선 제어")
        self.workspace_title.setObjectName("title")
        self.workspace_title.setMinimumHeight(32)
        header.addWidget(self.workspace_title)
        header.addStretch()
        self.state_badge = QLabel("대기")
        self.state_badge.setObjectName("badge")
        self.state_badge.setAccessibleName("현재 제어 상태")
        header.addWidget(self.state_badge)
        layout.addLayout(header)
        status_card = QFrame()
        status_card.setObjectName("statusCard")
        self.status_card = status_card
        shadow = QGraphicsDropShadowEffect(status_card)
        shadow.setBlurRadius(22)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(28, 43, 66, 16))
        status_card.setGraphicsEffect(shadow)
        status_layout = QVBoxLayout(status_card)
        self.status_layout = status_layout
        status_layout.setContentsMargins(20, 18, 20, 18)
        status_layout.setSpacing(10)
        workflow = QHBoxLayout()
        workflow.setSpacing(8)
        self.workflow_steps = []
        for index, text in enumerate(("카메라", "보정", "제어")):
            step = QLabel(f"{index + 1}  {text}")
            step.setObjectName("workflowStep")
            step.setAlignment(Qt.AlignmentFlag.AlignCenter)
            step.setMinimumHeight(32)
            step.setAccessibleName(f"{index + 1}단계 {text}")
            workflow.addWidget(step, 1)
            self.workflow_steps.append(step)
        status_layout.addLayout(workflow)
        self.headline = QLabel("시선으로 시작하세요")
        self.headline.setObjectName("headline")
        self.headline.setWordWrap(True)
        self.headline.setAlignment(Qt.AlignmentFlag.AlignLeft)
        status_layout.addWidget(self.headline)
        self.summary = QLabel(self.message)
        self.summary.setWordWrap(True)
        self.summary.setObjectName("muted")
        self.summary.setAccessibleName("현재 상태와 다음 단계")
        self.summary.setAlignment(Qt.AlignmentFlag.AlignLeft)
        status_layout.addWidget(self.summary)
        self.network_status = QLabel("인터넷 사용 중")
        self.network_status.setObjectName("network")
        self.network_status.setAccessibleDescription(
            "Jev에 온라인 요청을 보내고 응답을 기다리는 중입니다."
        )
        self.network_status.setToolTip("Jev 응답 대기 · 인터넷을 사용하고 있습니다.")
        self.network_status.setVisible(False)
        header.insertWidget(2, self.network_status)
        self.advice = QLabel("")
        self.advice.setWordWrap(True)
        self.advice.setObjectName("muted")
        self.advice.setVisible(False)
        status_layout.addWidget(self.advice)
        self.control_button = QPushButton("제어 시작")
        self.control_button.setObjectName("primary")
        self.control_button.setMinimumWidth(240)
        self.control_button.setToolTip(
            "제어 중에는 일시정지합니다. F9로도 정지·재개할 수 있습니다."
        )
        self.control_button.clicked.connect(self.activate_primary_action)
        status_layout.addWidget(self.control_button)
        self.buttons.append(self.control_button)
        layout.addWidget(status_card)
        self.controls_scroll = QScrollArea()
        self.controls_scroll.setWidgetResizable(True)
        self.controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        controls = QVBoxLayout(content)
        controls.setContentsMargins(0, 0, 4, 0)
        controls.setSpacing(12)
        self.controls_scroll.setWidget(content)
        layout.addWidget(self.controls_scroll, 1)
        modes = QFrame()
        mode_layout = QVBoxLayout(modes)
        mode_layout.setContentsMargins(0, 0, 0, 0)
        mode_layout.setSpacing(10)
        mode_title = QLabel("조작 방식")
        mode_title.setObjectName("sectionTitle")
        mode_heading = QHBoxLayout()
        mode_heading.addWidget(mode_title)
        mode_heading.addStretch()
        mode_hint = QLabel("응시로 전환")
        mode_hint.setObjectName("eyebrow")
        mode_heading.addWidget(mode_hint)
        mode_layout.addLayout(mode_heading)
        mode_grid = QGridLayout()
        mode_grid.setSpacing(8)
        mode_grid.setColumnStretch(0, 1)
        mode_grid.setColumnStretch(1, 1)
        mode_layout.addLayout(mode_grid)
        self.mode_buttons = {}
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        mode_icons = ("click", "double", "drag", "scroll")
        for index, (mode, text) in enumerate(
            [
                (ControlMode.NORMAL, "일반 클릭"),
                (ControlMode.DOUBLE, "더블클릭"),
                (ControlMode.DRAG, "드래그"),
                (ControlMode.SCROLL, "스크롤"),
            ]
        ):
            button = QPushButton(text)
            button.setProperty("mode", True)
            button.setIcon(icon_for(mode_icons[index]))
            button.setIconSize(QSize(20, 20))
            button.setAccessibleName(text)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, selected=mode: self.set_mode(selected))
            self.mode_group.addButton(button)
            self.mode_buttons[mode] = button
            mode_grid.addWidget(button, index // 2, index % 2)
            self.buttons.append(button)
        self.wink_button = QPushButton()
        self.wink_button.setObjectName("wink")
        self.wink_button.setIcon(icon_for("wink"))
        self.wink_button.setIconSize(QSize(20, 20))
        self.wink_button.setCheckable(True)
        self.wink_button.setChecked(self.settings.wink_click)
        self.update_wink_label()
        self.wink_button.setToolTip(
            "기존 깜박임 클릭을 유지하며, 왼쪽·오른쪽 윙크 클릭을 추가합니다."
        )
        self.wink_button.clicked.connect(self.toggle_wink)
        mode_layout.addWidget(self.wink_button)
        self.buttons.append(self.wink_button)
        controls.addWidget(modes)
        self.preparation_toggle = QPushButton("보정 및 상태 확인  +")
        self.preparation_toggle.setObjectName("disclosure")
        self.preparation_toggle.setCheckable(True)
        self.preparation_toggle.setAccessibleName("보정 및 상태 확인 펼치기")
        controls.addWidget(self.preparation_toggle)
        self.preparation_panel = RevealFrame()
        preparation_grid = QGridLayout(self.preparation_panel)
        preparation_grid.setContentsMargins(0, 0, 0, 0)
        preparation_grid.setSpacing(8)
        self.calibration_buttons = []
        button = QPushButton("9점 보정")
        button.setToolTip("수동 보정과 재보정은 9개 지점으로 새로 계산합니다.")
        button.clicked.connect(lambda: self.begin_calibration(CalibrationKind.MANUAL))
        preparation_grid.addWidget(button, 0, 0, 1, 2)
        self.buttons.append(button)
        self.calibration_buttons.append(button)
        precision = QPushButton(CalibrationKind.PRECISION.label)
        precision.setToolTip("화면을 5×5로 나눈 25개 지점으로 새 보정을 계산합니다.")
        precision.clicked.connect(lambda: self.begin_calibration(CalibrationKind.PRECISION))
        preparation_grid.addWidget(precision, 1, 0, 1, 2)
        self.buttons.append(precision)
        self.calibration_buttons.append(precision)
        self.accuracy_button = QPushButton("정확도 측정")
        self.accuracy_button.setToolTip(
            "보정과 별도 검증점을 3초씩 응시해 오차·치우침·떨림을 기록합니다. "
            "확대·스냅·Jev·클릭은 끈 상태로 측정합니다."
        )
        accuracy_menu = QMenu(self.accuracy_button)
        for kind in AccuracyKind:
            action = accuracy_menu.addAction(kind.label)
            action.triggered.connect(lambda checked=False, k=kind: self.begin_accuracy(k))
        if self.preview_only:
            compare_offset = accuracy_menu.addAction(OffsetAccuracySession.label)
            compare_offset.triggered.connect(lambda: self.begin_accuracy(compare_offset=True))
        self.accuracy_button.setMenu(accuracy_menu)
        preparation_grid.addWidget(self.accuracy_button, 3, 0, 1, 2)
        self.buttons.append(self.accuracy_button)
        self.training_button = QPushButton("개인 시선 학습")
        self.training_button.setToolTip(
            "선택적으로 한 번 표본을 모아 개인 모델을 저장하고 재사용합니다."
        )
        training_menu = QMenu(self.training_button)
        training_menu.addAction("표본 수집 · 약 7분", self.begin_training)
        training_menu.addAction("중단한 표본 수집 이어서 하기", self.resume_training)
        training_menu.addAction("저장한 표본으로 다시 학습", self.train_saved_samples)
        training_menu.addAction("저장한 개인 모델 사용", self.use_saved_personal_model)
        training_menu.addAction("저장한 학습 표본 삭제", self.delete_training_samples)
        self.training_button.setMenu(training_menu)
        preparation_grid.addWidget(self.training_button, 2, 0, 1, 2)
        self.buttons.append(self.training_button)
        restart = QPushButton("카메라 재시작")
        restart.clicked.connect(self.toggle_camera)
        self.camera_button = restart
        preparation_grid.addWidget(restart, 4, 0, 1, 2)
        self.buttons.append(restart)
        preview = QPushButton("카메라 화면 · 눈 인식 확인")
        preview.clicked.connect(self.open_camera_preview)
        preparation_grid.addWidget(preview, 5, 0, 1, 2)
        self.buttons.append(preview)
        controls.addWidget(self.preparation_panel)
        self.preparation_panel.hide()
        self.preparation_toggle.toggled.connect(self.toggle_preparation_panel)
        self.buttons.append(self.preparation_toggle)
        self.details_panel = RevealFrame()
        self.details_panel.setObjectName("detailsPanel")
        details_layout = QVBoxLayout(self.details_panel)
        details_layout.setContentsMargins(12, 12, 12, 12)
        self.status = QLabel(self.message)
        self.status.setWordWrap(True)
        self.status.setAccessibleName("상세 점검 상태")
        details_layout.addWidget(self.status)
        self.metrics = QLabel("추적 대기")
        self.metrics.setObjectName("muted")
        self.metrics.setWordWrap(True)
        details_layout.addWidget(self.metrics)
        guidance = QLabel(
            "버튼 응시 0.8초 · 두 번 깜박임: 선택\n"
            "긴 눈감음 후 뜨기: 우클릭 · 입 벌리기 1초: 정지·재개"
        )
        guidance.setObjectName("muted")
        guidance.setWordWrap(True)
        details_layout.addWidget(guidance)
        controls.addWidget(self.details_panel)
        self.details_panel.hide()
        tools_grid = QGridLayout()
        self.zoom_button = QPushButton("정밀 확대")
        self.zoom_button.setObjectName("precision")
        self.zoom_button.setIcon(icon_for("zoom"))
        self.zoom_button.setIconSize(QSize(20, 20))
        self.zoom_button.clicked.connect(self.toggle_zoom)
        self.settings_button = QPushButton("설정")
        self.settings_button.setIcon(icon_for("settings"))
        self.settings_button.setIconSize(QSize(20, 20))
        self.settings_button.clicked.connect(self.open_settings)
        tools_grid.addWidget(self.zoom_button, 0, 0)
        tools_grid.addWidget(self.settings_button, 0, 1)
        self.buttons.extend((self.zoom_button, self.settings_button))
        controls.addStretch()
        layout.addLayout(tools_grid)
        note = QLabel(
            "F9  정지·재개" + ("    ·    실제 입력 없는 미리보기" if self.preview_only else "")
        )
        note.setObjectName("shortcut")
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(note)
        self.refresh_control_ui()
        available = self.screen.availableGeometry()
        self.resize(min(900, available.width() - 40), min(740, available.height() - 40))
        self.move(self.screen.availableGeometry().topLeft() + QPoint(16, 16))
        self.tray = QSystemTrayIcon(
            self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon), self
        )
        menu = QMenu()
        for text, callback in [
            ("창 보기", self.showNormal),
            ("정지", self.pause),
            ("종료", self.close),
        ]:
            action = QAction(text, self)
            action.triggered.connect(callback)
            menu.addAction(action)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("Gaze Mouse")
        self.tray.show()

    def resizeEvent(self, event):
        compact = self.width() < 720
        self.sidebar.setVisible(not compact)
        self.settings_button.setVisible(compact)
        self.workspace_title.setText("Gaze Mouse" if compact else "시선 제어")
        self.workspace_layout.setContentsMargins(*(20, 20, 20, 16) if compact else (28, 24, 28, 20))
        self.control_panel.layout().setSpacing(12 if compact else 16)
        self.status_layout.setContentsMargins(*(16, 12, 16, 12) if compact else (24, 22, 24, 22))
        self.status_layout.setSpacing(8 if compact else 10)
        margins = self.workspace_layout.contentsMargins()
        panel_width = self.width() - margins.left() - margins.right()
        if not compact:
            panel_width -= self.sidebar.width()
        self.control_panel.setFixedWidth(min(560, panel_width))
        super().resizeEvent(event)

    def toggle_preparation_panel(self, expanded):
        self.preparation_panel.reveal(expanded)
        self.details_panel.reveal(expanded)
        self.preparation_toggle.setText(
            "보정 및 상태 확인  −" if expanded else "보정 및 상태 확인  +"
        )
        self.preparation_toggle.setAccessibleName(
            "보정 및 상태 확인 접기" if expanded else "보정 및 상태 확인 펼치기"
        )

    @staticmethod
    def _cleanup_unconfirmed(camera):
        report = camera.diagnostics()
        if report.get("cleanup_owner_retained"):
            return True
        return camera.poll() == ("error", ERRORS["isolation_cleanup_failed"]) and report.get(
            "cleanup_owner_retained", True
        )

    def refresh_control_ui(self):
        active = self.input.active
        blocked = self.camera_blocked
        camera_state = self.camera.state if self.camera else CameraState.IDLE
        tracking_ready = self.valid_tracking()
        measuring = any(s is not None for s in (self.calibration, self.accuracy, self.training))
        needs_camera = self.camera is None and not tracking_ready and not active and not measuring
        waiting_for_face = (
            camera_state is CameraState.RUNNING
            and not tracking_ready
            and not active
            and not measuring
        )
        cleanup_pending = camera_state is CameraState.CLEANUP_PENDING
        busy = (
            camera_state
            in {CameraState.PREPARING, CameraState.STOPPING, CameraState.CLEANUP_PENDING}
            or self.closing
        )
        calibrated = self.profile is not None and self.session_calibrated
        recovering = (
            calibrated
            and tracking_ready
            and self.gaze is not None
            and self.blink_recovery.recovering
            and not (blocked or busy or self.calibration_notice)
        )
        current_step = (
            0
            if self.display_invalid or blocked or busy
            else 2
            if active
            else 1
            if measuring
            else 0
            if not tracking_ready
            else 2
            if calibrated
            else 1
        )
        for index, (step, text) in enumerate(
            zip(self.workflow_steps, ("카메라", "보정", "제어"), strict=True)
        ):
            phase = (
                "complete"
                if index < current_step
                else "current"
                if index == current_step
                else "upcoming"
            )
            if index == current_step and (self.display_invalid or blocked or cleanup_pending):
                phase = "attention"
            if step.property("phase") != phase:
                step.setProperty("phase", phase)
                step.style().unpolish(step)
                step.style().polish(step)
            step.setText(f"{text} 완료" if index < current_step else f"{index + 1}  {text}")
            description = {
                "complete": "완료",
                "current": "현재 단계",
                "upcoming": "대기",
                "attention": "확인 필요",
            }[phase]
            step.setAccessibleDescription(f"{text}: {description}")
        self.headline.setText(
            "화면 변경 · 재시작 필요"
            if self.display_invalid
            else "시선을 맞추는 중"
            if self.calibration
            else "정확도를 측정하는 중"
            if self.accuracy
            else "개인 시선 표본을 모으는 중"
            if self.training
            else "시선 안정화 중"
            if recovering
            else "시선으로 제어 중"
            if active
            else "격리 정리 확인이 필요합니다"
            if cleanup_pending
            else "카메라 사용 보류"
            if blocked
            else "카메라 환경 준비 중"
            if camera_state is CameraState.PREPARING
            else "카메라 환경 정리 중"
            if camera_state is CameraState.STOPPING or self.closing
            else "보정 결과를 확인하세요"
            if self.calibration_notice
            else "얼굴과 눈을 확인하세요"
            if waiting_for_face
            else "카메라를 준비하세요"
            if needs_camera
            else "시선 제어를 시작하세요"
            if calibrated
            else "시선을 보정하세요"
        )
        self.summary.setText(
            DISPLAY_RESTART_MESSAGE
            if self.display_invalid
            else "개인정보 보호 점검 중입니다. 카메라는 아직 사용하지 않습니다."
            if CAMERA_PRIVACY_BLOCK and self.message == CAMERA_PRIVACY_BLOCK
            else (
                "먼저 카메라를 준비해 얼굴과 눈을 확인하세요."
                if needs_camera
                else "카메라 화면에서 얼굴과 양쪽 눈을 확인하세요."
                if waiting_for_face
                else "초록 시선 표시를 확인한 뒤 제어를 시작하세요."
                if calibrated
                else "18개 표적을 차례로 응시해 시선을 맞춥니다."
            )
            if self.message == "카메라 준비 → 18점 보정 → 제어 시작"
            else self.display_message
        )
        self.summary.setAccessibleDescription(self.summary.text())
        self.network_status.setVisible(self.connection_test.busy or self.online.busy)
        self.state_badge.setText(
            "재시작 필요"
            if self.display_invalid
            else "보정 중"
            if self.calibration
            else "정확도 측정"
            if self.accuracy
            else "개인 학습"
            if self.training
            else "시선 회복 중"
            if recovering
            else "제어 중"
            if active
            else "정리 확인"
            if cleanup_pending
            else "촬영 차단"
            if blocked
            else "준비 중"
            if camera_state is CameraState.PREPARING
            else "정리 중"
            if camera_state is CameraState.STOPPING or self.closing
            else "보정 확인"
            if self.calibration_notice
            else "인식 대기"
            if waiting_for_face
            else "카메라 대기"
            if needs_camera
            else "시작 준비됨"
            if calibrated
            else "보정 대기"
            if tracking_ready
            else "일시정지"
        )
        tone = (
            "warning"
            if self.display_invalid or blocked or cleanup_pending or self.calibration_notice
            else "neutral"
            if recovering
            else "positive"
            if active
            else "neutral"
        )
        if self.state_badge.property("tone") != tone:
            self.state_badge.setProperty("tone", tone)
            self.state_badge.style().unpolish(self.state_badge)
            self.state_badge.style().polish(self.state_badge)
        self.state_badge.setAccessibleDescription(
            "시선 회복 중 · 깜박임 뒤 눈을 다시 인식하는 동안 마지막 시선 위치를 유지합니다."
            if recovering
            else self.state_badge.text()
        )
        self.control_button.setText(
            "앱 재시작 필요"
            if self.display_invalid
            else "보정 취소"
            if self.calibration
            else "측정 취소"
            if self.accuracy
            else "학습 취소"
            if self.training
            else "일시정지"
            if active
            else "정리 다시 시도"
            if cleanup_pending
            else "카메라 점검 대기"
            if blocked
            else "카메라 준비 대기"
            if camera_state is CameraState.PREPARING
            else "카메라 정리 대기"
            if camera_state is CameraState.STOPPING or self.closing
            else "얼굴 감지 대기"
            if waiting_for_face
            else "카메라 준비"
            if needs_camera
            else "제어 시작"
            if self.profile is not None and self.session_calibrated
            else "제어 시작 · 18점 보정"
        )
        self.control_button.setEnabled(
            not self.display_invalid
            and not self.closing
            and (not busy or cleanup_pending)
            and (not blocked or active or measuring or cleanup_pending)
            and (not cleanup_pending or self.camera.is_alive())
            and not waiting_for_face
        )
        self.control_button.setAccessibleDescription(
            "기존 보호 도우미의 격리 자원 정리만 다시 시도합니다. 촬영은 재개하지 않습니다."
            if cleanup_pending
            else "카메라 화면에서 얼굴과 양쪽 눈이 감지되면 보정·제어를 시작할 수 있습니다."
            if waiting_for_face
            else "촬영 전 카메라 격리와 통신 보호 정책의 동의창을 엽니다."
            if needs_camera
            else "시선 제어를 시작하거나 일시정지합니다."
        )
        self.control_button.setToolTip(
            "촬영 없이 기존 격리 자원의 정리만 다시 시도합니다."
            if cleanup_pending
            else "카메라 화면에서 얼굴과 양쪽 눈 인식 상태를 먼저 확인하세요."
            if waiting_for_face
            else "먼저 카메라 환경을 준비합니다. 첫 제어 시작 전 18점 보정을 진행합니다."
            if needs_camera
            else "보정 후 제어를 시작합니다. F9로 일시정지·재개할 수 있습니다."
        )
        for button in self.calibration_buttons:
            button.setEnabled(
                not self.display_invalid
                and not busy
                and self.accuracy is None
                and self.training is None
            )
        self.accuracy_button.setEnabled(
            not self.display_invalid
            and not busy
            and self.calibration is None
            and self._accuracy_profile() is not None
            and self.training is None
        )
        self.training_button.setEnabled(not self.display_invalid and not busy and not measuring)
        self.camera_button.setText(
            "정리 다시 시도"
            if cleanup_pending
            else "준비 취소"
            if camera_state is CameraState.PREPARING
            else "카메라 준비"
            if needs_camera
            else "카메라 재시작"
        )
        self.camera_button.setAccessibleDescription(
            "기존 보호 도우미의 격리 자원 정리만 다시 시도합니다. 촬영은 재개하지 않습니다."
            if cleanup_pending
            else "카메라 환경을 준비하거나 재시작합니다."
        )
        self.camera_button.setEnabled(
            not self.display_invalid
            and not self.closing
            and camera_state is not CameraState.STOPPING
            and not self.camera_cleanup_failed
            and (not cleanup_pending or self.camera.is_alive())
        )
        self.zoom_button.setText(
            "확대 닫기" if self.overlay.zoom_source or self.zoom_pending else "정밀 확대"
        )
        self.zoom_button.setEnabled(not self.display_invalid and not busy and not measuring)
        # PRECISION is temporary and must not leave a stale base mode highlighted.
        self.mode_group.setExclusive(False)
        for mode, button in self.mode_buttons.items():
            button.setChecked(self.input.mode == mode)
            button.setEnabled(not self.display_invalid)
        self.mode_group.setExclusive(True)
        self.advice.setVisible(bool(self.advice.text()))

    def update_wink_label(self):
        self.wink_button.setText("윙크 클릭: " + ("켜짐" if self.settings.wink_click else "꺼짐"))

    def toggle_wink(self):
        enabled = not self.settings.wink_click
        self.settings.wink_click = enabled
        self.gestures.wink_enabled = enabled
        self.gestures.reset()
        self.wink_button.setChecked(enabled)
        self.update_wink_label()
        self.message = (
            "윙크 클릭 켜짐 · 왼쪽 눈=좌클릭, 오른쪽 눈=우클릭"
            if enabled
            else "윙크 클릭 꺼짐 · 기존 깜박임 클릭은 유지됩니다."
        )
        try:
            self.settings.save(self.directory / "settings.json")
        except OSError:
            self.message += " · 이번 실행에만 적용됨(설정 저장 실패)"

    def load_profile(self):
        self.session_calibrated = False
        if self.display_invalid:
            self.profile = None
            return
        try:
            self.profile = CalibrationProfile.load(
                self.profile_path, self.settings.camera, self.width_px, self.height_px
            )
            self.gestures.eye_threshold = self.profile.eye_threshold
            # An explicitly accepted personal model is reusable across launches.
            self.session_calibrated = self.profile.personal is not None
        except FileNotFoundError:
            self.profile = None
        except OSError, ValueError, TypeError, KeyError:
            self.profile = None
            self.message = "보정 파일을 읽지 못했습니다. 18점 보정을 진행하세요."

    def load_key(self):
        self.key = ""
        if self.settings.jev_enabled and self.settings.jev_consent:
            try:
                self.key = CredentialStore().get()
            except RuntimeError, OSError:
                self.message = "저장된 키를 읽지 못했습니다. Jev 없이 정밀 모드를 사용합니다."

    @property
    def display_message(self):
        if self.calibration_notice and self.message != self.calibration_notice:
            return f"{self.calibration_notice}\n{self.message}"
        return self.message

    def cancel_calibration(self):
        if self.calibration is not None:
            self.calibration_notice = "보정 취소 · 새 보정은 저장하지 않았습니다. 다시 시작하세요."
        self.calibration = self.overlay.calibration = None

    def cancel_accuracy(self, *, save_partial=False):
        session = self.accuracy
        if session is not None:
            self.input.pause()
            self.gestures.cancel_click_candidates()
            session.abort()
            if save_partial and session.has_results:
                try:
                    path = self._accuracy_report_path()
                    save_accuracy_report(session.report(), path)
                    self.message = (
                        f"정확도 측정 중단 · 부분 결과 저장: {path.name} "
                        "(출시 합격 판정이 아닙니다)"
                    )
                except (OSError, ValueError) as exc:
                    self.message = f"정확도 측정 중단 · 부분 결과 저장 실패: {exc}"
            else:
                self.message = "정확도 측정 취소 · 결과는 저장하지 않았습니다."
        self.accuracy = self.overlay.accuracy = None
        self.gaze = self.gaze_timestamp = self.anchor = None
        self.overlay.point = None

    def invalidate_selection(self):
        self.target = self.target_gaze = self.pending_click = None
        self.target_click_path = ClickPath.LOCAL
        self.candidates = []
        self.candidate_dwell.reset()
        self.resolver.cancel()
        self.overlay.target = None
        self.advice.setText("")

    def update_candidate_dwell(self, now):
        point = None
        if (
            self.input.active
            and self.valid_tracking()
            and 0 <= now - self.candidates_at < 0.4
            and self.gaze is not None
            and self.latest is not None
            and not self.blink_recovery.recovering
        ):
            eyes = [
                self.latest.eye_open,
                *[
                    value
                    for value in (self.latest.left_eye_open, self.latest.right_eye_open)
                    if value is not None
                ],
            ]
            if min(eyes) >= self.gestures.eye_threshold:
                point = self.gaze
        self.candidates = self.candidate_dwell.update(self.candidates, point, now)

    def pause(self):
        self.input.pause()
        self.dwell.latch_current()
        self.invalidate_selection()
        self.overlay.clear_zoom()
        self.zoom_pending = False
        self.message = (
            DISPLAY_RESTART_MESSAGE
            if self.display_invalid
            else "일시정지 · 입 벌리기 또는 제어 시작으로 재개"
        )
        self.refresh_control_ui()

    def _clear_gaze_fixation(self):
        self.gaze = self.gaze_timestamp = self.overlay.point = self.anchor = None
        self.zoom_pending = False
        self.gestures.cancel_click_candidates()
        self.blink_recovery.reset()
        for axis in self.filters:
            axis.reset()

    def display_changed(self, *args):
        if self.closing:
            return
        self.display_invalid = True
        self.session_calibrated = False
        self.calibration_notice = None
        self.profile = None
        self.cancel_training()
        self.calibration = self.overlay.calibration = None
        self.accuracy = self.overlay.accuracy = None
        self.gaze = self.gaze_timestamp = self.anchor = None
        self.overlay.point = None
        self.gestures.reset()
        # Even a queued capture must not restore an overlay using the old coordinates.
        self.zoom_generation += 1
        self.pause()
        self.overlay.message = ""
        self.overlay.hide()
        self.show()

    def valid_tracking(self):
        return (
            self.latest is not None
            and (self.camera is None or self.camera.state is CameraState.RUNNING)
            and self.latest.confidence >= 0.6
            and 0 <= time.monotonic() - self.latest.timestamp < 0.25
        )

    def activate_primary_action(self):
        # Only the visible action's activation authorizes cleanup. F9 and face
        # gestures still call toggle_control(), which cannot retry resources.
        if self.camera and self.camera.state is CameraState.CLEANUP_PENDING:
            self.toggle_camera()
        elif (
            self.camera is None
            and self.calibration is None
            and self.accuracy is None
            and self.training is None
            and not self.input.active
            and not self.valid_tracking()
        ):
            # Only the visible button prepares a camera; F9/face gestures cannot grant consent.
            self.start_camera()
        else:
            if (
                self.valid_tracking()
                or self.calibration is not None
                or self.accuracy is not None
                or self.training is not None
                or self.input.active
            ):
                if self.camera_preview.isVisible():
                    self.gestures.reset()
                self.camera_preview.hide()
            self.toggle_control()

    @property
    def input_dialog_open(self) -> bool:
        # Modal dialogs run nested event loops that keep delivering camera observations.
        return self.training_dialog_open or self.accuracy_dialog_open

    def toggle_control(self):
        if self.input_dialog_open:
            self.input.pause()
            return
        if self.camera_preview.isVisible() and not self.input.active:
            self.pause()
            self.message = "눈 인식 확인 중 · 얼굴이 감지되면 메인 버튼으로 보정·제어를 시작하세요."
            self.refresh_control_ui()
            return
        if self.display_invalid:
            self.message = DISPLAY_RESTART_MESSAGE
            return
        if self.camera and self.camera.state in {
            CameraState.PREPARING,
            CameraState.STOPPING,
            CameraState.CLEANUP_PENDING,
        }:
            self.pause()
            self.message = "카메라 준비·정리 중에는 제어를 시작할 수 없습니다."
            return
        if self.training:
            self.cancel_training()
            self.show()
        elif self.calibration:
            self.cancel_calibration()
            self.overlay.show()
            self.show()
            self.pause()
        elif self.accuracy:
            self.cancel_accuracy(save_partial=True)
            self.overlay.show()
            self.show()
            self.pause()
        elif self.input.active:
            self.pause()
        elif self.profile is None or not self.session_calibrated:
            self.begin_calibration(CalibrationKind.STARTUP)
        elif self.valid_tracking():
            if self.input.arm(True):
                self.gestures.cancel_click_candidates()
                self.message = "미리보기 제어 중" if self.preview_only else "실제 마우스 제어 중"
            else:
                self.message = (
                    "버튼 해제 실패 · 제어는 정지 상태입니다. "
                    "잠시 후 ‘제어 시작’으로 다시 시도하세요."
                )
        else:
            self.message = "얼굴이 안정적으로 감지된 후 시작하세요."
        self.refresh_control_ui()

    def set_mode(self, mode):
        self.invalidate_selection()
        self.overlay.clear_zoom()
        self.zoom_pending = False
        try:
            self.input.set_mode(mode)
        except OSError:
            self.pause()
            self.message = (
                "입력 오류로 제어를 정지했습니다. 잠시 후 ‘제어 시작’으로 다시 시도하세요."
            )
        else:
            self.message = f"{mode.value} 모드"
        self.refresh_control_ui()

    def toggle_camera(self):
        if self.closing or self.display_invalid:
            return
        if self.camera and self.camera.state is CameraState.CLEANUP_PENDING:
            self.pause()
            self.camera_restart_pending = False
            try:
                self.camera.retry_cleanup()
            except RuntimeError:
                self.message = (
                    "정리 재시도를 요청하지 못했습니다. 연결 상태와 정리 기록을 확인하세요."
                )
            else:
                self.message = "격리 정리를 다시 시도합니다. 촬영은 재개하지 않습니다."
            self.refresh_control_ui()
        elif self.camera and self.camera.state is CameraState.PREPARING:
            self.pause()
            self.camera_restart_pending = False
            self.camera.close()
            self.message = "카메라 준비 취소·격리 권한 정리 중입니다."
            self.refresh_control_ui()
        else:
            self.start_camera()

    def open_camera_preview(self):
        self.cancel_training()
        self.pause()  # Testing a wink must never click another application.
        self.gestures.reset()
        if self.camera is None:
            self.start_camera()
            return
        self.camera_preview.waiting("새 카메라 영상을 기다립니다.")
        self.camera_preview.show()
        self.camera_preview.raise_()

    def camera_preview_hidden(self):
        if self.camera is not None:
            self.camera.discard_preview()

    def stop_camera(self):
        self.pause()
        self.camera_restart_pending = False
        self.cancel_calibration()
        self.cancel_training()
        if self.camera is not None:
            self.camera.close()
        self.camera_preview.waiting("카메라 중단 요청 · 작업자와 격리 환경을 정리합니다.")
        self.message = "카메라 중단 요청 · 작업자와 격리 환경을 정리합니다."
        self.show()
        self.refresh_control_ui()

    def start_camera(self):
        if self.closing or self.display_invalid:
            return
        self.cancel_training()
        if self.camera and self.camera.state is CameraState.CLEANUP_PENDING:
            self.pause()
            self.camera_restart_pending = False
            self.message = "먼저 ‘정리 다시 시도’로 기존 격리 환경의 정리를 확인하세요."
            self.refresh_control_ui()
            return
        self.pause()
        self.latest = None
        self.gaze = None
        self.gaze_timestamp = None
        self.overlay.point = None
        self.frames.clear()
        self.camera_blocked = False
        if self.camera:
            self.camera.close()
            if self.camera.is_alive():
                self.camera_restart_pending = True
                self.message = "기존 카메라 종료·격리 정리 후 다시 준비합니다."
                self.refresh_control_ui()
                return
            if self._cleanup_unconfirmed(self.camera):
                self.camera_cleanup_failed = True
                self.retained_camera_sessions.append(self.camera)
            self.camera = None
        self.camera_restart_pending = False
        if self.camera_cleanup_failed:
            self.camera_blocked = True
            self.message = ERRORS["isolation_cleanup_failed"]
            self.refresh_control_ui()
            return
        if CAMERA_PRIVACY_BLOCK:
            self.camera_blocked = True
            self.message = CAMERA_PRIVACY_BLOCK
            self.refresh_control_ui()
            return
        model = model_path()
        if not model.exists():
            self.message = "모델이 없습니다. scripts/download_model.py를 먼저 실행하세요."
            return
        if not self.camera_isolation_consent:
            dialog = QMessageBox(self)
            dialog.setWindowTitle("카메라 격리 및 통신 보호")
            dialog.setText("카메라용 임시 격리 환경과 통신 차단 정책을 준비할까요?")
            dialog.setInformativeText(
                "실험용 활성화 상태입니다. 실제 촬영의 통신 개인정보·비정상 복구·시선 정확도는 "
                "검증을 마치지 않았습니다. 실행 허용은 검증 합격을 뜻하지 않습니다.\n"
                "지원 버전에서는 같은 영상의 로컬 미리보기와 눈 인식 표시를 사용합니다. "
                "미리보기는 파일에 저장하거나 Jev에 보내지 않습니다.\n"
                "새 임시 프로필 전용 통신 차단 규칙 4개를 추가하고, 작업자 종료 확인 후 제거합니다. "
                "읽기·실행 권한은 새 실행 파일 복사본에만 부여하고 제거합니다.\n"
                "원본 폴더 권한·기존 방화벽 규칙·전역 설정은 바꾸지 않습니다. "
                "정리 확인 실패 시 관련 항목과 기록을 보존하며, 복사본과 기록은 로컬에 남습니다.\n"
                "동의는 이번 앱 실행의 카메라 준비·재시작에만 적용됩니다. "
                "준비 시 별도 보호 도우미의 Windows 관리자 승인 창을 요청합니다. "
                "설치·관리자 권한 승인·실제 입력·Jev 전송 동의를 대신하지 않습니다."
            )
            prepare = dialog.addButton("동의하고 준비", QMessageBox.ButtonRole.AcceptRole)
            cancel = dialog.addButton("취소", QMessageBox.ButtonRole.RejectRole)
            dialog.setDefaultButton(cancel)
            dialog.setEscapeButton(cancel)
            try:
                dialog.exec()
                approved = dialog.clickedButton() is prepare
            finally:
                dialog.deleteLater()
            if self.closing:
                return
            if not approved:
                self.message = "카메라 환경 준비를 취소했습니다."
                self.refresh_control_ui()
                return
            self.camera_isolation_consent = True
        self.camera = CameraSession(
            self.settings.camera,
            camera_package_path(),
            self.directory / "camera-isolation",
            performance=self.performance,
            policy_consent=self.camera_isolation_consent,
        )
        self.camera.start()
        self.gestures.reset()
        self.camera_preview.waiting("카메라 준비 중 · 관리자 승인을 기다릴 수 있습니다.")
        self.camera_preview.show()
        self.message = "카메라 격리 환경 준비 중 · 작업자가 종료된 뒤 권한을 정리합니다."
        self.refresh_control_ui()

    def begin_calibration(self, kind=CalibrationKind.MANUAL):
        if self.training is not None or self.training_dialog_open:
            self.message = "개인 학습을 마치거나 취소한 뒤 보정하세요."
            return
        if self.display_invalid:
            self.message = DISPLAY_RESTART_MESSAGE
            self.refresh_control_ui()
            return
        if self.accuracy is not None:
            self.message = "정확도 측정 중에는 보정을 시작할 수 없습니다."
            return
        if not self.valid_tracking():
            self.message = "카메라에서 얼굴을 찾은 후 보정을 시작하세요."
            return
        self.pause()
        self.calibration_notice = None
        self.calibration = CalibrationSession(
            self.width_px,
            self.height_px,
            self.settings.camera,
            kind=kind,
            assist=self.settings.calibration_assist,
        )
        self.overlay.calibration = self.calibration
        self.camera_preview.hide()
        self.hide()
        self.overlay.raise_()

    def finish_calibration(self):
        try:
            profile = self.calibration.finish()
            profile.save(self.profile_path)
            self.profile = profile
            self.session_calibrated = True
            self.gestures.eye_threshold = profile.eye_threshold
            self.calibration_notice = None
            self.message = "보정 저장 완료 · 초록 시선 위치를 확인하고 제어를 시작하세요."
            independent_error = getattr(self.calibration, "independent_error", None)
            if independent_error is not None:
                median_px, worst_p90_px = independent_error
                self.message += (
                    f" 별도 지점 확인: 중앙 {median_px:.0f}px · 최악 P90 {worst_p90_px:.0f}px"
                )
            elif profile.validation_median_px is not None and profile.validation_max_px is not None:
                self.message += (
                    f" 보정 내부 점검: 중앙 {profile.validation_median_px:.0f}px"
                    f" · 최대 {profile.validation_max_px:.0f}px (실사용 오차는 별도 확인)"
                )
        except (OSError, ValueError) as exc:
            self.calibration_notice = self.message = f"보정 실패: {exc}"
        self.calibration = self.overlay.calibration = None
        self.gaze = self.gaze_timestamp = None
        self.overlay.point = None
        self.anchor = None
        self.filters = [
            OneEuroFilter(self.settings.smoothing),
            OneEuroFilter(self.settings.smoothing),
        ]
        self.show()

    def _accuracy_report_path(self) -> Path:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        return self.directory / "accuracy-reports" / f"accuracy-{stamp}-{uuid.uuid4().hex}.json"

    def begin_training(self):
        self._begin_training(resume=False)

    def resume_training(self):
        self._begin_training(resume=True)

    def _begin_training(self, *, resume: bool):
        if self.training_dialog_open or self.training is not None:
            return
        if self.calibration is not None or self.accuracy is not None or self.display_invalid:
            self.message = "진행 중인 보정·측정을 마친 뒤 개인 학습을 시작하세요."
            return
        if (
            self.profile is None
            or not self.valid_tracking()
            or (not resume and not self.session_calibrated)
        ):
            self.message = "카메라 준비와 기본 보정을 마친 뒤 개인 학습을 시작하세요."
            return
        if self.latest.face_center is None:
            self.message = (
                "개인 학습에는 새 얼굴 위치 기능이 필요합니다. 보호 도우미를 업데이트하세요."
            )
            return
        directory = self.directory / "personal-training"
        if len(list(directory.glob("personal-training-*.json"))) >= 5:
            self.message = (
                "학습 표본이 5개 저장되어 있습니다. 표본 삭제 메뉴로 정리한 뒤 수집하세요."
            )
            return
        self.pause()
        self.gestures.reset()
        baseline = self.profile
        self.training_dialog_open = True
        try:
            if resume:
                path, _ = QFileDialog.getOpenFileName(
                    self,
                    "이어서 수집할 표본 선택",
                    str(directory),
                    "개인 학습 표본 (personal-training-*.json)",
                )
                if not path or self.display_invalid or self.closing or self.profile != baseline:
                    return
                session = PersonalTrainingSession.resume(Path(path), baseline=baseline)
                remaining = len(session.blocks) - session.retained_count
                minutes = remaining * session.fixation_seconds / 60
                intro = (
                    f"기존 {session.retained_count}구간을 재사용합니다. "
                    f"남은 {remaining}구간은 약 {minutes:.1f}분입니다.\n"
                    "이전과 같은 카메라 위치와 조명에서 점을 바라보며 안내를 따라 주세요.\n"
                    "재개한 표본은 별도 파일에 저장합니다.\n"
                )
            else:
                session = PersonalTrainingSession(baseline)
                intro = "약 7분 동안 점을 바라보며 머리 방향·얼굴 위치·거리를 천천히 바꿉니다.\n"
            accepted = (
                QMessageBox.question(
                    self,
                    "개인 시선 학습 · 로컬 표본 저장",
                    intro
                    + "눈 위치, 머리 방향, 얼굴 크기·위치와 바라본 점 좌표를 이 PC에 저장합니다.\n"
                    "이 자료는 개인 특성을 담습니다. 영상은 저장하지 않으며 외부로 보내지 않습니다.\n"
                    "수집 중 클릭·Jev는 중지합니다. 취소해도 모은 표본은 부분 자료로 보존합니다.\n"
                    "학습에 쓰지 않은 점에서 비교한 뒤 모델 적용 여부를 직접 선택합니다.\n"
                    f"저장 위치: {directory}\n\n표본 수집과 로컬 저장을 시작할까요?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                == QMessageBox.StandardButton.Yes
            )
        except (OSError, ValueError) as exc:
            self.message = str(exc)
            self.refresh_control_ui()
            return
        finally:
            self.training_dialog_open = False
        if not accepted:
            self.message = "개인 학습 취소 · 표본을 수집하지 않았습니다."
            return
        if (
            self.closing
            or self.display_invalid
            or not self.valid_tracking()
            or self.latest.face_center is None
            or self.profile != session.baseline
        ):
            self.message = "동의창을 여는 동안 추적·보정 상태가 바뀌었습니다. 다시 시작하세요."
            return
        self.pause()
        self.gestures.reset()
        self.training = self.overlay.training = session
        session.advance(time.monotonic())
        self.camera_preview.hide()
        self.gaze = self.gaze_timestamp = self.overlay.point = None
        self.hide()
        self.overlay.show()
        self.overlay.raise_()
        self.message = "개인 학습 표본 수집 중 · 입력 정지 · F9로 취소"
        self.refresh_control_ui()

    def cancel_training(self):
        session = self.training
        if session is None:
            return
        self.training = self.overlay.training = None
        self.pause()
        self.gestures.reset()
        self.gaze = self.gaze_timestamp = self.overlay.point = None
        session.aborted = True
        if any(b.samples for b in session.blocks):
            try:
                session.save(self.directory / "personal-training")
                self.message = "개인 학습 중단 · 부분 표본 저장 · 기존 보정 유지"
            except (OSError, ValueError) as exc:
                self.message = f"개인 학습 중단 · 표본 저장 실패: {exc}"
        else:
            self.message = "개인 학습 취소 · 저장할 표본이 없습니다."
        if not self.closing:
            self.show()

    def _apply_personal_profile(self, profile):
        self.pause()
        self.gestures.reset()
        profile.save(self.profile_path)
        self.profile = profile
        self.session_calibrated = True
        self.gestures.eye_threshold = profile.eye_threshold
        self.calibration_notice = None
        self.anchor = None
        self.gaze = self.gaze_timestamp = self.overlay.point = None
        self.blink_recovery.reset()
        self.filters = [
            OneEuroFilter(self.settings.smoothing),
            OneEuroFilter(self.settings.smoothing),
        ]
        self.message = "개인 모델 저장·적용 완료 · 초록 시선 위치를 확인한 뒤 제어를 시작하세요."

    def finish_training(self, *, save_samples=True):
        session = self.training
        if session is None:
            return
        self.training = self.overlay.training = None
        self.pause()
        self.gestures.reset()
        self.show()
        self.training_dialog_open = True
        try:
            directory = self.directory / "personal-training"
            if save_samples:
                session.save(directory)
            profile, report = session.finish()
            path = new_report_path(
                directory / f"comparison-{session.dataset_id}-{uuid.uuid4().hex}.json"
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("x", encoding="utf-8") as output:
                json.dump(report, output, ensure_ascii=False, indent=2, allow_nan=False)
            before, after = report["before"], report["after"]
            summary = (
                "학습에 쓰지 않은 점에서 비교했습니다.\n"
                f"지점별 중앙 오차의 중앙값: {before['median_block_error_px']:.0f} → "
                f"{after['median_block_error_px']:.0f}px\n"
                f"지점별 P90의 중앙값: {before['median_block_p90_px']:.0f} → "
                f"{after['median_block_p90_px']:.0f}px\n"
                "지시한 점을 바라봤다는 전제의 비교이며, 출시 합격 판정은 아닙니다."
            )
            if profile is None:
                self.message = (
                    "개인 학습 비교에서 개선 조건을 충족하지 못했습니다. 기존 보정을 유지합니다."
                )
                QMessageBox.information(self, "개인 학습 결과", summary + "\n" + self.message)
                return
            accepted = (
                QMessageBox.question(
                    self,
                    "개인 모델 적용",
                    summary + "\n\n이 모델을 저장하고 다음 실행에도 사용할까요?\n"
                    "기본 보정을 다시 하면 개인 모델 적용은 해제됩니다. 제어는 자동 시작하지 않습니다.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                == QMessageBox.StandardButton.Yes
            )
            if accepted and not self.display_invalid and not self.closing:
                session.baseline.save(self.directory / "calibration-before-personal.json")
                profile.save(self.directory / "personal-model.json")
                self._apply_personal_profile(profile)
            else:
                self.message = "표본과 비교 결과 저장 완료 · 기존 보정을 유지합니다."
        except (OSError, ValueError) as exc:
            self.message = f"개인 학습 완료 처리 실패 · 기존 보정 유지: {exc}"
        finally:
            self.training_dialog_open = False
            self.refresh_control_ui()

    def train_saved_samples(self):
        if (
            self.training_dialog_open
            or any(s is not None for s in (self.training, self.calibration, self.accuracy))
            or self.display_invalid
        ):
            return
        self.pause()
        self.gestures.reset()
        self.training_dialog_open = True
        try:
            path, _ = QFileDialog.getOpenFileName(
                self,
                "다시 학습할 완료 표본 선택",
                str(self.directory / "personal-training"),
                "개인 학습 표본 (personal-training-*.json)",
            )
        finally:
            self.training_dialog_open = False
        if not path or self.display_invalid or self.closing:
            return
        try:
            session = PersonalTrainingSession.load(
                Path(path),
                camera=self.settings.camera,
                width=self.width_px,
                height=self.height_px,
            )
        except (OSError, ValueError) as exc:
            self.message = f"저장 표본 학습을 시작하지 못했습니다: {exc}"
            return
        self.training = session
        self.finish_training(save_samples=False)

    def use_saved_personal_model(self):
        if (
            self.training_dialog_open
            or any(s is not None for s in (self.training, self.calibration, self.accuracy))
            or self.display_invalid
        ):
            return
        self.pause()
        try:
            profile = CalibrationProfile.load(
                self.directory / "personal-model.json",
                self.settings.camera,
                self.width_px,
                self.height_px,
            )
            if profile.personal is None:
                raise ValueError("저장된 개인 모델이 없습니다.")
            self._apply_personal_profile(profile)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            self.message = f"개인 모델을 불러오지 못했습니다: {exc}"
        self.refresh_control_ui()

    def delete_training_samples(self):
        if self.training is not None or self.training_dialog_open:
            return
        self.pause()
        directory = self.directory / "personal-training"
        if any(p.is_symlink() or p.is_junction() for p in (directory, *directory.parents)):
            self.message = "연결된 경로에서는 학습 표본을 삭제하지 않습니다."
            return
        paths = [
            p
            for p in directory.glob("personal-training-*.json")
            if (
                p.is_file()
                and not p.is_symlink()
                and not p.is_junction()
                and len(p.stem.removeprefix("personal-training-")) == 32
                and all(c in "0123456789abcdef" for c in p.stem.removeprefix("personal-training-"))
            )
        ]
        if not paths:
            self.message = "삭제할 개인 학습 표본이 없습니다."
            return
        self.training_dialog_open = True
        try:
            accepted = (
                QMessageBox.question(
                    self,
                    "개인 학습 표본 삭제",
                    f"저장한 표본 {len(paths)}개를 삭제할까요?\n개인 모델과 비교 요약은 유지됩니다.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                == QMessageBox.StandardButton.Yes
            )
            if accepted:
                for path in paths:
                    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
                        raise ValueError("삭제할 표본 경로가 변경되었습니다.")
                    path.unlink()
                self.message = "개인 학습 표본 삭제 완료 · 개인 모델은 유지됩니다."
        except (OSError, ValueError) as exc:
            self.message = f"표본 삭제를 마치지 못했습니다: {exc}"
        finally:
            self.training_dialog_open = False

    def _accuracy_profile(self) -> CalibrationProfile | None:
        # Preview can measure a previous session's calibration without enabling live input.
        return self.profile if self.preview_only or self.session_calibrated else None

    def begin_accuracy(self, kind=AccuracyKind.SPARSE, *, compare_offset=False):
        if compare_offset and not self.preview_only:
            self.message = "4점 보정 효과 비교는 미리보기에서 열 수 있습니다."
            return
        if self.training is not None or self.training_dialog_open:
            self.message = "개인 학습을 마치거나 취소한 뒤 정확도를 측정하세요."
            return
        if self.accuracy is not None or self.accuracy_dialog_open:
            self.message = "정확도 측정이 이미 진행 중입니다."
            return
        if self.display_invalid:
            self.message = DISPLAY_RESTART_MESSAGE
            self.refresh_control_ui()
            return
        if self.calibration is not None:
            self.message = "보정 중에는 정확도 측정을 시작할 수 없습니다."
            return
        profile = self._accuracy_profile()
        if profile is None:
            self.message = "정확도 측정에 사용할 보정이 없습니다. 먼저 보정을 완료하세요."
            return
        if not self.valid_tracking():
            self.message = "카메라에서 얼굴을 찾은 후 정확도 측정을 시작하세요."
            return
        self.pause()
        self.gestures.cancel_click_candidates()
        # Block gesture/F9 reactivation while the memo's nested event loop runs.
        self.accuracy_dialog_open = True
        try:
            memo, accepted = QInputDialog.getMultiLineText(
                self,
                "정확도 측정 · 환경 메모",
                ("기준점 4개와 검증점 9개를 3초씩 바라봅니다.\n" if compare_offset else "")
                + "조명·거리·안경·모니터 등 환경 메모를 남기세요. (선택)",
                "",
            )
        finally:
            self.accuracy_dialog_open = False
        if not accepted:
            self.pause()
            self.refresh_control_ui()
            return
        memo = memo.strip()
        if len(memo) > 500:
            self.message = "환경 메모는 500자 이하여야 합니다."
            return
        # The modal dialog runs a nested event loop; camera/display state can change.
        if (
            self.display_invalid
            or self._accuracy_profile() is not profile
            or not self.valid_tracking()
        ):
            self.message = "측정 준비 중 추적 상태가 바뀌었습니다. 카메라와 보정을 확인하세요."
            self.refresh_control_ui()
            return
        # Measurement keeps zoom/snap/Jev/click off: pause input and clear overlays first.
        self.pause()
        self.overlay.clear_zoom()
        self.zoom_pending = False
        self.invalidate_selection()
        try:
            session_type = OffsetAccuracySession if compare_offset else AccuracySession
            self.accuracy = session_type(
                self.width_px,
                self.height_px,
                self.settings.camera,
                profile,
                kind=kind,
                smoothing=self.settings.smoothing,
                environment_memo=memo,
            )
        except ValueError as exc:
            self.accuracy = None
            self.message = f"정확도 측정 시작 실패: {exc}"
            self.refresh_control_ui()
            return
        self.overlay.accuracy = self.accuracy
        self.accuracy.advance(time.monotonic())
        self.camera_preview.hide()
        self.hide()
        self.overlay.raise_()
        self.message = f"{self.accuracy.target_label} · 점 하나를 3초간 바라보세요"
        self.refresh_control_ui()

    def finish_accuracy(self):
        try:
            report = self.accuracy.finish()
            path = save_accuracy_report(report, self._accuracy_report_path())

            def pixels(value):
                return "자료 없음" if value is None else f"{value:.0f}px"

            if isinstance(self.accuracy, OffsetAccuracySession):
                before, after = report["baseline"], report["corrected"]
                self.message = (
                    "기준점에서 눈을 충분히 인식하지 못해 비교를 종료했습니다."
                    if report["anchor_failed"]
                    else f"4점 보정 효과 · 중앙 오차 {pixels(before['error_median_px'])} → "
                    f"{pixels(after['error_median_px'])} · P90 {pixels(before['error_p90_px'])} → "
                    f"{pixels(after['error_p90_px'])}"
                )
                if report["measurement_valid"]:
                    self.message += (
                        f" · 중앙 오차가 줄어든 지점 {report['improved_validation_points']}"
                        f"/{report['usable_validation_points']}개"
                    )
                self.message += f" · {path.name}"
            else:
                raw, filtered = report["overall_raw"], report["overall_filtered"]
                self.message = (
                    f"정확도 측정 저장 · {path.name} · "
                    f"원본 중앙 {pixels(raw['error_median_px'])} / "
                    f"P90 {pixels(raw['error_p90_px'])} · "
                    f"필터 중앙 {pixels(filtered['error_median_px'])} / "
                    f"P90 {pixels(filtered['error_p90_px'])} "
                    "(출시 합격 판정이 아닙니다)"
                )
            if not report["measurement_valid"]:
                self.message += " · 유효 표본이 부족한 지점이 있어 측정 결과를 확정할 수 없습니다."
        except (OSError, ValueError) as exc:
            self.message = f"정확도 측정 저장 실패: {exc}"
        self.accuracy = self.overlay.accuracy = None
        self.gaze = self.gaze_timestamp = None
        self.overlay.point = None
        self.anchor = None
        self.show()
        self.refresh_control_ui()

    def toggle_zoom(self):
        if self.accuracy is not None or self.training is not None or self.input_dialog_open:
            return
        if self.overlay.zoom_source or self.zoom_pending:
            self.overlay.clear_zoom()
            self.zoom_pending = False
            self.zoom_cooldown = time.monotonic() + 2
        elif self.gaze and self.input.active:
            self.open_zoom()

    def open_zoom(self):
        if (
            self.closing
            or self.display_invalid
            or self.accuracy is not None
            or self.training is not None
            or self.input_dialog_open
            or self.zoom_pending
            or self.overlay.zoom_source
            or not self.gaze
        ):
            return
        self.invalidate_selection()
        self.zoom_pending = True
        self.zoom_generation += 1
        generation = self.zoom_generation
        self.overlay.hide()
        center = self.gaze

        def capture():
            # A cancelled callback must not reveal or capture over a newer request.
            if self.closing or generation != self.zoom_generation:
                return
            if not self.zoom_pending or not self.input.active:
                self.overlay.show()
                return
            size_logical = min(520, self.overlay.width() * 0.65, self.overlay.height() * 0.65)
            size = round(size_logical * self.dpr / self.settings.zoom)
            left = int(min(max(0, center[0] - size / 2), self.width_px - size))
            top = int(min(max(0, center[1] - size / 2), self.height_px - size))
            image = self.screen.grabWindow(
                0,
                round(left / self.dpr),
                round(top / self.dpr),
                round(size / self.dpr),
                round(size / self.dpr),
            )
            self.zoom_pending = False
            if image.isNull():
                self.message = "화면 확대를 읽지 못했습니다."
            else:
                self.overlay.set_zoom(
                    image, Rect(left, top, left + size, top + size), self.settings.zoom
                )
                self.message = "확대 영역을 바라본 후 두 번 깜박이세요."
            self.overlay.show()

        QTimer.singleShot(60, capture)

    def toolbar_button(self, point):
        if not self.isVisible():
            return None
        local = self.mapFromGlobal(QPoint(round(point[0] / self.dpr), round(point[1] / self.dpr)))
        hit = self.childAt(local)
        for button in self.buttons:
            if button.isEnabled() and (hit is button or (hit and button.isAncestorOf(hit))):
                return button
        return None

    def on_observation(self, obs: FrameObservation):
        now = time.monotonic()
        # Replayed/reordered observations must not reset One Euro's history or
        # replay eye gestures. The input watchdog still expires the last fresh sample.
        if (
            not math.isfinite(obs.timestamp)
            or not 0 <= obs.timestamp <= now
            or (self.latest is not None and obs.timestamp <= self.latest.timestamp)
        ):
            return
        if self.latest is not None and not 0 < obs.timestamp - self.latest.timestamp <= 0.25:
            self.dwell.latch_current()
            if self.gaze is not None:
                self.pause()
                self._clear_gaze_fixation()
        self.latest = obs
        self.frames.append(now)
        if self.performance is not None:
            self.performance.gui_observation(obs.timestamp, now)
        if self.settings_open or self.display_invalid or self.input_dialog_open:
            self.input.pause()
            self.dwell.latch_current()
            return
        if self.camera_preview.isVisible():
            # Do not carry a test blink/wink into the next real-control session.
            self.input.pause()
            self.gestures.reset()
            self.dwell.latch_current()
            self.invalidate_selection()
            self.overlay.point = None
            return
        valid = obs.confidence >= 0.6 and 0 <= now - obs.timestamp <= 0.25
        self.input.observe(obs.timestamp, valid)
        events = self.gestures.update(obs if valid else FrameObservation(now, 0))
        if GestureEvent.TOGGLE_PAUSE in events:
            self.dwell.latch_current()
            self.toggle_control()
            return
        if self.calibration:
            self.dwell.latch_current()
            if self.calibration.feed(obs if valid else FrameObservation(now, 0)):
                self.finish_calibration()
            return
        if self.training:
            self.input.pause()
            self.dwell.latch_current()
            self.overlay.point = None
            if self.training.advance(now):
                self.finish_training()
            else:
                self.training.feed(obs if valid else FrameObservation(now, 0))
            return
        if self.accuracy:
            # Accuracy mode keeps pointer assistance off; only feed the measurement session.
            self.dwell.latch_current()
            self.invalidate_selection()
            self.overlay.clear_zoom()
            self.zoom_pending = False
            self.overlay.point = None
            if self.accuracy.feed(obs if valid else FrameObservation(obs.timestamp, 0)):
                self.finish_accuracy()
            return
        if not valid:
            self._clear_gaze_fixation()
            self.dwell.latch_current()
            self.invalidate_selection()
            self.overlay.clear_zoom()
            self.message = "추적 상실 · 입력 정지. 얼굴을 찾은 후 재개하세요."
            return
        if self.profile is None:
            self.dwell.interrupt()
            self.message = "얼굴 감지됨 · 제어 시작 전 18점 보정 또는 수동 9점 보정을 진행하세요."
            return
        if len(obs.features) != 8:
            self.blink_recovery.reset()
            self.dwell.interrupt()
            return
        # Gesture detection still sees every frame; only recovered iris samples
        # may change the pointer or the filter's raw/derivative history.
        eyes = [
            obs.eye_open,
            *[value for value in (obs.left_eye_open, obs.right_eye_open) if value is not None],
        ]
        try:
            model_point = (
                self.profile.predict_unclipped(obs.features, face_center=obs.face_center)
                if min(eyes) >= self.gestures.eye_threshold
                else None
            )
        except ValueError as exc:
            self.pause()
            self._clear_gaze_fixation()
            self.message = str(exc)
            return
        # Clamping first would collapse unstable off-screen estimates onto a single corner.
        gaze_ready = self.blink_recovery.update(obs, self.gestures.eye_threshold, point=model_point)
        if gaze_ready and not events and model_point is not None:
            point = bound_to_screen(model_point, self.width_px, self.height_px)
            self.gaze = tuple(f.update(v, obs.timestamp) for f, v in zip(self.filters, point))
            self.gaze_timestamp = obs.timestamp
        if self.gaze is None:
            self.dwell.interrupt()
            return
        self.update_candidate_dwell(now)
        self.overlay.point = self.gaze
        dwell_allowed = (
            gaze_ready
            and not events
            and obs.mouth_open < self.gestures.mouth_threshold
            and obs.timestamp >= self.gestures.lock_until
        )
        if dwell_allowed:
            button = self.toolbar_button(self.gaze)
            if self.dwell.update(button, now) and button:
                button.click()
                return
        else:
            self.dwell.interrupt()
        # Own windows consume all gaze input: never leak a click through them.
        local = self.mapFromGlobal(
            QPoint(round(self.gaze[0] / self.dpr), round(self.gaze[1] / self.dpr))
        )
        if self.isVisible() and self.rect().contains(local):
            self.invalidate_selection()
            return
        if not self.input.active:
            return
        if self.performance is not None:
            self.input.start_performance(obs.timestamp)
        if self.target and (
            not stable_origin(self.target_gaze, self.gaze, 40)
            or foreground_id() != self.candidates_window
        ):
            self.invalidate_selection()
        if self.overlay.zoom_source:
            for event in events:
                if event in (GestureEvent.LEFT, GestureEvent.RIGHT):
                    mapped = self.overlay.zoom_point(self.gaze)
                    if mapped:
                        self.overlay.clear_zoom()
                        self.input.move(
                            mapped,
                            source_timestamp=self.gaze_timestamp,
                            kind=MovementKind.MAGNIFIED,
                        )
                        self.input.gesture(event, path=ClickPath.MAGNIFIED)
                        self.zoom_cooldown = now + 2
            return
        if self.zoom_pending:
            return
        if self.input.mode == ControlMode.SCROLL:
            if gaze_ready and not events:
                self.input.scroll(self.gaze[1], self.height_px)
        else:
            if self.target:
                movement_kind = MovementKind.SNAP
            elif self.gaze_timestamp == obs.timestamp:
                movement_kind = MovementKind.DIRECT
            else:
                movement_kind = MovementKind.FROZEN
            self.input.move(
                self.target.rect.center if self.target else self.gaze,
                source_timestamp=self.gaze_timestamp,
                kind=movement_kind,
            )
        for event in events:
            if event not in (GestureEvent.LEFT, GestureEvent.RIGHT):
                continue
            if self.resolver.pending:
                self.message = "대상 판단 중입니다. 강조 표시 후 다시 선택하세요."
            elif self.target:
                self.pending_click = PendingClick(
                    self.target,
                    event,
                    now,
                    self.candidates_window,
                    self.gaze,
                    path=self.target_click_path,
                )
                action = "우클릭" if event is GestureEvent.RIGHT else "좌클릭"
                self.message = f"{action} 요청 · 대상 상태 확인 중"
            else:
                self.input.gesture(event)
        if self.input.mode != ControlMode.NORMAL or events or not gaze_ready:
            return
        if not stable_origin(self.anchor, self.gaze):
            self.anchor, self.anchor_at = self.gaze, now
        if now > self.zoom_cooldown and (
            self.targeting is TargetingMethod.SEMANTIC or now - self.anchor_at > 0.7
        ):
            # The semantic resolver owns its 250ms stability window, including empty results.
            self.semantic_tick(now)

    def semantic_tick(self, now):
        if self.targeting is TargetingMethod.DIRECT:
            return
        if self.targeting is TargetingMethod.MAGNIFY:
            if not self.overlay.zoom_source and not self.zoom_pending:
                self.open_zoom()
            return
        if self.accessibility is None:
            try:
                self.accessibility = AccessibilityWorker()
                self.accessibility.start()
            except OSError, RuntimeError:
                if self.accessibility is not None:
                    self.accessibility.close()
                    self.accessibility = None
                self.open_zoom()
                self.message = "UI 후보 조회 시작 실패 · 확대 정밀 선택"
                return
            self.message = "주변 UI 후보 확인 중"
        if now - self.candidates_at > 0.2:
            self.accessibility.request(self.gaze, self.bounds, foreground_id())
        if now - self.candidates_at > 0.4:
            return
        if self.target:
            if any(c.ui_identity() == self.target.ui_identity() for c in self.candidates):
                return
            self.invalidate_selection()
            return
        action, candidate = self.resolver.inspect(self.candidates, self.gaze, self.bounds, now)
        if action == "local":
            self.target, self.target_gaze = candidate, self.gaze
            self.target_click_path = ClickPath.LOCAL
            self.overlay.target = candidate.rect
        elif action == "request":
            pending = self.resolver.pending
            if self.settings.jev_enabled and self.settings.jev_consent and self.key:
                if self.online.request(
                    pending.generation,
                    list(pending.candidates),
                    self.gaze,
                    self.key,
                    assistance=self.settings.jev_assistance,
                ):
                    self.message = "Jev 요청 중 · 주변 UI 이름·위치 전송"
                else:
                    self.open_zoom()
            else:
                self.open_zoom()
        elif action == "precision":
            self.open_zoom()

    def service_tick(self, now):
        if self.accessibility:
            result = self.accessibility.poll()
            if result:
                generation, candidates, window, error = result
                if window == foreground_id():
                    if self.candidates_window != window:
                        self.candidate_dwell.reset()
                    self.candidates, self.candidates_window = candidates, window
                    self.candidates_at = now
                    self.update_candidate_dwell(now)
                else:
                    self.invalidate_selection()
                if error:
                    self.message = error
                pending = self.pending_click
                # Only a query issued after this click gesture can authorize input.
                if pending and pending.generation == generation:
                    self.pending_click = None
                    if (
                        not error
                        and 0 <= now - pending.requested < 0.3
                        and self.valid_tracking()
                        and self.input.active
                        and stable_origin(pending.gaze, self.gaze, 40)
                        and pending.window == window == foreground_id()
                        and any(c.ui_identity() == pending.target.ui_identity() for c in candidates)
                    ):
                        self.input.move(
                            pending.target.rect.center,
                            source_timestamp=self.gaze_timestamp,
                            kind=MovementKind.SNAP,
                        )
                        self.input.gesture(pending.event, path=pending.path)
                        self.invalidate_selection()
                        self.zoom_cooldown = now + 2
                    else:
                        self.message = "대상이 바뀌어 클릭을 취소했습니다."
            if self.accessibility.stuck:
                self.accessibility.close()
                self.accessibility = None
                self.invalidate_selection()
                self.message = "UI 응답 지연 · 확대 모드 사용"
                if self.input.active:
                    self.open_zoom()
            elif self.pending_click and self.pending_click.generation is None:
                if now - self.pending_click.requested < 0.3:
                    self.pending_click.generation = self.accessibility.request(
                        self.gaze, self.bounds, foreground_id()
                    )
        result = self.online.poll()
        if result:
            generation, decision, error = result
            if (
                self.resolver.pending
                and generation == self.resolver.pending.generation
                and self.input.active
                and self.valid_tracking()
                and self.candidates_window == foreground_id()
            ):
                chosen = (
                    self.resolver.accept(generation, decision, self.candidates, self.gaze, now)
                    if decision and now - self.candidates_at < 0.3
                    else None
                )
                if chosen:
                    if isinstance(decision, AssistanceDecision):
                        if (
                            not self.settings.jev_assistance
                            or decision.precision_confidence < 0.8
                            or decision.precision == SuggestedPrecision.MAGNIFY
                        ):
                            self.open_zoom()
                            return
                        self.advice.setText(decision.notice(chosen))
                    self.target, self.target_gaze = chosen, self.gaze
                    self.target_click_path = ClickPath.JEV
                    self.overlay.target = chosen.rect
                    self.message = "Jev 대상 추천 · 클릭 제스처로 선택"
                else:
                    self.open_zoom()
        if self.resolver.pending and now - self.resolver.pending.started > 0.5:
            self.resolver.cancel()
            if self.input.active:
                self.open_zoom()
        if self.pending_click and now - self.pending_click.requested >= 0.3:
            self.pending_click = None

    def tick(self):
        if self.closing:
            if self.camera is None or not self.camera.is_alive():
                self.close()
            return
        try:
            now = time.monotonic()
            with self.input.lock:
                hotkey, self.input.hotkey = self.input.hotkey, None
            if hotkey == "paused":
                self.f9_resume = (
                    self.calibration is None
                    and self.accuracy is None
                    and self.training is None
                    and not self.input_dialog_open
                )
                self.pause()
                if self.training:
                    self.cancel_training()
                    self.show()
                elif self.calibration:
                    self.cancel_calibration()
                    self.show()
                elif self.accuracy:
                    self.cancel_accuracy(save_partial=True)
                    self.show()
            elif hotkey == "resume" and self.f9_resume:
                self.toggle_control()
            if self.camera:
                result = self.camera.poll()
                if self.camera_preview.isVisible() and not self.camera_preview.isMinimized():
                    frame = self.camera.poll_preview()
                    if frame is not None:
                        self.camera_preview.set_frame(
                            frame, eye_threshold=self.gestures.eye_threshold
                        )
                    elif self.camera.diagnostics().get("preview_available") is False:
                        self.camera_preview.waiting(
                            "설치된 보호 도우미는 영상 미지원입니다. 업데이트가 필요합니다."
                        )
                    elif self.camera.state is CameraState.RUNNING:
                        self.camera_preview.await_frame()
                if result:
                    kind, value = result
                    if kind == "observation":
                        self.on_observation(value)
                    else:
                        self.pause()
                        self.cancel_training()
                        if self.accuracy is not None:
                            self.cancel_accuracy(save_partial=True)
                            self.show()
                        self.message = value
                        self.camera.close()
                        if value == ERRORS["privacy_blocked"]:
                            self.camera_blocked = True
                if self.camera.state is CameraState.CLEANUP_PENDING and self.camera.is_alive():
                    self.pause()
                    self.cancel_training()
                    if self.accuracy is not None:
                        self.cancel_accuracy(save_partial=True)
                        self.show()
                    self.camera_restart_pending = False
                    self.message = (
                        "‘정리 다시 시도’를 눌러 격리 자원을 정리하세요. 촬영은 재개하지 않습니다."
                    )
                elif self.camera and not self.camera.is_alive():
                    self.cancel_training()
                    if self.accuracy is not None:
                        self.pause()
                        self.cancel_accuracy(save_partial=True)
                        self.show()
                    stopped = self.camera
                    if self._cleanup_unconfirmed(stopped):
                        self.camera_cleanup_failed = True
                        self.retained_camera_sessions.append(stopped)
                    self.camera = None
                    self.latest = None
                    self._clear_gaze_fixation()
                    self.frames.clear()
                    self.camera_preview.waiting("카메라가 종료되었습니다. 다시 준비하세요.")
                    if self.camera_cleanup_failed:
                        self.camera_restart_pending = False
                        self.camera_blocked = True
                        self.message = ERRORS["isolation_cleanup_failed"]
                    elif self.camera_restart_pending:
                        self.start_camera()
                    elif result == ("error", ERRORS["isolation_cleanup_failed"]):
                        self.message = (
                            "격리 정리는 완료됐습니다. 카메라 오류를 확인한 뒤 다시 준비하세요."
                        )
                    elif result is None:
                        self.pause()
                        self.message = "카메라 세션이 종료되었습니다. 재시작하세요."
                elif self.camera and result is None:
                    if self.camera.state is CameraState.RUNNING and self.message.startswith(
                        "카메라 격리 환경 준비 중"
                    ):
                        self.message = "카메라 연결 중 · 시선 추적을 기다립니다."
                    elif self.camera.state is CameraState.STOPPING:
                        self.cancel_training()
                        if self.accuracy is not None:
                            self.pause()
                            self.cancel_accuracy(save_partial=True)
                            self.show()
                        self.message = "카메라 종료·격리 권한 정리 중입니다."
            if self.accuracy is not None and self.accuracy.advance(time.monotonic()):
                self.finish_accuracy()
            if self.training is not None and self.training.advance(time.monotonic()):
                self.finish_training()
            if self.latest and now - self.latest.timestamp > 0.25:
                self.input.pause()
                self.dwell.latch_current()
                self.invalidate_selection()
                self.overlay.clear_zoom()
                self._clear_gaze_fixation()
            self.service_tick(now)
            fps = (
                (len(self.frames) - 1) / max(0.01, self.frames[-1] - self.frames[0])
                if len(self.frames) > 1
                else 0
            )
            latency = max(0, (now - self.latest.timestamp) * 1000) if self.latest else 0
            status_text = self.display_message
            if self.online.busy:
                status_text += " · 인터넷 사용 중: Jev 대상 선택 요청 종료 대기"
            if self.connection_test.busy:
                status_text += " · 인터넷 사용 중: Jev 연결 시험 요청 종료 대기"
            self.status.setText(status_text)
            self.refresh_control_ui()
            self.metrics.setText(
                f"{self.input.mode.value} · {fps:.0f} fps · 표본 지연 {latency:.0f} ms"
                if self.latest
                else "추적 대기 · 카메라 → 보정 → 제어 시작"
            )
            # Passive status belongs in the app, not over every other application.
            self.overlay.message = (
                status_text if self.input.active and not self.settings_open else ""
            )
            self.overlay.update()
        except (OSError, ValueError, RuntimeError) as exc:
            self.cancel_training()
            self.pause()
            self.message = f"제어 중단: {exc}"

    def open_settings(self):
        self.cancel_training()
        self.pause()
        dialog = SettingsDialog(self.settings, self, connection_worker=self.connection_test)
        self.settings_open = True
        accepted = dialog.exec() == dialog.DialogCode.Accepted
        self.settings_open = False
        self.dwell = DwellSelector()
        if not accepted:
            return
        updated = dialog.values()
        try:
            updated.validate()
            if dialog.forget.isChecked():
                CredentialStore().delete()
                updated.jev_enabled = False
            elif dialog.key.text().strip():
                CredentialStore().set(dialog.key.text().strip())
            updated.save(self.directory / "settings.json")
            camera_changed = updated.camera != self.settings.camera
            assistance_changed = updated.calibration_assist != self.settings.calibration_assist
            self.settings = updated
            self.gestures.wink_enabled = updated.wink_click
            self.gestures.reset()
            self.wink_button.setChecked(updated.wink_click)
            self.update_wink_label()
            self.load_key()
            self.filters = [OneEuroFilter(updated.smoothing), OneEuroFilter(updated.smoothing)]
            if camera_changed:
                self.calibration_notice = None
                self.load_profile()
                self.start_camera()
            self.message = (
                "설정 저장됨 · 보정 도움 변경을 적용하려면 새 9점 보정을 진행하세요."
                if assistance_changed
                else "설정 저장됨 · 제어를 다시 시작하세요."
            )
        except (ValueError, OSError, RuntimeError) as exc:
            QMessageBox.warning(self, "설정 저장 실패", str(exc))

    def closeEvent(self, event):
        self.camera_preview.close()
        if not self.closing:
            self.cancel_accuracy(save_partial=True)
            self.cancel_training()
            self.closing = True
            self.camera_restart_pending = False
            self.input.close()
        if self.camera:
            self.camera.abandon_cleanup()
            if self.camera.is_alive():
                self.message = "카메라 종료·격리 권한 정리 후 앱을 닫습니다."
                self.status.setText(self.display_message)
                self.refresh_control_ui()
                event.ignore()
                return
            stopped, self.camera = self.camera, None
            if self._cleanup_unconfirmed(stopped):
                self.camera_cleanup_failed = True
                self.retained_camera_sessions.append(stopped)
        # Stop polling before a warning's nested event loop can re-enter close.
        self.timer.stop()
        if self.camera_cleanup_failed and not self.camera_cleanup_warning_shown:
            self.camera_cleanup_warning_shown = True
            QMessageBox.warning(
                self,
                "카메라 격리 정리 확인 필요",
                "입력은 중단했지만 격리 환경의 정리를 확인하지 못했습니다.\n"
                "보호 도우미 설치 영역의 CameraState와 "
                f"{self.directory / 'camera-isolation'}의 관련 정리 기록을 보존하세요. "
                "이전 프로필·권한을 자동으로 다시 제거하지 않습니다.",
            )
        if self.accessibility:
            self.accessibility.close()
        self.overlay.close()
        self.tray.hide()
        event.accept()
        QApplication.instance().quit()


def main():
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="Windows webcam gaze mouse (experimental)")
    parser.add_argument("--preview", action="store_true", help="Never send real mouse events")
    parser.add_argument("--no-camera", action="store_true", help="Open UI without camera capture")
    parser.add_argument(
        "--performance-report",
        type=Path,
        help="Opt-in aggregate timing report; never enables input or capture",
    )
    parser.add_argument("--performance-seconds", type=float)
    parser.add_argument(
        "--targeting",
        type=TargetingMethod,
        choices=list(TargetingMethod),
        default=TargetingMethod.SEMANTIC,
        help="Session-only target strategy for the three-method comparison; never authorizes capture",
    )
    parser.add_argument(
        "--target-test",
        action="store_true",
        help="Separate target window; no camera, Jev or OS input",
    )
    parser.add_argument("--test-source", type=BenchmarkSource, choices=list(BenchmarkSource))
    parser.add_argument("--test-seed", type=int)
    parser.add_argument("--test-repeats", type=int)
    parser.add_argument(
        "--click-run-id",
        type=uuid.UUID,
        help="Optional shared random UUID for a local gaze target measurement",
    )
    parser.add_argument(
        "--smoke-test", action="store_true", help="Preview UI for 2 seconds then exit"
    )
    parser.add_argument("--data-dir", type=Path, help="Override local profile/settings directory")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="Check model checksum and UIA only; never capture or run MediaPipe inference",
    )
    parser.add_argument(
        "--worker-guard-test",
        action="store_true",
        help="Check blocked camera-worker lifetime only; no capture or inference",
    )
    parser.add_argument(
        "--camera-session-test",
        action="store_true",
        help="Check blocked background session and temporary isolation cleanup; explicit approval required",
    )
    parser.add_argument("--allow-temporary-profile", action="store_true")
    parser.add_argument("--report", type=Path, help="Write diagnostic result to this JSON file")
    parser.add_argument("--isolation-sid", help="Prepared AppContainer SID; guard diagnostic only")
    parser.add_argument("--isolated-runtime", type=Path, help="Prepared copied worker directory")
    parser.add_argument("--isolation-temp", type=Path, help="Prepared profile temporary directory")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Windows 11에서 실행하세요.")
    if sum(
        (args.worker_guard_test, args.camera_session_test, args.self_test, args.target_test)
    ) > 1 or (
        args.smoke_test and (args.worker_guard_test or args.camera_session_test or args.self_test)
    ):
        parser.error("Diagnostic modes cannot be combined")
    if (
        any(v is not None for v in (args.test_source, args.test_seed, args.test_repeats))
        and not args.target_test
    ):
        parser.error("Test options require --target-test")
    if args.target_test and not args.report:
        parser.error("--target-test requires a new --report path")
    click_tags = None
    if args.click_run_id is not None:
        if (
            args.preview
            or args.smoke_test
            or any((args.self_test, args.worker_guard_test, args.camera_session_test))
        ):
            parser.error("--click-run-id requires a real-input app or gaze target test")
        if args.target_test and args.test_source is not BenchmarkSource.GAZE_DECLARED:
            parser.error("--click-run-id requires --test-source gaze-declared for the target test")
        try:
            click_tags = ClickRunTags(args.click_run_id)
        except ValueError as error:
            parser.error(str(error))
    if args.performance_seconds is not None and args.performance_report is None:
        parser.error("--performance-seconds requires --performance-report")
    if args.performance_report and any(
        (
            args.target_test,
            args.worker_guard_test,
            args.camera_session_test,
            args.self_test,
            args.report,
        )
    ):
        parser.error("Performance recording is only for the regular app, not diagnostic/test modes")
    performance = None
    if args.performance_report:
        try:
            args.performance_report = new_report_path(args.performance_report)
            performance = PerformanceRecorder(
                PerformanceBackend.PREVIEW
                if args.preview or args.smoke_test
                else PerformanceBackend.NATIVE,
                args.targeting,
                duration=600 if args.performance_seconds is None else args.performance_seconds,
            )
        except ValueError as error:
            parser.error(str(error))
    if args.allow_temporary_profile and not args.camera_session_test:
        parser.error("--allow-temporary-profile is valid only with --camera-session-test")
    if args.camera_session_test and not (
        args.allow_temporary_profile and args.data_dir and args.report
    ):
        parser.error(
            "--camera-session-test requires explicit approval, --allow-temporary-profile, --data-dir and --report"
        )
    isolation_values = (args.isolation_sid, args.isolated_runtime, args.isolation_temp)
    if any(value is not None for value in isolation_values) and (
        not args.worker_guard_test or not all(value is not None for value in isolation_values)
    ):
        parser.error("All isolation options and --worker-guard-test are required together")
    enable_dpi_awareness()
    if args.target_test:
        from .benchmark_ui import run_test

        try:
            test = TargetTest(
                args.targeting,
                args.test_source or BenchmarkSource.MANUAL,
                seed=1 if args.test_seed is None else args.test_seed,
                repeats=4 if args.test_repeats is None else args.test_repeats,
                click_tags=click_tags,
            )
            report_path = new_report_path(args.report)
        except ValueError as error:
            parser.error(str(error))
        run_test(test, report_path, smoke=args.smoke_test)
        return
    if args.camera_session_test:
        from .worker_lifecycle import check_blocked_session

        if args.report.exists() or args.report.is_symlink() or args.report.is_junction():
            parser.error("Session report already exists or is linked; choose a new path")
        report = check_blocked_session(
            camera_package_path(), args.data_dir.absolute() / "camera-isolation"
        )
        args.report.parent.mkdir(parents=True, exist_ok=True)
        with args.report.open("x", encoding="utf-8") as output:
            json.dump(report, output, indent=2)
        return
    if args.worker_guard_test:
        from .worker_lifecycle import check_blocked_worker

        if args.isolation_sid is not None:
            from .camera_worker import PreparedCameraIsolation
            from .windows_isolation import AppContainerPolicy

            isolation = PreparedCameraIsolation(
                args.isolated_runtime, args.isolation_temp, AppContainerPolicy(args.isolation_sid)
            )
            report = check_blocked_worker(
                isolation.runtime / "_internal/models/face_landmarker.task",
                timeout=20,
                isolation=isolation,
            )
        else:
            report = check_blocked_worker(model_path())
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            with args.report.open("x", encoding="utf-8") as output:
                json.dump(report, output, indent=2)
        return
    if args.self_test:
        import asyncio
        from importlib import import_module

        import httpx
        import uiautomation as auto

        if args.report and (
            args.report.exists() or args.report.is_symlink() or args.report.is_junction()
        ):
            parser.error("Self-test report already exists or is linked; choose a new path")
        with model_path().open("rb") as model:
            model_ok = hashlib.file_digest(model, "sha256").hexdigest() == MODEL_SHA256
        if not model_ok:
            raise RuntimeError("Self-test model checksum mismatch")
        with auto.UIAutomationInitializerInThread():
            root = auto.GetRootControl()
            automation_ok = bool(root.ControlTypeName)
        worker = AccessibilityWorker()
        worker_ok = False
        worker.start()
        try:
            deadline = time.monotonic() + 6
            query = None
            while time.monotonic() < deadline and not worker.stuck:
                if query is None:
                    # Every sample is off-screen: exercise IPC without reading UI labels.
                    query = worker.request((-1000, -1000), Rect(0, 0, 1, 1), foreground_id())
                reply = worker.poll()
                if reply is not None:
                    worker_ok = reply[0] == query and reply[1] == [] and not reply[3]
                    break
                time.sleep(0.01)
        finally:
            worker.close()
        jev_ok = False
        try:
            # Check the frozen dependency used by HTTPX without opening any socket to a server.
            import_module("anyio._backends._asyncio")

            async def offline_response(request):
                await asyncio.sleep(0)
                return httpx.Response(
                    200, json={"answers": {"target": {"choice": "c0", "confidence": 0.99}}}
                )

            decision = JevClient("offline-self-test", httpx.MockTransport(offline_response)).choose(
                [TargetCandidate("self-test", "Offline test", "Button", Rect(0, 0, 44, 44))],
                (22, 22),
            )
            jev_ok = (decision.candidate_id, decision.confidence) == ("self-test", 0.99)
        except ImportError, JevError:
            jev_ok = False
        worker_path = (
            camera_package_path() / "GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe"
            if getattr(sys, "frozen", False)
            else Path(__file__).with_name("camera_host.py")
        )
        preview_ok = verify_preview_codec()
        report = {
            "check_kind": "camera-free-self-test",
            "model_checksum_verified": model_ok,
            "uia_available": automation_ok,
            "uia_worker_available": worker_ok,
            "camera_worker_present": worker_path.is_file(),
            "jev_offline_verified": jev_ok,
            "preview_jpeg_verified": preview_ok,
            "mediapipe_inference_requested": False,
            "camera_opened": False,
            "network_probe_requested": False,
            "real_input_sent": False,
        }
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            with args.report.open("x", encoding="utf-8") as output:
                json.dump(report, output, indent=2)
        if not all(
            [
                report["model_checksum_verified"],
                automation_ok,
                worker_ok,
                report["camera_worker_present"],
                jev_ok,
                preview_ok,
            ]
        ):
            raise RuntimeError("Self-test failed")
        return
    app = QApplication(sys.argv[:1])
    apply_theme(app)
    window = MainWindow(
        preview=args.preview or args.smoke_test,
        no_camera=args.no_camera or args.smoke_test,
        data_dir=args.data_dir,
        targeting=args.targeting,
        performance=performance,
        click_tags=click_tags,
    )
    window.show()
    if args.smoke_test:
        QTimer.singleShot(2000, window.close)
    app.exec()
    if performance is not None:
        performance.save(args.performance_report, time.monotonic())


if __name__ == "__main__":
    main()
