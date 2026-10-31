from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from components.access import require_authentication, require_page
from components.data import (
    get_config,
    get_paths,
    load_eval_freshness,
    load_meta,
    load_public_dev_score,
    load_report_csv,
    pipeline_ready,
)
from components.ui import COLORS, DETECTOR_COLORS, footnote, kpi, no_data_message, section, setup_page

user = require_authentication()
require_page(user, "model_evaluation")

if not pipeline_ready():
    setup_page("Model Evaluation")
    no_data_message()
    st.stop()

meta, cfg = load_meta(), get_config()
k = meta["top_k"]
sp = meta["splits"]
setup_page(
    "Model Evaluation",
    f"Quick health check of rankings. Public-dev Precision@{k} first; technical tables in the tabs.",
    meta,
)

eval_fresh = load_eval_freshness()
st.markdown(
    f'<div class="pg-chips">'
    f'<span class="pg-chip brand">{eval_fresh.get("chip_panel", "")}</span>'
    f'<span class="pg-chip">{eval_fresh.get("chip_score", "")}</span>'
    f'<span class="pg-chip">Primary · {meta["primary_detector"]}</span>'
    f"</div>",
    unsafe_allow_html=True,
)
st.caption(f"Model {meta['model_version']} · train ≤ {sp['train_end']} · public labels → {sp['val_end']}")

COLS = {
    "precision_at_k_per_prediction_count": f"P@{k}",
    "precision_at_k_fixed_k": f"P@{k} (/{k})",
    "precision_at_k_ceiling": f"P@{k} ceiling",
    "recall_at_k": f"Recall@{k}",
    "event_recall": "Event recall",
    "event_recall_reachable": "Event recall (reachable)",
    "detection_delay_median_days": "Median delay (days)",
    "pr_auc_candidates": "PR-AUC",
}


def metric_formats(t: pd.DataFrame) -> dict:
    return {c: st.column_config.NumberColumn(format="%.1f" if "delay" in c else "%.3f") for c in t.columns[1:]}


def table(results: dict) -> pd.DataFrame:
    rows = []
    for det, m in results.items():
        rows.append({"Detector": det, **{v: m.get(c, np.nan) for c, v in COLS.items()}})
    return pd.DataFrame(rows)


BASELINE = 0.40
dev_score = load_public_dev_score()
ev = meta.get("evaluation", {})

tab1, tab2, tab3, tab4 = st.tabs(
    [
        "Is the list useful?",
        "Demand model",
        "Supervised model",
        "Method & trust limits",
    ]
)

