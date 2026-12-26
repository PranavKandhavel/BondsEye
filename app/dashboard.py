"""Debt Wall Radar: analyst dashboard (Phase 8).

Run from the project root:   streamlit run app/dashboard.py

This file only arranges controls, tables and charts. Every number comes from
debtwall.analysis (which calls the tested metrics, rates, stress and risk
modules). No financial formula lives here.
"""

from decimal import Decimal

import pandas as pd
import streamlit as st

from charts import company_comparison, maturity_timeline, sensitivity_heatmap
from debtwall.analysis import (
    CompanyAnalysis,
    analyse_all,
    illustrative_market_inputs,
    load_sample_dataset,
    with_scenario_changes,
)
from debtwall.metrics.report import MetricsConfig
from debtwall.models.debt import BUCKET_ORDER
from debtwall.rates.scenarios import load_scenario_set
from debtwall.reporting.company_note import KEY_METRICS, render_company_note
from debtwall.reporting.formatting import (
    LABEL_COLOUR,
    LABEL_TEXT_ON_COLOUR,
    badge_text,
    metric_value,
    money,
    percent,
)
from debtwall.risk.assessment import DISCLAIMER, ranked_review_list
from debtwall.risk.config import load_risk_config

st.set_page_config(page_title="Debt Wall Radar", layout="wide")


def badge(label) -> str:
    return (f'<span style="background:{LABEL_COLOUR[label]};color:{LABEL_TEXT_ON_COLOUR[label]};'
            f'padding:2px 10px;border-radius:4px;font-weight:600">{badge_text(label)}</span>')


# ---------------------------------------------------------------- controls
dataset = load_sample_dataset()
scenario_set = load_scenario_set()
risk_config = load_risk_config()

st.sidebar.header("Assumptions")
st.sidebar.caption("Every control here is an analyst assumption, not a reported fact.")
fixed_pct = st.sidebar.number_input(
    f"{scenario_set.fixed_rate_benchmark} (5-year Treasury), %", 0.0, 20.0, 3.80, 0.05,
    help="ILLUSTRATIVE hand-entered value. Use scripts/fetch_fred.py for real FRED data.")
floating_pct = st.sidebar.number_input(
    f"{scenario_set.floating_rate_benchmark}, %", 0.0, 20.0, 4.30, 0.05,
    help="Benchmark that existing floating-rate loans reset against (+ their margin).")
horizon = st.sidebar.slider("Maturity horizon (years)", 1, 5, 1,
                            help="Debt due within this many years must be repaid or refinanced.")

for name, scenario in scenario_set.scenarios.items():
    with st.sidebar.expander(f"Scenario: {name}", expanded=(name == "base")):
        st.caption(scenario.description)
        shift = st.slider("Benchmark shift (bps)", -200, 400, int(scenario.benchmark_shift_bps),
                          25, key=f"{name}_shift")
        spread = st.slider("Credit spread (bps)", 0, 2000, int(scenario.spread.spread_bps), 25,
                           key=f"{name}_spread")
        share = st.slider("Share lenders refinance (%)", 0, 100,
                          int(scenario.refinance_share * 100), 5, key=f"{name}_share")
        scenario_set = with_scenario_changes(
            scenario_set, name, benchmark_shift_bps=Decimal(shift), spread_bps=Decimal(spread),
            refinance_share=Decimal(share) / 100)

market = illustrative_market_inputs(scenario_set, dataset.as_of_date,
                                    Decimal(str(fixed_pct)), Decimal(str(floating_pct)))
analyses = analyse_all(dataset, market, scenario_set, risk_config,
                       MetricsConfig(horizon_years=horizon))
by_id: dict[str, CompanyAnalysis] = {a.company_id: a for a in analyses}

# ---------------------------------------------------------------- header
st.title("Debt Wall Radar")
st.caption(f"Data as of {dataset.as_of_date} · dataset: {dataset.name} · horizon {horizon} year(s)"
           f" · labels use the '{risk_config.stressed_coverage_scenario}' scenario for coverage and"
           f" '{risk_config.funding_gap_scenario}' for the funding gap")
if dataset.is_fictional:
    st.warning(f"**Fictional data.** {dataset.note} Benchmarks are illustrative, not FRED data.")
