from __future__ import annotations

import time
from string import Template

from keyring.errors import KeyringError
from PySide6.QtCore import (
    QByteArray,
    QEasingCurve,
    QEvent,
    QPointF,
    QPropertyAnimation,
    QRectF,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .core import Rect
from .online import ConnectionTestWorker
from .settings import CredentialStore, Settings

CONNECTION_ERRORS = {
    "missing_key": "API 키를 입력하거나 먼저 저장해 주세요.",
    "authentication_failed": "인증 실패 · API 키와 계정의 API 사용 권한을 확인해 주세요.",
    "rate_limited": "요청 한도 초과 · 계정 한도를 확인한 뒤 잠시 후 다시 시도해 주세요.",
    "server_error": "Jev 서버 오류 · 잠시 후 다시 시도해 주세요.",
    "request_rejected": "요청이 거부되었습니다. API 계약 또는 계정 상태 확인이 필요합니다.",
    "network_error": "연결 실패 · 인터넷 연결과 프록시 설정을 확인해 주세요.",
    "invalid_response": "응답 형식이 예상과 다릅니다. 앱의 API 호환성 확인이 필요합니다.",
    "deadline_exceeded": "응답 대기 5초 초과 · 진행 중인 요청은 종료될 때까지 남을 수 있습니다.",
}

COLORS = {
    "surface": "#f5f5f7",
    "card": "#ffffff",
    "text": "#1d1d1f",
    "muted": "#6e6e73",
    "subtle": "#f6f8fb",
    "sidebar": "#eceef3",
    "border": "#d9dce3",
    "hover": "#f0f3f8",
    "selected": "#eaf3ff",
    "focus": "#0066cc",
    "accent": "#0066cc",
    "accent_hover": "#005ebc",
    "accent_pressed": "#004d99",
    "icon": "#4b515c",
    "positive": "#17643b",
    "positive_surface": "#edf8f0",
    "warning": "#805400",
    "warning_surface": "#fff5e0",
}

STYLE = Template("""
QWidget { background: $surface; color: $text;
          font-family: 'Segoe UI', 'Malgun Gothic'; font-size: 14px; }
QLabel { background: transparent; }
QWidget#numberField { background: transparent; }
QLabel#title { font-size: 20px; font-weight: 600; }
QLabel#headline { font-size: 25px; font-weight: 600; }
QLabel#sectionTitle { font-size: 14px; font-weight: 600; }
QLabel#eyebrow, QLabel#shortcut { font-size: 12px; color: $muted; }
QLabel#muted { color: $muted; }
QLabel#badge { background: #e8ebf0; color: $muted; border-radius: 13px;
              padding: 6px 10px; font-size: 12px; }
QLabel#badge[tone="positive"] { background: $positive_surface; color: $positive; }
QLabel#badge[tone="warning"] { background: $warning_surface; color: $warning; }
QLabel#network { color: $warning; background: $warning_surface; border-radius: 10px;
                 padding: 4px 8px; font-size: 12px; }
QLabel#workflowStep { color: $muted; background: $subtle; border-radius: 8px;
                      font-size: 13px; padding: 0 6px; }
QLabel#workflowStep[phase="current"] { color: $accent; background: $selected; font-weight: 600; }
QLabel#workflowStep[phase="complete"] { color: $positive; background: $positive_surface; }
QLabel#workflowStep[phase="attention"] { color: $warning; background: $warning_surface; font-weight: 600; }
QFrame#sidebar { background: $sidebar; border-right: 1px solid #e0e3e9; }
QFrame#statusCard { background: $card; border: 1px solid #ffffff; border-radius: 20px; }
QFrame#detailsPanel { background: $card; border: 1px solid $border; border-radius: 16px; }
QGroupBox { background: $card; border: 1px solid #e0e3e9; border-radius: 16px;
            margin-top: 12px; padding: 20px 16px 16px; font-weight: 600; }
QGroupBox::title { subcontrol-origin: margin; left: 16px; padding: 0 5px;
                  color: $muted; }
QGroupBox[compact="true"] { padding: 0; margin-top: 8px; }
QPushButton { background: $card; border: 1px solid $border; border-radius: 12px;
              padding: 10px 14px; min-height: 24px; }
QPushButton:hover { border-color: #b5c3d7; background: $hover; }
QPushButton:pressed { background: #e6ecf5; }
QPushButton:checked { background: $selected; border-color: $focus; color: $accent; }
QPushButton[mode="true"] { min-height: 34px; text-align: left; padding-left: 16px; }
QPushButton[mode="true"]:checked { font-weight: 600; }
QPushButton#precision { background: $card; }
QPushButton#wink { text-align: left; }
QPushButton[navigation="true"] { background: transparent; border-color: transparent;
                                 text-align: left; padding: 10px 12px; border-radius: 14px; }
QPushButton[navigation="true"]:hover { background: $hover; }
QPushButton[navigation="true"][current="true"] { background: $card; color: $accent;
                                                font-weight: 600; }
QPushButton#disclosure { text-align: left; background: transparent;
                         border-color: transparent; color: $muted; }
QPushButton#disclosure:hover { background: $subtle; }
QPushButton#disclosure:checked { color: $text; }
QPushButton:focus { border: 2px solid $focus; padding: 9px 13px; }
QPushButton[numberStep="true"] { padding: 0; min-height: 40px; font-size: 18px;
                                  border-radius: 10px; }
QPushButton[numberStep="true"]:focus { padding: 0; }
QPushButton#primary { background: $accent; border-color: $accent; border-radius: 12px;
                      color: #ffffff; font-size: 15px; font-weight: 600; min-height: 28px; }
QPushButton#primary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:pressed { background: $accent_pressed; border-color: $accent_pressed; }
QPushButton:disabled { color: $muted; background: #f3f3f3; border-color: #e5e5e5; }
QPushButton#primary:disabled { color: $muted; background: #ededed; border-color: #ededed; }
QSpinBox, QDoubleSpinBox, QLineEdit, QComboBox { background: $card; padding: 9px;
                  border: 1px solid $border; border-radius: 10px; min-height: 22px; }
QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus, QComboBox:focus { border-color: $focus; }
QCheckBox { background: $card; min-height: 32px; padding: 6px 0; spacing: 10px; }
QCheckBox::indicator { width: 20px; height: 20px; }
QCheckBox:focus { color: $accent; }
QScrollArea { border: none; background: transparent; }
QTabWidget::pane { border: none; padding-top: 14px; }
QTabBar { background: #e8eaf0; border-radius: 12px; padding: 4px; }
QTabBar::tab { background: transparent; color: $muted; min-width: 140px;
               min-height: 44px; padding: 0 14px; margin: 0; border-radius: 9px; }
QTabBar::tab:selected { background: $card; color: $text; font-weight: 600; }
QTabBar::tab:hover { background: $hover; }
QScrollBar:vertical { background: transparent; width: 8px; margin: 0; border-radius: 4px; }
QScrollBar::handle:vertical { background: #bfbfbf; min-height: 28px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
""").substitute(COLORS)

ICON_PATHS = {
    "panel": '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="M9 4v16"/>',
    "settings": '<path d="M12 3v3m0 12v3M3 12h3m12 0h3M5.6 5.6l2.1 2.1m8.6 8.6 2.1 2.1M5.6 18.4l2.1-2.1m8.6-8.6 2.1-2.1"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.5"/>',
    "click": '<path d="m6 3 12 9-6 1-3 6-3-16Z"/>',
    "double": '<path d="m5 4 11 8-5 1-3 6L5 4ZM15 3l4 2m-2 4h4"/>',
    "drag": '<path d="m5 4 9 7-4 1-2 5L5 4Zm10 11h6m-2-2 2 2-2 2M14 20H4m2-2-2 2 2 2"/>',
    "scroll": '<rect x="7" y="3" width="10" height="18" rx="5"/><path d="M12 6v4"/>',
    "wink": '<path d="M3 12c3-6 15-6 18 0-3 6-15 6-18 0Zm6 0h6"/>',
    "zoom": '<circle cx="10" cy="10" r="6"/><path d="m15 15 6 6M7 10h6m-3-3v6"/>',
}


def icon_svg(name):
    return (
        '<svg width="24" height="24" viewBox="0 0 24 24" fill="none" '
        f'xmlns="http://www.w3.org/2000/svg" stroke="{COLORS["icon"]}" stroke-width="1.6" '
        'stroke-linecap="round" stroke-linejoin="round">' + ICON_PATHS[name] + "</svg>"
    )


def icon_for(name):
    renderer = QSvgRenderer(QByteArray(icon_svg(name).encode()))
    icon = QIcon()
    for size in (24, 48):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()
        icon.addPixmap(pixmap)
    return icon


class RevealFrame(QFrame):
    """Fade newly revealed content without moving gaze targets or delaying hiding."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.fade_effect = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self.fade_effect)
        self.fade_effect.setOpacity(1.0)
        self.fade_animation = QPropertyAnimation(self.fade_effect, b"opacity", self)
        self.fade_animation.setDuration(180)
        self.fade_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def reveal(self, visible):
        if visible and not self.isHidden():
            return
        self.fade_animation.stop()
        self.fade_effect.setOpacity(1.0)
        self.setVisible(visible)
        if visible and QApplication.isEffectEnabled(Qt.UIEffect.UI_AnimateMenu):
            self.fade_effect.setOpacity(0.0)
            self.fade_animation.setStartValue(0.0)
            self.fade_animation.setEndValue(1.0)
            self.fade_animation.start()


class SpinField(QWidget):
    """Keep native number entry with readable, gaze-sized increment controls."""

    def __init__(self, number, label):
        super().__init__()
        self.setObjectName("numberField")
        self.number = number
        number.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        number.setMinimumHeight(44)
        self.setFocusProxy(number)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(number, 1)
        self.decrease = QPushButton("−")
        self.increase = QPushButton("+")
        for button, action, callback in (
            (self.decrease, "감소", number.stepDown),
            (self.increase, "증가", number.stepUp),
        ):
            button.setProperty("numberStep", True)
            button.setAccessibleName(f"{label} {action}")
            button.setFixedSize(44, 44)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            layout.addWidget(button)
        number.valueChanged.connect(self.refresh)
        number.installEventFilter(self)
        self.refresh()

    def refresh(self):
        enabled = self.number.isEnabled() and not self.number.isReadOnly()
        self.decrease.setEnabled(enabled and self.number.value() > self.number.minimum())
        self.increase.setEnabled(enabled and self.number.value() < self.number.maximum())

    def eventFilter(self, watched, event):
        if watched is self.number and event.type() in (
            QEvent.Type.EnabledChange,
            QEvent.Type.ReadOnlyChange,
        ):
            self.refresh()
        return super().eventFilter(watched, event)


def apply_theme(app):
    """Use consistent native controls even when Windows has a dark system theme."""
    app.setStyle("Fusion")
    palette = app.palette()
    for role in (QPalette.ColorRole.Window, QPalette.ColorRole.Base, QPalette.ColorRole.Button):
        palette.setColor(
            role,
            QColor(COLORS["surface"] if role is QPalette.ColorRole.Window else COLORS["card"]),
        )
    for role in (
        QPalette.ColorRole.Text,
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(role, QColor(COLORS["text"]))
    palette.setColor(QPalette.ColorRole.Highlight, QColor(COLORS["accent"]))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#ffffff"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)


class GazeMark(QWidget):
    """An original static sight mark, not a camera or connection status."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(48, 48)
        self.setAccessibleName("시선 조작")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.scale(self.width() / 48, self.height() / 48)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(COLORS["selected"]))
        painter.drawRoundedRect(QRectF(0, 0, 48, 48), 14, 14)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(COLORS["accent"]), 1.7))
        painter.drawEllipse(QPointF(24, 24), 10, 10)
        for x1, y1, x2, y2 in ((24, 3, 24, 9), (24, 39, 24, 45), (3, 24, 9, 24), (39, 24, 45, 24)):
            painter.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        painter.setBrush(QColor(COLORS["accent"]))
        painter.drawEllipse(QPointF(24, 24), 2, 2)
        painter.end()


