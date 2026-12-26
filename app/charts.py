"""Plotly figure builders. Presentation only: every number comes from CompanyAnalysis.

Colour rules (validated default palette):
- Series identity uses categorical slots in fixed order: slot 1 blue, slot 2 orange.
  A company keeps its colour whatever is filtered.
- Magnitude (sensitivity heatmap) uses one hue, light -> dark.
- Status colours are reserved for risk labels and never used for data series.
"""

from decimal import Decimal

import plotly.graph_objects as go

from debtwall.analysis import CompanyAnalysis
from debtwall.models.debt import BUCKET_ORDER

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]  # categorical slots 1-4, fixed order
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
SEQUENTIAL_BLUE = [[0.0, "#cce3fd"], [0.5, "#519ced"], [1.0, "#0e3d7e"]]
# "Thereafter" covers every year after year 5, so it is not comparable to a single year.
BUCKET_LABELS = ["Year 1", "Year 2", "Year 3", "Year 4", "Year 5", "After year 5 (all)"]


def _num(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _layout(fig: go.Figure, title: str, y_title: str) -> go.Figure:
    fig.update_layout(
        title={"text": title, "font": {"size": 15, "color": INK}},
        font={"family": 'system-ui, -apple-system, "Segoe UI", sans-serif', "color": INK2},
        plot_bgcolor="#ffffff", paper_bgcolor="#ffffff",
        bargap=0.3, bargroupgap=0.08,  # surface gap between adjacent bars
        legend={"orientation": "h", "y": 1.02, "yanchor": "bottom", "x": 0},
        margin={"l": 60, "r": 20, "t": 70, "b": 50},
        hoverlabel={"bgcolor": "#ffffff", "font": {"color": INK}},
    )
    fig.update_yaxes(title=y_title, gridcolor=GRID, zerolinecolor=AXIS, tickformat=",")
    fig.update_xaxes(linecolor=AXIS)
    return fig


def maturity_timeline(a: CompanyAnalysis) -> go.Figure:
    """Debt principal and lease payments per year, side by side (never summed)."""
    fig = go.Figure()
    for name, schedule, colour in (
        ("Debt principal (face)", a.debt_schedule, SERIES[0]),
        ("Lease payments (undiscounted)", a.lease_schedule, SERIES[1]),
    ):
        if schedule is None:
            continue
        fig.add_bar(
            name=name, x=BUCKET_LABELS, y=[_num(schedule.get(b)) for b in BUCKET_ORDER],
            marker={"color": colour, "cornerradius": 4},
            hovertemplate="%{x}<br>" + name + ": %{y:,.0f} USD m<extra></extra>",
        )
    return _layout(fig, f"{a.company_name}: what falls due, by year after {a.as_of_date}",
                   "USD millions")


def company_comparison(analyses: list[CompanyAnalysis], all_ids: list[str]) -> go.Figure:
    """Debt maturities by year, one series per company. Colour follows the company."""
    fig = go.Figure()
    for a in analyses:
        colour = SERIES[all_ids.index(a.company_id) % len(SERIES)]
        if a.debt_schedule is None:
            continue
        fig.add_bar(
            name=a.company_name, x=BUCKET_LABELS,
            y=[_num(a.debt_schedule.get(b)) for b in BUCKET_ORDER],
            marker={"color": colour, "cornerradius": 4},
            hovertemplate="%{x}<br>" + a.company_name + ": %{y:,.0f} USD m<extra></extra>",
        )
    return _layout(fig, "Debt maturity walls compared (principal, face amount)", "USD millions")


def sensitivity_heatmap(a: CompanyAnalysis) -> go.Figure:
    """Stressed coverage (or EBIT − stressed interest when EBIT ≤ 0) over shift × spread."""
    use_ratio = all(p.stressed_interest_coverage is not None for p in a.sensitivity)
    shifts = sorted({p.benchmark_shift_bps for p in a.sensitivity})
    spreads = sorted({p.spread_bps for p in a.sensitivity})
    lookup = {(p.benchmark_shift_bps, p.spread_bps): p for p in a.sensitivity}

    def value(shift: Decimal, spread: Decimal) -> float | None:
        p = lookup[(shift, spread)]
        return _num(p.stressed_interest_coverage if use_ratio else p.ebit_minus_stressed_interest)

    z = [[value(sh, sp) for sp in spreads] for sh in shifts]
    text_fmt = "%{z:.2f}x" if use_ratio else "%{z:,.0f}"
    measure = "Stressed interest coverage (x)" if use_ratio else "EBIT − stressed interest (USD m)"
    fig = go.Figure(go.Heatmap(
        z=z, x=[f"{int(s)} bps" for s in spreads], y=[f"{int(s):+} bps" for s in shifts],
        colorscale=SEQUENTIAL_BLUE, xgap=2, ygap=2, texttemplate=text_fmt,
        colorbar={"title": {"text": "higher = better", "side": "right"}},
        hovertemplate="Benchmark shift %{y}, spread %{x}<br>" + measure + ": " + text_fmt +
                      "<extra></extra>",
    ))
    fig = _layout(fig, f"{measure} by benchmark shift and spread ({a.sensitivity_scenario} scenario otherwise)",
                  "Benchmark shift")
    fig.update_xaxes(title="Credit spread over benchmark")
    fig.update_yaxes(tickformat=None, gridcolor="rgba(0,0,0,0)")
    return fig
