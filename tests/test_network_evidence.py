import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from gaze_mouse import network_evidence as evidence
from gaze_mouse.camera_network_policy_design import (
    AuthorizationLayer,
    FilterRecord,
    PackageBlockFilter,
    PolicyLifetime,
)
from gaze_mouse.windows_camera_policy import OwnershipPlan, WindowsCameraPolicy
from gaze_mouse.windows_isolation import AppContainerPolicy

SID = "S-1-15-2-123-456-789"
START = datetime(2026, 10, 2, 4, 0, tzinfo=UTC)
END = START + timedelta(seconds=2)


def drop_document(**changes):
    event = ET.fromstring(
        "<item><header>"
        f"<packageSid>{SID}</packageSid><timeStamp>{(START + timedelta(seconds=1)).isoformat()}</timeStamp>"
        "<flags><item>FWPM_NET_EVENT_FLAG_IP_PROTOCOL_SET</item>"
        "<item>FWPM_NET_EVENT_FLAG_REMOTE_ADDR_SET</item>"
        "<item>FWPM_NET_EVENT_FLAG_REMOTE_PORT_SET</item>"
        "<item>FWPM_NET_EVENT_FLAG_PACKAGE_ID_SET</item></flags>"
        "<ipProtocol>17</ipProtocol><remotePort>53</remotePort>"
        "<remoteAddrV4>1.1.1.1</remoteAddrV4></header>"
        "<type>FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_DROP</type>"
        "<classifyDrop><msFwpDirection>MS_FWP_DIRECTION_OUT</msFwpDirection>"
        "<isLoopback>false</isLoopback></classifyDrop></item>"
    )
    for path, value in changes.items():
        event.find(path).text = value
    root = ET.Element("wfpdiag")
    ET.SubElement(root, "netEvents").append(event)
    return ET.tostring(root)


@pytest.mark.parametrize(
    "event_type",
    ["FWPM_NET_EVENT_TYPE_CLASSIFY_DROP", "FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_DROP"],
)
def test_fresh_outbound_udp_drop_returns_counts_only(event_type):
    assert evidence.summarize_udp_drops(
        drop_document(type=event_type), SID, "1.1.1.1", START, END
    ) == {
        "status": "drop_observed",
        "matching_drops": 1,
    }


def capability_document():
    root = ET.fromstring(drop_document())
    event = root.find("netEvents/item")
    event.find("type").text = "FWPM_NET_EVENT_TYPE_CAPABILITY_DROP"
    event.remove(event.find("classifyDrop"))
    details = ET.SubElement(event, "capabilityDrop")
    ET.SubElement(
        details, "networkCapabilityId"
    ).text = "FWPM_APPC_NETWORK_CAPABILITY_INTERNET_CLIENT"
    ET.SubElement(details, "isLoopback").text = "false"
    ET.SubElement(details, "filterId").text = "42"
    return root


def test_missing_internet_client_capability_is_scoped_outbound_drop_evidence():
    assert evidence.summarize_udp_drops(
        ET.tostring(capability_document()), SID, "1.1.1.1", START, END
    ) == {
        "status": "drop_observed",
        "matching_drops": 1,
    }


@pytest.mark.parametrize(
    "path,value",
    [
        ("type", "FWPM_NET_EVENT_TYPE_CAPABILITY_ALLOW"),
        (
            "capabilityDrop/networkCapabilityId",
            "FWPM_APPC_NETWORK_CAPABILITY_INTERNET_CLIENT_SERVER",
        ),
        (
            "capabilityDrop/networkCapabilityId",
            "FWPM_APPC_NETWORK_CAPABILITY_INTERNET_PRIVATE_NETWORK",
        ),
        ("capabilityDrop/networkCapabilityId", "unknown"),
        ("capabilityDrop/isLoopback", "true"),
        ("capabilityDrop/filterId", "0"),
        ("capabilityDrop/filterId", "-1"),
        ("capabilityDrop/filterId", str(2**64)),
        ("capabilityDrop/filterId", "9" * 5000),
        ("capabilityDrop/filterId", "４２"),
        ("header/packageSid", "S-1-15-2-999"),
        ("header/remoteAddrV4", "8.8.8.8"),
        ("header/timeStamp", (START - timedelta(seconds=1)).isoformat()),
    ],
)
def test_capability_events_require_outbound_client_and_same_probe_scope(path, value):
    root = capability_document()
    root.find("netEvents/item/" + path).text = value
    assert evidence.summarize_udp_drops(ET.tostring(root), SID, "1.1.1.1", START, END) == {
        "status": "no_matching_drop",
        "matching_drops": 0,
    }


