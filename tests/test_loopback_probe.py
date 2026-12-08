import importlib.util
from pathlib import Path

import pytest


@pytest.fixture
def module():
    spec = importlib.util.spec_from_file_location(
        "loopback_probe_test", Path(__file__).resolve().parents[1] / "scripts/loopback_probe.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "failure", [None, PermissionError(13, "denied"), TimeoutError(), OSError(10065, "no route")]
)
def test_fixed_addresses_and_positive_access_denial_only(module, monkeypatch, failure):
    addresses = []
    payloads = []

    class Client:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def settimeout(self, timeout):
            assert timeout == 0.5

        def connect(self, address):
            addresses.append(address)
            if failure is not None:
                raise failure

        def send(self, value):
            payloads.append(value)
            return len(value)

    monkeypatch.setattr(module.socket, "socket", lambda *_: Client())
    results = module.probe([51001, 51002, 51003, 51004])
    assert addresses == [("127.0.0.1", 51001), ("::1", 51002), ("127.0.0.1", 51003), ("::1", 51004)]
    assert module.denied(results) is isinstance(failure, PermissionError)
    if failure is None:
        assert results == [
            {"family": family, "transport": transport, "result": result, "native_status": None}
            for family, transport, result in [
                (4, "tcp", "connected"),
                (6, "tcp", "connected"),
                (4, "udp", "sent"),
                (6, "udp", "sent"),
            ]
        ]
        assert payloads == [module.PAYLOAD, module.PAYLOAD]


@pytest.mark.parametrize("ports", [[], [1, 2, 3], [1, 2, 3, 0], [1, 2, 3, 65536], [1, 2, 3, True]])
def test_bad_ports_never_open_sockets(module, monkeypatch, ports):
    monkeypatch.setattr(module.socket, "socket", lambda *_: pytest.fail("No socket"))
    with pytest.raises(ValueError, match="invalid_loopback_probe_ports"):
        module.probe(ports)


def test_missing_or_mixed_denial_evidence_is_rejected(module):
    denied = [
        {
            "family": endpoint[4],
            "transport": endpoint[3],
            "result": "access_denied",
            "native_status": 10013,
        }
        for endpoint in module.ENDPOINTS
    ]
    assert module.denied(denied)
    assert not module.denied(denied[:3])
    assert not module.denied(denied[::-1])
    assert not module.denied([*denied[:3], {**denied[3], "native_status": 10065}])


@pytest.mark.parametrize("failure", [None, "baseline", "udp"])
def test_listeners_require_actual_udp_baseline_and_always_close(module, monkeypatch, failure):
    closed, addresses, servers = [], [], []

    class Server:
        def __enter__(self):
            servers.append(self)
            return self

        def __exit__(self, *_):
            closed.append(self)

        def settimeout(self, timeout):
            pass

        def bind(self, address):
            addresses.append(address)

        def listen(self, backlog):
            assert backlog == 8

        def getsockname(self):
            return ("unused", 51000 + len(servers))

        def recvfrom(self, limit):
            return (b"wrong" if failure == "udp" else module.PAYLOAD, ("unused", 0))

    monkeypatch.setattr(module.socket, "socket", lambda *_: Server())
    monkeypatch.setattr(
        module,
        "probe",
        lambda ports: [
            {"result": result}
            for result in (
                ["error"] * 4
                if failure == "baseline"
                else ["connected", "connected", "sent", "sent"]
            )
        ],
    )
    if failure:
        with pytest.raises(RuntimeError, match="loopback_"):
            with module.listeners():
                pytest.fail("No child launch with invalid baseline")
    else:
        with module.listeners() as ports:
            assert ports == [51001, 51002, 51003, 51004]
    assert addresses == [("127.0.0.1", 0), ("::1", 0), ("127.0.0.1", 0), ("::1", 0)]
    assert closed == servers[::-1]
