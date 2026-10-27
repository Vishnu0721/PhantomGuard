"""Local sign-in: two roles, demo passwords that do not reset, env passwords that do."""
from __future__ import annotations

from src.auth import INSPECTOR, REVIEWER, AuthStore, planned_accounts


def _cfg(synthetic=True):
    return {"dataset": {"is_synthetic": synthetic}}


def test_demo_accounts_are_created_once_and_not_reset(tmp_path):
    store = AuthStore(tmp_path / "audit.db", iterations=1000)
    plans, err = planned_accounts(_cfg(), {})
    assert err is None
    store.sync(plans)
    assert store.authenticate("reviewer", "review-demo")["role"] == REVIEWER
    assert store.authenticate("inspector", "inspect-demo")["role"] == INSPECTOR
    assert store.authenticate("reviewer", "wrong") is None
    assert store.authenticate("nobody", "review-demo") is None
    # A password already stored survives the next start when no env password is set.
    row = store.get("reviewer")
    other = AuthStore(tmp_path / "audit.db", iterations=1000)
    other.sync(plans)
    assert other.get("reviewer")["password_hash"] == row["password_hash"]
    assert len(other.demo_logins) == 2


def test_env_password_replaces_the_stored_one_and_hides_the_demo(tmp_path):
    store = AuthStore(tmp_path / "audit.db", iterations=1000)
    first, _ = planned_accounts(_cfg(), {})
    store.sync(first)
    second, err = planned_accounts(_cfg(), {"PHANTOMGUARD_INSPECTOR_PASSWORD": "floor-secret"})
    assert err is None
    store.sync(second)
    assert store.authenticate("inspector", "floor-secret")["role"] == INSPECTOR
    assert store.authenticate("inspector", "inspect-demo") is None
    assert [item["username"] for item in store.demo_logins] == ["reviewer"]


def test_real_dataset_has_no_demo_accounts_until_a_password_is_set(tmp_path):
    plans, err = planned_accounts(_cfg(False), {})
    assert err is None and plans == []
    plans, err = planned_accounts(_cfg(False), {"PHANTOMGUARD_REVIEWER_PASSWORD": "short"})
    assert plans == [] and "8 characters" in err
    plans, err = planned_accounts(_cfg(False), {
        "PHANTOMGUARD_REVIEWER_USER": "same", "PHANTOMGUARD_REVIEWER_PASSWORD": "review-pass",
        "PHANTOMGUARD_INSPECTOR_USER": "same", "PHANTOMGUARD_INSPECTOR_PASSWORD": "inspect-pass"})
    assert plans == [] and "same" in err
    plans, err = planned_accounts(_cfg(False), {"PHANTOMGUARD_REVIEWER_PASSWORD": "review-pass"})
    assert err is None and [a["username"] for a in plans] == ["reviewer"]
    store = AuthStore(tmp_path / "audit.db", iterations=1000)
    store.sync(plans)
    assert store.demo_logins == []
    assert store.authenticate("reviewer", "review-pass")["role"] == REVIEWER


def test_a_username_cannot_change_role(tmp_path):
    store = AuthStore(tmp_path / "audit.db", iterations=1000)
    store.sync([{"username": "sam", "password": "review-pass", "role": REVIEWER,
                 "display_name": "Reviewer", "managed": True}])
    try:
        store.sync([{"username": "sam", "password": "inspect-pass", "role": INSPECTOR,
                     "display_name": "Floor inspector", "managed": True}])
    except ValueError as exc:
        assert "reviewer" in str(exc)
    else:
        raise AssertionError("role change was accepted")
