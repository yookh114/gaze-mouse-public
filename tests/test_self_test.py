import builtins
import hashlib
import importlib
import json
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import httpx
import pytest

from gaze_mouse import app
from gaze_mouse.semantic import JevError


@pytest.mark.parametrize("fault", [None, "jev_failure", "backend_missing", "preview_codec_missing"])
def test_self_test_never_starts_camera_or_inference_and_records_exact_safe_schema(
    monkeypatch, tmp_path, fault
):
    events = []
    model = tmp_path / "model.task"
    model.write_bytes(b"model checksum fixture")
    monkeypatch.setattr(app, "model_path", lambda: model)
    monkeypatch.setattr(app, "MODEL_SHA256", hashlib.sha256(model.read_bytes()).hexdigest())
    monkeypatch.setattr(app, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(app, "foreground_id", lambda: 1)
    monkeypatch.setitem(
        sys.modules,
        "uiautomation",
        SimpleNamespace(
            UIAutomationInitializerInThread=nullcontext,
            GetRootControl=lambda: SimpleNamespace(ControlTypeName="PaneControl"),
        ),
    )

    class Worker:
        stuck = False

        def start(self):
            events.append("start_uia")

        def request(self, point, bounds, window):
            assert point == (-1000, -1000)
            return 1

        def poll(self):
            return (1, [], 1, False)

        def close(self):
            events.append("close_uia")

    monkeypatch.setattr(app, "AccessibilityWorker", Worker)
    monkeypatch.setattr(
        httpx.AsyncHTTPTransport,
        "handle_async_request",
        lambda *args: pytest.fail("Offline self-test cannot use an HTTP network transport"),
    )
    if fault == "jev_failure":

        def reject(*args):
            raise JevError("deadline_exceeded")

        monkeypatch.setattr(app, "JevClient", lambda *args: SimpleNamespace(choose=reject))
    elif fault == "backend_missing":
        original_module_import = importlib.import_module

        def missing(name, *args, **kwargs):
            if name == "anyio._backends._asyncio":
                raise ImportError("missing backend")
            return original_module_import(name, *args, **kwargs)

        monkeypatch.setattr(importlib, "import_module", missing)
    elif fault == "preview_codec_missing":
        monkeypatch.setattr(app, "verify_preview_codec", lambda: False)
    original_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name in {"mediapipe", "cv2", "gaze_mouse.camera_worker", "gaze_mouse.camera_host"}:
            raise AssertionError("Self-test must not initialize camera/inference")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded)
    report = tmp_path / "self-test.json"
    monkeypatch.setattr(sys, "argv", ["gaze-mouse", "--self-test", "--report", str(report)])
    if fault is not None:
        with pytest.raises(RuntimeError, match="Self-test failed"):
            app.main()
    else:
        app.main()
    assert events == ["start_uia", "close_uia"]
    assert json.loads(report.read_text(encoding="utf-8")) == {
        "check_kind": "camera-free-self-test",
        "model_checksum_verified": True,
        "uia_available": True,
        "uia_worker_available": True,
        "camera_worker_present": True,
        "jev_offline_verified": fault not in {"jev_failure", "backend_missing"},
        "preview_jpeg_verified": fault != "preview_codec_missing",
        "mediapipe_inference_requested": False,
        "camera_opened": False,
        "network_probe_requested": False,
        "real_input_sent": False,
    }
