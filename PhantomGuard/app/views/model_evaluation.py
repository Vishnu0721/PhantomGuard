from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from components.data import get_config, get_paths, load_meta, load_report_csv, pipeline_ready
from components.ui import COLORS, DETECTOR_COLORS, footnote, kpi, no_data_message, section, setup_page

if not pipeline_ready():
    setup_page("Model Evaluation")
    no_data_message()
    st.stop()

meta, cfg = load_meta(), get_config()
k = meta["top_k"]
sp = meta["splits"]
setup_page(
    "Model Evaluation",
    "A scorecard for how well the daily check list finds true empty shelves. "
    "Read the plain summary first; the tables are for detail.",
    meta,
)
st.caption(
    f"Model {meta['model_version']} · list builder: **{meta['primary_detector']}** · "
    f"trained to {sp['train_end']}, checked on {sp['val_end']} → {sp['test_end']}."
)

COLS = {"precision_at_k_per_prediction_count": f"P@{k}", "precision_at_k_fixed_k": f"P@{k} (/{k})",
        "precision_at_k_ceiling": f"P@{k} ceiling", "recall_at_k": f"Recall@{k}", "event_recall": "Event recall",
        "event_recall_reachable": "Event recall (reachable)", "detection_delay_median_days": "Median delay (days)",
        "pr_auc_candidates": "PR-AUC"}


def metric_formats(t: pd.DataFrame) -> dict:
    return {c: st.column_config.NumberColumn(format="%.1f" if "delay" in c else "%.3f") for c in t.columns[1:]}


def table(results: dict) -> pd.DataFrame:
    rows = []
    for det, m in results.items():
        rows.append({"Detector": det, **{v: m.get(c, np.nan) for c, v in COLS.items()}})
    return pd.DataFrame(rows)


