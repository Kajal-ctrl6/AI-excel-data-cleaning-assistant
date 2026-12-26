"""Shared test fixtures: small in-memory files built on the fly."""

import io

import pandas as pd
import pytest


@pytest.fixture
def csv_bytes() -> bytes:
    return (
        "Emp Name,Dept,Annual Salary,Joining Dt\n"
        "Asha Rao,Finance,\"₹50,000\",2023-01-15\n"
        " Ravi K ,FINANCE,45000,15/01/2023\n"
        "Meera,fin.,NA,\n"
    ).encode("utf-8")


@pytest.fixture
def xlsx_bytes() -> bytes:
    """A workbook with two data sheets and one empty sheet."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame({"ID": [1, 2, 3], "Name": ["a", "b", "c"]}).to_excel(writer, sheet_name="People", index=False)
        pd.DataFrame({"Region": ["N", "S"], "Sales": [10.5, 20]}).to_excel(writer, sheet_name="Sales", index=False)
        pd.DataFrame().to_excel(writer, sheet_name="Blank", index=False)
    return buf.getvalue()
