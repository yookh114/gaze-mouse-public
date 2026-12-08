"""Reference/file-object matching only; no publisher/source authentication or writes."""

import ctypes as c
import hashlib
import sys
from pathlib import Path

import pytest

from gaze_mouse import windows_image_match as image
from gaze_mouse import windows_local_pipe as pipe

PATH, DATA = r"C:\runtime\python.exe", b"known numeric fixture reference"
DIGEST = hashlib.sha256(DATA).hexdigest()


class FileKernel:
    def __init__(self):
        self.paths, self.offsets, self.calls = {}, {}, []
        self.fault, self.attrs, self.drive, self.file_type = None, 0x80, 3, 1
        self.process_path, self.alternate_id, self.close_failure = PATH, False, None

    def GetDriveTypeW(self, root):
        assert root == "C:\\"
        return self.drive

    def CreateFileW(self, path, access, share, security, disposition, flags, template):
        directory = flags & 0x2000000 != 0
        assert (access, share, security, disposition, flags, template) == (
            0x80 if directory else 0x80000000,
            3 if directory else 1,
            None,
            3,
            0x2300000 if directory else 0x300080,
            None,
        )
        self.calls.append(("open", path))
        if self.fault == "open" and path == PATH:
            return c.c_void_p(-1).value
        handle = 10 + len(self.paths)
        self.paths[handle], self.offsets[handle] = path, 0
        return handle

    def GetFileType(self, handle):
        return self.file_type

    def GetFileInformationByHandle(self, handle, output):
        data = output._obj
        directory = self.paths[handle] != PATH and not self.paths[handle].endswith(".exe")
        data.attributes = 0x10 if directory else self.attrs
        data.size_low = 0 if directory else len(DATA)
        data.links = 1
        if self.fault == "size" and not directory:
            data.size_high = 1
        if self.fault == "changed" and not directory and self.offsets[handle]:
            data.written.dwLowDateTime = 1
        return self.fault != "info"

    def GetFileInformationByHandleEx(self, handle, kind, output, size):
        assert kind == 18 and size == 24
        data = output._obj
        data.volume = 7
        identifier = 2 if self.alternate_id and handle > 12 else 1
        data.identifier[:] = bytes([identifier]) * 16
        if self.fault == "zero_id":
            data.identifier[:] = bytes(16)
        return self.fault != "identity"

    def GetFinalPathNameByHandleW(self, handle, output, capacity, flags):
        assert capacity == 32768 and flags == 0
        value = "\\\\?\\" + self.paths[handle]
        if self.fault == "alias":
            value = "\\\\?\\C:\\other\\python.exe"
        output.value = value
        return 32768 if self.fault == "final" else len(value.encode("utf-16-le")) // 2

    def CompareStringOrdinal(self, first, first_count, second, second_count, ignore_case):
        assert (first_count, second_count, ignore_case) == (-1, -1, True)
        if self.fault == "compare":
            return 0
        # Tests use ASCII paths here; actual Unicode behavior is tested natively.
        return 2 if first.lower() == second.lower() else 1

    def QueryFullProcessImageNameW(self, process, flags, output, size):
        assert (process, flags, size._obj.value) == (42, 0, 32768)
        output.value = self.process_path
        size._obj.value = len(self.process_path.encode("utf-16-le")) // 2
        if self.fault == "process_size":
            size._obj.value += 1
        return self.fault != "process"

    def ReadFile(self, handle, buffer, size, count, overlap):
        assert overlap is None
        self.calls.append(("read", handle))
        data = DATA[self.offsets[handle] : self.offsets[handle] + size]
        if self.fault == "short":
            data = b""
        if self.fault == "partial":
            data = data[:1]
        if self.fault == "extra" and not data:
            data = b"x"
        c.memmove(buffer, data, len(data))
        count._obj.value = len(data)
        self.offsets[handle] += len(data)
        return self.fault != "read"

    def CloseHandle(self, handle):
        self.calls.append(("close", handle))
        return handle != self.close_failure


@pytest.fixture
def model(monkeypatch):
    kernel = FileKernel()
    monkeypatch.setattr(image, "_image_api", lambda: kernel)
    monkeypatch.setattr(image.c, "get_last_error", lambda: 5)
    return kernel


