"""Report model/camera health without saving video or injecting input."""

import argparse
import json
import time
from pathlib import Path

import numpy as np


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--camera", action="store_true")
    parser.add_argument("--render-ui", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.render_ui:
        from PySide6.QtGui import QFontDatabase
        from PySide6.QtWidgets import QApplication

        from gaze_mouse.app import MainWindow
        from gaze_mouse.tracking import CAMERA_PRIVACY_BLOCK
        from gaze_mouse.widgets import SettingsDialog, apply_theme

        app = QApplication([])
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/malgun.ttf")
        QFontDatabase.addApplicationFont("C:/Windows/Fonts/segoeui.ttf")
        apply_theme(app)
        window = MainWindow(preview=True, no_camera=True, data_dir=root / "work/diagnostics")
        window.show()
        app.processEvents()
        window.grab().save(str(root / "work/ui-preview.png"))
        window.resize(900, 740)
        app.processEvents()
        window.grab().save(str(root / "work/ui-desktop-preview.png"))
        window.camera_blocked = bool(CAMERA_PRIVACY_BLOCK)
        window.message = CAMERA_PRIVACY_BLOCK or "카메라 점검 대기 · 실제 촬영 없는 화면 시험"
        window.tick()
        app.processEvents()
        window.grab().save(str(root / "work/ui-blocked-preview.png"))
        window.preparation_toggle.click()
        app.processEvents()
        window.controls_scroll.ensureWidgetVisible(window.details_panel)
        app.processEvents()
        window.grab().save(str(root / "work/ui-details-preview.png"))
        window.preparation_toggle.click()
        settings = SettingsDialog(window.settings, window)
        settings.show()
        app.processEvents()
        settings.grab().save(str(root / "work/settings-preview.png"))
        settings.tabs.setCurrentIndex(1)
        app.processEvents()
        scroll = settings.jev_scroll
        scroll.ensureWidgetVisible(settings.test_status)
        app.processEvents()
        settings.grab().save(str(root / "work/settings-jev-preview.png"))
        settings.resize(520, 440)
        app.processEvents()
        scroll.ensureWidgetVisible(settings.test_status)
        app.processEvents()
        settings.grab().save(str(root / "work/settings-small-preview.png"))
        settings.reject()
        window.resize(460, 520)
        window.controls_scroll.verticalScrollBar().setValue(0)
        app.processEvents()
        window.grab().save(str(root / "work/ui-small-preview.png"))
        window.tick()
        window.overlay.grab().save(str(root / "work/overlay-paused.png"))
        window.overlay.message = "Jev 대상 추천 · 두 번 깜박여 선택 확인"
        window.overlay.grab().save(str(root / "work/overlay-active.png"))
        window.close()
        print("UI rendered to work/ui-preview.png and work/settings-preview.png")
        return
    import mediapipe as mp

    options = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(
            model_asset_path=str(root / "models/face_landmarker.task")
        )
    )
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as detector:
        result = detector.detect(
            mp.Image(
                image_format=mp.ImageFormat.SRGB, data=np.zeros((720, 1280, 3), dtype=np.uint8)
            )
        )
        assert not result.face_landmarks
    print("Model loaded; blank-frame inference passed")
    if args.camera:
        from gaze_mouse.tracking import CameraWorker

        camera = CameraWorker(0, root / "models/face_landmarker.task")
        start = time.monotonic()
        observations, valid, latencies = 0, 0, []
        camera.start()
        try:
            while time.monotonic() - start < 8:
                item = camera.poll()
                if item:
                    kind, value = item
                    if kind == "error":
                        raise RuntimeError(value)
                    observations += 1
                    valid += value.confidence >= 0.6
                    latencies.append((time.monotonic() - value.timestamp) * 1000)
                time.sleep(0.01)
        finally:
            camera.close()
        print(
            json.dumps(
                {
                    "observations": observations,
                    "valid_face_frames": valid,
                    "median_result_age_ms": float(np.median(latencies)) if latencies else None,
                    "camera_stopped": not camera.is_alive(),
                }
            )
        )


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    main()
