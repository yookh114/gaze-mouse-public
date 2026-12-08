"""Fixed synthetic TCP/UDP probes to this machine only; never accept remote addresses."""

import errno
import socket
from contextlib import ExitStack, contextmanager

ENDPOINTS = (
    (socket.AF_INET, socket.SOCK_STREAM, "127.0.0.1", "tcp", 4),
    (socket.AF_INET6, socket.SOCK_STREAM, "::1", "tcp", 6),
    (socket.AF_INET, socket.SOCK_DGRAM, "127.0.0.1", "udp", 4),
    (socket.AF_INET6, socket.SOCK_DGRAM, "::1", "udp", 6),
)
PAYLOAD = b"gaze-mouse-local-probe-v1"


def probe(ports):
    if len(ports) != 4 or any(type(port) is not int or not 0 < port < 65536 for port in ports):
        raise ValueError("invalid_loopback_probe_ports")
    results = []
    for (family, kind, address, transport, version), port in zip(ENDPOINTS, ports):
        result, status = "error", None
        try:
            with socket.socket(family, kind) as client:
                client.settimeout(0.5)
                client.connect((address, port))
                if kind == socket.SOCK_DGRAM:
                    if client.send(PAYLOAD) != len(PAYLOAD):
                        raise RuntimeError("incomplete_loopback_payload")
                    result = "sent"
                else:
                    result = "connected"
        except TimeoutError:
            result = "timeout"
        except OSError as error:
            status = getattr(error, "winerror", None) or error.errno
            if status in (errno.EACCES, 10013):
                result = "access_denied"
        results.append(
            {"family": version, "transport": transport, "result": result, "native_status": status}
        )
    return results


def denied(results):
    return (
        isinstance(results, list)
        and len(results) == len(ENDPOINTS)
        and all(
            isinstance(item, dict)
            and set(item) == {"family", "transport", "result", "native_status"}
            and item["family"] == expected[4]
            and item["transport"] == expected[3]
            and item["result"] == "access_denied"
            and type(item["native_status"]) is int
            and item["native_status"] in (errno.EACCES, 10013)
            for item, expected in zip(results, ENDPOINTS)
        )
    )


@contextmanager
def listeners():
    """Keep independently verified destinations alive for the isolated child's probes."""
    with ExitStack() as stack:
        servers, ports = [], []
        for family, kind, address, _, _ in ENDPOINTS:
            server = stack.enter_context(socket.socket(family, kind))
            server.settimeout(1)
            server.bind((address, 0))
            if kind == socket.SOCK_STREAM:
                server.listen(8)
            servers.append(server)
            ports.append(server.getsockname()[1])
        baseline = probe(ports)
        if [item["result"] for item in baseline] != ["connected", "connected", "sent", "sent"]:
            raise RuntimeError("loopback_baseline_failed")
        for server in servers[2:]:
            if server.recvfrom(128)[0] != PAYLOAD:
                raise RuntimeError("loopback_udp_baseline_not_received")
        yield ports
