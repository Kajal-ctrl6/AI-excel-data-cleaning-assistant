"""Draw the README charts from a real run of the pipeline on the employee sample.

Run from the project folder: `python scripts/generate_readme_charts.py`

It uses the offline rule engine with every recommendation approved, so the
result is reproducible and needs no API key. Each chart is written to
`docs/images/` as an SVG in a light and a dark version.
"""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from modules import ai_engine  # noqa: E402
from modules import cleaning_engine as ce  # noqa: E402
from modules import quality_score as qs  # noqa: E402
from modules import validation_engine as ve  # noqa: E402
from modules.data_profiler import profile_dataset  # noqa: E402
from modules.file_handler import read_table  # noqa: E402
from modules.issue_detector import detect_issues, suggest_key_columns  # noqa: E402
from modules.recommendation_validator import validate_analysis  # noqa: E402

SAMPLE = ROOT / "data" / "sample_files" / "employees_messy.xlsx"
OUT = ROOT / "docs" / "images"
FONT = "system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif"
THEMES = {
    "light": {"surface": "#ffffff", "ink": "#191919", "muted": "#666666", "grid": "#e7e7e7",
              "border": "#e0e0e0", "before": "#9c9c9c", "after": "#257de0"},
    "dark": {"surface": "#191919", "ink": "#efefef", "muted": "#9c9c9c", "grid": "#303030",
             "border": "#383838", "before": "#8a8a8a", "after": "#338ced"},
}
# Readable names for the detector's checks, used as chart labels.
CHECK_LABELS = {
    "mixed_date_formats": "mixed date formats", "category_variants": "spelling and case variants",
    "formatted_numbers": "currency symbols in numbers", "numbers_stored_as_text": "numbers stored as text",
    "invalid_emails": "invalid addresses", "inconsistent_capitalisation": "inconsistent capitals",
    "leading_trailing_spaces": "stray spaces",
}
WIDTH = 860


def run_sample():
    """Profile, detect, recommend, apply and validate, exactly as the app does."""
    df = read_table(SAMPLE.name, SAMPLE.read_bytes(), "Employees").df
    profile = profile_dataset(df)
    keys = suggest_key_columns(profile)
    issues = detect_issues(df, key_columns=keys, profile=profile)
    run = ai_engine.run_analysis(df, profile, issues, ai_engine.RuleBasedProvider(), "", True)
    recs = validate_analysis(run.analysis, df, issues, source="rules").accepted
    for rec in recs:
        rec.decision = "approved"
    result = ce.apply_plan(df, recs, issues, allow_row_deletion=True)
    report = ve.validate_cleaning(df, result, recs, issues, keys)
    before = qs.compute_quality(df, issues, keys)
    after = qs.compute_quality(result.df.reset_index(drop=True), report.issues_after, keys)
    return df, issues, result, report, before, after


def text(x, y, value, fill, size=13, anchor="start", weight=400) -> str:
    return (f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" font-size="{size}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{escape(str(value))}</text>')


def frame(height: int, t: dict, title: str, subtitle: str, body: list[str], legend_shape: str) -> str:
    legend, x = [], 28
    for key, label in (("before", "Before cleaning"), ("after", "After cleaning")):
        legend.append(f'<circle cx="{x + 5}" cy="88" r="5" fill="{t[key]}"/>' if legend_shape == "dot"
                      else f'<rect x="{x}" y="83" width="10" height="10" rx="2" fill="{t[key]}"/>')
        legend.append(text(x + 17, 92.5, label, t["muted"]))
        x += 145
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height}" width="{WIDTH}" height="{height}" '
        f'font-family="{FONT}" role="img" aria-label="{escape(title)}">',
        f'<rect x=".5" y=".5" width="{WIDTH - 1}" height="{height - 1}" rx="10" fill="{t["surface"]}" stroke="{t["border"]}"/>',
        text(28, 38, title, t["ink"], 18, weight=600), text(28, 61, subtitle, t["muted"]),
        *legend, *body, "</svg>", ""])


