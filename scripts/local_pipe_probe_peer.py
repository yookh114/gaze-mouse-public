"""Owned numeric-only local IPC probe peer; never a restoration owner."""

import json
import sys
from ctypes import wintypes as w

from gaze_mouse.windows_local_pipe import LocalPipe, LocalPipeError, _api
from gaze_mouse.windows_peer_identity import TokenPinnedProcess


def main():
    if len(sys.argv) != 3:
        return 2
    endpoint, parent_pid = sys.argv[1], int(sys.argv[2])
    if not 0 < parent_pid < 2**32:
        return 2
    kernel = _api()
    # This PID belongs to the diagnostic that launches this fixed probe fixture.
    # Only query/synchronize, never terminate, impersonate or change process policy.
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    process = kernel.OpenProcess(0x101000, False, parent_pid)
    passed = False
    try:
        if not process:
            raise LocalPipeError("pipe_probe_parent_unavailable")
        with TokenPinnedProcess(int(process)) as parent:
            with LocalPipe.connect(endpoint, parent) as client:
                client.write(b'{"probe":1}', timeout=2)
                if client.read(timeout=2) != b'{"probe":2}':
                    raise LocalPipeError("pipe_probe_message_mismatch")
                client.write(b'{"probe":3}', timeout=2)
                if client.read(timeout=2) != b'{"probe":4}':
                    raise LocalPipeError("pipe_probe_message_mismatch")
                passed = True
    except OSError, ValueError, LocalPipeError:
        passed = False
    finally:
        if process and not kernel.CloseHandle(process):
            passed = False
    print(json.dumps({"passed": passed, "recovery_ready": False}), flush=True)
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
