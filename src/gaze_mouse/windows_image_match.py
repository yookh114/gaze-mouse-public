"""Read-only on-disk image matching; not publisher or running-code authentication.

The expected digest must come from the caller's trusted reference, not the peer.
Does not authenticate Python source, loaded DLLs, memory, signatures, or Job lifetime.
"""

import ctypes as c
import hashlib
import re
import threading
from ctypes import wintypes as w
from dataclasses import dataclass
from pathlib import PureWindowsPath

from .windows_local_pipe import LocalPipeError, ProcessPin, _api, _require

_LIMIT = 256 * 1024 * 1024
_UNSAFE_ATTRIBUTES = 0x400 | 0x1000 | 0x40000 | 0x400000  # Reparse/offline/recall.
_retained_files = set()


def _path(value):
    if (
        type(value) is not str
        or len(value) > 32760
        or not re.match(r"^[A-Za-z]:\\", value)
        or any(ord(char) < 32 for char in value)
        or any(char in value[3:] for char in '/:"<>|?*')
    ):
        raise ValueError("invalid_image_reference_path")
    parts = value[3:].split("\\")
    if value[3:] and any(
        not part
        or part in (".", "..")
        or part[-1] in " ."
        or re.fullmatch(r"CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9]", part.split(".")[0].upper())
        for part in parts
    ):
        raise ValueError("invalid_image_reference_path")
    try:
        if len(value.encode("utf-16-le")) // 2 > 32760:
            raise ValueError("invalid_image_reference_path")
    except UnicodeError as error:
        raise ValueError("invalid_image_reference_path") from error
    return value


@dataclass(frozen=True, repr=False)
class ImageExpectation:
    path: str
    sha256: str

    def __post_init__(self):
        _path(self.path)
        if (
            PureWindowsPath(self.path).name == ""
            or type(self.sha256) is not str
            or not re.fullmatch("[0-9a-f]{64}", self.sha256)
        ):
            raise ValueError("invalid_image_reference")


class ImageCleanupPending(LocalPipeError):
    def __init__(self, owner):
        self.owner = owner
        super().__init__("image_cleanup_pending")


class _FileInfo(c.Structure):
    _fields_ = [
        ("attributes", w.DWORD),
        ("created", w.FILETIME),
        ("accessed", w.FILETIME),
        ("written", w.FILETIME),
        ("volume", w.DWORD),
        ("size_high", w.DWORD),
        ("size_low", w.DWORD),
        ("links", w.DWORD),
        ("index_high", w.DWORD),
        ("index_low", w.DWORD),
    ]


class _FileId(c.Structure):
    _fields_ = [("volume", c.c_ulonglong), ("identifier", c.c_ubyte * 16)]


def _image_api():
    kernel = _api()
    for name, result, arguments in (
        ("GetDriveTypeW", w.UINT, [w.LPCWSTR]),
        ("GetFileType", w.DWORD, [w.HANDLE]),
        ("GetFileInformationByHandle", w.BOOL, [w.HANDLE, c.POINTER(_FileInfo)]),
        ("GetFileInformationByHandleEx", w.BOOL, [w.HANDLE, c.c_int, c.c_void_p, w.DWORD]),
        ("GetFinalPathNameByHandleW", w.DWORD, [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD]),
        ("QueryFullProcessImageNameW", w.BOOL, [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]),
        ("CompareStringOrdinal", c.c_int, [w.LPCWSTR, c.c_int, w.LPCWSTR, c.c_int, w.BOOL]),
    ):
        function = getattr(kernel, name)
        function.restype, function.argtypes = result, arguments
    return kernel


def _same_path(kernel, first, second):
    # Unicode casefold can equate different Windows names (for example ss/ß).
    result = kernel.CompareStringOrdinal(first, -1, second, -1, True)
    _require(result, "image_path_compare_failed")
    return result == 2


def _final_path(kernel, handle):
    output = c.create_unicode_buffer(32768)
    size = kernel.GetFinalPathNameByHandleW(handle, output, len(output), 0)
    _require(0 < size < len(output), "image_final_path_query_failed")
    value = output.value
    if not value.startswith("\\\\?\\"):
        raise LocalPipeError("image_final_path_invalid")
    try:
        parsed = _path(value[4:])
        if len(value.encode("utf-16-le")) // 2 != size:
            raise ValueError("invalid_image_reference_path")
        return parsed
    except ValueError as error:
        raise LocalPipeError("image_final_path_invalid") from error


