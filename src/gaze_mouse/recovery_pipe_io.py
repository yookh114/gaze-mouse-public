"""Diagnostic text adapter, not a trusted or independently running recovery owner.

Adopts a peer-pinned local pipe. Never opens WFP, launches a helper, authenticates
code, or changes settings. Each ASCII line must occupy exactly one native message.
"""

from .windows_local_pipe import (
    MAX_MESSAGE,
    LocalPipe,
    LocalPipeError,
    PipeDirection,
    _milliseconds,
)


def _line(value):
    if (
        type(value) is not str
        or not value.endswith("\n")
        or any(not 32 <= ord(char) <= 126 for char in value[:-1])
        or not value.isascii()
        or not 1 < len(value) <= MAX_MESSAGE
    ):
        raise ValueError("invalid_recovery_pipe_line")
    return value.encode("ascii")


class _Reader:
    def __init__(self, owner):
        self._owner = owner

    def readline(self, limit=-1):
        if type(limit) is not int or limit == 0 or limit < -1:
            raise ValueError("invalid_recovery_pipe_limit")
        self._owner._require_open()
        try:
            data = self._owner._read.read(timeout=self._owner._timeout)
        except LocalPipeError as error:
            if error.native_status in (109, 232, 233):
                return ""
            raise OSError("recovery_pipe_read_failed") from error
        try:
            text = data.decode("ascii")
        except UnicodeDecodeError as error:
            raise ValueError("invalid_recovery_pipe_line") from error
        _line(text)
        if limit != -1 and len(text) > limit:
            raise ValueError("recovery_pipe_line_too_long")
        return text


class _Writer:
    def __init__(self, owner):
        self._owner = owner

    def write(self, value):
        data = _line(value)
        self._owner._require_open()
        try:
            self._owner._write.write(data, timeout=self._owner._timeout)
        except LocalPipeError as error:
            raise OSError("recovery_pipe_write_failed") from error
        return len(value)

    def flush(self):
        # WriteFile completion has already been checked; no extra buffered data.
        self._owner._require_open()


class RecoveryPipeIO:
    """Own original/read/write handles; concurrent read/write use separate buffers."""

    def __init__(self, connection, *, timeout=30):
        _milliseconds(timeout)
        if not isinstance(connection, LocalPipe):
            raise ValueError("invalid_recovery_pipe_connection")
        self._timeout, self._closed = timeout, False
        self._connections = [connection]
        try:
            self._read = connection.duplicate(PipeDirection.READ)
            self._connections.append(self._read)
            self._write = connection.duplicate(PipeDirection.WRITE)
            self._connections.append(self._write)
        except BaseException:
            self.close()
            raise
        self.reader, self.writer = _Reader(self), _Writer(self)

    def _require_open(self):
        if self._closed:
            raise OSError("recovery_pipe_closed")

    def close(self):
        self._closed = True
        # Request both cancellations before waiting for either. Each handle's
        # operation thread, not this thread, owns completion/buffer release.
        for connection in self._connections:
            connection.request_stop()
        failures = []
        for connection in reversed(self._connections):
            try:
                connection.close()
            except LocalPipeError as error:
                failures.append(error)
        if failures:
            raise failures[0]

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
