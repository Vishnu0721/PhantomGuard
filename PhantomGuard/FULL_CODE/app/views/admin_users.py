"""Administrator-only user provisioning + store assignment for self-registered accounts."""

from __future__ import annotations

import streamlit as st
from components.access import can_manage_users, require_authentication, require_page
from components.data import get_identity_store, load_alerts, pipeline_ready
from components.ui import section, setup_page

from src.auth import ADMIN, ROLE_LABELS, ROLES, STORE_MANAGER

user = require_authentication()
require_page(user, "admin_users")

setup_page("User Administration", "Provision accounts, roles, and store access.")
if not can_manage_users(user):
    st.error("Administrators only.")
    st.stop()

store = get_identity_store()
store_opts: list[str] = []
if pipeline_ready():
    alerts = load_alerts()
    if len(alerts):
        store_opts = sorted(alerts["store_id"].astype(str).unique().tolist())
else:
    st.caption("Pipeline outputs not loaded — you can still create users; assign stores after data is ready.")

st.info(
    "Users may **self-register** (email OTP). Self-registered Store Manager / LP accounts "
    "start with **no stores** — assign store access below before they can use the queue. "
    "Extra administrators are created here (self-register Admin is only allowed when none exist)."
)

section("Create user", "Passwords are hashed with Argon2id · never stored in plaintext")
with st.form("admin_create_user"):
    email = st.text_input("Email")
    display_name = st.text_input("Display name")
    role = st.selectbox("Role", list(ROLES), format_func=lambda r: ROLE_LABELS.get(r, r))
    password = st.text_input("Temporary password", type="password")
    stores = st.multiselect(
        "Store access",
        store_opts,
        help="Required for Store Manager / LP. Administrators see all stores by permission.",
    )
    create = st.form_submit_button("Create account", type="primary")
if create:
    try:
        if role == STORE_MANAGER and not stores and store_opts:
            st.error("Assign at least one store for Store Manager / LP accounts.")
        else:
            uid = store.create_user(
                email=email,
                password=password,
                display_name=display_name,
                role=role,
                store_ids=stores if role != ADMIN else [],
                actor_user_id=user["id"],
                actor_role=user["role"],
            )
            st.success(f"Created user `{email}` ({ROLE_LABELS.get(role)}) · id `{uid[:8]}…`")
            st.rerun()
    except Exception as exc:
        st.error(str(exc))

section("Accounts", "Deactivate instead of deleting · inspection history is never erased here")
rows = store.list_users()
if not rows:
    st.info("No users yet.")
    st.stop()

needs_stores = [r for r in rows if r.get("is_active") and r.get("role") != ADMIN and not (r.get("store_ids") or [])]
if needs_stores:
    names = ", ".join(f"`{r['email']}`" for r in needs_stores[:8])
    more = f" (+{len(needs_stores) - 8} more)" if len(needs_stores) > 8 else ""
    st.warning(
        f"**{len(needs_stores)} account(s) need store assignment** before queue / "
        f"inspection pages show data: {names}{more}"
    )

for row in rows:
    needs = bool(row.get("is_active")) and row.get("role") != ADMIN and not (row.get("store_ids") or [])
    with st.container(border=True):
        c1, c2, c3 = st.columns([2.2, 1.4, 1.2])
        status = "Active" if row["is_active"] else "Inactive"
        badge = " · **needs stores**" if needs else ""
        c1.markdown(
            f"**{row['display_name']}** · `{row['email']}`  \n"
            f"{ROLE_LABELS.get(row['role'], row['role'])} · {status}{badge}"
        )
        if needs:
            c2.error("Stores: none — assign below")
        else:
            c2.caption(
                "Stores: "
                + (
                    ", ".join(row["store_ids"])
                    if row["store_ids"]
                    else ("all (admin)" if row["role"] == ADMIN else "none")
                )
            )
        if row["is_active"] and row["id"] != user["id"]:
            if c3.button("Deactivate", key=f"deact_{row['id']}"):
                store.deactivate_user(row["id"], actor_user_id=user["id"], actor_role=user["role"])
                st.rerun()
        with st.expander(f"Edit access · {row['email']}", expanded=needs):
            new_role = st.selectbox(
                "Role",
                list(ROLES),
                index=list(ROLES).index(row["role"]) if row["role"] in ROLES else 0,
                format_func=lambda r: ROLE_LABELS.get(r, r),
                key=f"role_{row['id']}",
            )
            new_stores = st.multiselect(
                "Stores",
                store_opts,
                default=[s for s in row["store_ids"] if s in store_opts],
                key=f"stores_{row['id']}",
                help="Required for Store Manager / LP before store pages unlock.",
            )
            if st.button("Save changes", key=f"save_{row['id']}"):
                try:
                    if new_role != row["role"]:
                        store.set_role(row["id"], new_role, actor_user_id=user["id"], actor_role=user["role"])
                    store.set_store_access(
                        row["id"],
                        [] if new_role == ADMIN else new_stores,
                        actor_user_id=user["id"],
                        actor_role=user["role"],
                    )
                    st.success("Updated.")
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
