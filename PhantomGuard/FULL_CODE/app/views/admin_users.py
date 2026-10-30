"""Administrator-only user provisioning (Phase 0). No public registration."""
from __future__ import annotations

import streamlit as st

from components.access import can_manage_users, require_authentication, require_page, role_label
from components.data import get_identity_store, load_alerts, pipeline_ready
from components.ui import no_data_message, section, setup_page
from src.auth import ADMIN, LP_MANAGER, ROLE_LABELS, ROLES, STORE_MANAGER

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
        if role in (STORE_MANAGER, LP_MANAGER) and not stores and store_opts:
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

for row in rows:
    with st.container(border=True):
        c1, c2, c3 = st.columns([2.2, 1.4, 1.2])
        status = "Active" if row["is_active"] else "Inactive"
        c1.markdown(
            f"**{row['display_name']}** · `{row['email']}`  \n"
            f"{ROLE_LABELS.get(row['role'], row['role'])} · {status}"
        )
        c2.caption("Stores: " + (", ".join(row["store_ids"]) if row["store_ids"] else ("all (admin)" if row["role"] == ADMIN else "none")))
        if row["is_active"] and row["id"] != user["id"]:
            if c3.button("Deactivate", key=f"deact_{row['id']}"):
                store.deactivate_user(row["id"], actor_user_id=user["id"], actor_role=user["role"])
                st.rerun()
        with st.expander(f"Edit access · {row['email']}", expanded=False):
            new_role = st.selectbox(
                "Role", list(ROLES),
                index=list(ROLES).index(row["role"]) if row["role"] in ROLES else 0,
                format_func=lambda r: ROLE_LABELS.get(r, r),
                key=f"role_{row['id']}",
            )
            new_stores = st.multiselect(
                "Stores", store_opts, default=[s for s in row["store_ids"] if s in store_opts],
                key=f"stores_{row['id']}",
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
