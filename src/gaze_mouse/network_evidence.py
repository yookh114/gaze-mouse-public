"""Read existing WFP drops for a single probe; never enable tracing or change policy."""

import ipaddress
import math
import os
import subprocess
import xml.etree.ElementTree as ET
from datetime import UTC, datetime
from enum import IntEnum
from pathlib import Path

from .camera_network_policy_design import AuthorizationLayer, FilterRecord
from .windows_camera_policy import WindowsCameraPolicy
from .windows_isolation import AppContainerPolicy

PUBLIC_DNS = ("1.1.1.1", "2606:4700:4700::1111")
MAX_EVENT_BYTES = 1024 * 1024


class ProbeProtocol(IntEnum):
    TCP = 6
    UDP = 17

    @property
    def port(self) -> int:
        return 443 if self is ProbeProtocol.TCP else 53


def _validate_scope(sid: str, address: str, started: datetime, finished: datetime):
    AppContainerPolicy(sid)
    if (
        address not in PUBLIC_DNS
        or started.tzinfo is None
        or finished.tzinfo is None
        or not 0 <= (finished - started).total_seconds() <= 10
    ):
        raise ValueError("invalid_udp_evidence_scope")


def summarize_udp_drops(
    document: bytes, sid: str, address: str, started: datetime, finished: datetime
) -> dict:
    """Only fresh outbound drops with the exact profile/destination can be evidence."""
    return _summarize_drops(document, sid, address, started, finished, ProbeProtocol.UDP)


def _summarize_drops(
    document, sid, address, started, finished, protocol, *, filter_identifier=None
):
    _validate_scope(sid, address, started, finished)
    if not isinstance(protocol, ProbeProtocol):
        raise ValueError("invalid_policy_probe_protocol")
    if len(document) > MAX_EVENT_BYTES:
        return {"status": "invalid_document", "matching_drops": 0}
    try:
        # netsh writes a leading CRLF before its XML declaration to the console.
        root = ET.fromstring(document.lstrip(b" \t\r\n"))
    except ET.ParseError:
        return {"status": "invalid_document", "matching_drops": 0}
    matched = 0
    for event in root.iter():
        if event.tag not in ("item", "netEvent"):
            continue
        event_type = event.findtext("type")
        # netsh on the approved Windows 11 trial emits PUBLIC_CLASSIFY_DROP,
        # unlike the SDK enum label. Keep both exact labels, not arbitrary drops.
        if event_type in (
            "FWPM_NET_EVENT_TYPE_CLASSIFY_DROP",
            "FWPM_NET_EVENT_TYPE_PUBLIC_CLASSIFY_DROP",
        ):
            outbound_drop = (
                event.findtext("classifyDrop/msFwpDirection") == "MS_FWP_DIRECTION_OUT"
                and event.findtext("classifyDrop/isLoopback") == "false"
                and (
                    filter_identifier is None
                    or event.findtext("classifyDrop/filterId") == str(filter_identifier)
                )
            )
        elif event_type == "FWPM_NET_EVENT_TYPE_CAPABILITY_DROP" and filter_identifier is None:
            # INTERNET_CLIENT grants outgoing Internet requests. The server/private
            # capabilities are bidirectional and cannot alone prove an outbound drop.
            filter_id = event.findtext("capabilityDrop/filterId", "")
            outbound_drop = (
                event.findtext("capabilityDrop/networkCapabilityId")
                == "FWPM_APPC_NETWORK_CAPABILITY_INTERNET_CLIENT"
                and event.findtext("capabilityDrop/isLoopback") == "false"
                and filter_id.isascii()
                and filter_id.isdecimal()
                and len(filter_id) <= 20
                and 0 < int(filter_id) < 2**64
            )
        else:
            continue
        if (
            not outbound_drop
            or event.findtext("header/packageSid") != sid
            or event.findtext("header/ipProtocol") != str(protocol.value)
            or event.findtext("header/remotePort") != str(protocol.port)
        ):
            continue
        flags = {flag.text for flag in event.findall("header/flags/item")}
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
    return {
        "status": "drop_observed" if matched else "no_matching_drop",
        "matching_drops": matched,
    }


def _owned_connect_filter(records: tuple[FilterRecord, ...], sid: str, address: str) -> int:
    if (
        not isinstance(records, tuple)
        or len(records) != len(AuthorizationLayer)
        or any(not isinstance(record, FilterRecord) for record in records)
        or len({record.identifier for record in records}) != len(records)
        or {record.specification.layer for record in records} != set(AuthorizationLayer)
        or any(record.specification.package_sid != sid for record in records)
    ):
        raise ValueError("invalid_policy_probe_receipts")
    layer = (
        AuthorizationLayer.CONNECT_V4
        if ipaddress.ip_address(address).version == 4
        else AuthorizationLayer.CONNECT_V6
    )
    return next(record.identifier for record in records if record.specification.layer is layer)


def summarize_policy_drops(
    document: bytes,
    records: tuple[FilterRecord, ...],
    sid: str,
    address: str,
    started: datetime,
    finished: datetime,
    *,
    protocol: ProbeProtocol,
) -> dict:
    """Attribute fresh outbound drops to the exact owned connect filter only.

    Pure receipts are not proof of current policy ownership. The native reader
    below revalidates its live owner's full inventory on both sides of the query.
    Capability drops, receive filters and arbitrary IDs cannot stand in for it.
    """
    _validate_scope(sid, address, started, finished)
    identifier = _owned_connect_filter(records, sid, address)
    return _summarize_drops(
        document, sid, address, started, finished, protocol, filter_identifier=identifier
    )


def read_udp_drops(
    executable: Path, sid: str, address: str, started: datetime, finished: datetime
) -> dict:
    """Query only this helper's existing events. The caller must hold read permission."""
    return _read_drops(executable, sid, address, started, finished, ProbeProtocol.UDP)


def _read_drops(executable, sid, address, started, finished, protocol, *, filter_identifier=None):
    _validate_scope(sid, address, started, finished)
    if not isinstance(protocol, ProbeProtocol):
        raise ValueError("invalid_policy_probe_protocol")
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
                f"remoteport={protocol.port}",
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
    return _summarize_drops(
        result.stdout,
        sid,
        address,
        started,
        finished,
        protocol,
        filter_identifier=filter_identifier,
    )


def read_policy_drops(
    executable: Path,
    owner: WindowsCameraPolicy,
    address: str,
    started: datetime,
    finished: datetime,
    *,
    protocol: ProbeProtocol,
) -> dict:
    """Existing events only, with full native revalidation before and after querying.

    Never opens a policy, loads saved deletion authority, changes collection,
    enables tracking or launches a worker. Missing/changed policy is inconclusive.
    """
    if not isinstance(owner, WindowsCameraPolicy):
        raise ValueError("policy_probe_requires_live_owner")
    sid = owner.plan.profile.sid
    _validate_scope(sid, address, started, finished)
    if not isinstance(protocol, ProbeProtocol):
        raise ValueError("invalid_policy_probe_protocol")
    before = owner.read_owned_filters()
    identifier = _owned_connect_filter(before, sid, address)
    evidence = _read_drops(
        executable, sid, address, started, finished, protocol, filter_identifier=identifier
    )
    after = owner.read_owned_filters()
    try:
        _owned_connect_filter(after, sid, address)
    except ValueError:
        return {"status": "policy_changed", "matching_drops": 0}
    if set(before) != set(after):
        return {"status": "policy_changed", "matching_drops": 0}
    return evidence
