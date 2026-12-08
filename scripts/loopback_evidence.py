"""Read existing, narrowly scoped localhost WFP drops; never change event collection."""

import ipaddress
import math
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

from gaze_mouse.network_evidence import MAX_EVENT_BYTES, ProbeProtocol, _owned_connect_filter
from gaze_mouse.windows_camera_policy import WindowsCameraPolicy
from gaze_mouse.windows_isolation import AppContainerPolicy


def validate_scope(sid, address, port, protocol, started, finished, *, filter_identifier=None):
    AppContainerPolicy(sid)
    if (
        address not in ("127.0.0.1", "::1")
        or type(port) is not int
        or not 0 < port < 65536
        or not isinstance(protocol, ProbeProtocol)
        or started.tzinfo is None
        or finished.tzinfo is None
        or not 0 <= (finished - started).total_seconds() <= 10
        or filter_identifier is not None
        and (type(filter_identifier) is not int or not 0 < filter_identifier < 2**64)
    ):
        raise ValueError("invalid_loopback_evidence_scope")


def summarize_drop(
    document, sid, address, port, protocol, started, finished, *, filter_identifier=None
):
    validate_scope(
        sid, address, port, protocol, started, finished, filter_identifier=filter_identifier
    )
    if len(document) > MAX_EVENT_BYTES:
        return {"status": "invalid_document", "matching_drops": 0}
    try:
        root = ET.fromstring(document.lstrip(b" \t\r\n"))
    except ET.ParseError:
        return {"status": "invalid_document", "matching_drops": 0}
    matched = 0
    for event in root.iter():
        if (
            event.tag not in ("item", "netEvent")
            or event.findtext("type")
            not in (
                "FWPM_NET_EVENT_TYPE_CLASSIFY_DROP",
                "FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_DROP",
            )
            or event.findtext("header/packageSid") != sid
            or event.findtext("header/ipProtocol") != str(protocol.value)
            or event.findtext("header/remotePort") != str(port)
            or event.findtext("classifyDrop/msFwpDirection") != "MS_FWP_DIRECTION_OUT"
            or event.findtext("classifyDrop/isLoopback") != "true"
        ):
            continue
        flags = {item.text for item in event.findall("header/flags/item")}
        if (
            not {
                "FWPM_NET_EVENT_FLAG_IP_PROTOCOL_SET",
                "FWPM_NET_EVENT_FLAG_REMOTE_ADDR_SET",
                "FWPM_NET_EVENT_FLAG_REMOTE_PORT_SET",
                "FWPM_NET_EVENT_FLAG_PACKAGE_ID_SET",
            }
            <= flags
        ):
            continue
        identifier = event.findtext("classifyDrop/filterId", "")
        if not (
            identifier.isascii()
            and identifier.isdecimal()
            and len(identifier) <= 20
            and 0 < int(identifier) < 2**64
            and (filter_identifier is None or identifier == str(filter_identifier))
        ):
            continue
        try:
            timestamp = datetime.fromisoformat(event.findtext("header/timeStamp", ""))
            remote = event.findtext("header/remoteAddrV4") or event.findtext(
                "header/remoteAddrV6.byteArray16", ""
            )
            if (
                timestamp.tzinfo is not None
                and started <= timestamp <= finished
                and ipaddress.ip_address(remote) == ipaddress.ip_address(address)
            ):
                matched += 1
        except ValueError:
            continue
    return {"status": "drop_observed" if matched else "no_matching_drop", "matching_drops": matched}


def read_drop(
    executable, sid, address, port, protocol, started, finished, *, filter_identifier=None
):
    validate_scope(
        sid, address, port, protocol, started, finished, filter_identifier=filter_identifier
    )
    window = math.ceil((datetime.now(UTC) - started).total_seconds()) + 1
    if not 1 <= window <= 60:
        return {"status": "stale_query", "matching_drops": 0}
    try:
        result = subprocess.run(
            [
                str(Path(os.environ["SystemRoot"]) / "System32/netsh.exe"),
                "wfp",
                "show",
                "netevents",
                "file=-",
                f"appid={executable.resolve(strict=True)}",
                f"protocol={protocol.value}",
                f"remoteaddr={address}",
                f"remoteport={port}",
                f"timewindow={window}",
            ],
            check=False,
            capture_output=True,
            timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except OSError, subprocess.SubprocessError:
        return {"status": "query_unavailable", "matching_drops": 0}
    if result.returncode != 0:
        return {"status": "query_unavailable", "matching_drops": 0}
    return summarize_drop(
        result.stdout,
        sid,
        address,
        port,
        protocol,
        started,
        finished,
        filter_identifier=filter_identifier,
    )


def read_policy_drop(executable, owner, address, port, protocol, started, finished):
    """Read only this live owner's exact CONNECT drop; never install or recover policy."""
    if not isinstance(owner, WindowsCameraPolicy):
        raise ValueError("loopback_policy_probe_requires_live_owner")
    sid = owner.plan.profile.sid
    validate_scope(sid, address, port, protocol, started, finished)
    before = owner.read_owned_filters()
    identifier = _owned_connect_filter(before, sid, address)
    evidence = read_drop(
        executable,
        sid,
        address,
        port,
        protocol,
        started,
        finished,
        filter_identifier=identifier,
    )
    after = owner.read_owned_filters()
    try:
        _owned_connect_filter(after, sid, address)
    except ValueError:
        return {"status": "policy_changed", "matching_drops": 0}
    if set(before) != set(after):
        return {"status": "policy_changed", "matching_drops": 0}
    return evidence
