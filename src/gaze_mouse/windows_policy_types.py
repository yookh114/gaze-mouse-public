"""WFP ctypes ABI from Windows SDK 10.0.26100; importing this never loads a DLL."""

import ctypes as c
from uuid import UUID


class Guid(c.Structure):
    _fields_ = [("a", c.c_uint32), ("b", c.c_uint16), ("d", c.c_uint16), ("tail", c.c_ubyte * 8)]

    @classmethod
    def from_uuid(cls, value: UUID):
        return cls.from_buffer_copy(value.bytes_le)

    def uuid(self) -> UUID:
        return UUID(bytes_le=bytes(self))


class DisplayData(c.Structure):
    _fields_ = [("name", c.c_wchar_p), ("description", c.c_wchar_p)]


class Blob(c.Structure):
    _fields_ = [("size", c.c_uint32), ("data", c.POINTER(c.c_ubyte))]


class ValueUnion(c.Union):
    _fields_ = [
        ("uint8", c.c_uint8),
        ("uint16", c.c_uint16),
        ("uint32", c.c_uint32),
        ("pointer", c.c_void_p),
        ("float32", c.c_float),
    ]


class Value(c.Structure):
    _anonymous_ = ("value",)
    _fields_ = [("type", c.c_int32), ("value", ValueUnion)]


class Session(c.Structure):
    _fields_ = [
        ("key", Guid),
        ("display", DisplayData),
        ("flags", c.c_uint32),
        ("transaction_timeout", c.c_uint32),
        ("process_id", c.c_uint32),
        ("sid", c.c_void_p),
        ("username", c.c_wchar_p),
        ("kernel_mode", c.c_int32),
    ]


class Sublayer(c.Structure):
    _fields_ = [
        ("key", Guid),
        ("display", DisplayData),
        ("flags", c.c_uint32),
        ("provider", c.POINTER(Guid)),
        ("data", Blob),
        ("weight", c.c_uint16),
    ]


class Condition(c.Structure):
    _fields_ = [("key", Guid), ("match", c.c_int32), ("value", Value)]


class Action(c.Structure):
    _fields_ = [("type", c.c_uint32), ("key", Guid)]


class Context(c.Union):
    _fields_ = [("raw", c.c_uint64), ("provider", Guid)]


class Filter(c.Structure):
    _fields_ = [
        ("key", Guid),
        ("display", DisplayData),
        ("flags", c.c_uint32),
        ("provider", c.POINTER(Guid)),
        ("data", Blob),
        ("layer", Guid),
        ("sublayer", Guid),
        ("weight", Value),
        ("condition_count", c.c_uint32),
        ("conditions", c.POINTER(Condition)),
        ("action", Action),
        ("context", Context),
        ("reserved", c.POINTER(Guid)),
        ("identifier", c.c_uint64),
        ("effective_weight", Value),
    ]


def bind_native_api():
    """Caller must have already checked activation/consent; no engine is opened here."""
    api = c.WinDLL("fwpuclnt", use_last_error=True)
    for name, arguments in (
        (
            "FwpmEngineOpen0",
            [c.c_wchar_p, c.c_uint32, c.c_void_p, c.POINTER(Session), c.POINTER(c.c_void_p)],
        ),
        ("FwpmEngineClose0", [c.c_void_p]),
        ("FwpmTransactionBegin0", [c.c_void_p, c.c_uint32]),
        ("FwpmTransactionCommit0", [c.c_void_p]),
        ("FwpmTransactionAbort0", [c.c_void_p]),
        ("FwpmSubLayerAdd0", [c.c_void_p, c.POINTER(Sublayer), c.c_void_p]),
        ("FwpmSubLayerGetByKey0", [c.c_void_p, c.POINTER(Guid), c.POINTER(c.POINTER(Sublayer))]),
        ("FwpmSubLayerDeleteByKey0", [c.c_void_p, c.POINTER(Guid)]),
        ("FwpmFilterAdd0", [c.c_void_p, c.POINTER(Filter), c.c_void_p, c.POINTER(c.c_uint64)]),
        ("FwpmFilterGetById0", [c.c_void_p, c.c_uint64, c.POINTER(c.POINTER(Filter))]),
        ("FwpmFilterGetByKey0", [c.c_void_p, c.POINTER(Guid), c.POINTER(c.POINTER(Filter))]),
        ("FwpmFilterDeleteByKey0", [c.c_void_p, c.POINTER(Guid)]),
    ):
        function = getattr(api, name)
        function.restype, function.argtypes = c.c_uint32, arguments
    api.FwpmFreeMemory0.argtypes = [c.POINTER(c.c_void_p)]
    api.FwpmFreeMemory0.restype = None
    return api
