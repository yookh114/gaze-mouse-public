"""Local settings; credentials are never serialized alongside preferences."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, fields
from pathlib import Path


def data_directory() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / "GazeMouse"


@dataclass
class Settings:
    version: int = 1
    camera: int = 0
    smoothing: float = 1.0
    zoom: int = 3
    jev_enabled: bool = False
    jev_consent: bool = False
    wink_click: bool = False
    jev_assistance: bool = False
    calibration_assist: bool = False

    def validate(self) -> None:
        if self.version != 1 or type(self.camera) is not int or not 0 <= self.camera <= 10:
            raise ValueError("지원하지 않는 설정입니다.")
        if type(self.smoothing) not in (float, int) or not 0.3 <= self.smoothing <= 4:
            raise ValueError("부드러움 설정이 잘못되었습니다.")
        if type(self.zoom) is not int or self.zoom not in (2, 3, 4):
            raise ValueError("확대 배율이 잘못되었습니다.")
        if type(self.jev_enabled) is not bool or type(self.jev_consent) is not bool:
            raise ValueError("Jev 동의 설정이 잘못되었습니다.")
        self.jev_enabled = self.jev_enabled and self.jev_consent
        if type(self.jev_assistance) is not bool:
            raise ValueError("Jev 확장 도움 설정이 잘못되었습니다.")
        self.jev_assistance = self.jev_assistance and self.jev_enabled
        if type(self.wink_click) is not bool:
            raise ValueError("윙크 클릭 설정이 잘못되었습니다.")
        if type(self.calibration_assist) is not bool:
            raise ValueError("보정 도움 설정이 잘못되었습니다.")

    @classmethod
    def load(cls, path: Path) -> tuple[Settings, str]:
        if not path.exists():
            return cls(), ""
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or set(data) - {f.name for f in fields(cls)}:
                raise ValueError("알 수 없는 설정 필드")
            value = cls(**data)
            value.validate()
            return value, ""
        except OSError, ValueError, TypeError:
            return cls(), "설정을 읽지 못해 기본값을 사용합니다. 원본 파일은 유지됩니다."

    def save(self, path: Path) -> None:
        self.validate()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")
        temporary.replace(path)


class CredentialStore:
    def __init__(self):
        # Explicit backend prevents insecure third-party keyring fallbacks.
        from keyring.backends.Windows import WinVaultKeyring

        self.backend = WinVaultKeyring()

    def get(self) -> str:
        return self.backend.get_password("GazeMouse", "typesafe-api") or ""

    def set(self, value: str) -> None:
        self.backend.set_password("GazeMouse", "typesafe-api", value)

    def delete(self) -> None:
        if self.get():
            self.backend.delete_password("GazeMouse", "typesafe-api")
