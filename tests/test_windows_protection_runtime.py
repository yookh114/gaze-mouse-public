import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_protection_runtime as runtime

ADMIN = runtime._sid_bytes(32, 544)
USER = runtime._sid_bytes(21, 1, 2, 3, 1001)


@pytest.mark.parametrize(
    "mask", [2, 4, 0x10, 0x40, 0x100, 0x10000, 0x40000, 0x80000, 0x10000000, 0x40000000, 0x02000000]
)
def test_any_untrusted_write_allow_is_rejected_even_with_a_deny_ace(mask):
    with pytest.raises(runtime.ProtectionRuntimeError, match="writable"):
        runtime._validate_acl(ADMIN, ((1, 0, mask, USER), (0, 0, mask, USER)))


def test_acl_accepts_readers_and_inherit_only_creator_but_not_unknown_owner_or_ace():
    runtime._validate_acl(
        ADMIN, ((0, 0, 0x1F01FF, ADMIN), (0, 0, 0x1200A9, USER), (0, 8, 0x1F01FF, USER))
    )
    with pytest.raises(runtime.ProtectionRuntimeError, match="owner_rejected"):
        runtime._validate_acl(USER, ())
    with pytest.raises(runtime.ProtectionRuntimeError, match="ace_unsupported"):
        runtime._validate_acl(ADMIN, ((5, 0, 0x1200A9, USER),))
    runtime._validate_acl(ADMIN, ((0, 0, 6, USER),), role=runtime._PathRole.ANCESTOR)
    with pytest.raises(runtime.ProtectionRuntimeError, match="writable"):
        runtime._validate_acl(ADMIN, ((0, 0, 0x40, USER),), role=runtime._PathRole.ANCESTOR)


@pytest.fixture
def model(monkeypatch, tmp_path):
    directory = tmp_path / "GazeMouse/Protection"
    directory.mkdir(parents=True)
    (directory.parent / "CameraState").mkdir()
    (directory / runtime.HELPER_NAME).write_bytes(b"never executed")
    (directory / "_internal").mkdir()
    (directory / "_internal/runtime.dll").write_bytes(b"never loaded")
    owner_buffer = c.create_string_buffer(ADMIN)
    user_owner_buffer = c.create_string_buffer(USER)
    acl = c.create_string_buffer(32)
    header = runtime._AceHeader.from_buffer(acl, 8)
    header.kind, header.flags, header.size = 0, 0, 24
    w.DWORD.from_buffer(acl, 12).value = 0x1F01FF
    acl[16:32] = ADMIN
    writable_acl = c.create_string_buffer(16 + len(USER))
    writable_header = runtime._AceHeader.from_buffer(writable_acl, 8)
    writable_header.kind, writable_header.flags, writable_header.size = 0, 0, 8 + len(USER)
    w.DWORD.from_buffer(writable_acl, 12).value = 0x1F01FF
    writable_acl[16 : 16 + len(USER)] = USER
    handles, events, faults = {}, [], {}

    def opened(path, access, share, security, disposition, flags, template):
        assert (access, share, security, disposition, flags, template) == (
            0x20080,
            1,
            None,
            3,
            0x2200000,
            None,
        )
        handle = 100 + len(events)
        events.append(("open", Path(path)))
        handles[handle] = Path(path)
        return handle

    def information(handle, output):
        path = handles[handle]
        output._obj.attributes = (0x10 if path.is_dir() else 0) | (
            0x400 if faults.get("reparse") == path else 0
        )
        output._obj.links = 2 if faults.get("hardlink") == path else 1
        return not faults.get("information")

    def security_info(handle, kind, query, owner, group, dacl, sacl, descriptor):
        assert (kind, query, group, sacl) == (1, 5, None, None)
        path = handles[handle]
        owner._obj.value, dacl._obj.value, descriptor._obj.value = (
            c.addressof(user_owner_buffer if faults.get("owner") == path else owner_buffer),
            c.addressof(writable_acl if faults.get("writable") == path else acl),
            77,
        )
        if faults.get("null_dacl"):
            dacl._obj.value = None
        return 5 if faults.get("security") else 0

    def acl_info(pointer, output, size, kind):
        output._obj.count = 1
        output._obj.used = (
            len(writable_acl) if pointer.value == c.addressof(writable_acl) else len(acl)
        )
        return True

    def ace(pointer, index, output):
        output._obj.value = pointer.value + 8
        return True

    def descriptor_control(descriptor, control, revision):
        assert descriptor.value == 77
        control._obj.value = faults.get("control_bits", 0x9004)
        revision._obj.value = 2 if faults.get("revision") else 1
        events.append(("control", directory.parent.parent))
        return not faults.get("control")

    def close(handle):
        events.append(("close", handles[handle]))
        return not faults.get("close")

    kernel = SimpleNamespace(
        CreateFileW=opened,
        GetFileInformationByHandle=information,
        CloseHandle=close,
        LocalFree=lambda pointer: 0,
    )
    security = SimpleNamespace(
        GetSecurityInfo=security_info,
        GetSecurityDescriptorControl=descriptor_control,
        GetAclInformation=acl_info,
        GetAce=ace,
        IsValidSid=lambda pointer: True,
    )
    monkeypatch.setattr(runtime, "protection_directory", lambda: directory)
    monkeypatch.setattr(runtime, "_bind", lambda: (kernel, security))
    return SimpleNamespace(directory=directory, faults=faults, events=events, acl=acl)