with tab1:
    # Detector scorecards when this run has labelled eval (reference layout).
    if ev.get("available") and isinstance(ev.get("results"), dict):
        cards = []
        for det in ("rule", "statistical", "supervised", "hybrid"):
            m = (ev["results"] or {}).get(det) or {}
            p = m.get("precision_at_k_per_prediction_count")
            color = DETECTOR_COLORS.get(det, COLORS["blue"])
            val = f"{p:.3f}" if p is not None else "—"
            cards.append(
                f'<div class="pg-det" style="border-top-color:{color}">'
                f'<div class="n">{det}</div><div class="v">{val}</div>'
                f'<div class="s">P@{k} (this run)</div></div>'
            )
        st.markdown(f'<div class="pg-det-row">{"".join(cards)}</div>', unsafe_allow_html=True)

    if dev_score.get("primary_score") is not None:
        p20 = float(dev_score["primary_score"])
        ceil = dev_score.get("ceiling_precision_at_20")
        share = dev_score.get("primary_score_as_share_of_ceiling")
        base = float(dev_score.get("baseline_dev_p20_approx", BASELINE))
        # Historical E0 / early-ladder reference — kept even after large lifts
        e0_ref = float(dev_score.get("e0_dev_p20_approx", 0.433))
        src = "live" if dev_score.get("_source") == "live" else "snapshot"
        exp_id = dev_score.get("experiment_id") or ""
        with st.container(key="card_public_dev"):
            section(
                "Public-dev Precision@20",
                f"{dev_score.get('window', {}).get('start', '2026-06-04')} → "
                f"{dev_score.get('window', {}).get('end', '2026-09-02')} · {src}" + (f" · {exp_id}" if exp_id else ""),
            )
            c1, c2, c3, c4 = st.columns(4)
            kpi(
                c1,
                "Precision@20",
                f"{100 * p20:.1f}%",
                f"{(p20 - base) * 100:+.1f} pp vs pack ~{100 * base:.0f}%",
                accent=True,
            )
            kpi(
                c2,
                "Share of ceiling",
                f"{100 * float(share):.1f}%" if share is not None else "—",
                f"ceiling {100 * float(ceil):.1f}%" if ceil is not None else "",
            )
            kpi(
                c3,
                "Row recall",
                f"{100 * float(dev_score.get('row_recall') or 0):.1f}%",
                f"{dev_score.get('n_hits')} / {dev_score.get('n_positive_rows_in_truth')}",
            )
            kpi(
                c4,
                "Episode recall",
                f"{100 * float(dev_score.get('episode_recall') or 0):.1f}%",
                f"delisted {float(dev_score.get('share_of_flags_on_delisted_decoys') or 0):.2%}",
            )
            # P1 — shortlist trust (from score_dev_window extras or snapshot)
            sl = dev_score.get("shortlist_precision") or {}
            p5, p8 = sl.get("precision_at_5"), sl.get("precision_at_8")
            if p5 is not None or p8 is not None:
                s1, s2, s3 = st.columns(3)
                kpi(s1, "Precision@5", f"{100 * float(p5):.1f}%" if p5 is not None else "—", "top of list · local")
                kpi(s2, "Precision@8", f"{100 * float(p8):.1f}%" if p8 is not None else "—", "shortlist trust")
                kpi(s3, "Precision@20", f"{100 * p20:.1f}%", "official primary")
                st.caption(
                    "P@5 / P@8 are local shortlist diagnostics (same list, rank≤cutoff). "
                    "Official competition metric remains Precision@20."
                )
            # Floor audit precision when inspections exist
            from components.data import get_audit_store

            from src.ops_metrics import summarize_ops_value

            ops = summarize_ops_value(get_audit_store().all())
            if ops.get("available") and ops.get("audit_precision") is not None:
                st.caption(
                    f"Floor audit precision (inspections): **{100 * float(ops['audit_precision']):.1f}%** "
                    f"· {ops.get('n_audits', 0)} audits — separate from TalentAP P@20."
                )
            elif not ops.get("available"):
                st.caption("Floor audit precision: no Physical Inspection audits yet.")
            compare = pd.DataFrame(
                {
                    "Reference": ["Pack baseline", "E0 ladder", "PhantomGuard", "Ceiling"],
                    "Precision@20": [
                        base,
                        e0_ref,
                        p20,
                        float(ceil) if ceil is not None else np.nan,
                    ],
                }
            )
            fig = px.bar(
                compare,
                x="Reference",
                y="Precision@20",
                text=[f"{100 * x:.1f}%" if pd.notna(x) else "—" for x in compare["Precision@20"]],
                color="Reference",
                color_discrete_map={
                    "Pack baseline": COLORS["slate"],
                    "E0 ladder": COLORS.get("violet", "#7C3AED"),
                    "PhantomGuard": COLORS["blue"],
                    "Ceiling": COLORS["amber"],
                },
                range_y=[0, 1],
            )
            fig.update_traces(textposition="outside", cliponaxis=False, showlegend=False)
            fig.update_layout(height=280, showlegend=False)
            st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
            st.caption(
                "Pack baseline and E0 (~43%) kept for comparison. "
                "Official list = pre-70 scores + gated protect8 fill (P@20 ~79.2%). "
                "CSV confidence = rank÷100 (not a calibrated P). Delisted = decoy, not a hit."
            )
            if p20 + 1e-9 < e0_ref:
                st.warning(
                    f"Current P@20 ({p20:.4f}) is below the E0 reference ({e0_ref:.4f}). "
                    "E0 is not removed — investigate before promoting."
                )
    else:
        st.info("No public-dev score. Run `score_dev_window.py` or keep `docs/public_dev_score.json`.")

    with st.container(key="card_trust"):
        section("Trust strip", "public labels only")
        leak = (
            (meta.get("supervised") or {}).get("leakage_protocol")
            or dev_score.get("leakage_protocol")
            or ("Public labels not used for early stopping on the validation window.")
        )
        st.caption(f"Leakage: {leak}")
        st.caption("Hidden test is held by organisers. Injected-episode AP understates real FPs.")

    lb = meta.get("list_behavior_test_window") or {}
    if lb.get("available"):
        b1, b2, b3 = st.columns(3)
        kpi(
            b1,
            "Jaccard vs prior day",
            f"{100 * lb['mean_jaccard_overlap']:.1f}%",
            f"{lb['n_consecutive_store_day_pairs']:,} pairs",
        )
        kpi(b2, "New SKUs vs prior day", f"{100 * lb['mean_share_new_skus']:.1f}%", "list rotation")
        kpi(b3, "Confidence", "rank ÷ 100", "ordering scale")

    if ev.get("available"):
        prim = meta["primary_detector"]
        res = ev["results"]
        with st.expander("Pipeline labelled eval (synthetic / hidden)", expanded=False):
            p = res[prim]["precision_at_k_per_prediction_count"]
            rule_p = res["rule"]["precision_at_k_per_prediction_count"]
            rnd = res.get("random", {})
            rnd_p = rnd.get("precision_at_k_per_prediction_count")
            c1, c2, c3 = st.columns(3)
            kpi(c1, "Our list", f"{100 * p:.1f}%", f"top-{k}")
            kpi(c2, "Zero-sales rule", f"{100 * rule_p:.1f}%", "baseline")
            kpi(c3, "Random", f"{100 * rnd_p:.1f}%" if rnd_p is not None else "—", "candidates")
            t = table(ev["results"])
            st.dataframe(t, hide_index=True, width="stretch", column_config=metric_formats(t))
            daily = load_report_csv("daily_precision_test.csv")
            if len(daily):
                f2 = go.Figure()
                for det in [c for c in daily.columns if c != "date"]:
                    f2.add_scatter(
                        x=daily["date"],
                        y=daily[det].rolling(7, min_periods=1).mean(),
                        name=det,
                        line=dict(color=DETECTOR_COLORS.get(det), width=2),
                    )
                f2.update_layout(height=260, yaxis=dict(range=[0, 1], title=f"P@{k}"))
                st.plotly_chart(f2, width="stretch", config={"displayModeBar": False})

    dev = meta.get("dev_validation_injected") or {}
    if dev:
        with st.expander("Injected-episode validation", expanded=False):
            st.dataframe(table(dev), hide_index=True, width="stretch", column_config=metric_formats(table(dev)))

    from pathlib import Path

    dev_md = get_paths().reports / "dev_score.md"
    if not dev_md.exists():
        dev_md = Path(__file__).resolve().parents[2] / "docs" / "DEV_SCORE.md"
    if dev_md.exists():
        with st.expander("DEV_SCORE.md", expanded=False):
            st.markdown(dev_md.read_text(encoding="utf-8"))