def score_chart(t: dict, before, after) -> str:
    """Dumbbell chart: one row per dimension, before and after."""
    rows = [("Overall score", before.overall, after.overall)]
    rows += [(d, before.dimensions[d], after.dimensions[d]) for d in before.dimensions
             if before.dimensions[d] is not None]
    left, right, top, step = 190, WIDTH - 110, 124, 42
    low = min(min(b, a) for _, b, a in rows) // 5 * 5 - 5
    x = lambda v: left + (v - low) / (100 - low) * (right - left)  # noqa: E731
    bottom = top + step * len(rows)
    body = []
    for tick in range(int(low), 101, 5):
        body.append(f'<line x1="{x(tick):.1f}" x2="{x(tick):.1f}" y1="{top}" y2="{bottom}" stroke="{t["grid"]}"/>')
        body.append(text(x(tick), bottom + 20, tick, t["muted"], 12, "middle"))
    for n, (name, b, a) in enumerate(rows):
        y, weight = top + step * (n + 0.5), 600 if n == 0 else 400
        body.append(text(28, y + 4.5, name, t["ink"], 14, weight=weight))
        body.append(f'<line x1="{x(b):.1f}" x2="{x(a):.1f}" y1="{y}" y2="{y}" stroke="{t["muted"]}" stroke-width="2"/>')
        for key, v in (("before", b), ("after", a)):
            body.append(f'<circle cx="{x(v):.1f}" cy="{y}" r="6" fill="{t[key]}" stroke="{t["surface"]}" stroke-width="2"/>')
        if abs(x(a) - x(b)) > 14:
            sign = 1 if a > b else -1
            body.append(text(x(b) - 12 * sign, y + 4.5, f"{b:.1f}", t["muted"], 13, "end" if sign > 0 else "start"))
            body.append(text(x(a) + 12 * sign, y + 4.5, f"{a:.1f}", t["ink"], 13, "start" if sign > 0 else "end", 600))
        else:  # the dots overlap: one label for both
            label = f"{b:.1f}, no change" if a == b else f"{b:.1f} → {a:.1f}"
            body.append(text(max(x(a), x(b)) + 12, y + 4.5, label, t["muted"]))
    subtitle = f"Employee sample, score out of 100. The axis starts at {int(low)} to make the differences visible."
    return frame(bottom + 40, t, f"Data quality score: {before.overall} before, {after.overall} after", subtitle, body, "dot")


def problems_chart(t: dict, issues, status) -> str:
    """Paired bars: affected cells per problem, before and after."""
    after_by_id = dict(zip(status["ID"], status["After"]))
    chosen = sorted((i for i in issues if i.check in CHECK_LABELS), key=lambda i: -i.affected_count)[:8]
    left, right, top, step = 340, WIDTH - 70, 118, 44
    longest = max(i.affected_count for i in chosen)
    body = []
    for n, issue in enumerate(chosen):
        y = top + step * n
        label = f"{issue.column.replace('_', ' ')}: {CHECK_LABELS[issue.check]}"
        body.append(text(left - 14, y + 20.5, label, t["ink"], 13, "end"))
        for key, count, dy in (("before", issue.affected_count, 1), ("after", int(after_by_id[issue.id]), 17)):
            w = count / longest * (right - left)
            if w:
                r = min(4, w)
                body.append(f'<path d="M{left} {y + dy}h{w - r:.1f}a{r} {r} 0 0 1 {r} {r}v{14 - 2 * r}a{r} {r} 0 0 1 -{r} {r}h-{w - r:.1f}z" fill="{t[key]}"/>')
            body.append(text(left + w + 7, y + dy + 11.5, count, t["ink"] if key == "after" else t["muted"], 12))
    bottom = top + step * len(chosen)
    body.append(f'<line x1="{left}" x2="{left}" y1="{top - 4}" y2="{bottom - 8}" stroke="{t["muted"]}"/>')
    return frame(bottom + 14, t, "Cells affected by the most common formatting problems",
                 "Employee sample. Invalid emails are flagged for a person, because fixing them would mean guessing.",
                 body, "square")


def main() -> None:
    df, issues, result, report, before, after = run_sample()
    OUT.mkdir(parents=True, exist_ok=True)
    for name, theme in THEMES.items():
        (OUT / f"quality-score-{name}.svg").write_text(score_chart(theme, before, after), encoding="utf-8")
        (OUT / f"problems-{name}.svg").write_text(problems_chart(theme, issues, report.issue_status), encoding="utf-8")
    print(f"Rows {len(df)} -> {len(result.df)}; score {before.overall} -> {after.overall}; "
          f"{len(result.applied_ids)} steps; {len(result.changes)} logged changes; {len(issues)} issues: "
          f"{report.issue_status['Status'].value_counts().to_dict()}")


if __name__ == "__main__":
    main()
