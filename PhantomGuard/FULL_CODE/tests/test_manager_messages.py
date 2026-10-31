"""Wave D — human-in-loop manager messages (no ranking side effects)."""

from __future__ import annotations

from pathlib import Path

from src.manager_messages import (
    STATUS_PENDING_REVIEW,
    ManagerMessageStore,
    confirm_send_to_peer,
    send_review_to_author,
    split_subject_body,
)


def test_split_subject_body():
    subj, body = split_subject_body("Subject: Hello\n\nWorld")
    assert subj == "Hello"
    assert "World" in body


def test_draft_review_dry_run_and_peer_dry_run(tmp_path: Path):
    store = ManagerMessageStore(tmp_path / "m.db")
    row = store.create_draft(
        author_user_id="u1",
        author_email="sm@example.com",
        author_role="store_manager",
        subject="Stock check",
        body_text="Please confirm shelf counts.",
        sku_id="SKU1",
    )
    rev = send_review_to_author(store, row["id"], cfg={}, dry_run=True)
    assert rev["ok"] and rev.get("dry_run")
    pending = store.get(row["id"])
    assert pending["status"] == STATUS_PENDING_REVIEW
    assert pending["review_token"]
    out = confirm_send_to_peer(
        store,
        row["id"],
        peer_email="peer@example.com",
        cfg={"innovations": {"manager_messages": {"enabled": True}}},
        dry_run=True,
    )
    assert out["ok"] and out.get("dry_run")
    # dry-run peer send does not flip to sent
    assert store.get(row["id"])["status"] == STATUS_PENDING_REVIEW


def test_cancel_message(tmp_path: Path):
    store = ManagerMessageStore(tmp_path / "m2.db")
    row = store.create_draft(
        author_user_id="u1",
        author_email="a@x.com",
        author_role="store_manager",
        subject="S",
        body_text="B",
    )
    store.cancel(row["id"], note="nope")
    assert store.get(row["id"])["status"] == "cancelled"
