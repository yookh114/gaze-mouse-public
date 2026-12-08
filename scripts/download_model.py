"""Explicit model download from the versioned MediaPipe distribution."""

import hashlib
from pathlib import Path
from urllib.request import urlopen

URL = "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
SHA256 = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"


def main():
    target = Path(__file__).resolve().parents[1] / "models/face_landmarker.task"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with urlopen(URL, timeout=30) as response:
            data = response.read(20 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != SHA256:
            raise ValueError("Model checksum mismatch; download not saved")
        temporary = target.with_suffix(".tmp")
        temporary.write_bytes(data)
        temporary.replace(target)
    actual = hashlib.sha256(target.read_bytes()).hexdigest()
    if actual != SHA256:
        raise ValueError("Existing model checksum mismatch")
    print("SHA256", actual)
    print("Model", target)


if __name__ == "__main__":
    main()
