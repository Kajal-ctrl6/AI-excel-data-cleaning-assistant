"""One-step mode: the clean.py script and pipeline.run_auto_on_table."""

import io
import shutil

import openpyxl
import pandas as pd

import clean
from config import settings
from modules import pipeline


def _cleaned(path):
    return pd.read_excel(path, sheet_name="Cleaned_Data", dtype=object)


def test_file_in_cleaned_workbook_out(tmp_path):
    src = tmp_path / "employees_messy.xlsx"
    shutil.copy(settings.SAMPLE_DIR / src.name, src)
    before = src.read_bytes()
    assert clean.main([str(src)]) == 0
    assert src.read_bytes() == before
    out = tmp_path / "employees_messy_Employees_cleaned.xlsx"
    assert list(tmp_path.glob("*_cleaned.xlsx")) == [out]  # the other sheets are already clean
    assert "Cleaned_Data" in openpyxl.load_workbook(out).sheetnames
    assert len(_cleaned(out)) < len(pd.read_excel(src))


def test_never_overwrites_an_earlier_result(tmp_path, csv_bytes):
    src = tmp_path / "a.csv"
    src.write_bytes(csv_bytes)
    clean.main([str(src)])
    clean.main([str(src)])
    assert (tmp_path / "a_cleaned.xlsx").exists() and (tmp_path / "a_cleaned_2.xlsx").exists()


def test_every_messy_worksheet_is_cleaned_and_blank_ones_skipped(tmp_path):
    src = tmp_path / "book.xlsx"
    with pd.ExcelWriter(src) as writer:
        for sheet in ("People", "Sales"):
            pd.DataFrame({"Name": [" a", "b ", "c"]}).to_excel(writer, sheet_name=sheet, index=False)
        pd.DataFrame().to_excel(writer, sheet_name="Blank", index=False)
    assert clean.main([str(src)]) == 0
    assert sorted(p.name for p in tmp_path.glob("*_cleaned.xlsx")) == ["book_People_cleaned.xlsx", "book_Sales_cleaned.xlsx"]


def test_bad_file_is_reported_and_others_still_run(tmp_path, csv_bytes, capsys):
    good = tmp_path / "good.csv"
    good.write_bytes(csv_bytes)
    assert clean.main([str(tmp_path / "missing.csv"), str(good)]) == 1
    assert "Could not clean" in capsys.readouterr().out
    assert (tmp_path / "good_cleaned.xlsx").exists()


def test_ambiguous_dates_wait_for_an_answer():
    df = pd.DataFrame({"Joined": ["05/04/2023", "06/07/2023", "2023-01-15", "08/09/2023"]})
    out = pipeline.run_auto_on_table(df, "d.csv")
    assert [r.action for r in out.to_review] == ["standardize_date"]
    assert _cleaned(io.BytesIO(out.workbook))["Joined"][0] == "05/04/2023"
    answered = pipeline.run_auto_on_table(df, "d.csv", date_order="day_first")
    assert not answered.to_review
    assert str(_cleaned(io.BytesIO(answered.workbook))["Joined"][0])[:10] == "2023-04-05"


def test_duplicates_can_be_kept(tmp_path):
    src = tmp_path / "d.csv"
    src.write_text("Name,City\nAsha,Pune\nAsha,Pune\nRavi,Delhi\n")
    clean.main([str(src), "--keep-duplicates"])
    assert len(_cleaned(tmp_path / "d_cleaned.xlsx")) == 3


def test_likely_fixes_only_on_request():
    df = pd.read_csv(settings.SAMPLE_DIR / "employees_messy.csv", dtype=str, keep_default_na=False)
    careful = pipeline.run_auto_on_table(df, "e.csv")
    assert "Hyderbad" in set(_cleaned(io.BytesIO(careful.workbook))["Location"])
    likely = pipeline.run_auto_on_table(df, "e.csv", fix_likely=True)
    assert "Hyderbad" not in set(_cleaned(io.BytesIO(likely.workbook))["Location"])
