"""Tests for modules/file_handler.py."""

import pandas as pd
import pytest

from config import settings
from modules import file_handler as fh


class TestValidation:
    def test_rejects_unsupported_extension(self):
        with pytest.raises(fh.FileHandlingError, match="not a supported file type"):
            fh.inspect_file("report.pdf", b"%PDF-1.4")

    def test_rejects_empty_file(self):
        with pytest.raises(fh.FileHandlingError, match="empty"):
            fh.inspect_file("data.csv", b"")

    def test_rejects_whitespace_only_csv(self):
        with pytest.raises(fh.FileHandlingError, match="blank"):
            fh.inspect_file("data.csv", b"   \n\n  ")

    def test_rejects_oversized_file(self, monkeypatch):
        monkeypatch.setattr(settings, "MAX_FILE_SIZE_BYTES", 10)
        with pytest.raises(fh.FileHandlingError, match="limit"):
            fh.inspect_file("data.csv", b"a,b\n1,2\n3,4\n")

    def test_extension_is_case_insensitive(self, csv_bytes):
        assert fh.inspect_file("DATA.CSV", csv_bytes).file_type == "csv"


class TestCsv:
    def test_reads_values_exactly_as_written(self, csv_bytes):
        ds = fh.read_table("emp.csv", csv_bytes)
        assert ds.n_rows == 3 and ds.n_cols == 4
        assert list(ds.df.columns) == ["Emp Name", "Dept", "Annual Salary", "Joining Dt"]
        # Nothing is cleaned on read: spaces, currency and "NA" survive untouched.
        assert ds.df.loc[1, "Emp Name"] == " Ravi K "
        assert ds.df.loc[0, "Annual Salary"] == "₹50,000"
        assert ds.df.loc[2, "Annual Salary"] == "NA"
        assert ds.sheet_name is None

    def test_detects_semicolon_delimiter(self):
        data = b"a;b;c\n1;2;3\n4;5;6\n"
        ds = fh.read_table("semi.csv", data)
        assert list(ds.df.columns) == ["a", "b", "c"]
        assert any("separator" in w for w in ds.warnings)

    def test_falls_back_to_non_utf8_encoding(self):
        data = "name,city\nJosé,Málaga\n".encode("cp1252")
        ds = fh.read_table("latin.csv", data)
        assert ds.df.loc[0, "name"] == "José"
        assert any("encoding" in w for w in ds.warnings)

    def test_header_only_csv_has_no_rows(self):
        with pytest.raises(fh.FileHandlingError, match="No data rows"):
            fh.read_table("hdr.csv", b"a,b,c\n")

    def test_drops_fully_empty_rows(self):
        ds = fh.read_table("gaps.csv", b"a,b\n1,2\n,\n3,4\n")
        assert ds.n_rows == 2
        assert any("empty row" in w for w in ds.warnings)

    def test_ragged_rows_give_friendly_error(self):
        with pytest.raises(fh.FileHandlingError, match="could not be parsed"):
            fh.read_table("bad.csv", b"a,b\n1,2\n3,4,5,6\n")


class TestExcel:
    def test_lists_all_sheets(self, xlsx_bytes):
        info = fh.inspect_file("book.xlsx", xlsx_bytes)
        assert info.file_type == "excel"
        assert info.sheet_names == ["People", "Sales", "Blank"]

    def test_reads_first_sheet_by_default(self, xlsx_bytes):
        ds = fh.read_table("book.xlsx", xlsx_bytes)
        assert ds.sheet_name == "People"
        assert ds.df["Name"].tolist() == ["a", "b", "c"]

    def test_reads_selected_sheet_with_native_types(self, xlsx_bytes):
        ds = fh.read_table("book.xlsx", xlsx_bytes, "Sales")
        assert ds.df.shape == (2, 2)
        assert ds.df.loc[0, "Sales"] == 10.5

    def test_empty_sheet_gives_friendly_error(self, xlsx_bytes):
        with pytest.raises(fh.FileHandlingError, match="No data rows"):
            fh.read_table("book.xlsx", xlsx_bytes, "Blank")

    def test_unknown_sheet(self, xlsx_bytes):
        with pytest.raises(fh.FileHandlingError, match="not found"):
            fh.read_table("book.xlsx", xlsx_bytes, "Nope")

    def test_corrupted_workbook(self):
        with pytest.raises(fh.FileHandlingError, match="corrupted"):
            fh.inspect_file("broken.xlsx", b"this is not a zip file at all")

    def test_original_values_not_modified(self, xlsx_bytes):
        ds = fh.read_table("book.xlsx", xlsx_bytes, "People")
        assert ds.df["ID"].tolist() == [1, 2, 3]


def test_sample_workbook_loads():
    path = settings.SAMPLE_DIR / "employees_messy.xlsx"
    if not path.exists():
        pytest.skip("Run scripts/generate_sample_data.py first")
    info = fh.inspect_file(path.name, path.read_bytes())
    assert info.sheet_names == ["Employees", "Departments", "Notes"]
    ds = fh.read_table(path.name, path.read_bytes(), "Employees")
    assert "Annual_Salary" in ds.df.columns and ds.n_rows > 100


def test_preview_caps_rows():
    df = pd.DataFrame({"x": range(5000)})
    assert len(fh.preview(df, 50)) == 50
    assert len(fh.preview(df, 10**6)) == settings.MAX_PREVIEW_ROWS
