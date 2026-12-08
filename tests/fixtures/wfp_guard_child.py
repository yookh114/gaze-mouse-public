"""Subprocess protocol fixture: JSON numbers only, no native WFP or networking."""

import json
import sys
from pathlib import Path

from gaze_mouse.wfp_guard import serve

state_path = Path(sys.argv[1])


class FileEngine:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self):
        return json.loads(state_path.read_text())["collection"]

    def read_keywords(self):
        return json.loads(state_path.read_text())["keywords"]

    def set(self, value):
        self.write("collection", value)

    def set_keywords(self, value):
        self.write("keywords", value)

    def write(self, setting, value):
        state = json.loads(state_path.read_text())
        state[setting] = value
        state["restores"].append([setting, value])
        state_path.write_text(json.dumps(state), encoding="utf-8")


raise SystemExit(serve(sys.stdin, sys.stdout, FileEngine, timeout=float(sys.argv[2])))
