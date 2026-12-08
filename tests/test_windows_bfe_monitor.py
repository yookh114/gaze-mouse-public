"""SCM/subscription doubles only: no service, WFP, process, camera or network calls."""

import ctypes as c
import gc
import weakref
from types import SimpleNamespace

import pytest

from gaze_mouse.windows_bfe_monitor import BfeMonitorError, ServiceStatus, WindowsBfeMonitor


class Function:
    def __init__(self, implementation):
        self.implementation = implementation

    def __call__(self, *args):
        return self.implementation(*args)


@pytest.fixture
def model(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("No native DLL in BFE models")

    monkeypatch.setattr(c, "WinDLL", forbidden, raising=False)
    monkeypatch.setattr(c, "get_last_error", lambda: 5, raising=False)
    calls, faults = [], {}
    state = SimpleNamespace(callback=None, information=None, monitor=None)

    def scm(machine, database, access):
        assert machine is database is None and access == 1
        calls.append("open_scm_query_only")
        return None if faults.get("scm") else 101

    def service(manager, name, access):
        assert manager == 101 and name == "BFE" and access == 4
        calls.append("open_bfe_query_only")
        return None if faults.get("service") else 102

    def subscribe(handle, event, callback, context, registration):
        assert handle == 102 and event == 2 and context is None
        calls.append("subscribe")
        if faults.get("subscribe"):
            return 5
        state.callback = callback
        if not faults.get("missing_registration"):
            registration._obj.value = 103
        if not faults.get("skip_initial_notification"):
            callback(8, None)
        return 0

    def query(handle, kind, output, size, returned):
        assert handle == 102 and kind == 0 and size == c.sizeof(ServiceStatus)
        calls.append("query_running")
        info = output._obj
        info.service_type = faults.get("service_type", 0x20)
        info.state = faults.get("state", 4)
        info.process_id = faults.get("pid", 456)
        returned._obj.value = faults.get("size", c.sizeof(ServiceStatus))
        if faults.get("notification_during_query"):
            state.callback(4, None)
        state.information = info
        return not faults.get("query")

    def unsubscribe(registration):
        assert registration.value == 103 and state.monitor._callback is state.callback
        calls.append("unsubscribe_and_drain")
        if faults.get("unsubscribe"):
            raise OSError("unsubscribe_unconfirmed")
        if faults.get("notification_during_close"):
            state.callback(1, None)
        state.callback = None

    def close(handle):
        assert handle in (101, 102) and state.callback is None
        calls.append(("close", handle))
        return not faults.get(f"close_{handle}")

    api = SimpleNamespace(
        OpenSCManagerW=Function(scm),
        OpenServiceW=Function(service),
        QueryServiceStatusEx=Function(query),
        CloseServiceHandle=Function(close),
    )
    notifications = SimpleNamespace(
        SubscribeServiceChangeNotifications=Function(subscribe),
        UnsubscribeServiceChangeNotifications=Function(unsubscribe),
    )
    monitor = WindowsBfeMonitor(api=api, notifications=notifications)
    state.monitor = monitor
    yield SimpleNamespace(
        monitor=monitor,
        calls=calls,
        faults=faults,
        state=state,
        api=api,
        notifications=notifications,
    )
    faults.clear()
    if monitor._unknown_registration:
        # Model-only teardown: there is no actual native registration to retain.
        state.callback = None
        monitor._unknown_registration = False
    monitor.close()


def test_subscription_precedes_query_and_close_drains_before_releasing_handles(model):
    model.monitor.start()
    model.monitor.check()
    model.monitor.check()
    assert model.calls == [
        "open_scm_query_only",
        "open_bfe_query_only",
        "subscribe",
        "query_running",
    ]
    model.monitor.close()
    assert model.calls[-3:] == ["unsubscribe_and_drain", ("close", 102), ("close", 101)]
    assert model.monitor.closed
    with pytest.raises(BfeMonitorError, match="invalidated"):
        model.monitor.check()
    with pytest.raises(BfeMonitorError, match="not_reusable"):
        model.monitor.start()


@pytest.mark.parametrize("notification", [0, 1, 2, 4, 8, 0x10, 0x20, 0x40, 0x200, 0xFFFFFFFF])
def test_any_armed_notification_invalidates_session_without_native_work_in_callback(
    model, notification
):
    model.monitor.start()
    before = list(model.calls)
    model.state.callback(notification, None)
    model.state.callback(8, None)  # A later RUNNING indication cannot clear observed loss.
    with pytest.raises(BfeMonitorError, match="invalidated"):
        model.monitor.check()
    assert model.calls == before


@pytest.mark.parametrize("fault", ["scm", "service", "subscribe", "query"])
def test_partial_start_is_owned_until_explicit_close_and_never_restarts(model, fault):
    model.faults[fault] = True
    with pytest.raises(BfeMonitorError):
        model.monitor.start()
    with pytest.raises(BfeMonitorError, match="invalidated"):
        model.monitor.check()
    with pytest.raises(BfeMonitorError, match="not_reusable"):
        model.monitor.start()
    model.monitor.close()
    assert model.monitor.closed


@pytest.mark.parametrize(
    "fault,value",
    [
        ("state", 1),
        ("state", 2),
        ("state", 3),
        ("state", 7),
        ("service_type", 1),
        ("pid", 0),
        ("size", 0),
        ("notification_during_query", True),
    ],
)
def test_nonrunning_invalid_or_racing_initial_snapshot_cannot_arm(model, fault, value):
    model.faults[fault] = value
    with pytest.raises(BfeMonitorError, match="running_state_unconfirmed"):
        model.monitor.start()
    model.monitor.close()
    assert model.monitor.closed


def test_initial_notification_before_snapshot_is_not_armed_session_loss(model):
    model.monitor.start()
    model.monitor.check()
    assert model.calls.count("query_running") == 1


def test_deferred_initial_notification_is_acknowledged_before_arming(model):
    model.faults["skip_initial_notification"] = True

    def receive(timeout):
        assert timeout == 1
        assert "query_running" not in model.calls
        model.state.callback(8, None)
        return True

    model.monitor._notification_seen = SimpleNamespace(wait=receive, set=lambda: None)
    model.monitor.start()
    model.monitor.check()
    model.state.callback(8, None)
    with pytest.raises(BfeMonitorError, match="invalidated"):
        model.monitor.check()


def test_missing_initial_notification_never_arms_or_queries_the_service(model):
    model.faults["skip_initial_notification"] = True
    with pytest.raises(BfeMonitorError, match="initial_notification_unconfirmed"):
        model.monitor.start()
    assert "query_running" not in model.calls
    model.monitor.close()
    assert model.monitor.closed


@pytest.mark.parametrize("fault", ["unsubscribe", "close_102", "close_101"])
def test_close_failure_retains_remaining_native_owners_for_explicit_retry(model, fault):
    model.monitor.start()
    model.faults[fault] = True
    with pytest.raises((OSError, BfeMonitorError)):
        model.monitor.close()
    assert not model.monitor.closed
    if fault == "unsubscribe":
        assert model.monitor._callback is model.state.callback
        assert model.monitor._registration.value == 103
        assert ("close", 102) not in model.calls
    else:
        assert model.monitor._callback is None and not model.monitor._registration.value
    model.faults.clear()
    model.monitor.close()
    assert model.monitor.closed and model.calls[-1] == ("close", 101)


def test_success_without_registration_cannot_release_callback_or_service_handles(model):
    model.faults["missing_registration"] = True
    with pytest.raises(BfeMonitorError, match="registration_unconfirmed"):
        model.monitor.start()
    with pytest.raises(BfeMonitorError, match="registration_cleanup_unconfirmed"):
        model.monitor.close()
    assert not model.monitor.closed and model.monitor._callback is model.state.callback
    assert ("close", 102) not in model.calls


def test_notifications_during_unsubscribe_are_drained_before_callback_release(model):
    model.monitor.start()
    model.faults["notification_during_close"] = True
    model.monitor.close()
    assert model.monitor._callback is None and model.monitor.closed


def test_binding_rejects_half_injected_api_and_uses_fixed_width_status_layout(model):
    with pytest.raises(ValueError, match="both_test_bindings"):
        WindowsBfeMonitor(api=model.api)
    assert c.sizeof(ServiceStatus) == 36
    assert ServiceStatus.process_id.offset == 28
    assert model.api.OpenServiceW.argtypes[-1] is c.c_uint32
    assert model.notifications.UnsubscribeServiceChangeNotifications.restype is None


def test_native_callback_lease_survives_lost_caller_reference_until_unsubscribe(model):
    monitor = WindowsBfeMonitor(api=model.api, notifications=model.notifications)
    model.state.monitor = weakref.proxy(monitor)
    monitor.start()
    owner = weakref.ref(monitor)
    model.state.callback = None  # Native code would retain only the raw callback address.
    del monitor
    gc.collect()
    assert owner() is not None
    retained = owner()
    model.state.callback = retained._callback
    retained.close()
    del retained
    gc.collect()
    assert owner() is None