class Overlay(QWidget):
    def __init__(self, screen):
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setGeometry(screen.geometry())
        self.dpr = screen.devicePixelRatio()
        self.point = None
        self.target: Rect | None = None
        self.message = ""
        self.calibration = None
        self.accuracy = None
        self.training = None
        self.zoom_image = None
        self.zoom_source: Rect | None = None
        self.zoom_dest = QRectF()
        self.progress = 0.0

    def clear_zoom(self):
        self.zoom_image = self.zoom_source = None
        self.update()

    def set_zoom(self, image, source: Rect, zoom: int):
        self.zoom_image, self.zoom_source = image, source
        size = min(520, self.width() * 0.65, self.height() * 0.65)
        self.zoom_dest = QRectF((self.width() - size) / 2, (self.height() - size) / 2, size, size)
        self.update()

    def zoom_point(self, point):
        if self.zoom_source is None:
            return None
        local = QPointF(point[0] / self.dpr, point[1] / self.dpr)
        if not self.zoom_dest.contains(local):
            return None
        fx = (local.x() - self.zoom_dest.left()) / self.zoom_dest.width()
        fy = (local.y() - self.zoom_dest.top()) / self.zoom_dest.height()
        r = self.zoom_source
        return (r.left + fx * (r.right - r.left), r.top + fy * (r.bottom - r.top))

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        session = self.training or self.calibration or self.accuracy
        if session is not None:
            painter.fillRect(self.rect(), QColor("#101a23"))
            x, y = session.targets[min(session.index, len(session.targets) - 1)]
            center = QPointF(x / self.dpr, y / self.dpr)
            assist = bool(getattr(session, "assist", False))
            measuring = self.accuracy is not None and self.calibration is None
            radius = 36 if assist else 24
            painter.setPen(QPen(QColor("#70e6c0"), 4))
            painter.drawEllipse(center, radius, radius)
            painter.setBrush(QColor("#ffffff"))
            painter.drawEllipse(center, 9 if assist else 5, 9 if assist else 5)
            painter.drawArc(
                QRectF(
                    center.x() - radius - 10,
                    center.y() - radius - 10,
                    2 * radius + 20,
                    2 * radius + 20,
                ),
                90 * 16,
                -int(session.progress * 360 * 16),
            )
            painter.setFont(QFont("Malgun Gothic", 16))
            text_top = min(y for _, y in session.targets) / self.dpr + radius + 12
            if self.training is not None:
                guidance = self.training.guidance
            elif measuring:
                guidance = (
                    f"{session.target_label}\n"
                    "점 하나를 3초간 바라보세요\n"
                    "입 벌리기 1초로 취소 · F9 정지"
                )
            else:
                guidance = session.guidance
            if self.training is not None or self.calibration is not None:
                # Keep instructions away from the current fixation target.
                text_top = 24 if center.y() >= self.height() / 2 else self.height() - 134
                text_height = 110
            else:
                text_height = max(60, self.height() / 2 - radius - 12 - text_top)
            painter.drawText(
                QRectF(
                    20,
                    text_top,
                    self.width() - 40,
                    text_height,
                ),
                Qt.AlignmentFlag.AlignCenter,
                guidance,
            )
            painter.end()
            return
        if self.zoom_image is not None:
            painter.fillRect(self.rect(), QColor(8, 16, 23, 120))
            painter.drawPixmap(self.zoom_dest, self.zoom_image, QRectF(self.zoom_image.rect()))
            painter.setPen(QPen(QColor("#70e6c0"), 3))
            painter.drawRect(self.zoom_dest)
            painter.drawText(
                self.zoom_dest.adjusted(0, -36, 0, -self.zoom_dest.height()),
                Qt.AlignmentFlag.AlignCenter,
                "확대 영역을 보고 두 번 깜박이세요",
            )
        if self.target:
            r = self.target
            painter.setPen(QPen(QColor("#ffd779"), 3))
            painter.drawRoundedRect(
                QRectF(
                    r.left / self.dpr,
                    r.top / self.dpr,
                    (r.right - r.left) / self.dpr,
                    (r.bottom - r.top) / self.dpr,
                ),
                6,
                6,
            )
        if self.point:
            p = QPointF(self.point[0] / self.dpr, self.point[1] / self.dpr)
            painter.setPen(QPen(QColor("#70e6c0"), 2))
            painter.setBrush(QColor(25, 83, 72, 120))
            painter.drawEllipse(p, 13, 13)
            painter.drawLine(p + QPointF(-19, 0), p + QPointF(19, 0))
            painter.drawLine(p + QPointF(0, -19), p + QPointF(0, 19))
        if self.message:
            painter.setFont(QFont("Malgun Gothic", 10))
            available = self.screen().availableGeometry()
            left = available.left() - self.geometry().left()
            top = available.top() - self.geometry().top()
            max_width = min(520, available.width() - 64)
            bounds = painter.fontMetrics().boundingRect(
                0, 0, max_width - 32, 0, Qt.TextFlag.TextWordWrap, self.message
            )
            width = min(max_width, bounds.width() + 32)
            box = QRectF(
                left + (available.width() - width) / 2, top + 20, width, bounds.height() + 24
            )
            painter.setPen(QPen(QColor("#3a5060"), 1))
            painter.setBrush(QColor(16, 26, 35, 235))
            painter.drawRoundedRect(box, 12, 12)
            painter.setPen(QColor("#ebf2f5"))
            painter.drawText(
                box.adjusted(16, 12, -16, -12),
                Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                self.message,
            )
        painter.end()