def pin():
    process = pipe.ProcessPin.__new__(pipe.ProcessPin)
    process._handle = 42
    process.calls = []
    process.verify = lambda pid: process.calls.append(pid)
    return process


@pytest.mark.parametrize(
    "path",
    [
        "",
        "python.exe",
        "C:python.exe",
        "C:/python.exe",
        r"\\server\share\python.exe",
        r"\\?\C:\python.exe",
        r"C:\folder\..\python.exe",
        r"C:\folder\.\python.exe",
        r"C:\folder\\python.exe",
        r"C:\folder\python.exe:stream",
        r"C:\folder\NUL.exe",
        "C:\\folder\\python.exe ",
        "C:\\folder\\bad\x00.exe",
        "C:\\bad\ud800.exe",
    ],
)
def test_invalid_reference_path_never_opens_files_or_loads_native_api(monkeypatch, path):
    monkeypatch.setattr(image, "_image_api", lambda: pytest.fail("No native API"))
    with pytest.raises(ValueError):
        image.ImageExpectation(path, DIGEST)


@pytest.mark.parametrize("digest", [None, "", "f" * 63, "F" * 64, "g" * 64])
def test_invalid_reference_digest_is_not_accepted_as_trust(monkeypatch, digest):
    monkeypatch.setattr(image, "_image_api", lambda: pytest.fail("No native API"))
    with pytest.raises(ValueError, match="reference"):
        image.ImageExpectation(PATH, digest)


def test_reference_hash_and_process_file_object_match_while_handles_remain_owned(model):
    process = pin()
    expectation = image.ImageExpectation(PATH, DIGEST)
    with image.ImageFileMatch(expectation) as match:
        assert not any(call[0] == "close" for call in model.calls)
        match.verify(process, 8)
        assert process.calls == [8, 8]
        assert [call for call in model.calls if call[0] == "read"] == [("read", 12), ("read", 12)]
        assert model.calls[-1] == ("close", 13)
    assert model.calls[-3:] == [("close", 12), ("close", 11), ("close", 10)]
    assert not image._retained_files and PATH not in repr(expectation)
    with pytest.raises(pipe.LocalPipeError, match="closed"):
        match.verify(process, 8)


@pytest.mark.parametrize("drive", [0, 1, 2, 4, 5, 6])
def test_nonfixed_or_unknown_drive_rejected_without_opening_a_file(model, drive):
    model.drive = drive
    with pytest.raises(pipe.LocalPipeError, match="drive_rejected"):
        image.ImageFileMatch(image.ImageExpectation(PATH, DIGEST))
    assert model.calls == []


@pytest.mark.parametrize(
    "fault",
    [
        "open",
        "info",
        "identity",
        "zero_id",
        "size",
        "alias",
        "final",
        "compare",
        "read",
        "short",
        "partial",
        "extra",
        "changed",
    ],
)
def test_native_file_or_read_failures_reject_and_close_all_captured_handles(model, fault):
    model.fault = fault
    with pytest.raises(pipe.LocalPipeError):
        image.ImageFileMatch(image.ImageExpectation(PATH, DIGEST))
    captured = set(model.paths)
    assert {value for kind, value in model.calls if kind == "close"} == captured


@pytest.mark.parametrize("attrs", [0x10, 0x400, 0x1000, 0x40000, 0x400000])
def test_directory_reparse_offline_or_recall_leaf_rejected_before_content_read(model, attrs):
    model.attrs = attrs
    with pytest.raises(pipe.LocalPipeError, match="attributes_rejected"):
        image.ImageFileMatch(image.ImageExpectation(PATH, DIGEST))
    assert not any(call[0] == "read" for call in model.calls)


def test_pipe_device_not_accepted_as_an_image(model):
    model.file_type = 3
    with pytest.raises(pipe.LocalPipeError, match="not_disk"):
        image.ImageFileMatch(image.ImageExpectation(PATH, DIGEST))


def test_wrong_digest_does_not_return_a_verified_reference(model):
    with pytest.raises(pipe.LocalPipeError, match="digest_mismatch"):
        image.ImageFileMatch(image.ImageExpectation(PATH, "0" * 64))
    assert model.calls[-3:] == [("close", 12), ("close", 11), ("close", 10)]


