from datetime import datetime, timedelta, timezone

from muesli_win.toasts import activation_arg, toast_spec


def test_body_click_carries_the_toast_tag_and_falls_back_to_the_default():
    # windows-toasts sets launch=toast.tag, so a body click arrives with the tag, never empty
    assert activation_arg("6f1c2e9a-tag", "review=S1") == "review=S1"
    assert activation_arg("", "review=S1") == "review=S1"
    assert activation_arg(None, "review=S1") == "review=S1"


def test_button_click_keeps_its_argument():
    assert activation_arg("file=S1", "review=S1") == "file=S1"


NOW = datetime(2026, 10, 16, 2, 0, tzinfo=timezone.utc)


def test_saved_toast_leaves_action_center_soon_and_shares_the_calls_slot():
    spec = toast_spec("saved", "S1", NOW)
    assert spec["expiration_time"] == NOW + timedelta(minutes=2)
    assert spec["tag"] == "S1" and spec["group"] == "call"


def test_ready_toast_replaces_saved_stays_in_action_center_and_shows_longer():
    spec = toast_spec("ready", "S1", NOW)
    assert spec["tag"] == "S1" and spec["group"] == "call"
    assert "expiration_time" not in spec and spec["long"] is True


def test_saved_toast_without_a_call_id_gets_no_tag():
    assert "tag" not in toast_spec("saved", None, NOW)
