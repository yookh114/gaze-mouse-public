"""AppContainer launch policy with no network grants; never creates profiles or ACLs."""

import ctypes as c
import re
from contextlib import ExitStack, contextmanager
from ctypes import wintypes as w
from dataclasses import dataclass
from enum import StrEnum


class IsolationError(RuntimeError):
    """The requested isolation could not be established or independently verified."""


class DeviceAccess(StrEnum):
    NONE = "none"
    WEBCAM = "webcam"


# KSCATEGORY_VIDEO_CAMERA {E5323777-F976-4F5B-9B55-B94699C46E44},
# represented as four little-endian DWORDs under the capability SID authority.
# Hashing the name "webcam" alone does not grant this device-class capability.
WEBCAM_DEVICE_SID = "S-1-15-3-3845273463-1331427702-1186551195-1148109977"


class SidAndAttributes(c.Structure):
    _fields_ = [("sid", c.c_void_p), ("attributes", w.DWORD)]


class TokenGroups(c.Structure):
    _fields_ = [("count", w.DWORD), ("groups", SidAndAttributes * 1)]


class SecurityCapabilities(c.Structure):
    _fields_ = [
        ("sid", c.c_void_p),
        ("capabilities", c.c_void_p),
        ("count", w.DWORD),
        ("reserved", w.DWORD),
    ]


def _security():
    security = c.WinDLL("advapi32", use_last_error=True)
    for name, result, arguments in (
        ("ConvertStringSidToSidW", w.BOOL, [w.LPCWSTR, c.POINTER(c.c_void_p)]),
        ("IsValidSid", w.BOOL, [c.c_void_p]),
        ("EqualSid", w.BOOL, [c.c_void_p, c.c_void_p]),
        ("OpenProcessToken", w.BOOL, [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)]),
        (
            "GetTokenInformation",
            w.BOOL,
            [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)],
        ),
    ):
        function = getattr(security, name)
        function.restype, function.argtypes = result, arguments
    return security


def _require(result, stage):
    if not result:
        raise IsolationError(stage)


def _verify_no_loopback_exemption(security, sid):
    """Read only: an exempt profile can reach local proxies without network grants."""
    firewall = c.WinDLL("Firewallapi", use_last_error=True)
    query = firewall.NetworkIsolationGetAppContainerConfig
    query.argtypes = [w.LPDWORD, c.POINTER(c.POINTER(SidAndAttributes))]
    query.restype = w.DWORD
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.GetProcessHeap.argtypes, kernel.GetProcessHeap.restype = [], w.HANDLE
    kernel.HeapFree.argtypes = [w.HANDLE, w.DWORD, c.c_void_p]
    kernel.HeapFree.restype = w.BOOL
    heap = kernel.GetProcessHeap()
    _require(heap, "loopback_config_heap_unavailable")
    entries, count = c.POINTER(SidAndAttributes)(), w.DWORD()
    result = query(c.byref(count), c.byref(entries))

    def free(pointer):
        _require(kernel.HeapFree(heap, 0, pointer), "free_loopback_config_failed")

    # The API allocates each SID and its containing array on the process heap.
    with ExitStack() as owned:
        if entries:
            owned.callback(free, c.cast(entries, c.c_void_p))
            _require(count.value <= 65536, "invalid_loopback_config_count")
            for index in range(count.value):
                if entries[index].sid:
                    owned.callback(free, entries[index].sid)
        _require(result == 0, "read_loopback_config_failed")
        _require(count.value == 0 or bool(entries), "invalid_loopback_config")
        for index in range(count.value):
            pointer = entries[index].sid
            _require(pointer and security.IsValidSid(pointer), "invalid_loopback_config_sid")
            _require(not security.EqualSid(pointer, sid), "appcontainer_loopback_exempt")


