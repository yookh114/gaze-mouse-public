"""Owned profile lifetime with API doubles; never creates a Windows profile."""

from types import SimpleNamespace

import pytest

from gaze_mouse.windows_profile import WindowsProfile


@pytest.fixture
def owned_profile():
    events, faults = [], {}
    api = WindowsProfile.__new__(WindowsProfile)
    api._used = api._active_profile = False
    api._created_name = None
    api.profile_created = api.profile_removed = api.retained_for_review = False

    def create(*args):
        events.append(("create", args[0]))
        return -1 if faults.get("create") else 0

    def delete(name):
        events.append(("delete", name))
        return -1 if faults.get("delete") else 0

    api.userenv = SimpleNamespace(
        CreateAppContainerProfile=create, DeleteAppContainerProfile=delete
    )
    api.security = SimpleNamespace(FreeSid=lambda sid: events.append("free_sid"))
    return SimpleNamespace(api=api, events=events, faults=faults)


def test_explicit_delete_failure_keeps_original_context_for_retry_and_ignores_mutable_profile_name(
    owned_profile,
):
    api, events, faults = owned_profile.api, owned_profile.events, owned_profile.faults
    with api.profile("owned-profile"):
        api.profile_name = "foreign-profile"
        faults["delete"] = True
        with pytest.raises(OSError, match="delete_profile"):
            api.remove_after_cleanup()
        assert api._active_profile and not api.profile_removed
        assert "free_sid" not in events
        api.retain_for_review()
        with pytest.raises(RuntimeError, match="retained"):
            api.remove_after_cleanup()
        api.allow_removal_after_cleanup()
        faults["delete"] = False
        api.remove_after_cleanup()
        api.remove_after_cleanup()  # Successful deletion must not be replayed by the finally block.
    assert events == [
        ("create", "owned-profile"),
        ("delete", "owned-profile"),
        ("delete", "owned-profile"),
        "free_sid",
    ]
    assert api.profile_removed and not api._active_profile


@pytest.mark.parametrize("scenario", ["failed_creation", "retained_closed_context"])
def test_only_successfully_created_active_context_grants_explicit_deletion_authority(
    owned_profile, scenario
):
    api, events, faults = owned_profile.api, owned_profile.events, owned_profile.faults
    if scenario == "failed_creation":
        faults["create"] = True
        with pytest.raises(OSError, match="create_profile"):
            with api.profile("existing-profile"):
                pytest.fail("Do not reuse a profile after failed creation")
    else:
        with api.profile("owned-profile"):
            api.retain_for_review()
    before = list(events)
    with pytest.raises(RuntimeError, match="active_owned"):
        api.remove_after_cleanup()
    assert events == before and not any(
        isinstance(event, tuple) and event[0] == "delete" for event in events
    )


def test_profile_owner_cannot_be_replaced_by_nested_or_second_creation(owned_profile):
    api, events = owned_profile.api, owned_profile.events
    with api.profile("first-profile"):
        with pytest.raises(RuntimeError, match="already_used"):
            with api.profile("second-profile"):
                pytest.fail("Do not replace the original creation receipt")
        api.remove_after_cleanup()
    with pytest.raises(RuntimeError, match="already_used"):
        with api.profile("third-profile"):
            pytest.fail("Use a fresh owner for a fresh profile")
    assert events == [("create", "first-profile"), ("delete", "first-profile"), "free_sid"]