st.info(DISCLAIMER)

tab_review, tab_company, tab_compare, tab_method = st.tabs(
    ["Ranked review list", "Company analysis", "Compare companies", "Method & sources"])

# ---------------------------------------------------------------- review list
with tab_review:
    st.subheader("Which companies deserve closer review, and why")
    ranked = ranked_review_list([a.assessment for a in analyses])
    for rank, assessment in enumerate(ranked, start=1):
        a = by_id[assessment.company_id]
        st.markdown(f"**{rank}. {a.company_name}** &nbsp; {badge(assessment.label)} &nbsp; "
                    f"Relationship view: *{assessment.priority.value}*", unsafe_allow_html=True)
        st.write(assessment.summary)
        st.caption(f"Refinancing need: {assessment.need.explanation} {assessment.priority_reason}")
    st.markdown("**Table view**")
    st.dataframe(pd.DataFrame([{
        "Rank": i, "Company": by_id[s.company_id].company_name, "Label": badge_text(s.label),
        "At-risk flags": sum(d.label.value == "At risk" for d in s.dimensions),
        "Watch flags": sum(d.label.value == "Watch" for d in s.dimensions),
        "Due in horizon (USD m)": money(s.need.maturities_within_horizon),
        "Relationship view": s.priority.value,
    } for i, s in enumerate(ranked, start=1)]), hide_index=True, width="stretch")