def _file_state(kernel, handle, *, directory):
    _require(kernel.GetFileType(handle) == 1, "image_not_disk_file")
    data, identity = _FileInfo(), _FileId()
    _require(kernel.GetFileInformationByHandle(handle, c.byref(data)), "image_file_info_failed")
    if data.attributes & _UNSAFE_ATTRIBUTES or bool(data.attributes & 0x10) != directory:
        raise LocalPipeError("image_file_attributes_rejected")
    _require(
        kernel.GetFileInformationByHandleEx(handle, 18, c.byref(identity), c.sizeof(identity)),
        "image_file_identity_failed",
    )
    if not any(identity.identifier):
        raise LocalPipeError("image_file_identity_invalid")
    length = data.size_low | data.size_high << 32
    if not directory and not 0 < length <= _LIMIT:
        raise LocalPipeError("image_file_size_rejected")
    return (
        identity.volume,
        bytes(identity.identifier),
        data.attributes,
        length,
        data.created.dwLowDateTime | data.created.dwHighDateTime << 32,
        data.written.dwLowDateTime | data.written.dwHighDateTime << 32,
        data.links,
    )


class _PathOwner:
    def __init__(self, kernel, path, *, directory):
        self._kernel, self._handle = kernel, None
        try:
            # Existing objects only, no inherited handle; no share-delete. The
            # directory chain also stays open, so a checked parent cannot move.
            handle = kernel.CreateFileW(
                path,
                0x80 if directory else 0x80000000,
                3 if directory else 1,
                None,
                3,
                0x300000 | (0x2000000 if directory else 0x80),
                None,
            )
            _require(handle and handle != c.c_void_p(-1).value, "image_file_open_failed")
            self._handle = handle
            self.state = _file_state(kernel, handle, directory=directory)
            if not _same_path(kernel, _final_path(kernel, handle), path):
                raise LocalPipeError("image_path_alias_rejected")
        except BaseException:
            self.close()
            raise

    def close(self):
        if self._handle is not None:
            if not self._kernel.CloseHandle(self._handle):
                _retained_files.add(self)
                raise ImageCleanupPending(self)
            self._handle = None
        _retained_files.discard(self)

    def digest(self):
        digest, buffer = hashlib.sha256(), c.create_string_buffer(65536)
        remaining = self.state[3]
        while remaining:
            count = w.DWORD()
            size = min(len(buffer), remaining)
            _require(
                self._kernel.ReadFile(self._handle, buffer, size, c.byref(count), None),
                "image_file_read_failed",
            )
            if count.value != size:
                raise LocalPipeError("image_file_read_incomplete")
            digest.update(buffer.raw[: count.value])
            remaining -= count.value
        count = w.DWORD()
        _require(
            self._kernel.ReadFile(self._handle, buffer, 1, c.byref(count), None),
            "image_file_read_failed",
        )
        if count.value or _file_state(self._kernel, self._handle, directory=False) != self.state:
            raise LocalPipeError("image_file_changed")
        return digest.hexdigest()


class ImageFileMatch:
    """Hold a caller-specified disk image reference until explicit session close."""

    def __init__(self, expectation):
        if not isinstance(expectation, ImageExpectation):
            raise ValueError("invalid_image_expectation")
        self._expected, self._owned, self._closed = expectation, [], False
        self._lock, self._kernel = threading.RLock(), _image_api()
        try:
            root = PureWindowsPath(expectation.path).anchor
            _require(self._kernel.GetDriveTypeW(root) == 3, "image_drive_rejected")
            for directory in reversed(PureWindowsPath(expectation.path).parents):
                self._owned.append(_PathOwner(self._kernel, str(directory), directory=True))
            self._file = _PathOwner(self._kernel, expectation.path, directory=False)
            self._owned.append(self._file)
            if self._file.digest() != expectation.sha256:
                raise LocalPipeError("image_digest_mismatch")
        except BaseException:
            self.close()
            raise

    def verify(self, process, peer_pid):
        if not isinstance(process, ProcessPin):
            raise ValueError("invalid_image_process_pin")
        with self._lock:
            if self._closed:
                raise LocalPipeError("image_match_closed")
            process.verify(peer_pid)
            output, size = c.create_unicode_buffer(32768), w.DWORD(32768)
            _require(
                self._kernel.QueryFullProcessImageNameW(process._handle, 0, output, c.byref(size)),
                "image_process_query_failed",
            )
            try:
                actual = _path(output.value)
            except ValueError as error:
                raise LocalPipeError("image_process_path_invalid") from error
            if (
                size.value != len(actual.encode("utf-16-le")) // 2
                or size.value >= len(output)
                or not _same_path(self._kernel, actual, self._expected.path)
            ):
                raise LocalPipeError("image_process_path_mismatch")
            # Match the file object too, not just a case-insensitive path string.
            candidate = _PathOwner(self._kernel, actual, directory=False)
            try:
                if (
                    candidate.state != self._file.state
                    or _file_state(self._kernel, self._file._handle, directory=False)
                    != self._file.state
                ):
                    raise LocalPipeError("image_process_file_mismatch")
                process.verify(peer_pid)
            finally:
                candidate.close()

    def close(self):
        with self._lock:
            self._closed = True
            failures = []
            for owner in reversed(self._owned):
                try:
                    owner.close()
                except LocalPipeError as error:
                    failures.append(error)
            if failures:
                raise failures[0]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