ev = meta.get("evaluation", {})
tab1, tab2, tab3, tab4 = st.tabs(["How good is the list?", "Demand model", "Supervised model", "Method & limits"])
with tab1:
    if ev.get("available"):
        prim = meta["primary_detector"]
        res = ev["results"]
        view = st.radio("Who is reading?", ["Manager view", "Technical detail"],
                        horizontal=True, key="me_view",
                        help="Manager view keeps three plain numbers. Technical detail shows full tables.")
        p = res[prim]["precision_at_k_per_prediction_count"]
        rule_p = res["rule"]["precision_at_k_per_prediction_count"]
        rnd = res.get("random", {})
        rnd_p = rnd.get("precision_at_k_per_prediction_count")
        ceil = res[prim].get("precision_at_k_ceiling")
        delay = res[prim]["detection_delay_median_days"]
        with st.container(key="card_eval_plain"):
            section("In plain words", "start here")
            c1, c2, c3 = st.columns(3)
            kpi(c1, "Our list hit rate", f"{100 * p:.1f}%",
                f"of top-{k} checks were true phantoms")
            kpi(c2, "Simple zero-sales rule", f"{100 * rule_p:.1f}%",
                "counting quiet days only")
            kpi(c3, "Random picks", f"{100 * rnd_p:.1f}%" if rnd_p is not None else "—",
                "among shelf-check candidates")
            st.caption(
                (f"Best possible here is about {100 * ceil:.1f}%. " if ceil is not None else "")
                + f"Typical first flag: day {delay:.0f} of an episode. "
                f"Overview “audit precision” is different — it only uses shelf counts you saved."
            )
        if view == "Manager view":
            st.write("")
            with st.container(key="card_evalbar"):
                section("Hit rate comparison", "share of checks that were true phantoms · higher is better")
                simple = pd.DataFrame({
                    "Method": [prim, "rule", "random"] if rnd_p is not None else [prim, "rule"],
                    "Hit rate": ([p, rule_p, rnd_p] if rnd_p is not None else [p, rule_p]),
                })
                fig = px.bar(simple, x="Method", y="Hit rate", text=[f"{100 * x:.1f}%" for x in simple["Hit rate"]],
                             color="Method", color_discrete_map=DETECTOR_COLORS, range_y=[0, 1],
                             labels={"Hit rate": "True phantoms among checks", "Method": ""})
                if ceil:
                    fig.add_hline(y=ceil, line_dash="dot", line_color=COLORS["amber"],
                                  annotation_text=f"Best possible {100 * ceil:.1f}%",
                                  annotation_position="bottom right")
                fig.update_traces(textposition="outside", cliponaxis=False)
                fig.update_layout(height=300, showlegend=False)
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
        else:
            st.write("")
            with st.container(key="card_eval"):
                section("Synthetic hidden-label test" if meta.get("synthetic") else "Hidden-label test",
                        "full metrics · labels read only after predictions are fixed")
                t = table(ev["results"])
                st.dataframe(t, hide_index=True, width="stretch",
                             column_config=metric_formats(t))
                if rnd:
                    st.caption(f"**random** is a fair baseline: its P@{k} is the expected hit rate if you picked "
                               f"shelf-check candidates by chance. Picking any in-stock item at random would give only "
                               f"{rnd['precision_random_in_stock']:.1%}.")
            st.write("")
            g1, g2 = st.columns(2, gap="medium")
            with g1, st.container(key="card_evalbar"):
                section("Headline metrics", "taller bars are better")
                long = t.melt(id_vars="Detector", value_vars=[f"P@{k}", "PR-AUC", f"Recall@{k}"], var_name="Metric")
                fig = px.bar(long, x="Metric", y="value", color="Detector", barmode="group",
                             color_discrete_map=DETECTOR_COLORS, range_y=[0, 1], labels={"value": "", "Metric": ""})
                ceiling = ev["results"][meta["primary_detector"]].get("precision_at_k_ceiling")
                if ceiling:
                    fig.add_hline(y=ceiling, line_dash="dot", line_color=COLORS["amber"],
                                  annotation_text=f"P@{k} ceiling {ceiling:.2f}", annotation_position="bottom right")
                fig.update_layout(height=300)
                st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            with g2, st.container(key="card_evaldaily"):
                section(f"Daily Precision@{k}", "7-day rolling mean")
                daily = load_report_csv("daily_precision_test.csv")
                if len(daily):
                    f2 = go.Figure()
                    for det in [c for c in daily.columns if c != "date"]:
                        f2.add_scatter(x=daily["date"], y=daily[det].rolling(7, min_periods=1).mean(), name=det,
                                       line=dict(color=DETECTOR_COLORS.get(det), width=2))
                    f2.update_layout(height=300, yaxis=dict(range=[0, 1]))
                    st.plotly_chart(f2, width="stretch", config={"displayModeBar": False})
        if view == "Technical detail":
            per_store = load_report_csv("per_store_test.csv")
            if len(per_store):
                st.write("")
                with st.container(key="card_stores"):
                    section("By store", f"{prim} detector vs rule and random · weakest stores first")
                    ps = per_store.pivot_table(index=["store_id", "store"], columns="detector",
                                               values="precision_at_k_per_prediction_count").reset_index()
                    mine = per_store[per_store["detector"] == prim].set_index("store_id")
                    if "precision_at_k_ceiling" in mine.columns:
                        ps["ceiling"] = ps["store_id"].map(mine["precision_at_k_ceiling"])
                    ps["recall"] = ps["store_id"].map(mine["recall_at_k"])
                    ps["episodes caught"] = ps["store_id"].map(mine["event_recall"])
                    ps["delay (d)"] = ps["store_id"].map(mine["detection_delay_median_days"])
                    ps = ps.sort_values(prim)
                    show = ["store"] + [d for d in (prim, "ceiling", "rule", "random") if d in ps.columns] + \
                           ["recall", "episodes caught", "delay (d)"]
                    s1, s2 = st.columns([1.25, 1], gap="medium")
                    s1.dataframe(ps[show].rename(columns={"store": "Store", prim: f"P@{k} {prim}",
                                                          "rule": f"P@{k} rule", "random": f"P@{k} random"}),
                                 hide_index=True, width="stretch",
                                 column_config={c: st.column_config.NumberColumn(format="%.3f")
                                                for c in [f"P@{k} {prim}", f"P@{k} rule", f"P@{k} random", "recall",
                                                          "episodes caught"]}
                                 | {"delay (d)": st.column_config.NumberColumn(format="%.0f"),
                                    "ceiling": st.column_config.NumberColumn(f"P@{k} ceiling", format="%.3f",
                                                                             help="Best possible P@K for this store")})
                    s1.caption("A low ceiling means the store had few phantoms per day, not that the detector missed them.")
                    long = ps.melt(id_vars="store",
                                   value_vars=[d for d in (prim, "rule", "random") if d in ps.columns],
                                   var_name="Detector", value_name="P@K")
                    long["store"] = long["store"].str.split(",").str[0]
                    fs = px.bar(long, x="P@K", y="store", color="Detector", orientation="h", barmode="group",
                                color_discrete_map=DETECTOR_COLORS, labels={"store": "", "P@K": f"Precision@{k}"})
                    fs.update_layout(height=max(260, 34 * len(ps) + 80), xaxis=dict(range=[0, 1]), margin=dict(t=44),
                                     legend=dict(orientation="h", y=1.02, yanchor="bottom", x=0, title_text=""))
                    s2.plotly_chart(fs, width="stretch", config={"displayModeBar": False})
            bands = ev["results"][meta["primary_detector"]].get("by_velocity_band", {})
            chk = ev.get("cause_hint_check_SYNTHETIC")
            if bands or chk:
                st.write("")
                h1, h2 = st.columns(2, gap="medium")
                if bands:
                    with h1, st.container(key="card_bands"):
                        section("By sales speed", "primary detector · slow sellers are hardest")
                        bt = pd.DataFrame(bands).T.rename_axis("Speed band").reset_index()
                        st.dataframe(bt, hide_index=True, width="stretch", column_config={
                            "alerts": st.column_config.NumberColumn("Alerts", format="%d"),
                            "hit_rate": st.column_config.ProgressColumn("Hit rate", min_value=0, max_value=1,
                                                                        format="%.2f")})
                if chk:
                    with h2, st.container(key="card_causecheck"):
                        section("Cause hints vs simulator root cause", "synthetic only")
                        flat = {k_: v for k_, v in chk.items()
                                if k_ != "crosstab" and not isinstance(v, (dict, list))}
                        st.dataframe(pd.DataFrame({"Measure": list(flat),
                                                   "Value": [str(v) for v in flat.values()]}),
                                     hide_index=True, width="stretch")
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
                     column_config=metric_formats(t))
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
    st.dataframe(pd.DataFrame({"Sales-speed band": list(dm["dispersion"]),
                               "Dispersion r": [round(float(v), 2) for v in dm["dispersion"].values()]}),
                 hide_index=True)

