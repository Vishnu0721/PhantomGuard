"""WP1.1 quarantine lane tests."""

from __future__ import annotations

import pandas as pd

from src.quarantine import (
    LANE_ACTIONABLE,
    LANE_QUARANTINE,
    actionable_alerts,
    quarantine_summary,
    tag_alert_lanes,
)


def test_tags_peers_and_store_wide_as_quarantine():
    df = pd.DataFrame(
        [
            {"store_id": "S1", "sku_id": "A", "caveats": "PEERS_ALSO_LOW: quiet peers", "reasons": "ZERO_STREAK"},
            {"store_id": "S1", "sku_id": "B", "caveats": "", "reasons": "ZERO_STREAK: 5 days"},
            {"store_id": "S1", "sku_id": "C", "caveats": "STORE_WIDE_ZEROS: 80%", "reasons": ""},
        ]
    )
    out = tag_alert_lanes(df)
    assert out.loc[0, "lane"] == LANE_QUARANTINE
    assert out.loc[1, "lane"] == LANE_ACTIONABLE
    assert out.loc[2, "lane"] == LANE_QUARANTINE
    floor = actionable_alerts(out)
    assert set(floor["sku_id"]) == {"B"}
    summ = quarantine_summary(out)
    assert summ["n_quarantine"] == 2 and summ["n_actionable"] == 1


def test_closure_pad_quarantined():
    df = pd.DataFrame([{"store_id": "S1", "sku_id": "A", "list_tier": "closure_pad", "caveats": "", "reasons": ""}])
    out = tag_alert_lanes(df)
    assert out.iloc[0]["lane"] == LANE_QUARANTINE