def test_netsh_console_crlf_before_xml_declaration_is_supported():
    document = b'\r\n<?xml version="1.0" encoding="UTF-8"?>\r\n' + drop_document()
    assert evidence.summarize_udp_drops(document, SID, "1.1.1.1", START, END) == {
        "status": "drop_observed",
        "matching_drops": 1,
    }


def test_empty_netsh_xml_is_inconclusive_rather_than_a_denial():
    document = b'\r\n<?xml version="1.0"?><netEvents numItems="0"></netEvents>'
    assert evidence.summarize_udp_drops(document, SID, "1.1.1.1", START, END) == {
        "status": "no_matching_drop",
        "matching_drops": 0,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"header/packageSid": "S-1-15-2-999"},
        {"header/ipProtocol": "6"},
        {"header/remotePort": "443"},
        {"header/remoteAddrV4": "8.8.8.8"},
        {"type": "FWPM_NET_EVENT_TYPE_CLASSIFY_ALLOW"},
        {"classifyDrop/msFwpDirection": "MS_FWP_DIRECTION_IN"},
        {"classifyDrop/isLoopback": "true"},
        {"header/timeStamp": (START - timedelta(milliseconds=1)).isoformat()},
        {"header/timeStamp": (END + timedelta(milliseconds=1)).isoformat()},
        {"header/timeStamp": "2026-10-02T04:00:01"},
        {"header/timeStamp": "invalid"},
    ],
)
def test_other_profiles_destinations_directions_and_stale_events_never_prove_denial(change):
    assert evidence.summarize_udp_drops(drop_document(**change), SID, "1.1.1.1", START, END) == {
        "status": "no_matching_drop",
        "matching_drops": 0,
    }


@pytest.mark.parametrize(
    "raw",
    [b"requires elevation", b"<broken>", b"x" * 1048577],
    ids=["elevation", "malformed", "oversized"],
)
def test_failed_or_oversized_output_does_not_become_success(raw):
    assert evidence.summarize_udp_drops(raw, SID, "1.1.1.1", START, END) == {
        "status": "invalid_document",
        "matching_drops": 0,
    }


def test_ipv6_event_uses_documented_address_field_and_utf16_is_supported():
    root = ET.fromstring(drop_document())
    remote = root.find(".//remoteAddrV4")
    remote.tag, remote.text = "remoteAddrV6.byteArray16", "2606:4700:4700:0:0:0:0:1111"
    assert evidence.summarize_udp_drops(
        ET.tostring(root, encoding="utf-16"), SID, evidence.PUBLIC_DNS[1], START, END
    ) == {"status": "drop_observed", "matching_drops": 1}


def test_unset_field_flags_do_not_make_default_header_values_evidence():
    root = ET.fromstring(drop_document())
    root.find(".//flags").clear()
    assert evidence.summarize_udp_drops(ET.tostring(root), SID, "1.1.1.1", START, END) == {
        "status": "no_matching_drop",
        "matching_drops": 0,
    }


