"""Plotly chart builders with one consistent, quiet style.

All charts here show a single measure, so they use a single hue and no legend;
identity comes from the axis labels. Hover tooltips carry exact values.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

SERIES = "#257de0"  # single-series blue
TEXT = "#191919"
TEXT_MUTED = "#666666"
GRID = "#ececec"
FONT = "Inter, -apple-system, Segoe UI, Roboto, sans-serif"


def _base_layout(fig: go.Figure, title: str, height: int) -> go.Figure:
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color=TEXT), x=0, xanchor="left"),
        height=height,
        margin=dict(l=8, r=16, t=48, b=8),
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        font=dict(family=FONT, size=12, color=TEXT_MUTED),
        showlegend=False,
        bargap=0.35,
        hoverlabel=dict(bgcolor="#ffffff", bordercolor=GRID, font=dict(color=TEXT, family=FONT)),
    )
    fig.update_xaxes(gridcolor=GRID, zeroline=False, linecolor=GRID)
    fig.update_yaxes(gridcolor="rgba(0,0,0,0)", zeroline=False, linecolor=GRID, automargin=True)
    return fig


def _hbar(labels: list[str], values: list[float], hover: list[str], title: str, x_title: str,
          x_format: str | None = None, x_range: list[float] | None = None) -> go.Figure:
    fig = go.Figure(go.Bar(
        x=values, y=labels, orientation="h",
        marker=dict(color=SERIES, cornerradius=4),
        hovertext=hover, hoverinfo="text",
    ))
    height = max(220, 36 * len(labels) + 90)
    _base_layout(fig, title, height)
    fig.update_xaxes(title_text=x_title, tickformat=x_format, range=x_range)
    fig.update_yaxes(autorange="reversed")
    return fig


def missing_by_column(summary: pd.DataFrame) -> go.Figure:
    """Share of missing cells per column, largest first."""
    data = summary.sort_values("Missing %", ascending=False)
    hover = [f"<b>{c}</b><br>{m:,} missing ({p:.1%})" for c, m, p in
             zip(data["Column"], data["Missing"], data["Missing %"])]
    top = max(0.05, float(data["Missing %"].max()) * 1.15)
    return _hbar(data["Column"].tolist(), data["Missing %"].tolist(), hover,
                 "Missing values by column", "Share of rows missing", ".0%", [0, top])


def uniqueness_by_column(summary: pd.DataFrame) -> go.Figure:
    """Distinct values as a share of non-missing values. 100% suggests an ID column."""
    data = summary.copy()
    data["Uniqueness"] = (data["Unique"] / data["Non-missing"].where(data["Non-missing"] > 0)).fillna(0)
    data = data.sort_values("Uniqueness", ascending=False)
    hover = [f"<b>{c}</b><br>{u:,} distinct of {n:,} values ({r:.0%})" for c, u, n, r in
             zip(data["Column"], data["Unique"], data["Non-missing"], data["Uniqueness"])]
    return _hbar(data["Column"].tolist(), data["Uniqueness"].tolist(), hover,
                 "Distinct values by column", "Distinct ÷ non-missing values", ".0%", [0, 1.05])


def top_values(values: list[tuple[str, int]], column: str, total: int) -> go.Figure:
    """Most frequent values of one column."""
    labels = [repr(v) if v != v.strip() else v for v, _ in values]  # show stray spaces
    counts = [n for _, n in values]
    hover = [f"<b>{lab}</b><br>{n:,} rows ({n / total:.1%})" for lab, n in zip(labels, counts)]
    return _hbar(labels, counts, hover, f"Most frequent values in {column}", "Rows")


def issues_by_category(table: pd.DataFrame) -> go.Figure:
    """Number of issues and affected cells per issue category."""
    grouped = table.groupby("Category").agg(Issues=("ID", "count"), Affected=("Affected", "sum")).reset_index()
    grouped = grouped.sort_values("Issues", ascending=False)
    hover = [f"<b>{c}</b><br>{i} issue(s) · {a:,} cells/rows affected" for c, i, a in
             zip(grouped["Category"], grouped["Issues"], grouped["Affected"])]
    fig = _hbar(grouped["Category"].tolist(), grouped["Issues"].tolist(), hover, "Issues by category", "Issues")
    fig.update_xaxes(dtick=1 if grouped["Issues"].max() <= 10 else None)
    return fig


BEFORE = "#a3a3a3"  # neutral grey: the baseline recedes, the result stands out


def _grouped_hbar(labels: list[str], before: list, after: list | None, title: str, x_title: str,
                  x_range: list[float] | None = None, fmt: str = "{:.1f}") -> go.Figure:
    fig = go.Figure()
    fig.add_trace(go.Bar(y=labels, x=before, name="Before", orientation="h",
                         marker=dict(color=BEFORE, cornerradius=4),
                         text=[fmt.format(v) if v is not None else "n/a" for v in before], textposition="outside",
                         hovertemplate="<b>%{y}</b><br>Before: %{x}<extra></extra>"))
    if after is not None:
        fig.add_trace(go.Bar(y=labels, x=after, name="After", orientation="h",
                             marker=dict(color=SERIES, cornerradius=4),
                             text=[fmt.format(v) if v is not None else "n/a" for v in after], textposition="outside",
                             hovertemplate="<b>%{y}</b><br>After: %{x}<extra></extra>"))
    _base_layout(fig, title, max(260, 64 * len(labels) + 90))
    fig.update_layout(barmode="group", bargroupgap=0.12, showlegend=after is not None,
                      legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="right", x=1),
                      uniformtext=dict(minsize=10, mode="hide"))
    fig.update_traces(textfont=dict(color=TEXT, size=11), cliponaxis=False)
    fig.update_xaxes(title_text=x_title, range=x_range)
    fig.update_yaxes(autorange="reversed")
    return fig


def quality_comparison(table: pd.DataFrame) -> go.Figure:
    """Quality score per dimension, before vs after."""
    data = table.dropna(subset=["Before"])
    after = data["After"].tolist() if "After" in data else None
    return _grouped_hbar(data["Dimension"].tolist(), data["Before"].tolist(), after,
                         "Quality score by dimension", "Score (0-100)", [0, 112])


def issues_comparison(before: pd.Series, after: pd.Series | None) -> go.Figure:
    """Affected cells/rows per issue category, before vs after."""
    cats = before.index.tolist()
    b = [int(before.get(c, 0)) for c in cats]
    a = [int(after.get(c, 0)) for c in cats] if after is not None else None
    top = max(b + (a or [0]) + [1]) * 1.18
    return _grouped_hbar(cats, b, a, "Affected cells by issue category", "Cells or rows affected", [0, top], "{:,.0f}")


def column_scores(per_column: pd.DataFrame, title: str) -> go.Figure:
    data = per_column.sort_values("Column score")
    hover = [f"<b>{c}</b><br>Score {s:.1f}" for c, s in zip(data["Column"], data["Column score"])]
    fig = _hbar(data["Column"].tolist(), data["Column score"].tolist(), hover, title, "Column score (0-100)",
                None, [0, 105])
    fig.update_yaxes(autorange=True)
    return fig