class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None, *, connection_worker=None):
        super().__init__(parent)
        self.connection_worker = connection_worker or ConnectionTestWorker()
        self._test_pending = False
        self._test_started = 0.0
        self._waiting_previous = self.connection_worker.busy
        if not self._waiting_previous:
            self.connection_worker.poll()
        self.setWindowTitle("Gaze Mouse 설정")
        self.setMinimumWidth(520)
        self.resize(620, 680)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 24, 24, 20)
        outer.setSpacing(14)
        title = QLabel("설정")
        title.setObjectName("title")
        outer.addWidget(title)
        subtitle = QLabel("기본 조작은 로컬에서 · Jev는 선택적으로 사용")
        subtitle.setObjectName("muted")
        subtitle.setWordWrap(True)
        outer.addWidget(subtitle)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.basic_scroll = QScrollArea()
        self.basic_scroll.setWidgetResizable(True)
        self.basic_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(16)
        self.basic_scroll.setWidget(content)
        self.tabs.addTab(self.basic_scroll, "기본 조작")
        self.jev_scroll = QScrollArea()
        self.jev_scroll.setWidgetResizable(True)
        self.jev_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        jev_content = QWidget()
        jev_page_layout = QVBoxLayout(jev_content)
        jev_page_layout.setContentsMargins(0, 0, 10, 0)
        self.jev_scroll.setWidget(jev_content)
        self.tabs.addTab(self.jev_scroll, "Jev 도움")
        self.camera = QSpinBox()
        self.camera.setRange(0, 10)
        self.camera.setValue(settings.camera)
        self.smooth = QDoubleSpinBox()
        self.smooth.setRange(0.3, 4)
        self.smooth.setSingleStep(0.1)
        self.smooth.setValue(settings.smoothing)
        self.zoom = QComboBox()
        self.zoom.addItems(["2", "3", "4"])
        self.zoom.setCurrentText(str(settings.zoom))
        self.jev = QCheckBox("Jev 정밀 선택 사용")
        self.jev.setChecked(settings.jev_enabled)
        self.assistance = QCheckBox("확장 도움 (조작 추천 · 위험 경고 · 확대 권고)")
        self.assistance.setChecked(settings.jev_assistance)
        self.wink = QCheckBox("윙크 클릭 사용")
        self.wink.setChecked(settings.wink_click)
        self.calibration_assist = QCheckBox("보정 도움 · 큰 표적과 긴 응시")
        self.calibration_assist.setChecked(settings.calibration_assist)
        self.consent = QCheckBox("주변 버튼·링크 이름과 상대 위치 전송에 동의")
        self.consent.setChecked(settings.jev_consent)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("변경할 때만 입력 · Windows 자격 증명에 저장")
        self.forget = QCheckBox("저장된 API 키 삭제")
        self.test_button = QPushButton("Jev 연결 테스트")
        self.test_button.setAutoDefault(False)
        self.test_button.clicked.connect(self.test_connection)
        self.test_status = QLabel(
            "이전 연결 요청이 종료되기를 기다리는 중"
            if self._waiting_previous
            else "연결 테스트는 설정을 저장하거나 Jev를 켜지 않습니다."
        )
        self.test_status.setWordWrap(True)
        self.test_status.setAccessibleName("Jev 연결 테스트 결과")
        self.test_status.setObjectName("muted")
        self.test_hint = QLabel()
        self.test_hint.setObjectName("muted")
        self.test_hint.setWordWrap(True)
        test_notice = QLabel(
            "버튼을 누르면 고정된 시험용 버튼 2개만 Jev에 한 번 전송합니다(요금 발생 가능).\n"
            "입력한 키를 우선 사용하고, 비어 있으면 저장된 키를 사용합니다. 최대 5초 대기합니다."
        )
        test_notice.setWordWrap(True)
        notice = QLabel(
            "이름에 개인정보가 포함될 수 있습니다. 카메라 영상·화면 캡처·입력란 값은 전송하지 않습니다.\n"
            "Jev는 실험 기능입니다. 정확도와 API 비용은 실제 사용 전에 확인하세요."
        )
        notice.setWordWrap(True)
        for label in (notice, test_notice, self.test_status, self.test_hint):
            label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        basic = QGroupBox("카메라와 포인터")
        basic_form = QFormLayout(basic)
        basic_form.setVerticalSpacing(12)
        self.camera_field = SpinField(self.camera, "카메라 번호")
        self.smooth_field = SpinField(self.smooth, "추적 반응 속도")
        basic_form.addRow("카메라 번호", self.camera_field)
        basic_form.addRow("추적 반응 속도", self.smooth_field)
        basic_form.addRow("확대 배율", self.zoom)
        basic_form.addRow(self.calibration_assist)
        calibration_note = QLabel(
            "난시가 있거나 안경·렌즈를 사용한다면 평소 착용 상태로 보정하세요.\n"
            "보정 도움은 표적을 크게 표시하고 응시 표본을 더 모읍니다. 18점·9점·정밀 25점에 적용됩니다.\n"
            "시력 교정 기능은 아닙니다.\n"
            "화면과 눈 사이 약 50–100cm에서 편안한 거리로 시작하고, 보정 중 거리와 자세를 유지하세요."
        )
        calibration_note.setObjectName("muted")
        calibration_note.setWordWrap(True)
        basic_form.addRow(calibration_note)
        basic_note = QLabel("카메라 번호를 바꾸면 재시작합니다. 반응 속도가 낮을수록 부드럽습니다.")
        basic_note.setWordWrap(True)
        basic_note.setObjectName("muted")
        basic_form.addRow(basic_note)
        layout.addWidget(basic)
        gestures = QGroupBox("클릭 제스처")
        gestures_layout = QVBoxLayout(gestures)
        gestures_layout.addWidget(self.wink)
        gesture_note = QLabel(
            "왼쪽 윙크는 좌클릭, 오른쪽 윙크는 우클릭입니다.\n"
            "기존 두 번 깜박임과 긴 눈감음 클릭도 그대로 사용할 수 있습니다."
        )
        gesture_note.setWordWrap(True)
        gesture_note.setObjectName("muted")
        gestures_layout.addWidget(gesture_note)
        layout.addWidget(gestures)
        jev_group = QGroupBox("Jev 온라인 도움 · 선택 사항")
        jev_layout = QVBoxLayout(jev_group)
        jev_layout.setSpacing(10)
        for widget in (self.jev, self.assistance, notice, self.consent):
            jev_layout.addWidget(widget)
        key_form = QFormLayout()
        key_form.addRow("API 키", self.key)
        jev_layout.addLayout(key_form)
        for widget in (
            self.forget,
            test_notice,
            self.test_button,
            self.test_hint,
            self.test_status,
        ):
            jev_layout.addWidget(widget)
        notice.setObjectName("muted")
        test_notice.setObjectName("muted")
        jev_page_layout.addWidget(jev_group)
        jev_page_layout.addStretch()
        layout.addStretch()
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("설정 저장")
        buttons.button(QDialogButtonBox.StandardButton.Save).setObjectName("primary")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("취소")
        outer.addWidget(buttons)
        self.key.textChanged.connect(self._connection_settings_changed)
        self.consent.toggled.connect(self._connection_settings_changed)
        self.forget.toggled.connect(self._connection_settings_changed)
        self.test_timer = QTimer(self)
        self.test_timer.setInterval(50)
        self.test_timer.timeout.connect(self._poll_connection)
        self.test_timer.start()
        self.finished.connect(self._finish_connection_test)
        self._update_connection_controls()

    def _update_connection_controls(self):
        busy = self._test_pending or self.connection_worker.busy
        self.tabs.setTabText(1, "Jev 도움 · 인터넷 사용 중" if busy else "Jev 도움")
        self.test_button.setEnabled(
            self.consent.isChecked() and not self.forget.isChecked() and not busy
        )
        self.key.setEnabled(not busy)
        self.forget.setEnabled(not busy)
        if busy:
            hint = "요청이 종료되면 다시 테스트할 수 있습니다."
        elif self.forget.isChecked():
            hint = "키 삭제를 해제한 뒤 연결을 테스트할 수 있습니다."
        elif not self.consent.isChecked():
            hint = "위의 외부 전송 동의 항목을 선택하면 테스트할 수 있습니다."
        else:
            hint = "입력한 키 또는 저장된 키로 테스트 · 기능 활성화와 설정 저장은 별도"
        self.test_hint.setText(hint)
        self.test_button.setToolTip(hint)

    def _connection_settings_changed(self):
        if self._test_pending:
            self._test_pending = False
            self.test_status.setText(
                "동의 변경으로 결과를 무시합니다. 이미 시작한 요청은 종료될 때까지 남을 수 있습니다."
            )
        else:
            self.test_status.setText("설정이 바뀌었습니다. 연결 테스트를 다시 실행해 주세요.")
        self._update_connection_controls()

    def test_connection(self):
        if not self.consent.isChecked() or self.forget.isChecked() or self.connection_worker.busy:
            return
        if self._test_pending:
            return
        key = self.key.text().strip()
        if not key:
            try:
                key = CredentialStore().get()
            except KeyringError, OSError, RuntimeError:
                self.test_status.setText(
                    "저장된 키를 읽지 못했습니다. API 키를 직접 입력해 주세요."
                )
                return
        if not key:
            self.test_status.setText(CONNECTION_ERRORS["missing_key"])
            return
        if self.connection_worker.start(key):
            self._test_pending = True
            self._test_started = time.monotonic()
            self.test_status.setText("인터넷 사용 중 · 시험용 데이터로 Jev 응답 확인 중…")
            self._update_connection_controls()

    def _poll_connection(self):
        result = self.connection_worker.poll()
        if self._test_pending and time.monotonic() - self._test_started >= 5:
            self._test_pending = False
            self.test_status.setText(CONNECTION_ERRORS["deadline_exceeded"])
        elif self._test_pending and result is not None:
            self._test_pending = False
            if result.error:
                self.test_status.setText(
                    CONNECTION_ERRORS.get(
                        result.error, "연결을 확인하지 못했습니다. 다시 시도해 주세요."
                    )
                )
            else:
                timing = (
                    "실시간 제한 500ms 이내"
                    if result.elapsed_ms <= 500
                    else "500ms 초과 · 실제 선택도 늦으면 확대 모드로 전환됩니다"
                )
                self.test_status.setText(
                    f"연결 성공 · {result.elapsed_ms:.0f}ms · {timing}\n"
                    "이번 시험의 API 응답만 확인했습니다. 실제 선택 정확도를 보장하지 않습니다."
                )
        elif self._waiting_previous and not self.connection_worker.busy:
            self._waiting_previous = False
            self.test_status.setText("이전 요청 종료 · 연결 테스트를 다시 실행해 주세요.")
        self._update_connection_controls()

    def _finish_connection_test(self):
        self._test_pending = False
        self.test_timer.stop()

    def values(self) -> Settings:
        return Settings(
            camera=self.camera.value(),
            smoothing=self.smooth.value(),
            zoom=int(self.zoom.currentText()),
            jev_enabled=self.jev.isChecked(),
            jev_consent=self.consent.isChecked(),
            wink_click=self.wink.isChecked(),
            jev_assistance=self.assistance.isChecked(),
            calibration_assist=self.calibration_assist.isChecked(),
        )