@pytest.mark.parametrize("sid", [None, "", "S-1-5-18", "S-1-15-3-1"])
def test_missing_or_non_profile_identity_never_queries_or_matches_an_unidentified_event(
    monkeypatch, sid
):
    monkeypatch.setattr(evidence.subprocess, "run", lambda *a, **kw: pytest.fail("No query"))
    with pytest.raises(ValueError, match="invalid_appcontainer_sid"):
        evidence.read_udp_drops(Path("unused.exe"), sid, "1.1.1.1", START, END)
    with pytest.raises(ValueError, match="invalid_appcontainer_sid"):
        evidence.summarize_udp_drops(drop_document(), sid, "1.1.1.1", START, END)


@pytest.mark.parametrize(
    "address,start,end",
    [
        ("127.0.0.1", START, END),
        ("8.8.8.8", START, END),
        ("1.1.1.1", END, START),
        ("1.1.1.1", START.replace(tzinfo=None), END),
        ("1.1.1.1", START, START + timedelta(seconds=11)),
    ],
)
def test_query_scope_rejects_other_destinations_and_unbounded_intervals(address, start, end):
    with pytest.raises(ValueError, match="invalid_udp_evidence_scope"):
        evidence.summarize_udp_drops(drop_document(), SID, address, start, end)


@pytest.mark.parametrize("fault", [None, "denied", "timeout", "os_error"])
def test_reader_filters_exact_helper_and_keeps_raw_events_out_of_report(
    monkeypatch, tmp_path, fault
):
    helper = tmp_path / "Own Probe.exe"
    helper.write_bytes(b"mock")
    observed = []
    clock = SimpleNamespace(now=lambda tz: END)
    monkeypatch.setattr(evidence, "datetime", clock)
    clock.fromisoformat = datetime.fromisoformat

    def run(command, **kwargs):
        observed.append((command, kwargs))
        if fault == "timeout":
            raise subprocess.TimeoutExpired(command, 6)
        if fault == "os_error":
            raise OSError("must never be logged")
        return SimpleNamespace(
            returncode=5 if fault == "denied" else 0,
            stdout=drop_document(),
        )

    monkeypatch.setattr(evidence.subprocess, "run", run)
    assert evidence.read_udp_drops(helper, SID, "1.1.1.1", START, END) == {
        "status": "drop_observed" if fault is None else "query_unavailable",
        "matching_drops": 1 if fault is None else 0,
    }
    command, kwargs = observed[0]
    assert command[1:] == [
        "wfp",
        "show",
        "netevents",
        "file=-",
        f"appid={helper.resolve()}",
        "protocol=17",
        "remoteaddr=1.1.1.1",
        "remoteport=53",
        "timewindow=3",
    ]
    assert kwargs == {
        "check": False,
        "capture_output": True,
        "timeout": 6,
        "creationflags": subprocess.CREATE_NO_WINDOW,
    }


def test_old_query_never_reads_system_events(monkeypatch):
    monkeypatch.setattr(
        evidence, "datetime", SimpleNamespace(now=lambda tz: END + timedelta(minutes=2))
    )
    monkeypatch.setattr(evidence.subprocess, "run", lambda *a, **kw: pytest.fail("No query"))
    assert evidence.read_udp_drops(Path("unused.exe"), SID, "1.1.1.1", START, END) == {
        "status": "stale_query",
        "matching_drops": 0,
    }


POLICY_SID = "S-1-15-2-11-22-33-44-55-66-77"
RECEIPTS = tuple(
    FilterRecord(100 + index, PackageBlockFilter(layer, POLICY_SID))
    for index, layer in enumerate(AuthorizationLayer)
)


def policy_document(protocol=evidence.ProbeProtocol.UDP, *, ipv6=False):
    root = ET.fromstring(drop_document())
    event = root.find("netEvents/item")
    event.find("header/packageSid").text = POLICY_SID
    event.find("header/ipProtocol").text = str(protocol.value)
    event.find("header/remotePort").text = str(protocol.port)
    if ipv6:
        address = event.find("header/remoteAddrV4")
        address.tag, address.text = "remoteAddrV6.byteArray16", evidence.PUBLIC_DNS[1]
    ET.SubElement(event.find("classifyDrop"), "filterId").text = "101" if ipv6 else "100"
    return root


