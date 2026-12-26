"""Tests for templates, history (SQLite) and the batch pipeline."""

import io
import zipfile

import openpyxl
import pandas as pd
import pytest

from config import settings
from modules import history, pipeline
from modules import templates as tp
from modules.schemas import Recommendation


def R(action, column=None, rid="R001", decision="approved", **kw):
    return Recommendation(id=rid, source="rules", column=column, issue="t", action=action, confidence=0.9,
                          decision=decision, **kw)


@pytest.fixture
def template():
    recs = [R("trim_whitespace", "City", "R001"),
            R("standardize_categories", "Dept", "R002", mapping={"FINANCE": "Finance", "Fin.": "Finance"}),
            R("convert_to_numeric", "Amount", "R003"),
            R("remove_exact_duplicates", None, "R004"),
            R("flag_outliers", "Amount", "R005", decision="rejected")]
    return tp.from_recommendations("Monthly", recs, "desc", "jan.csv", ["ID"])


def _csv(rows: list[str]) -> bytes:
    return ("ID,City,Dept,Amount\n" + "\n".join(rows) + "\n").encode()


def test_template_keeps_only_approved_steps_and_round_trips(template):
    assert [s.action for s in template.steps] == ["trim_whitespace", "standardize_categories", "convert_to_numeric",
                                                  "remove_exact_duplicates"]
    again = tp.from_json(tp.to_json(template))
    assert again == template
    assert {m.from_value for m in again.steps[1].mapping} == {"FINANCE", "Fin."}


def test_bad_template_file_is_rejected():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        tp.from_json('{"name": "x", "steps": [{"action": "run_python"}]}')


def test_history_and_templates_in_sqlite(tmp_path, template, monkeypatch):
    db = tmp_path / "h.db"
    history.record_run(file_name="a.csv", sheet_name=None, mode="interactive", rows_before=10, rows_after=9,
                       issues_detected=5, issues_remaining=2, steps_applied=3, score_before=80, score_after=95, path=db)
    runs = history.list_runs(path=db)
    assert runs.loc[0, "File"] == "a.csv" and runs.loc[0, "Score after"] == 95
    history.save_template(template, path=db)
    with pytest.raises(ValueError, match="already exists"):
        history.save_template(template, path=db)
    history.save_template(template, overwrite=True, path=db)
    assert [t.name for t in history.list_templates(path=db)] == ["Monthly"]
    history.delete_template("Monthly", path=db)
    assert history.list_templates(path=db) == []
    history.clear_runs(path=db)
    assert history.list_runs(path=db).empty
    monkeypatch.setattr(settings, "HISTORY_ENABLED", False)
    assert history.record_run(file_name="b", sheet_name=None, mode="batch", rows_before=1, rows_after=1,
                              issues_detected=0, issues_remaining=0, steps_applied=0, score_before=1,
                              score_after=1, path=db) is None


def test_template_on_next_months_file(template):
    df = pd.read_csv(io.BytesIO(_csv(["1,Pune ,FINANCE,\"₹1,000\"", "2,Delhi,Fin.,2000", "2,Delhi,Fin.,2000",
                                      "3,Pune,HR,3000"])), dtype=str, keep_default_na=False)
    out = pipeline.run_template_on_table(df, template, "feb.csv")
    assert out.ok and out.rows_before == 4 and out.rows_after == 3
    wb = openpyxl.load_workbook(io.BytesIO(out.workbook))
    cleaned = list(wb["Cleaned_Data"].values)
    assert cleaned[1] == ("1", "Pune", "Finance", 1000)


def test_template_respects_no_deletion(template):
    template.allow_row_deletion = False
    df = pd.DataFrame({"ID": ["1", "1"], "City": ["Pune", "Pune"], "Dept": ["HR", "HR"], "Amount": ["1", "1"]})
    out = pipeline.run_template_on_table(df, template, "x.csv")
    assert out.rows_after == 2


def test_batch_continues_after_a_bad_file(template):
    files = [("good.csv", _csv(["1,Pune ,FINANCE,10", "2,Delhi,HR,20"])),
             ("broken.xlsx", b"not a workbook"),
             ("other.csv", b"Region,Sales\nNorth,10\nSouth,20\n")]
    outcomes = pipeline.run_batch(files, template)
    assert [o.ok for o in outcomes] == [True, False, True]
    assert "corrupted" in outcomes[1].error
    assert outcomes[2].steps_applied == 0 and outcomes[2].steps_skipped  # columns absent -> steps skipped, not forced
    summary = pipeline.summary_frame(outcomes)
    assert list(summary["Status"]) == ["Cleaned", "Failed", "Cleaned"]
    with zipfile.ZipFile(io.BytesIO(pipeline.batch_zip(outcomes))) as z:
        assert sorted(z.namelist()) == ["batch_summary.csv", "good_cleaned.xlsx", "other_cleaned.xlsx"]