@pytest.mark.parametrize(
    "fault", ["process", "process_size", "different_path", "different_object", "changed_object"]
)
def test_same_pid_or_path_string_does_not_hide_image_query_or_object_failure(model, fault):
    with image.ImageFileMatch(image.ImageExpectation(PATH, DIGEST)) as match:
        if fault == "different_path":
            model.process_path = r"C:\other\python.exe"
        elif fault == "different_object":
            model.alternate_id = True
        elif fault == "changed_object":
            model.fault = "changed"
        else:
            model.fault = fault
        with pytest.raises(pipe.LocalPipeError):
            match.verify(pin(), 8)
        if fault in ("process", "process_size", "different_path"):
            assert len(model.paths) == 3  # Never read an unrelated image path.


def test_pid_failure_prevents_process_image_query(model):
    def refused(pid):
        raise pipe.LocalPipeError("pipe_peer_mismatch")

    process = pin()
    process.verify = refused
    with image.ImageFileMatch(image.ImageExpectation(PATH, DIGEST)) as match:
        with pytest.raises(pipe.LocalPipeError, match="peer_mismatch"):
            match.verify(process, 9)
        assert len(model.paths) == 3


def test_failed_close_keeps_only_failed_owner_and_attempts_remaining_cleanup(model):
    match = image.ImageFileMatch(image.ImageExpectation(PATH, DIGEST))
    model.close_failure = 12
    try:
        with pytest.raises(image.ImageCleanupPending) as error:
            match.close()
        owner = error.value.owner
        assert owner in image._retained_files and owner._handle == 12
        assert model.calls[-3:] == [("close", 12), ("close", 11), ("close", 10)]
        model.close_failure = None
        match.close()
        assert not image._retained_files and owner._handle is None
    finally:
        model.close_failure = None
        match.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows readonly file handles")
def test_native_read_reference_and_lock_release_use_only_owned_fixture_files(tmp_path):
    parent = tmp_path / "owned parent"
    parent.mkdir()
    file = parent / "숫자 ' 기준 😀.exe"
    file.write_bytes(DATA)
    expected = image.ImageExpectation(str(file), DIGEST)
    with image.ImageFileMatch(expected):
        with pytest.raises(PermissionError):
            with file.open("wb"):
                pytest.fail("Writable open must be denied while reference is held")
        with pytest.raises(PermissionError):
            file.rename(tmp_path / "moved.exe")
        with pytest.raises(PermissionError):
            parent.rename(tmp_path / "moved parent")
    file.write_bytes(b"new numeric fixture")
    assert not image._retained_files


def test_candidate_close_failure_is_not_success_and_retains_its_handle(model):
    with image.ImageFileMatch(image.ImageExpectation(PATH, DIGEST)) as match:
        model.close_failure = 13
        try:
            with pytest.raises(image.ImageCleanupPending) as error:
                match.verify(pin(), 8)
            candidate = error.value.owner
            assert candidate in image._retained_files and candidate._handle == 13
            model.close_failure = None
            candidate.close()
            assert not image._retained_files
        finally:
            model.close_failure = None
            for owner in tuple(image._retained_files):
                owner.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows owned process image query")
def test_native_current_interpreter_image_match_is_not_source_authentication():
    reference = Path(sys.base_prefix) / "python.exe"
    # A locally measured test reference, not a publisher-authenticated manifest.
    with reference.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    with pipe.ProcessPin(pipe._api().GetCurrentProcess()) as process:
        with image.ImageFileMatch(image.ImageExpectation(str(reference), digest)) as match:
            match.verify(process, process.pid)
    assert not image._retained_files


@pytest.mark.skipif(sys.platform != "win32", reason="Windows ordinal path comparison")
def test_native_ordinal_compare_does_not_equate_different_unicode_names():
    kernel = image._image_api()
    assert image._same_path(kernel, r"C:\runtime\Python.exe", r"c:\RUNTIME\python.exe")
    assert not image._same_path(kernel, r"C:\straße\python.exe", r"C:\strasse\python.exe")