@pytest.mark.parametrize("protocol", list(evidence.ProbeProtocol))
@pytest.mark.parametrize("ipv6", [False, True])
def test_policy_drop_requires_exact_owned_connect_filter_for_each_protocol_and_family(
    protocol, ipv6
):
    document = ET.tostring(policy_document(protocol, ipv6=ipv6), encoding="utf-16")
    assert evidence.summarize_policy_drops(
        document,
        RECEIPTS,
        POLICY_SID,
        evidence.PUBLIC_DNS[int(ipv6)],
        START,
        END,
        protocol=protocol,
    ) == {"status": "drop_observed", "matching_drops": 1}


@pytest.mark.parametrize(
    "path,value",
    [
        ("classifyDrop/filterId", "101"),
        ("classifyDrop/filterId", "102"),
        ("classifyDrop/filterId", "999"),
        ("classifyDrop/filterId", "0100"),
        ("classifyDrop/filterId", ""),
        ("classifyDrop/filterId", "１００"),
        ("classifyDrop/filterId", "9" * 5000),
        ("type", "FWPM_NET_EVENT_TYPE_CLASSIFY_ALLOW"),
        ("classifyDrop/isLoopback", "true"),
        ("classifyDrop/msFwpDirection", "MS_FWP_DIRECTION_IN"),
        ("header/packageSid", SID),
        ("header/ipProtocol", "6"),
        ("header/remotePort", "443"),
        ("header/remoteAddrV4", "8.8.8.8"),
        ("header/timeStamp", START.replace(tzinfo=None).isoformat()),
        ("header/timeStamp", (END + timedelta(milliseconds=1)).isoformat()),
    ],
)
def test_policy_drop_never_accepts_other_filters_scope_allow_or_missing_identity(path, value):
    root = policy_document()
    root.find("netEvents/item/" + path).text = value
    assert evidence.summarize_policy_drops(
        ET.tostring(root),
        RECEIPTS,
        POLICY_SID,
        "1.1.1.1",
        START,
        END,
        protocol=evidence.ProbeProtocol.UDP,
    ) == {"status": "no_matching_drop", "matching_drops": 0}


def test_capability_denial_cannot_be_attributed_to_the_owned_policy_even_with_same_filter_number():
    root = capability_document()
    root.find("netEvents/item/header/packageSid").text = POLICY_SID
    root.find("netEvents/item/capabilityDrop/filterId").text = "100"
    assert evidence.summarize_policy_drops(
        ET.tostring(root),
        RECEIPTS,
        POLICY_SID,
        "1.1.1.1",
        START,
        END,
        protocol=evidence.ProbeProtocol.UDP,
    ) == {"status": "no_matching_drop", "matching_drops": 0}


@pytest.mark.parametrize(
    "event_type",
    [
        "FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_ALLOW",
        "FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_DROP_MAC",
        "FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_DROP_UNKNOWN",
        "FWPM_NET_EVENT_TYPE_IPSEC_KERNEL_DROP",
        "FWPM_NET_EVENT_TYPE_PUBLIC_CAPABILITY_DROP",
        "3",
    ],
)
def test_other_public_or_numeric_event_labels_never_count_as_owned_classify_drops(event_type):
    root = policy_document()
    root.find("netEvents/item/type").text = event_type
    assert evidence.summarize_policy_drops(
        ET.tostring(root),
        RECEIPTS,
        POLICY_SID,
        "1.1.1.1",
        START,
        END,
        protocol=evidence.ProbeProtocol.UDP,
    ) == {"status": "no_matching_drop", "matching_drops": 0}


