from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path

import numpy as np

from .personal_training import PersonalCorrection


class EyeSelection(StrEnum):
    BOTH = "both"
    LEFT = "left"
    RIGHT = "right"


def _eye_axes(values: np.ndarray, selection: EyeSelection) -> np.ndarray:
    # Landmark 33/133 is the user's right eye; 362/263 is the user's left eye.
    if selection is EyeSelection.RIGHT:
        return values[..., :2]
    if selection is EyeSelection.LEFT:
        return values[..., 2:4]
    if selection is EyeSelection.BOTH:
        return (values[..., :2] + values[..., 2:4]) / 2
    raise ValueError("보정의 눈 선택 방식이 유효하지 않습니다.")


def bound_to_screen(point: tuple[float, float], width: int, height: int) -> tuple[float, float]:
    x, y = point
    return float(min(width - 1, max(0.0, x))), float(min(height - 1, max(0.0, y)))


def polynomial(x: np.ndarray, *, degree: int = 2) -> np.ndarray:
    if type(degree) is not int or degree not in (2, 3):
        raise ValueError("보정 모델 차수가 유효하지 않습니다.")
    x = np.atleast_2d(x)
    columns = [
        np.ones(len(x)),
        x,
        *[x[:, i] * x[:, j] for i in range(x.shape[1]) for j in range(i, x.shape[1])],
    ]
    if degree == 3:
        if x.shape[1] != 2:
            raise ValueError("정밀 보정에는 시선 좌표 두 축이 필요합니다.")
        columns.extend((x[:, 0] ** 3, x[:, 0] ** 2 * x[:, 1], x[:, 0] * x[:, 1] ** 2, x[:, 1] ** 3))
    return np.column_stack(columns)


def _eye_samples(features, targets, minimum, selection=EyeSelection.BOTH):
    x, y = np.asarray(features, dtype=float), np.asarray(targets, dtype=float)
    if (
        x.ndim != 2
        or x.shape[1] != 8
        or len(x) < minimum
        or y.shape != (len(x), 2)
        or not np.isfinite(x).all()
        or not np.isfinite(y).all()
    ):
        raise ValueError("보정 표본이 부족하거나 유효하지 않습니다.")
    # A stationary-head calibration grid cannot identify 45 independent terms.
    # Keep a two-axis fit; pose still gates tracking in the camera worker.
    eyes = _eye_axes(x, selection)
    points, groups = np.unique(y, axis=0, return_inverse=True)
    if len(points) < minimum:
        raise ValueError("보정 지점들이 구분되지 않습니다. 각 점을 바라보며 다시 보정하세요.")
    # Each target has equal weight, independent of its accepted camera-frame count.
    centers = np.array([np.median(eyes[groups == index], axis=0) for index in range(len(points))])
    return centers, points


def _ridge(design, targets):
    penalty = np.eye(design.shape[1]) * 0.01
    penalty[0, 0] = 0
    return np.linalg.solve(design.T @ design + penalty, design.T @ targets)


def _fit_axes(x, y, *, degree=2):
    mean = x.mean(axis=0)
    scale = np.maximum(x.std(axis=0), 1e-4)
    return mean, scale, _ridge(polynomial((x - mean) / scale, degree=degree), y)


