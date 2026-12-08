import importlib.util
import json
import subprocess
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest
from test_network_evidence import POLICY_SID, RECEIPTS

from gaze_mouse.camera_network_policy_design import FilterRecord, PolicyLifetime
from gaze_mouse.network_evidence import ProbeProtocol
from gaze_mouse.windows_camera_policy import OwnershipPlan, WindowsCameraPolicy
from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess

SID = "S-1-15-2-123-456-789"
START = datetime(2026, 10, 16, 6, 0, tzinfo=UTC)
END = START + timedelta(seconds=2)


@pytest.fixture
def modules(monkeypatch):
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    result = []
    for name in ("loopback_evidence", "check_loopback_evidence"):
        spec = importlib.util.spec_from_file_location(name + "_test", scripts / f"{name}.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result.append(module)
    return result


def drop_document(**changes):
    event = ET.fromstring(
        "<item><header>"
        f"<packageSid>{SID}</packageSid><timeStamp>{(START + timedelta(seconds=1)).isoformat()}</timeStamp>"
        "<flags><item>FWPM_NET_EVENT_FLAG_IP_PROTOCOL_SET</item>"
        "<item>FWPM_NET_EVENT_FLAG_REMOTE_ADDR_SET</item>"
        "<item>FWPM_NET_EVENT_FLAG_REMOTE_PORT_SET</item>"
        "<item>FWPM_NET_EVENT_FLAG_PACKAGE_ID_SET</item></flags>"
        "<ipProtocol>6</ipProtocol><remotePort>51001</remotePort>"
        "<remoteAddrV4>127.0.0.1</remoteAddrV4></header>"
        "<type>FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_DROP</type>"
        "<classifyDrop><filterId>42</filterId>"
        "<msFwpDirection>MS_FWP_DIRECTION_OUT</msFwpDirection>"
        "<isLoopback>true</isLoopback></classifyDrop></item>"
    )
    for path, value in changes.items():
        event.find(path).text = value
    root = ET.Element("netEvents")
    root.append(event)
    return ET.tostring(root)


def test_only_matching_drop_counts_are_returned(modules):
    reader, _ = modules
    assert reader.summarize_drop(
        drop_document(), SID, "127.0.0.1", 51001, ProbeProtocol.TCP, START, END
    ) == {"status": "drop_observed", "matching_drops": 1}


@pytest.mark.parametrize(
    "path,value",
    [
        ("header/packageSid", "S-1-15-2-999"),
        ("header/ipProtocol", "17"),
        ("header/remotePort", "51002"),
        ("header/remoteAddrV4", "1.1.1.1"),
        ("header/timeStamp", (START - timedelta(microseconds=1)).isoformat()),
        ("header/timeStamp", (END + timedelta(microseconds=1)).isoformat()),
        ("header/timeStamp", "2026-10-16T06:00:01"),
        ("header/timeStamp", "invalid"),
        ("type", "FWPM_NET_EVENT_TYPE_CLASSIFY_ALLOW"),
        ("type", "FWPM_NET_EVENT_TYPE_CAPABILITY_DROP"),
        ("classifyDrop/msFwpDirection", "MS_FWP_DIRECTION_IN"),
        ("classifyDrop/isLoopback", "false"),
        ("classifyDrop/filterId", "0"),
        ("classifyDrop/filterId", str(2**64)),
        ("classifyDrop/filterId", "４２"),
    ],
)
def test_unrelated_or_ambiguous_events_never_prove_a_loopback_denial(modules, path, value):
    reader, _ = modules
    assert reader.summarize_drop(
        drop_document(**{path: value}), SID, "127.0.0.1", 51001, ProbeProtocol.TCP, START, END
    ) == {"status": "no_matching_drop", "matching_drops": 0}


def test_ipv6_udp_and_utf16_event_document(modules):
    reader, _ = modules
    document = ET.fromstring(drop_document(**{"header/ipProtocol": "17"}))
    address = document.find("item/header/remoteAddrV4")
    address.tag, address.text = "remoteAddrV6.byteArray16", "0:0:0:0:0:0:0:1"
    assert reader.summarize_drop(
        ET.tostring(document, encoding="utf-16"), SID, "::1", 51001, ProbeProtocol.UDP, START, END
    ) == {"status": "drop_observed", "matching_drops": 1}
    document.find("item/header/flags").clear()
    assert reader.summarize_drop(
        ET.tostring(document), SID, "::1", 51001, ProbeProtocol.UDP, START, END
    ) == {"status": "no_matching_drop", "matching_drops": 0}


@pytest.mark.parametrize("protocol", list(ProbeProtocol))
@pytest.mark.parametrize("ipv6", [False, True])
@pytest.mark.parametrize(
    "change",
    [
        None,
        "wrong_filter",
        "missing",
        "rebound",
        "reordered",
        "read_failed",
        "query_failed",
        "duplicated",
        "list_inventory",
    ],
)
def test_owned_loopback_reader_requires_same_live_inventory_and_exact_connect_drop(
    modules, monkeypatch, tmp_path, protocol, ipv6, change
):
    reader, _ = modules
    helper = tmp_path / "Owned Local Probe.exe"
    helper.write_bytes(b"fixture only, never executed")
    owner = WindowsCameraPolicy(
        OwnershipPlan(AppContainerPolicy(POLICY_SID), PolicyLifetime.NONPERSISTENT),
        SimpleNamespace(),
        api=SimpleNamespace(),
    )
    calls = []

    def inventory():
        calls.append("inventory")
        if len(calls) == 1:
            return RECEIPTS
        if change == "missing":
            return RECEIPTS[:-1]
        if change == "rebound":
            return (FilterRecord(999, RECEIPTS[0].specification), *RECEIPTS[1:])
        if change == "duplicated":
            return (*RECEIPTS, RECEIPTS[0])
        if change == "list_inventory":
            return list(RECEIPTS)
        if change == "read_failed":
            raise RuntimeError("native_readback_failed")
        return RECEIPTS[::-1] if change == "reordered" else RECEIPTS

    monkeypatch.setattr(owner, "read_owned_filters", inventory)
    monkeypatch.setattr(
        reader,
        "datetime",
        SimpleNamespace(now=lambda tz: END, fromisoformat=datetime.fromisoformat),
    )
    address = "::1" if ipv6 else "127.0.0.1"

    def query(command, **options):
        calls.append("query")
        assert command[1:] == [
            "wfp",
            "show",
            "netevents",
            "file=-",
            f"appid={helper.resolve()}",
            f"protocol={protocol.value}",
            f"remoteaddr={address}",
            "remoteport=51001",
            "timewindow=3",
        ]
        if change == "query_failed":
            raise OSError("private text")
        root = ET.fromstring(
            drop_document(
                **{
                    "header/packageSid": POLICY_SID,
                    "header/ipProtocol": str(protocol.value),
                    "classifyDrop/filterId": "999"
                    if change == "wrong_filter"
                    else ("101" if ipv6 else "100"),
                }
            )
        )
        if ipv6:
            remote = root.find("item/header/remoteAddrV4")
            remote.tag, remote.text = "remoteAddrV6.byteArray16", address
        return SimpleNamespace(returncode=0, stdout=ET.tostring(root))

    monkeypatch.setattr(reader.subprocess, "run", query)
    if change == "read_failed":
        with pytest.raises(RuntimeError, match="native_readback_failed"):
            reader.read_policy_drop(helper, owner, address, 51001, protocol, START, END)
    else:
        status = (
            "policy_changed"
            if change in ("missing", "rebound", "duplicated", "list_inventory")
            else "query_unavailable"
            if change == "query_failed"
            else "no_matching_drop"
            if change == "wrong_filter"
            else "drop_observed"
        )
        assert reader.read_policy_drop(helper, owner, address, 51001, protocol, START, END) == {
            "status": status,
            "matching_drops": int(status == "drop_observed"),
        }
    assert calls == ["inventory", "query", "inventory"]


@pytest.mark.parametrize(
    "document",
    [b"requires elevation", b"<broken>", b"x" * 1048577],
    ids=["elevation", "malformed", "oversized"],
)
def test_bad_documents_are_inconclusive(modules, document):
    reader, _ = modules
    assert reader.summarize_drop(
        document, SID, "127.0.0.1", 51001, ProbeProtocol.TCP, START, END
    ) == {"status": "invalid_document", "matching_drops": 0}


@pytest.mark.parametrize(
    "address,port,protocol,started,finished",
    [
        ("1.1.1.1", 51001, ProbeProtocol.TCP, START, END),
        ("127.0.0.2", 51001, ProbeProtocol.TCP, START, END),
        ("127.0.0.1", 0, ProbeProtocol.TCP, START, END),
        ("127.0.0.1", True, ProbeProtocol.TCP, START, END),
        ("127.0.0.1", 51001, 6, START, END),
        ("127.0.0.1", 51001, ProbeProtocol.TCP, START.replace(tzinfo=None), END),
        ("127.0.0.1", 51001, ProbeProtocol.TCP, END, START),
        ("127.0.0.1", 51001, ProbeProtocol.TCP, START, START + timedelta(seconds=11)),
    ],
)
def test_invalid_scope_never_queries_windows(
    modules, monkeypatch, address, port, protocol, started, finished
):
    reader, _ = modules
    monkeypatch.setattr(reader.subprocess, "run", lambda *a, **k: pytest.fail("No query"))
    with pytest.raises(ValueError, match="invalid_loopback_evidence_scope"):
        reader.read_drop(Path("unused.exe"), SID, address, port, protocol, started, finished)


@pytest.mark.parametrize("identifier", [True, 0, -1, 2**64, "100"])
def test_invalid_owned_filter_is_rejected_before_the_windows_query(
    modules, monkeypatch, identifier
):
    reader, _ = modules
    monkeypatch.setattr(reader.subprocess, "run", lambda *a, **k: pytest.fail("No query"))
    with pytest.raises(ValueError, match="invalid_loopback_evidence_scope"):
        reader.read_drop(
            Path("unused.exe"),
            SID,
            "127.0.0.1",
            51001,
            ProbeProtocol.TCP,
            START,
            END,
            filter_identifier=identifier,
        )


def test_owned_loopback_query_requires_live_policy_owner(modules, monkeypatch):
    reader, _ = modules
    monkeypatch.setattr(reader.subprocess, "run", lambda *a, **k: pytest.fail("No query"))
    with pytest.raises(ValueError, match="loopback_policy_probe_requires_live_owner"):
        reader.read_policy_drop(
            Path("unused.exe"), SimpleNamespace(), "127.0.0.1", 51001, ProbeProtocol.TCP, START, END
        )


@pytest.mark.parametrize("fault", [None, "denied", "timeout", "os_error", "stale"])
def test_reader_filters_unique_executable_destination_and_time_without_writes(
    modules, monkeypatch, tmp_path, fault
):
    reader, _ = modules
    helper = tmp_path / "Own Helper.exe"
    helper.write_bytes(b"mock")
    calls = []
    monkeypatch.setattr(
        reader,
        "datetime",
        SimpleNamespace(
            now=lambda tz: END + timedelta(minutes=2) if fault == "stale" else END,
            fromisoformat=datetime.fromisoformat,
        ),
    )

    def run(command, **options):
        calls.append((command, options))
        if fault == "timeout":
            raise subprocess.TimeoutExpired(command, 6)
        if fault == "os_error":
            raise OSError("must not be persisted")
        return SimpleNamespace(returncode=5 if fault == "denied" else 0, stdout=drop_document())

    monkeypatch.setattr(reader.subprocess, "run", run)
    result = reader.read_drop(helper, SID, "127.0.0.1", 51001, ProbeProtocol.TCP, START, END)
    assert result == {
        "status": "drop_observed"
        if fault is None
        else "stale_query"
        if fault == "stale"
        else "query_unavailable",
        "matching_drops": int(fault is None),
    }
    if fault == "stale":
        assert not calls
    else:
        assert calls == [
            (
                [
                    str(Path(reader.os.environ["SystemRoot"]) / "System32/netsh.exe"),
                    "wfp",
                    "show",
                    "netevents",
                    "file=-",
                    f"appid={helper.resolve()}",
                    "protocol=6",
                    "remoteaddr=127.0.0.1",
                    "remoteport=51001",
                    "timewindow=3",
                ],
                {
                    "check": False,
                    "capture_output": True,
                    "timeout": 6,
                    "creationflags": subprocess.CREATE_NO_WINDOW,
                },
            )
        ]


def observations():
    return [
        {"family": family, "transport": transport, "result": result, "native_status": None}
        for family, transport, result in [
            (4, "tcp", "timeout"),
            (6, "tcp", "timeout"),
            (4, "udp", "sent"),
            (6, "udp", "sent"),
        ]
    ]


@pytest.mark.parametrize("fault", ["count", "order", "secret", "status", "oversized", "duplicate"])
def test_observation_report_rejects_untrusted_or_excess_fields(modules, fault):
    _, trial = modules
    values = observations()
    if fault == "count":
        values.pop()
    if fault == "order":
        values.reverse()
    if fault == "secret":
        values[0]["face_features"] = "not allowed"
    if fault == "status":
        values[0].update(result="access_denied", native_status=10065)
    raw = json.dumps(values).encode()
    if fault == "oversized":
        raw = b"x" * 4097
    if fault == "duplicate":
        raw = raw.replace(b'"family": 4', b'"family": 4, "family": 4', 1)
    with pytest.raises(ValueError):
        trial.parse_observations(raw)


def test_timeout_or_udp_send_alone_is_not_denial_even_after_new_reader(modules):
    _, trial = modules
    for item in observations():
        assert not trial.denial_confirmed(item, {"status": "no_matching_drop", "matching_drops": 0})
        assert trial.denial_confirmed(item, {"status": "drop_observed", "matching_drops": 1})
        assert not trial.denial_confirmed(item, {"status": "drop_observed", "matching_drops": True})
    assert not trial.denial_confirmed(
        {**observations()[0], "result": "connected"},
        {"status": "drop_observed", "matching_drops": 1},
    )


@pytest.mark.parametrize("failure", [None, "no_drop", "run", "stop", "acl"])
def test_trial_stops_before_cleanup_and_preserves_uncertain_owners(
    modules, monkeypatch, tmp_path, failure
):
    _, trial = modules
    calls = []
    source = tmp_path / "scripts/LoopbackSocketProbe.cs"
    source.parent.mkdir()
    source.write_text("mock source")

    class Api:
        profile_created = False
        profile_removed = False
        last_child_stopped = True
        retained = False

        @contextmanager
        def profile(self, name, *, device):
            assert device is DeviceAccess.WEBCAM
            self.profile_created = True
            calls.append("profile_create")
            try:
                yield "sid"
            finally:
                self.profile_removed = not self.retained
                calls.append("profile_retain" if self.retained else "profile_remove")

        def sid_text(self, sid):
            return SID

        def run(self, helper, arguments, sid, **options):
            calls.append("run_and_stop")
            assert arguments == ["51001", "51002", "51003", "51004"]
            assert options["timeout_ms"] == 8000
            assert options["policy"].device is DeviceAccess.WEBCAM
            options["log_path"].write_bytes(json.dumps(observations()).encode())
            self.last_child_stopped = failure != "stop"
            if failure in ("run", "stop"):
                raise RuntimeError("mock child failure")
            return 0

        def retain_for_review(self):
            calls.append("retain")
            self.retained = True

    @contextmanager
    def listeners():
        yield [51001, 51002, 51003, 51004]

    def run(command, **options):
        if "/nologo" in command:
            helper = next(item[5:] for item in command if item.startswith("/out:"))
            Path(helper).write_bytes(b"mock helper")
            calls.append("compile")
        else:
            remove = "/remove:g" in command
            calls.append("remove_acl" if remove else "grant_acl")
            if remove and failure == "acl":
                raise subprocess.CalledProcessError(5, command)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(trial, "WindowsContainer", Api)
    monkeypatch.setattr(trial, "listeners", listeners)
    monkeypatch.setattr(trial.subprocess, "run", run)
    monkeypatch.setattr(trial, "profile_environment", lambda *a: (tmp_path, {}))
    monkeypatch.setattr(
        trial,
        "read_drop",
        lambda *a: {
            "status": "no_matching_drop" if failure == "no_drop" else "drop_observed",
            "matching_drops": 0 if failure == "no_drop" else 1,
        },
    )
    monkeypatch.setattr(
        trial,
        "WindowsResidueInspector",
        lambda *a: SimpleNamespace(
            inspect=lambda *a: {"status": "no_residue_observed"},
        ),
    )
    code, report_path = trial.run_trial(tmp_path)
    report = json.loads(report_path.read_text())
    assert code == int(failure is not None)
    assert report["passed"] is (failure is None)
    assert all(
        report[name] is False
        for name in (
            "camera_opened",
            "mediapipe_inference_requested",
            "real_input_sent",
            "jev_used",
            "firewall_changed",
            "global_windows_settings_changed",
            "network_privacy_verified",
            "public_address_contacted",
        )
    )
    assert calls[:3] == ["compile", "profile_create", "grant_acl"]
    assert calls[3] == "run_and_stop"
    if failure == "stop":
        assert calls[4:] == ["retain", "profile_retain"]
    elif failure == "acl":
        assert calls[4:] == ["remove_acl", "retain", "profile_retain"]
    else:
        assert calls[4:] == ["remove_acl", "profile_remove"]
    assert report["cleanup_owner_retained"] is (failure in ("stop", "acl"))


def test_cli_requires_explicit_authority_before_preparation(modules, monkeypatch):
    _, trial = modules
    monkeypatch.setattr(trial, "run_trial", lambda *a: pytest.fail("No trial"))
    monkeypatch.setattr(
        trial.argparse.ArgumentParser,
        "parse_args",
        lambda *a: SimpleNamespace(
            allow_temporary_profile=False,
            read_existing_wfp_events=False,
        ),
    )
    with pytest.raises(SystemExit, match="2"):
        trial.main()


def test_cli_without_administrator_rights_never_prepares_a_profile(modules, monkeypatch):
    _, trial = modules
    monkeypatch.setattr(trial, "run_trial", lambda *a: pytest.fail("No trial"))
    monkeypatch.setattr(
        trial.argparse.ArgumentParser,
        "parse_args",
        lambda *a: SimpleNamespace(allow_temporary_profile=True, read_existing_wfp_events=True),
    )
    monkeypatch.setattr(
        trial.ctypes,
        "windll",
        SimpleNamespace(shell32=SimpleNamespace(IsUserAnAdmin=lambda: 0)),
    )
    with pytest.raises(SystemExit, match="2"):
        trial.main()