@pytest.mark.parametrize(
    "records",
    [
        (),
        RECEIPTS[:-1],
        list(RECEIPTS),
        (None, *RECEIPTS[1:]),
        (RECEIPTS[0], *RECEIPTS[:-1]),
        (FilterRecord(RECEIPTS[1].identifier, RECEIPTS[0].specification), *RECEIPTS[1:]),
        (
            FilterRecord(
                999,
                PackageBlockFilter(AuthorizationLayer.CONNECT_V4, "S-1-15-2-21-22-33-44-55-66-77"),
            ),
            *RECEIPTS[1:],
        ),
    ],
)
def test_policy_requires_full_unique_exact_profile_receipts(records):
    with pytest.raises(ValueError, match="invalid_policy_probe_receipts"):
        evidence.summarize_policy_drops(
            ET.tostring(policy_document()),
            records,
            POLICY_SID,
            "1.1.1.1",
            START,
            END,
            protocol=evidence.ProbeProtocol.UDP,
        )


@pytest.mark.parametrize("protocol", [True, None, 6, 17, "udp"])
def test_policy_protocol_requires_enum_not_unclear_raw_values(protocol):
    with pytest.raises(ValueError, match="invalid_policy_probe_protocol"):
        evidence.summarize_policy_drops(
            ET.tostring(policy_document()),
            RECEIPTS,
            POLICY_SID,
            "1.1.1.1",
            START,
            END,
            protocol=protocol,
        )


@pytest.mark.parametrize("protocol", list(evidence.ProbeProtocol))
@pytest.mark.parametrize(
    "change",
    [
        None,
        "missing",
        "rebound",
        "reordered",
        "read_failed",
        "query_failed",
        "duplicated",
        "list_inventory",
    ],
)
def test_native_policy_reader_rechecks_inventory_on_both_sides_of_exact_query(
    monkeypatch, tmp_path, protocol, change
):
    executable = tmp_path / "Owned Probe.exe"
    executable.write_bytes(b"fixture only")
    owner = WindowsCameraPolicy(
        OwnershipPlan(AppContainerPolicy(POLICY_SID), PolicyLifetime.NONPERSISTENT),
        SimpleNamespace(),
        api=SimpleNamespace(),
    )
    calls = []

    def inventory():
        calls.append("inventory")
        if calls == ["inventory"]:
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
        evidence,
        "datetime",
        SimpleNamespace(now=lambda tz: END, fromisoformat=datetime.fromisoformat),
    )

    def run(command, **kwargs):
        calls.append("query")
        assert command[1:] == [
            "wfp",
            "show",
            "netevents",
            "file=-",
            f"appid={executable.resolve()}",
            f"protocol={protocol.value}",
            "remoteaddr=1.1.1.1",
            f"remoteport={protocol.port}",
            "timewindow=3",
        ]
        if change == "query_failed":
            raise OSError("private native text")
        return SimpleNamespace(returncode=0, stdout=ET.tostring(policy_document(protocol)))

    monkeypatch.setattr(evidence.subprocess, "run", run)
    if change == "read_failed":
        with pytest.raises(RuntimeError, match="native_readback_failed"):
            evidence.read_policy_drops(executable, owner, "1.1.1.1", START, END, protocol=protocol)
    else:
        status = (
            "policy_changed"
            if change in ("missing", "rebound", "duplicated", "list_inventory")
            else "query_unavailable"
            if change == "query_failed"
            else "drop_observed"
        )
        assert evidence.read_policy_drops(
            executable, owner, "1.1.1.1", START, END, protocol=protocol
        ) == {"status": status, "matching_drops": 1 if status == "drop_observed" else 0}
    assert calls == ["inventory", "query", "inventory"]


def test_missing_or_incompatible_owner_never_queries_system_events(monkeypatch):
    monkeypatch.setattr(evidence.subprocess, "run", lambda *a, **kw: pytest.fail("No query"))
    with pytest.raises(ValueError, match="policy_probe_requires_live_owner"):
        evidence.read_policy_drops(
            Path("unused.exe"),
            SimpleNamespace(),
            "1.1.1.1",
            START,
            END,
            protocol=evidence.ProbeProtocol.UDP,
        )