@contextmanager
def device_capabilities(device: DeviceAccess, kernel):
    """Grant webcam's name and device-class SIDs, with no network capabilities."""
    if not isinstance(device, DeviceAccess):
        raise ValueError("invalid_isolation_device_access")
    if device is DeviceAccess.NONE:
        yield None
        return
    derive = c.WinDLL("kernelbase", use_last_error=True).DeriveCapabilitySidsFromName
    array_pointer = c.POINTER(c.c_void_p)
    derive.argtypes = [
        w.LPCWSTR,
        c.POINTER(array_pointer),
        c.POINTER(w.DWORD),
        c.POINTER(array_pointer),
        c.POINTER(w.DWORD),
    ]
    derive.restype = w.BOOL
    groups, capabilities = array_pointer(), array_pointer()
    group_count, capability_count = w.DWORD(), w.DWORD()
    with ExitStack() as owned:
        success = derive(
            device.value,
            c.byref(groups),
            c.byref(group_count),
            c.byref(capabilities),
            c.byref(capability_count),
        )
        for array, count in ((groups, group_count.value), (capabilities, capability_count.value)):
            if array:
                owned.callback(kernel.LocalFree, c.cast(array, c.c_void_p))
                # Counts come from the OS, not IPC. Bound iteration before dereferencing.
                _require(count <= 32, "invalid_device_capability_count")
                for index in range(count):
                    if array[index]:
                        owned.callback(kernel.LocalFree, c.c_void_p(array[index]))
        _require(success, "derive_device_capability_failed")
        _require(
            group_count.value == capability_count.value == 1
            and groups
            and capabilities
            and capabilities[0],
            "invalid_device_capability_count",
        )
        convert = c.WinDLL("advapi32", use_last_error=True).ConvertStringSidToSidW
        convert.argtypes = [w.LPCWSTR, c.POINTER(c.c_void_p)]
        convert.restype = w.BOOL
        device_sid = c.c_void_p()
        converted = convert(WEBCAM_DEVICE_SID, c.byref(device_sid))
        if device_sid.value:
            owned.callback(kernel.LocalFree, device_sid)
        _require(converted and device_sid.value, "derive_webcam_device_class_failed")
        entries = (SidAndAttributes * 2)(
            SidAndAttributes(capabilities[0], 4), SidAndAttributes(device_sid.value, 4)
        )
        yield entries


def _validated_sid(buffer, size, pointer, offset):
    begin = c.addressof(buffer)
    if pointer is None or not begin + offset <= pointer <= begin + size - 8:
        raise IsolationError("invalid_isolation_token_sid")
    header = c.string_at(pointer, 8)
    if header[1] > 15 or pointer + 8 + header[1] * 4 > begin + size:
        raise IsolationError("invalid_isolation_token_sid")
    return pointer


def _token_information(security, token, kind, minimum):
    size = w.DWORD()
    result = security.GetTokenInformation(token, kind, None, 0, c.byref(size))
    if result or c.get_last_error() != 122 or not minimum <= size.value <= 65536:
        raise IsolationError("invalid_isolation_token_size")
    capacity = size.value
    buffer = c.create_string_buffer(capacity)
    _require(
        security.GetTokenInformation(token, kind, buffer, capacity, c.byref(size)),
        "read_isolation_token_failed",
    )
    if not minimum <= size.value <= capacity:
        raise IsolationError("invalid_isolation_token_size")
    return buffer, size.value


class _BoundContainer:
    def __init__(self, security, kernel, capabilities):
        self.security, self.kernel, self.capabilities = security, kernel, capabilities

    def verify(self, process):
        token = w.HANDLE()
        _require(self.security.OpenProcessToken(process, 8, c.byref(token)), "open_isolation_token")
        if not token.value:
            raise IsolationError("missing_isolation_token")
        try:
            container, _ = _token_information(self.security, token, 29, c.sizeof(w.DWORD))
            groups, group_size = _token_information(self.security, token, 30, c.sizeof(w.DWORD))
            count = w.DWORD.from_buffer(groups).value
            if w.DWORD.from_buffer(container).value != 1 or count != self.capabilities.count:
                raise IsolationError("unexpected_isolation_token")
            if count:
                offset = TokenGroups.groups.offset
                end = offset + count * c.sizeof(SidAndAttributes)
                if group_size < end:
                    raise IsolationError("invalid_isolation_capability_buffer")
                expected = c.cast(self.capabilities.capabilities, c.POINTER(SidAndAttributes))
                unmatched = set(range(count))
                for index in range(count):
                    actual = SidAndAttributes.from_buffer(
                        groups, offset + index * c.sizeof(SidAndAttributes)
                    )
                    pointer = _validated_sid(groups, group_size, actual.sid, end)
                    _require(
                        actual.attributes & 4 and not actual.attributes & ~7,
                        "disabled_isolation_capability",
                    )
                    _require(self.security.IsValidSid(pointer), "invalid_isolation_capability_sid")
                    match = next(
                        (
                            item
                            for item in unmatched
                            if self.security.EqualSid(pointer, expected[item].sid)
                        ),
                        None,
                    )
                    _require(match is not None, "unexpected_isolation_capability_sid")
                    unmatched.remove(match)
            identity, size = _token_information(self.security, token, 31, c.sizeof(c.c_void_p))
            # Validate the SID range before passing its pointer back to a native API.
            pointer = _validated_sid(
                identity, size, c.c_void_p.from_buffer(identity).value, c.sizeof(c.c_void_p)
            )
            _require(self.security.IsValidSid(pointer), "invalid_isolation_token_sid")
            _require(
                self.security.EqualSid(pointer, self.capabilities.sid), "isolation_sid_mismatch"
            )
        finally:
            _require(self.kernel.CloseHandle(token), "close_isolation_token_failed")