with tab2:
    dm = meta.get("demand_model") or {}
    if not dm:
        st.info("No demand model metadata.")
    else:
        section("Demand model", f"chosen: {dm.get('choice', '?')} · lower is better")
        rows = [
            {"Model": n, "Poisson deviance": v.get("val_poisson_deviance"), "MAE": v.get("val_mae")}
            for n, v in (dm.get("comparison") or {}).items()
        ]
        if rows:
            st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        disp = dm.get("dispersion") or {}
        if disp:
            st.caption("NB dispersion r by sales-speed band (smaller = burstier)")
            st.dataframe(
                pd.DataFrame({"Band": list(disp), "r": [round(float(v), 2) for v in disp.values()]}),
                hide_index=True,
                width="stretch",
            )

with tab3:
    sup = meta.get("supervised", {})
    cw = sup.get("class_weight")
    if cw:
        section("Class weight", f"{cw['chosen']} · on {cw['selected_on']}")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Option": n,
                        "pos weight": e.get("scale_pos_weight"),
                        "val AP (sup)": e.get("val_ap_supervised"),
                        "val AP (hybrid)": e.get("val_ap_hybrid"),
                    }
                    for n, e in cw["candidates"].items()
                ]
            ),
            hide_index=True,
            width="stretch",
            column_config={
                c: st.column_config.NumberColumn(format="%.4f") for c in ("val AP (sup)", "val AP (hybrid)")
            },
        )
    flat = {k_: v for k_, v in sup.items() if k_ not in ("feature_importance_gain", "features", "class_weight")}
    if flat:
        st.dataframe(
            pd.DataFrame({"Setting": [k_.replace("_", " ") for k_ in flat], "Value": [str(v) for v in flat.values()]}),
            hide_index=True,
            width="stretch",
        )
    imp = sup.get("feature_importance_gain")
    if imp:
        s = pd.Series(imp).sort_values()
        fig = px.bar(
            x=s.values,
            y=s.index,
            orientation="h",
            labels={"x": "Gain share", "y": ""},
            color_discrete_sequence=[COLORS["violet"]],
        )
        fig.update_layout(height=360)
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})
    if not cw and not flat and not imp:
        st.info("No supervised metadata (inference-only or skipped).")

with tab4:
    section("Method & trust", "short reference")
    st.markdown(
        f"""
| Topic | Limit |
| --- | --- |
| **P@{k}** | Mean hits / {k} per store-day · `phantom`/`misplaced` only · empty slots = miss |
| **Ceiling** | Best possible on this truth · share = score ÷ ceiling |
| **Baseline** | Pack zero-sales-run ≈ **{BASELINE:.0%}** on public dev |
| **Confidence** | rank ÷ 100 for scorer · **not** a probability |
| **Freshness** | File age chips above · not a drift monitor |
| **Revenue** | Planning estimates · verified ₹ need inspections |
| **Retrain** | Audits never auto-retrain · use `--inference-only` + shipped models |
"""
    )
    st.caption("Loop: Queue → SKU → Inspection → Verify (Inspection / Savings). SO = soft decisions only.")

footnote(meta, eval_fresh.get("note", ""))
