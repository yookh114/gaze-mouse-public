"""Local-only, non-modal viewer. Preview data can never arm input or leave this widget."""

import time

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPixmap, QTransform
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .camera_preview import CameraPreviewFrame


def _decode_image(frame: CameraPreviewFrame) -> QImage:
    buffer = QBuffer()
    buffer.setData(QByteArray(frame.jpeg))
    if not buffer.open(QIODevice.OpenModeFlag.ReadOnly):
        return QImage()
    reader = QImageReader(buffer, b"JPEG")
    reader.setAutoTransform(False)
    expected = QSize(frame.width, frame.height)
    if reader.size() != expected:
        return QImage()
    reader.setScaledSize(expected)
    image = reader.read()
    return image if not image.isNull() and image.size() == expected else QImage()


def verify_preview_codec() -> bool:
    """Frozen self-test: synthetic 8×8 pixels only, no OpenCV/camera/inference/window."""
    image = QImage(8, 8, QImage.Format.Format_RGB888)
    image.fill(QColor(32, 64, 96))
    buffer = QBuffer()
    if not buffer.open(QIODevice.OpenModeFlag.WriteOnly) or not image.save(buffer, "JPEG"):
        return False
    try:
        frame = CameraPreviewFrame(0, 8, 8, bytes(buffer.data()))
        return not _decode_image(frame).isNull()
    except ValueError:
        return False


class CameraPreviewWindow(QWidget):
    stop_requested = Signal()
    preview_hidden = Signal()

    def __init__(self, parent=None, *, clock=time.monotonic):
        super().__init__(parent, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.clock = clock
        self._image = QImage()
        self._timestamp = None
        self._waiting_since = None
        self.setWindowTitle("Gaze Mouse · 카메라와 눈 인식 확인")
        self.setMinimumSize(360, 340)
        self.resize(500, 440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        title = QLabel("카메라와 눈 인식")
        title.setObjectName("sectionTitle")
        layout.addWidget(title)
        self.video = QLabel("카메라 영상 대기")
        self.video.setAccessibleName("좌우 반전된 로컬 카메라 영상과 눈 위치 표시")
        self.video.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.video.setWordWrap(True)
        self.video.setMinimumSize(240, 135)
        self.video.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.video.setStyleSheet("background: #171717; color: #ffffff; border-radius: 12px;")
        layout.addWidget(self.video, 1)
        self.details_scroll = QScrollArea()
        self.details_scroll.setWidgetResizable(True)
        self.details_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.details_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.details_scroll.setMinimumHeight(80)
        details = QWidget()
        details_layout = QVBoxLayout(details)
        details_layout.setContentsMargins(0, 0, 6, 0)
        details_layout.setSpacing(8)
        self.details_scroll.setWidget(details)
        layout.addWidget(self.details_scroll, 1)
        self.status = QLabel("카메라 준비 후 영상이 표시됩니다.")
        self.status.setWordWrap(True)
        details_layout.addWidget(self.status)
        eyes = QHBoxLayout()
        self.left_eye, self.right_eye = QLabel(), QLabel()
        for label in (self.left_eye, self.right_eye):
            label.setWordWrap(True)
            eyes.addWidget(label)
        details_layout.addLayout(eyes)
        self.distance_guide = QLabel(
            "권장 시작 거리 · 화면과 눈 사이 약 50–100cm\n"
            "얼굴을 정면으로 두고, 평소 안경·렌즈 착용 상태와 보정한 거리를 유지하세요."
        )
        self.distance_guide.setObjectName("muted")
        self.distance_guide.setWordWrap(True)
        self.distance_guide.setAccessibleName("얼굴 거리와 보정 자세 안내")
        details_layout.addWidget(self.distance_guide)
        note = QLabel(
            "내 왼쪽·오른쪽 눈 기준 · 눈감음은 보정 임계값으로 판정합니다.\n"
            "미리보기 저장·Jev 전송 없음. 전체 통신 개인정보 검증은 진행 중입니다."
        )
        note.setObjectName("muted")
        note.setWordWrap(True)
        details_layout.addWidget(note)
        actions = QHBoxLayout()
        self.stop_button = QPushButton("카메라 끄기")
        self.stop_button.setMinimumHeight(44)
        self.stop_button.clicked.connect(self.stop_requested.emit)
        self.hide_button = QPushButton("미리보기 숨기기")
        self.hide_button.setMinimumHeight(44)
        self.hide_button.setToolTip("영상만 숨깁니다. 카메라와 추적은 계속 동작합니다.")
        self.hide_button.clicked.connect(self.close)
        actions.addWidget(self.stop_button)
        actions.addWidget(self.hide_button)
        layout.addLayout(actions)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.expire)
        self.waiting("카메라 준비 후 영상이 표시됩니다.")

    def waiting(self, message):
        self._image = QImage()
        self._timestamp = None
        self._waiting_since = None
        self.video.clear()
        self.video.setText(message)
        self.status.setText(message)
        self.left_eye.setText("왼쪽 눈 · 감지 대기")
        self.right_eye.setText("오른쪽 눈 · 감지 대기")

    def await_frame(self):
        if self._timestamp is None and self._waiting_since is None:
            self._waiting_since = self.clock()

    def set_frame(self, frame: CameraPreviewFrame, *, eye_threshold=0.19):
        if not isinstance(frame, CameraPreviewFrame) or not 0.08 <= eye_threshold <= 0.4:
            raise ValueError("invalid_preview_display_input")
        if not 0 <= self.clock() - frame.timestamp <= 1:
            self.waiting("영상 수신 지연 · 눈 인식 상태를 확인할 수 없습니다.")
            return
        image = _decode_image(frame)
        if image.isNull():
            self.waiting("카메라 영상을 표시하지 못했습니다. 다시 준비하세요.")
            return
        self._image = image.transformed(QTransform().scale(-1, 1))
        self._timestamp = frame.timestamp
        self._waiting_since = None
        recognized = (
            frame.confidence >= 0.6
            and frame.left_eye_open is not None
            and frame.right_eye_open is not None
        )
        self.status.setText(
            "양쪽 눈 인식 중 · 눈 테두리와 홍채 표시를 확인하세요."
            if recognized
            else "눈 인식 대기 · 얼굴을 정면으로 두고 조명을 확인하세요."
        )
        for label, name, value in (
            (self.left_eye, "왼쪽 눈", frame.left_eye_open),
            (self.right_eye, "오른쪽 눈", frame.right_eye_open),
        ):
            state = ("감김" if value < eye_threshold else "뜸") if recognized else "인식 대기"
            label.setText(f"{name} · {state}")
        self._paint_image()

    def _paint_image(self):
        if not self._image.isNull():
            self.video.setPixmap(
                QPixmap.fromImage(self._image).scaled(
                    self.video.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "video"):
            self._paint_image()

    def expire(self):
        if (self._timestamp is not None and self.clock() - self._timestamp > 1) or (
            self._waiting_since is not None and self.clock() - self._waiting_since > 2
        ):
            self.waiting("영상 수신 지연 · 눈 인식 상태를 확인할 수 없습니다.")

    def hideEvent(self, event):
        self.timer.stop()
        self.waiting("미리보기 숨김 · 다시 열면 새 영상만 표시합니다.")
        self.preview_hidden.emit()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self.timer.start(100)
