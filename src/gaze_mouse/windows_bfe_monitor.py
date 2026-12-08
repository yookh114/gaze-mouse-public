"""Read-only BFE service notification lease, not protection-gap or recovery proof.

Callbacks only advance a generation and signal readiness. They never wait,
call SCM/WFP, or release resources. Close this object even after a failed start.
"""

import ctypes as c
import sys
import threading

_CALLBACK_OWNERS = set()


class BfeMonitorError(RuntimeError):
    def __init__(self, reason: str, native_status: int | None = None):
        self.native_status = native_status
        super().__init__(reason)


class ServiceStatus(c.Structure):
    _fields_ = [
        (name, c.c_uint32)
        for name in (
            "service_type",
            "state",
            "controls",
            "win32_exit",
            "service_exit",
            "checkpoint",
            "wait_hint",
            "process_id",
            "flags",
        )
    ]


class WindowsBfeMonitor:
    """One fixed BFE query/subscription; no control/configuration or WFP APIs.

    Notifications are asynchronous: this detects observed loss, not a guarantee
    that no protection gap occurred before the owner could stop its worker.
    """

    def __init__(self, *, api=None, notifications=None):
        if (api is None) != (notifications is None):
            raise ValueError("bfe_monitor_requires_both_test_bindings")
        if api is None:
            if sys.platform != "win32":
                raise OSError("BFE service monitoring requires Windows")
            api = c.WinDLL("advapi32", use_last_error=True)
            notifications = c.WinDLL("sechost", use_last_error=True)
        self._api, self._notifications = api, notifications
        callback_type = getattr(c, "WINFUNCTYPE", c.CFUNCTYPE)(None, c.c_uint32, c.c_void_p)
        for name, result, arguments in (
            ("OpenSCManagerW", c.c_void_p, [c.c_wchar_p, c.c_wchar_p, c.c_uint32]),
            ("OpenServiceW", c.c_void_p, [c.c_void_p, c.c_wchar_p, c.c_uint32]),
            ("CloseServiceHandle", c.c_int32, [c.c_void_p]),
            (
                "QueryServiceStatusEx",
                c.c_int32,
                [
                    c.c_void_p,
                    c.c_int32,
                    c.c_void_p,
                    c.c_uint32,
                    c.POINTER(c.c_uint32),
                ],
            ),
        ):
            function = getattr(api, name)
            function.restype, function.argtypes = result, arguments
        notifications.SubscribeServiceChangeNotifications.restype = c.c_uint32
        notifications.SubscribeServiceChangeNotifications.argtypes = [
            c.c_void_p,
            c.c_int32,
            callback_type,
            c.c_void_p,
            c.POINTER(c.c_void_p),
        ]
        notifications.UnsubscribeServiceChangeNotifications.restype = None
        notifications.UnsubscribeServiceChangeNotifications.argtypes = [c.c_void_p]
        self._scm = self._service = None
        self._registration = c.c_void_p()
        self._unknown_registration = False
        self._callback = callback_type(self._changed)
        self._generation = 0
        self._notification_seen = threading.Event()
        self._baseline = None
        self._used = self._started = self._closed = False

    def _changed(self, notification, context):
        # Even RUNNING/zero/unknown notifications invalidate an armed lease:
        # they must not hide an intervening stop/restart or an unknown change.
        self._generation += 1
        self._notification_seen.set()

    def start(self) -> None:
        if self._used or self._closed:
            raise BfeMonitorError("bfe_monitor_not_reusable")
        self._used = True
        self._scm = self._api.OpenSCManagerW(None, None, 1)  # SC_MANAGER_CONNECT.
        if not self._scm:
            raise BfeMonitorError("bfe_monitor_scm_open_failed", c.get_last_error())
        self._service = self._api.OpenServiceW(self._scm, "BFE", 4)  # SERVICE_QUERY_STATUS.
        if not self._service:
            raise BfeMonitorError("bfe_monitor_service_open_failed", c.get_last_error())
        # Native code retains only a function pointer, not a Python reference.
        # Keep the callback/runtime alive even if a failed caller loses its lease.
        _CALLBACK_OWNERS.add(self)
        status = self._notifications.SubscribeServiceChangeNotifications(
            self._service, 2, self._callback, None, c.byref(self._registration)
        )
        if status:
            raise BfeMonitorError("bfe_monitor_subscribe_failed", status)
        if not self._registration.value:
            # Success without a cancellation token is not safe to release.
            self._unknown_registration = True
            raise BfeMonitorError("bfe_monitor_registration_unconfirmed")
        # This supported-runtime handshake is before any camera policy/worker
        # execution. A deferred initial RUNNING notification is not active-session
        # loss; do not arm until it arrives and a fresh snapshot is stable.
        if not self._notification_seen.wait(1):
            raise BfeMonitorError("bfe_monitor_initial_notification_unconfirmed")
        generation = self._generation
        info, returned = ServiceStatus(), c.c_uint32()
        if not self._api.QueryServiceStatusEx(
            self._service, 0, c.byref(info), c.sizeof(info), c.byref(returned)
        ):
            raise BfeMonitorError("bfe_monitor_query_failed", c.get_last_error())
        if (
            returned.value != c.sizeof(info)
            or info.state != 4  # SERVICE_RUNNING.
            or info.service_type not in (0x10, 0x20)  # Win32 own/shared process, never a driver.
            or not info.process_id
            or self._generation != generation
        ):
            raise BfeMonitorError("bfe_monitor_running_state_unconfirmed")
        self._baseline, self._started = generation, True
        self.check()

    def check(self) -> None:
        if (
            not self._started
            or self._closed
            or not self._registration.value
            or self._generation != self._baseline
        ):
            raise BfeMonitorError("bfe_monitor_session_invalidated")

    @property
    def closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        if self._closed:
            return
        if self._unknown_registration:
            raise BfeMonitorError("bfe_monitor_registration_cleanup_unconfirmed")
        if self._registration.value:
            # Native unsubscribe drains callbacks. Never call it in _changed.
            self._notifications.UnsubscribeServiceChangeNotifications(self._registration)
            self._registration.value = None
        self._callback = None
        _CALLBACK_OWNERS.discard(self)
        for attribute in ("_service", "_scm"):
            handle = getattr(self, attribute)
            if handle:
                if not self._api.CloseServiceHandle(handle):
                    raise BfeMonitorError("bfe_monitor_handle_close_failed", c.get_last_error())
                setattr(self, attribute, None)
        self._closed = True