@dataclass(frozen=True)
class AppContainerPolicy:
    """Identity supplied by an explicitly prepared profile; no ambient capabilities."""

    sid: str
    device: DeviceAccess = DeviceAccess.NONE

    def __post_init__(self):
        if not isinstance(self.device, DeviceAccess):
            raise ValueError("invalid_isolation_device_access")
        if (
            not isinstance(self.sid, str)
            or not re.fullmatch(r"S-1-15-2(?:-[0-9]{1,10}){1,14}", self.sid)
            or any(int(value) > 0xFFFFFFFF for value in self.sid.split("-")[4:])
        ):
            raise ValueError("invalid_appcontainer_sid")

    @contextmanager
    def _bound_identity(self, kernel):
        security = _security()
        sid = c.c_void_p()
        try:
            _require(
                security.ConvertStringSidToSidW(self.sid, c.byref(sid)), "convert_isolation_sid"
            )
            _require(sid.value and security.IsValidSid(sid), "invalid_appcontainer_sid")
            with device_capabilities(self.device, kernel) as devices:
                capabilities = SecurityCapabilities(
                    sid,
                    c.cast(devices, c.c_void_p) if devices is not None else None,
                    len(devices) if devices is not None else 0,
                    0,
                )
                yield _BoundContainer(security, kernel, capabilities)
        finally:
            if sid.value:
                _require(not kernel.LocalFree(sid), "free_isolation_sid_failed")

    @contextmanager
    def bind_startup(self, attributes, kernel):
        with self._bound_identity(kernel) as bound:
            _verify_no_loopback_exemption(bound.security, bound.capabilities.sid)
            _require(
                kernel.UpdateProcThreadAttribute(
                    attributes,
                    0,
                    0x20009,
                    c.byref(bound.capabilities),
                    c.sizeof(bound.capabilities),
                    None,
                    None,
                ),
                "bind_isolation_failed",
            )
            yield bound

    def verify_current_process(self):
        """A diagnostic child must verify its token before opening a real device."""
        kernel = c.WinDLL("kernel32", use_last_error=True)
        for name, result, arguments in (
            ("GetCurrentProcess", w.HANDLE, []),
            ("CloseHandle", w.BOOL, [w.HANDLE]),
            ("LocalFree", c.c_void_p, [c.c_void_p]),
        ):
            function = getattr(kernel, name)
            function.restype, function.argtypes = result, arguments
        with self._bound_identity(kernel) as bound:
            bound.verify(kernel.GetCurrentProcess())

    def verify_process(self, process_handle: int):
        """Recheck a held worker token and loopback configuration, with no writes."""
        if type(process_handle) is not int or process_handle <= 0:
            raise ValueError("invalid_isolation_process_handle")
        kernel = c.WinDLL("kernel32", use_last_error=True)
        kernel.CloseHandle.argtypes, kernel.CloseHandle.restype = [w.HANDLE], w.BOOL
        kernel.LocalFree.argtypes, kernel.LocalFree.restype = [c.c_void_p], c.c_void_p
        with self._bound_identity(kernel) as bound:
            _verify_no_loopback_exemption(bound.security, bound.capabilities.sid)
            bound.verify(process_handle)