def test_protected_tree_is_pinned_parent_first_and_released_in_reverse_without_writes(model):
    with runtime.ProtectedRuntime() as lease:
        assert lease.executable == model.directory / runtime.HELPER_NAME
        opened = [path for operation, path in model.events if operation == "open"]
        assert opened.index(model.directory.parent) < opened.index(model.directory)
        assert ("control", model.directory.parent.parent) in model.events
        assert model.directory / "_internal/runtime.dll" in opened
    assert [path for operation, path in model.events if operation == "close"] == list(
        reversed(opened)
    )
    assert not runtime._retained


@pytest.mark.parametrize(
    "fault",
    [
        "information",
        "security",
        "null_dacl",
        "reparse",
        "hardlink",
        "bad_ace",
        "control",
        "revision",
    ],
)
def test_partial_runtime_validation_failure_closes_all_acquired_handles(model, fault):
    if fault == "reparse":
        model.faults[fault] = model.directory
    elif fault == "hardlink":
        model.faults[fault] = model.directory / runtime.HELPER_NAME
    elif fault == "bad_ace":
        runtime._AceHeader.from_buffer(model.acl, 8).size = 100
    else:
        model.faults[fault] = True
    with pytest.raises(runtime.ProtectionRuntimeError):
        runtime.ProtectedRuntime().open()
    assert len([event for event in model.events if event[0] == "open"]) == len(
        [event for event in model.events if event[0] == "close"]
    )


def test_writable_volume_root_does_not_cross_a_protected_program_files_boundary(model):
    model.faults["writable"] = Path(model.directory.anchor)
    with runtime.ProtectedRuntime():
        pass
    opened = [path for operation, path in model.events if operation == "open"]
    assert opened[0] == Path(model.directory.anchor)
    assert model.directory / "_internal/runtime.dll" in opened
    assert [path for operation, path in model.events if operation == "close"] == list(
        reversed(opened)
    )


@pytest.mark.parametrize("control", [0, 4, 0x1000, 0x8004])
def test_missing_dacl_or_inheritance_protection_never_accepts_payload(model, control):
    model.faults.update(writable=Path(model.directory.anchor), control_bits=control)
    with pytest.raises(runtime.ProtectionRuntimeError, match="inheritance_enabled"):
        runtime.ProtectedRuntime().open()
    opened = [path for operation, path in model.events if operation == "open"]
    assert model.directory not in opened
    assert model.directory.parent / "CameraState" not in opened
    assert [path for operation, path in model.events if operation == "close"] == list(
        reversed(opened)
    )


@pytest.mark.parametrize("node", ["boundary", "parent", "payload", "state", "exe", "dll"])
def test_untrusted_writes_below_the_volume_root_remain_rejected(model, node):
    paths = {
        "boundary": model.directory.parent.parent,
        "parent": model.directory.parent,
        "payload": model.directory,
        "state": model.directory.parent / "CameraState",
        "exe": model.directory / runtime.HELPER_NAME,
        "dll": model.directory / "_internal/runtime.dll",
    }
    model.faults["writable"] = paths[node]
    with pytest.raises(runtime.ProtectionRuntimeError, match="writable"):
        runtime.ProtectedRuntime().open()
    assert len([event for event in model.events if event[0] == "open"]) == len(
        [event for event in model.events if event[0] == "close"]
    )


def test_volume_root_still_requires_trusted_owner_and_cannot_be_a_reparse_point(model):
    root = Path(model.directory.anchor)
    for fault, reason in (("owner", "owner_rejected"), ("reparse", "reparse_or_type")):
        model.faults.clear()
        model.faults[fault] = root
        with pytest.raises(runtime.ProtectionRuntimeError, match=reason):
            runtime.ProtectedRuntime().open()


def test_volume_role_is_not_an_arbitrary_directory_permission_bypass(model):
    lease = runtime.ProtectedRuntime()
    with pytest.raises(runtime.ProtectionRuntimeError, match="volume_root_path_rejected"):
        lease._pin(model.directory, directory=True, role=runtime._PathRole.VOLUME_ROOT)
    with pytest.raises(ValueError, match="invalid_protection_path_role"):
        lease._pin(model.directory, directory=True, role="root")
    assert model.events == []


def test_failed_handle_close_keeps_lease_for_explicit_retry(model):
    lease = runtime.ProtectedRuntime().open()
    model.faults["close"] = True
    with pytest.raises(runtime.ProtectionRuntimeError, match="close_failed"):
        lease.close()
    assert lease in runtime._retained and lease._handles
    model.faults["close"] = False
    lease.close()
    assert lease not in runtime._retained and not lease._handles