@dataclass
class CalibrationProfile:
    camera: int
    width: int
    height: int
    mean: list
    scale: list
    coefficients: list
    correction: list
    eye_threshold: float = 0.19
    version: int = 4
    eye_selection: EyeSelection = EyeSelection.BOTH
    degree: int = 2
    validation_median_px: float | None = None
    validation_max_px: float | None = None
    personal: PersonalCorrection | None = None

    @classmethod
    def fit(
        cls, features, targets, camera: int, width: int, height: int, eye_threshold: float = 0.19
    ) -> CalibrationProfile:
        if width < 2 or height < 2:
            raise ValueError("보정 표본이 부족하거나 유효하지 않습니다.")
        raw_features = np.asarray(features, dtype=float)
        raw_targets = np.asarray(targets, dtype=float)

        def candidate(x, y, selection, degree):
            errors = []
            for index in range(len(x)):
                keep = np.arange(len(x)) != index
                mean, scale, coefficients = _fit_axes(x[keep], y[keep], degree=degree)
                design = polynomial((x[keep] - mean) / scale, degree=degree)
                # A cubic needs independent coverage in each training fold, not just more frames.
                if degree == 3 and np.linalg.matrix_rank(design) != 10:
                    return None
                estimate = (polynomial((x[index] - mean) / scale, degree=degree) @ coefficients)[0]
                errors.append(float(np.linalg.norm(estimate - y[index])))
            middle, worst = float(np.median(errors)), max(errors)
            diagonal = np.hypot(width, height)
            if middle > 0.08 * diagonal or worst > 0.18 * diagonal:
                return None
            mean, scale, coefficients = _fit_axes(x, y, degree=degree)
            raw_axes = _eye_axes(raw_features, selection)
            residuals = np.linalg.norm(
                polynomial((raw_axes - mean) / scale, degree=degree) @ coefficients - raw_targets,
                axis=1,
            )
            fixation_errors = [
                np.median(residuals[(raw_targets == target).all(axis=1)]) for target in y
            ]
            score = float(middle + 0.25 * worst + np.median(fixation_errors))
            return (
                score,
                cls(
                    camera,
                    width,
                    height,
                    mean.tolist(),
                    scale.tolist(),
                    coefficients.tolist(),
                    [[0, 0], [0, 0], [0, 0]],
                    eye_threshold,
                    eye_selection=selection,
                    degree=degree,
                    validation_median_px=middle,
                    validation_max_px=worst,
                ),
                worst,
            )

        fits, axes = {}, {}
        for selection in EyeSelection:
            x, y = _eye_samples(features, targets, 9, selection)
            if np.linalg.matrix_rank(x - x.mean(axis=0)) < 2:
                continue
            axes[selection] = (x, y)
            result = candidate(x, y, selection, 2)
            if result is None:
                continue
            if selection is not EyeSelection.BOTH and EyeSelection.BOTH in fits:
                if result[2] > fits[EyeSelection.BOTH][2] + 2:
                    continue
            fits[selection] = result
        if not axes:
            raise ValueError("보정 지점들이 구분되지 않습니다. 각 점을 바라보며 다시 보정하세요.")
        if not fits:
            raise ValueError(
                "보정 점 예측이 불안정합니다. 머리를 고정하고 각 점을 다시 바라봐 주세요."
            )
        best = min(fits, key=lambda selection: fits[selection][0])
        if EyeSelection.BOTH in fits and fits[best][0] + 2 >= 0.85 * fits[EyeSelection.BOTH][0]:
            best = EyeSelection.BOTH
        baseline = fits[best]
        x, y = axes[best]
        if len(x) >= 25:
            cubic = candidate(x, y, best, 3)
            worst_limit = baseline[2]
            if EyeSelection.BOTH in fits:
                worst_limit = min(worst_limit, fits[EyeSelection.BOTH][2])
            if (
                cubic is not None
                and cubic[0] + 2 < 0.85 * baseline[0]
                and cubic[2] <= worst_limit + 2
            ):
                return cubic[1]
        return baseline[1]

    def predict_unclipped(self, features, *, face_center=None) -> tuple[float, float]:
        """Calibrated model output before the desktop pointer's screen clamp."""
        values = np.asarray(features, dtype=float)
        if values.shape != (8,) or not np.isfinite(values).all():
            raise ValueError("시선 특징값이 유효하지 않습니다.")
        eyes = _eye_axes(values, self.eye_selection)
        x = (eyes - self.mean) / self.scale
        p = (polynomial(x, degree=self.degree) @ np.asarray(self.coefficients))[0]
        p += np.array([1, p[0] / self.width, p[1] / self.height]) @ self.correction
        if self.personal is not None:
            if face_center is None or len(face_center) != 2:
                raise ValueError("개인 모델에는 새 카메라 작업자의 얼굴 위치 정보가 필요합니다.")
            p = self.personal.combine(p, np.r_[values, face_center])[0]
        if not np.isfinite(p).all():
            raise ValueError("시선 예측 좌표가 유효하지 않습니다.")
        return float(p[0]), float(p[1])

    def predict(self, features, *, face_center=None) -> tuple[float, float]:
        return bound_to_screen(
            self.predict_unclipped(features, face_center=face_center), self.width, self.height
        )

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        data = asdict(self)
        if self.personal is None:
            del data["personal"]  # Keep ordinary v2-v4 profiles readable by older apps.
        temporary.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
        temporary.replace(path)

    @classmethod
    def load(cls, path: Path, camera: int, width: int, height: int) -> CalibrationProfile:
        with path.open("rb") as stream:
            encoded = stream.read(128 * 1024 + 1)
        if len(encoded) > 128 * 1024:
            raise ValueError("보정 파일이 너무 큽니다.")
        data = json.loads(encoded)
        return cls.from_data(data, camera, width, height)

    @classmethod
    def from_data(cls, data, camera: int, width: int, height: int) -> CalibrationProfile:
        if not isinstance(data, dict):
            raise ValueError("보정 파일 형식이 잘못되었습니다.")
        obj = cls(**data)
        if any(type(v) is not int for v in (obj.camera, obj.width, obj.height)):
            raise ValueError("카메라 또는 화면 설정의 형식이 유효하지 않습니다.")
        if type(obj.version) is not int or obj.version not in (2, 3, 4, 5):
            raise ValueError("보정 방식이 변경되었습니다. 9점 보정을 다시 진행하세요.")
        if obj.version >= 3 and "eye_selection" not in data:
            raise ValueError("보정의 눈 선택 정보가 없습니다. 9점 보정을 다시 진행하세요.")
        try:
            obj.eye_selection = EyeSelection(obj.eye_selection)
        except (TypeError, ValueError) as error:
            raise ValueError("보정의 눈 선택 방식이 유효하지 않습니다.") from error
        if obj.version == 2 and obj.eye_selection is not EyeSelection.BOTH:
            raise ValueError("이전 보정의 눈 선택 방식이 유효하지 않습니다.")
        if (obj.camera, obj.width, obj.height) != (camera, width, height):
            raise ValueError("카메라 또는 화면 설정이 달라 재보정이 필요합니다.")
        if obj.version >= 4 and "degree" not in data:
            raise ValueError("보정 모델 차수 정보가 없습니다. 새 보정을 진행하세요.")
        if (
            type(obj.degree) is not int
            or obj.degree not in (2, 3)
            or (obj.version < 4 and obj.degree != 2)
        ):
            raise ValueError("보정 모델 차수가 유효하지 않습니다.")
        quality = (obj.validation_median_px, obj.validation_max_px)
        if quality != (None, None):
            if any(type(v) not in (int, float) or not np.isfinite(v) or v < 0 for v in quality):
                raise ValueError("보정 점검 오차가 유효하지 않습니다.")
            if quality[0] > quality[1]:
                raise ValueError("보정 점검 오차가 유효하지 않습니다.")
        n = len(obj.mean)
        if (
            n != 2
            or len(obj.scale) != n
            or np.asarray(obj.coefficients).shape != ((10 if obj.degree == 3 else 6), 2)
        ):
            raise ValueError("보정 파일 형식이 잘못되었습니다.")
        if np.asarray(obj.correction).shape != (3, 2) or min(obj.scale) <= 0:
            raise ValueError("보정 파일 값이 잘못되었습니다.")
        for values in (obj.mean, obj.scale, obj.coefficients, obj.correction):
            if not np.isfinite(values).all():
                raise ValueError("보정 파일에 유효하지 않은 값이 있습니다.")
        if not isinstance(obj.eye_threshold, (float, int)) or not 0.08 <= obj.eye_threshold <= 0.4:
            raise ValueError("눈 감지 임계값이 유효하지 않습니다.")
        if obj.version == 5:
            if not isinstance(obj.personal, dict):
                raise ValueError("개인 모델 정보가 없습니다.")
            obj.personal = PersonalCorrection(**obj.personal)
            obj.personal.validate()
        elif obj.personal is not None:
            raise ValueError("이전 보정 형식에는 개인 모델을 사용할 수 없습니다.")
        return obj