# ---------------------------------------------------------------- company
with tab_company:
    company_id = st.selectbox("Company", dataset.company_ids,
                              format_func=lambda c: by_id[c].company_name)
    a = by_id[company_id]
    st.markdown(f"### {a.company_name} &nbsp; {badge(a.assessment.label)}", unsafe_allow_html=True)
    st.write(a.assessment.summary)

    st.markdown("#### Risk drivers")
    st.dataframe(pd.DataFrame([{
        "Dimension": d.dimension.value.replace("_", " ").capitalize(),
        "Label": badge_text(d.label), "Driver": d.driver, "Thresholds": d.threshold_text,
    } for d in a.assessment.dimensions]), hide_index=True, width="stretch")

    left, right = st.columns(2)
    with left:
        st.plotly_chart(maturity_timeline(a), width="stretch")
        st.dataframe(pd.DataFrame({
            "Period": [b.value.replace("_", " ") for b in BUCKET_ORDER],
            "Debt principal (USD m)": [money(None if a.debt_schedule is None
                                             else a.debt_schedule.get(b)) for b in BUCKET_ORDER],
            "Lease payments (USD m)": [money(None if a.lease_schedule is None
                                             else a.lease_schedule.get(b)) for b in BUCKET_ORDER],
        }), hide_index=True, width="stretch")
    with right:
        st.markdown("#### Key metrics (reported data, USD millions)")
        st.dataframe(pd.DataFrame([{"Metric": title, "Value": metric_value(a.metrics[key])}
                                   for key, title in KEY_METRICS]),
                     hide_index=True, width="stretch")

    st.markdown("#### Refinancing scenarios (scenario outputs, annual run-rate)")
    rows = []
    for name, result in a.stress.items():
        rate = a.scenario_rates[name]
        m = result.metrics
        rows.append({
            "Scenario": name,
            "New debt rate": f"{percent(rate.observed_benchmark_percent, 2)} "
                             f"{rate.benchmark_shift_bps:+} bps + {rate.spread_bps} bps = "
                             f"{percent(rate.rate_percent, 2)}",
            "Refinanced": percent(result.assumptions.refinance_share * 100, 0),
            "Δ interest (USD m)": money(result.incremental_interest, 1),
            "  of which refinancing": money(result.refinancing_effect, 1),
            "  floating repricing": money(result.floating_repricing_effect, 1),
            "  repayment": money(result.repayment_effect, 1),
            "Stressed coverage": metric_value(m["stressed_interest_coverage"]) if m else "—",
            "EBIT − stressed interest": money(m["ebit_minus_stressed_interest"].value) if m else "—",
            "Liquidity after repayment": money(m["liquidity_after_repayment"].value) if m else "—",
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(f"Method: {a.stress_method.replace('_', ' ')}. Break-even "
               f"({a.sensitivity_scenario}): {a.break_even.explanation}.")

    st.plotly_chart(sensitivity_heatmap(a), width="stretch")
    with st.expander("Warnings and assumptions attached to these results"):
        for w in dict.fromkeys(a.stress[a.sensitivity_scenario].warnings):
            st.write(f"• {w}")
    st.download_button("Download one-page analysis note (HTML)", render_company_note(a),
                       file_name=f"{a.company_id}_debt_wall_note.html", mime="text/html")

# ---------------------------------------------------------------- compare
with tab_compare:
    chosen = st.multiselect("Companies", dataset.company_ids, default=dataset.company_ids,
                            format_func=lambda c: by_id[c].company_name)
    selected = [by_id[c] for c in chosen]
    if selected:
        st.plotly_chart(company_comparison(selected, dataset.company_ids),
                        width="stretch")
        compare_keys = ("liquidity_coverage", "interest_coverage", "debt_to_ebitda",
                        "peak_year_share", "maturities_within_horizon", "lease_liabilities")
        titles = dict(KEY_METRICS)
        table = {"Metric": [titles.get(k, k) for k in compare_keys] +
                 ["Stressed coverage (base)", "Liquidity after repayment (adverse)", "Label"]}
        for x in selected:
            table[x.company_name] = (
                [metric_value(x.metrics[k]) for k in compare_keys]
                + [metric_value(x.stress[risk_config.stressed_coverage_scenario]
                                .metrics["stressed_interest_coverage"]),
                   metric_value(x.stress[risk_config.funding_gap_scenario]
                                .metrics["liquidity_after_repayment"]),
                   badge_text(x.assessment.label)])
        st.dataframe(pd.DataFrame(table), hide_index=True, width="stretch")

# ---------------------------------------------------------------- method
with tab_method:
    st.markdown(f"""
**What the labels mean.** *Safe* = no screening flag on the configured thresholds (not "safe to
lend"). *Watch* = a measure is in the warning band. *At risk* = a measure is in the risk band, or
an operating loss / negative EBITDA / funding gap. *Insufficient data* = could not be assessed;
missing data never produces Safe.

**Overall label** = worst dimension, except that any At risk wins over missing data, and missing
data wins over Watch and Safe.

**Benchmarks used:** {market.fixed.series.series_id} {market.fixed.value_percent}% and
{market.floating.series.series_id} {market.floating.value_percent}% at {dataset.as_of_date}
({market.fixed.observation.source_url}).

**Formulas:** `docs/methodology.md`. **Assumptions and limitations:**
`docs/assumptions_and_limitations.md`. **Thresholds:** `config/risk_thresholds.toml`.
**Scenarios:** `config/refinancing_scenarios.toml`.
""")
    st.dataframe(pd.DataFrame([
        {"Threshold": "Liquidity coverage", "Watch": f"< {risk_config.liquidity.watch_below}x",
         "At risk": f"< {risk_config.liquidity.at_risk_below}x",
         "Rationale": risk_config.liquidity.rationale},
        {"Threshold": "Stressed interest coverage",
         "Watch": f"< {risk_config.stressed_coverage.watch_below}x",
         "At risk": f"< {risk_config.stressed_coverage.at_risk_below}x or EBIT ≤ 0",
         "Rationale": risk_config.stressed_coverage.rationale},
        {"Threshold": "Borrowings / EBITDA", "Watch": f"> {risk_config.leverage.watch_above}x",
         "At risk": f"> {risk_config.leverage.at_risk_above}x or EBITDA ≤ 0",
         "Rationale": risk_config.leverage.rationale},
        {"Threshold": "Peak-year share", "Watch": f"> {risk_config.concentration.watch_above}%",
         "At risk": "never on its own", "Rationale": risk_config.concentration.rationale},
        {"Threshold": "Liquidity after repayment (adverse)", "Watch": "—",
         "At risk": f"< {risk_config.funding_gap.at_risk_below}",
         "Rationale": risk_config.funding_gap.rationale},
    ]), hide_index=True, width="stretch")
    st.caption("Company data sources: " + "; ".join(
        sorted({s for a in analyses for s in a.sources})))
