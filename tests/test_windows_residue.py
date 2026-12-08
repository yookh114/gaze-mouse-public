import ctypes as c
import struct
import sys
import uuid
from types import SimpleNamespace

import pytest

from gaze_mouse.windows_residue import MAPPINGS_KEY, WindowsResidueInspector

NAME = "GazeMouse.Probe." + "a" * 32
SID = "S-1-15-2-123-456-789"


def fake_inspector():
    inspector = WindowsResidueInspector.__new__(WindowsResidueInspector)
    inspector.userenv = SimpleNamespace(
        DeriveAppContainerSidFromAppContainerName=lambda name, sid: (
            setattr(sid._obj, "value", 123) or 0
        )
    )
    inspector.security = SimpleNamespace(FreeSid=lambda sid: None)
    inspector._sid_text = lambda sid: SID
    inspector._mapping = lambda sid, name: "absent"
    inspector._storage = lambda name: "absent"
    inspector._acl = lambda directory, sid: {"state": "absent"}
    return inspector


@pytest.mark.parametrize("observation", ["clean", "mapping", "storage", "acl", "unknown"])
@pytest.mark.parametrize("directory_name", ["isolation-probe-own", "loopback-evidence-own"])
def test_observations_distinguish_missing_resources_from_unknown(
    tmp_path, observation, directory_name
):
    trial = tmp_path / directory_name
    trial.mkdir()
    inspector = fake_inspector()
    freed = []
    inspector.security.FreeSid = lambda sid: freed.append(sid.value)
    if observation == "mapping":
        inspector._mapping = lambda *args: "matching"
    elif observation == "storage":
        inspector._storage = lambda name: "present"
    elif observation == "acl":
        inspector._acl = lambda *args: {"state": "matching_sid"}
    elif observation == "unknown":
        inspector._acl = lambda *args: {"state": "partial"}
    result = inspector.inspect(trial, NAME, SID)
    assert result["status"] == (
        "no_residue_observed"
        if observation == "clean"
        else "unknown"
        if observation == "unknown"
        else "residue_observed"
    )
    assert freed == [123]


@pytest.mark.parametrize("directory_name", ["unrelated", "loopback-evidence", "isolation-probe"])
def test_unowned_directory_names_are_rejected_before_native_queries(tmp_path, directory_name):
    inspector = fake_inspector()
    inspector.userenv.DeriveAppContainerSidFromAppContainerName = lambda *a: pytest.fail(
        "Do not query an unrelated directory"
    )
    with pytest.raises(ValueError, match="invalid_trial_directory"):
        inspector.inspect(tmp_path / directory_name, NAME, SID)


def test_mismatched_recorded_sid_never_reads_registry_folder_or_acl(tmp_path):
    trial = tmp_path / "isolation-probe-own"
    trial.mkdir()
    inspector = fake_inspector()
    inspector._mapping = lambda *args: pytest.fail("Do not query mismatched identity")
    inspector._storage = lambda *args: pytest.fail("Do not query mismatched identity")
    inspector._acl = lambda *args: pytest.fail("Do not query mismatched identity")
    assert inspector.inspect(trial, NAME, "S-1-15-2-999") == {
        "status": "unknown",
        "reason": "sid_mismatch",
    }


@pytest.mark.parametrize("outcome", ["matching", "mismatch", "missing", "denied", "wrong_type"])
def test_registry_query_is_exact_and_read_only(monkeypatch, outcome):
    calls = []

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            calls.append("close")

    def open_key(root, path, reserved, access):
        assert (root, path, reserved, access) == (111, MAPPINGS_KEY + "\\" + SID, 0, 222)
        if outcome == "missing":
            raise FileNotFoundError()
        if outcome == "denied":
            raise PermissionError("private registry data")
        calls.append("read_key")
        return Key()

    def query(key, value):
        assert value == "Moniker"
        return (NAME if outcome == "matching" else 123 if outcome == "wrong_type" else "other"), 1

    monkeypatch.setitem(
        sys.modules,
        "winreg",
        SimpleNamespace(
            HKEY_CURRENT_USER=111, KEY_READ=222, REG_SZ=1, OpenKey=open_key, QueryValueEx=query
        ),
    )
    inspector = WindowsResidueInspector.__new__(WindowsResidueInspector)
    result = inspector._mapping(SID, NAME)
    assert (
        result
        == {
            "matching": "matching",
            "mismatch": "mismatch",
            "missing": "absent",
            "denied": "unreadable",
            "wrong_type": "mismatch",
        }[outcome]
    )
    assert calls == ([] if outcome in {"missing", "denied"} else ["read_key", "close"])


@pytest.mark.parametrize(
    "scenario", ["matches", "absent", "unsupported", "invalid", "denied", "null"]
)
def test_dacl_reader_matches_exact_sid_and_always_frees_descriptor(tmp_path, scenario):
    buffers = []
    for kind, flags, match in [(0, 0x10, 1), (1, 0, 1), (0, 0, 2)]:
        if scenario == "absent":
            match = 2
        if scenario == "unsupported":
            kind = 5
        sid = bytes([1, 1]) + b"\0" * 5 + bytes([15]) + struct.pack("<I", match)
        header = struct.pack("<BBHI", kind, flags, 15 if scenario == "invalid" else 20, 0x1200A9)
        buffers.append(c.create_string_buffer(header + sid))
    freed = []

    def get_security(path, kind, information, owner, group, dacl, sacl, descriptor):
        assert information == 4 and kind == 1
        assert owner is group is sacl is None  # DACL only; no SACL or unrelated identity data.
        descriptor._obj.value = 555
        dacl._obj.value = None if scenario == "null" else 444
        return 5 if scenario == "denied" else 0

    def get_info(dacl, size, length, kind):
        size._obj.count = len(buffers)
        return True

    def get_ace(dacl, index, pointer):
        pointer._obj.value = c.addressof(buffers[index])
        return True

    inspector = WindowsResidueInspector.__new__(WindowsResidueInspector)
    inspector.security = SimpleNamespace(
        GetNamedSecurityInfoW=get_security,
        GetAclInformation=get_info,
        GetAce=get_ace,
        IsValidSid=lambda pointer: True,
        EqualSid=lambda sid, pointer: c.c_uint32.from_address(pointer + 8).value == 1,
    )
    inspector.kernel = SimpleNamespace(LocalFree=lambda pointer: freed.append(pointer.value))
    result = inspector._acl(tmp_path, c.c_void_p(123))
    assert (
        result["state"]
        == {
            "matches": "matching_sid",
            "absent": "absent",
            "unsupported": "partial",
            "invalid": "invalid",
            "denied": "unreadable",
            "null": "null_dacl",
        }[scenario]
    )
    if scenario == "matches":
        assert result["matching_aces"] == 2 and result["inherited_matching_aces"] == 1
    assert freed == [555]


@pytest.mark.skipif(sys.platform != "win32", reason="Read-only Windows API integration")
def test_real_unknown_profile_does_not_create_storage_or_mutate_trial(tmp_path):
    trial = tmp_path / "isolation-probe-own"
    trial.mkdir()
    packages = tmp_path / "packages"
    inspector = WindowsResidueInspector(packages)
    result = inspector.inspect(trial, "GazeMouse.Probe." + uuid.uuid4().hex, None)
    assert result["mapping"] in {"absent", "unreadable"}
    assert result["storage"] == "absent"
    assert result["trial_acl"]["state"] in {"absent", "partial", "unreadable"}
    assert result["status"] in {"no_residue_observed", "unknown"}
    assert not packages.exists() and list(trial.iterdir()) == []
