"""Bounded, typed local IPC. Never transport camera frames or deserialize pickle."""

import json
import math
from dataclasses import asdict

from .core import CameraPipelineSample, FrameObservation

MAX_MESSAGE_BYTES = 4096
PREVIEW_REQUEST = b"P"
PREVIEW_ACK = b'{"v":1,"kind":"preview_ack"}\n'
ERRORS = {
    "privacy_blocked": "카메라 추적 보류 · MediaPipe 외부 진단 통신 검증이 필요합니다.",
    "camera_failed": "카메라 작업자 오류 · 입력을 중단했습니다.",
    "protocol_failed": "카메라 응답 검증 실패 · 입력을 중단했습니다.",
    "worker_missing": "카메라 작업자 실행 파일을 찾거나 실행하지 못했습니다.",
    "startup_timeout": "카메라 작업자 시작 시간 초과 · 입력을 중단했습니다.",
    "lifetime_guard_failed": "카메라 작업자 종료 보호 설정 실패 · 입력을 중단했습니다.",
    "stream_timeout": "카메라 관찰값 수신 중단 · 입력을 중단했습니다. 카메라를 재시작하세요.",
    "isolation_failed": "카메라 작업자 격리 확인 실패 · 입력을 중단했습니다.",
    "isolation_cleanup_failed": "카메라 격리 정리 확인 실패 · 입력을 중단했습니다. 작업 기록을 확인하세요.",
}


def encode_message(kind: str, value: FrameObservation | str) -> bytes:
    payload = asdict(value) if isinstance(value, FrameObservation) else value
    version = 1
    if isinstance(value, FrameObservation):
        if value.pipeline is not None:
            version = 3
        else:
            del payload["pipeline"]
            if value.face_center is None:
                del payload["face_center"]
            else:
                version = 2
    encoded = (
        json.dumps({"v": version, "kind": kind, "value": payload}, allow_nan=False) + "\n"
    ).encode()
    decode_message(encoded)
    return encoded


def decode_message(encoded: bytes) -> tuple[str, FrameObservation | str]:
    if len(encoded) > MAX_MESSAGE_BYTES or not encoded.endswith(b"\n"):
        raise ValueError("invalid_message_size")

    def unique_fields(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("duplicate_fields")
            result[key] = item
        return result

    value = json.loads(encoded, object_pairs_hook=unique_fields)
    if not isinstance(value, dict) or set(value) != {"v", "kind", "value"}:
        raise ValueError("invalid_envelope")
    version = value["v"]
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError("invalid_version")
    payload = value["value"]
    if value["kind"] == "error":
        if value["v"] != 1 or not isinstance(payload, str) or payload not in ERRORS:
            raise ValueError("invalid_error")
        return "error", ERRORS[payload]
    if value["kind"] != "observation" or not isinstance(payload, dict):
        raise ValueError("invalid_kind")
    expected = set(FrameObservation.__dataclass_fields__)
    if version < 3:
        expected.remove("pipeline")
    if version == 1:
        expected.remove("face_center")
    if set(payload) != expected:
        raise ValueError("invalid_fields")

    def number(item, minimum, maximum):
        if type(item) not in (float, int) or not minimum <= item <= maximum:
            raise ValueError("invalid_number")
        return float(item)

    timestamp = number(payload["timestamp"], 0, 1e12)
    confidence = number(payload["confidence"], 0, 1)
    features = payload["features"]
    if not isinstance(features, list) or len(features) not in (0, 8):
        raise ValueError("invalid_features")
    if confidence > 0 and len(features) != 8:
        raise ValueError("missing_features")
    center = None
    if version == 2 or (version == 3 and payload["face_center"] is not None):
        items = payload["face_center"]
        if not isinstance(items, list) or len(items) != 2:
            raise ValueError("invalid_face_center")
        center = tuple(number(item, 0, 1) for item in items)
    pipeline = None
    if version == 3:
        counters = payload["pipeline"]
        if not isinstance(counters, dict) or set(counters) != {
            "offered",
            "completed",
            "callback_at",
        }:
            raise ValueError("invalid_pipeline_fields")
        offered, completed = counters["offered"], counters["completed"]
        if (
            type(offered) is not int
            or type(completed) is not int
            or not 1 <= completed <= offered <= 2**53 - 1
        ):
            raise ValueError("invalid_pipeline_counts")
        pipeline = CameraPipelineSample(
            offered, completed, number(counters["callback_at"], timestamp, 1e12)
        )
    return "observation", FrameObservation(
        timestamp,
        confidence,
        tuple(number(item, -math.pi * 2, math.pi * 2) for item in features),
        number(payload["eye_open"], 0, 4),
        number(payload["mouth_open"], 0, 4),
        None if payload["left_eye_open"] is None else number(payload["left_eye_open"], 0, 4),
        None if payload["right_eye_open"] is None else number(payload["right_eye_open"], 0, 4),
        center,
        pipeline,
    )
