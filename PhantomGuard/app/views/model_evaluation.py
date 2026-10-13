from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from components.data import get_config, get_paths, load_meta, load_report_csv, pipeline_ready
from components.ui import COLORS, DETECTOR_COLORS, no_data_message, setup_page, synthetic_banner

setup_page("Model Evaluation")
if not pipeline_ready():
    no_data_message()
    st.stop()

meta, cfg = load_meta(), get_config()
k = meta["top_k"]
synthetic_banner(meta)
st.caption(f"Model `{meta['model_version']}` | primary detector **{meta['primary_detector']}** | splits: train <= "
           f"{meta['splits']['train_end']}, validation <= {meta['splits']['val_end']}, test <= {meta['splits']['test_end']}")

COLS = {"precision_at_k_per_prediction_count": f"P@{k}", "precision_at_k_fixed_k": f"P@{k} (/{k})",
        "precision_at_k_ceiling": f"P@{k} ceiling", "recall_at_k": f"Recall@{k}", "event_recall": "Event recall",
        "event_recall_reachable": "Event recall (reachable)", "detection_delay_median_days": "Median delay (days)",
        "pr_auc_candidates": "PR-AUC"}


def table(results: dict) -> pd.DataFrame:
    rows = []
    for det, m in results.items():
        rows.append({"Detector": det, **{v: m.get(c, np.nan) for c, v in COLS.items()}})
    return pd.DataFrame(rows)


ev = meta.get("evaluation", {})
tab1, tab2, tab3, tab4 = st.tabs(["Detector comparison", "Demand model", "Supervised model", "Method & limits"])
with tab1:
    if ev.get("available"):
        st.subheader("Synthetic hidden-label test" if meta.get("synthetic") else "Hidden-label test")
        st.caption("Labels are read only after predictions are fixed, by src/evaluation.py.")
        t = table(ev["results"])
        st.dataframe(t, hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="%.3f") for c in t.columns[1:]})
        long = t.melt(id_vars="Detector", value_vars=[f"P@{k}", "PR-AUC", f"Recall@{k}"], var_name="Metric")
        fig = px.bar(long, x="Metric", y="value", color="Detector", barmode="group",
                     color_discrete_map=DETECTOR_COLORS, range_y=[0, 1])
        ceiling = ev["results"][meta["primary_detector"]].get("precision_at_k_ceiling")
        if ceiling:
            fig.add_hline(y=ceiling, line_dash="dot", line_color=COLORS["amber"],
                          annotation_text=f"P@{k} ceiling {ceiling:.2f}", annotation_position="top left")
        fig.update_layout(height=340)
        st.plotly_chart(fig, width="stretch")
        daily = load_report_csv("daily_precision_test.csv")
        if len(daily):
            f2 = go.Figure()
            for det in [c for c in daily.columns if c != "date"]:
                f2.add_scatter(x=daily["date"], y=daily[det].rolling(7, min_periods=1).mean(), name=det,
                               line=dict(color=DETECTOR_COLORS.get(det), width=2))
            f2.update_layout(height=300, title=f"Daily Precision@{k} (7-day rolling mean)", yaxis=dict(range=[0, 1]))
            st.plotly_chart(f2, width="stretch")
        bands = ev["results"][meta["primary_detector"]].get("by_velocity_band", {})
        if bands:
            st.markdown("**Hit rate by sales speed (primary detector)** - slow movers are the hardest case.")
            st.dataframe(pd.DataFrame(bands).T.rename_axis("band").reset_index(), hide_index=True)
        chk = ev.get("cause_hint_check_SYNTHETIC")
        if chk:
            st.markdown("**Possible-cause hints vs simulator root cause (synthetic only)**")
            st.json({k_: v for k_, v in chk.items() if k_ != "crosstab"})
    else:
        st.info("No hidden evaluation labels configured. Export predictions and run the official evaluator:\n\n"
                "```\npython scripts/export_predictions.py\npython scripts/run_official_evaluator.py\n```")
    dev = meta.get("dev_validation_injected") or {}
    if dev:
        st.subheader("Development validation on injected episodes (no hidden labels)")
        st.caption("Real unlabelled phantoms count as false positives here, so precision is understated; the "
                   "supervised model was trained on the same injection process, which favours it.")
        t = table(dev)
        st.dataframe(t, hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="%.3f") for c in t.columns[1:]})
    official = get_paths().reports / "official_evaluator_output.txt"
    if official.exists():
        st.subheader("Official evaluator output")
        st.code(official.read_text(encoding="utf-8")[:5000])

with tab2:
    dm = meta["demand_model"]
    st.markdown(f"Validation-split comparison (lower is better). Used: **{dm['choice']}**.")
    rows = [{"Model": n, "Poisson deviance": v.get("val_poisson_deviance"), "MAE": v.get("val_mae")}
            for n, v in dm["comparison"].items()]
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.markdown("Negative Binomial dispersion *r* by sales-speed band (smaller = burstier demand, zero days less "
                "surprising):")
    st.json(dm["dispersion"])

with tab3:
    sup = meta.get("supervised", {})
    st.json({k_: v for k_, v in sup.items() if k_ not in ("feature_importance_gain", "features")})
    imp = sup.get("feature_importance_gain")
    if imp:
        s = pd.Series(imp).sort_values()
        fig = px.bar(x=s.values, y=s.index, orientation="h", labels={"x": "Share of gain", "y": ""},
                     color_discrete_sequence=[COLORS["violet"]])
        fig.update_layout(height=480)
        st.plotly_chart(fig, width="stretch")

with tab4:
    st.markdown(f"""
**Precision@{k} definition.** Averaged over store-days. Mode in config: `{meta['precision_mode']}`.
`per_prediction_count` divides hits by the number of alerts issued for that store-day; `fixed_k` divides by {k}.
Both are shown until the official `evaluate.py` is available.

**Ceiling.** The best Precision@{k} a perfect ranker could reach on the same candidate rows. With small
assortments there are fewer than {k} true phantoms per store-day, so every detector is capped.

**Eligibility.** An item can be recommended only if recorded stock is positive, the day's sales were observed
(missing sales are never treated as zero), the store was not closed, and the item had a zero-sale day.

**Scores.** Risk is a 0-100 ranking score and is not a calibrated probability.

**Revenue.** Estimates from expected demand x price x stated assumptions (horizon, recovery rate, inspection
time and wage). They are not measured or recovered revenue.

**Retraining.** Audit outcomes are stored in SQLite and can be exported for a reviewed retraining run;
models are never retrained automatically.
""")