with tab3:
    sup = meta.get("supervised", {})
    cw = sup.get("class_weight")
    if cw:
        section("Rare-case weighting", f"chosen: {cw['chosen']} · compared on {cw['selected_on']}")
        st.dataframe(pd.DataFrame([{"Option": n, "Positive weight": e.get("scale_pos_weight"),
                                    "Validation AP (supervised)": e.get("val_ap_supervised"),
                                    "Validation AP (hybrid)": e.get("val_ap_hybrid")}
                                   for n, e in cw["candidates"].items()]),
                     hide_index=True, width="stretch",
                     column_config={c: st.column_config.NumberColumn(format="%.4f")
                                    for c in ("Validation AP (supervised)", "Validation AP (hybrid)")})
    flat = {k_: v for k_, v in sup.items() if k_ not in ("feature_importance_gain", "features", "class_weight")}
    st.dataframe(pd.DataFrame({"Setting": [k_.replace("_", " ") for k_ in flat], "Value": [str(v) for v in flat.values()]}),
                 hide_index=True, width="stretch")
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

**Scores.** The rank score is a 0-100 ordering and is not a calibrated probability.

**Revenue.** Estimates from expected demand x price x stated assumptions (horizon, recovery rate, inspection
time and wage). They are not measured or recovered revenue.

**Retraining.** Audit outcomes are stored in SQLite and can be exported for a reviewed retraining run;
models are never retrained automatically.
""")

footnote(meta)
