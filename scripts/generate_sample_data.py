"""Generate synthetic, intentionally messy datasets for testing.

Run from the project root:

    python scripts/generate_sample_data.py

Creates in data/sample_files/:
    employees_messy.xlsx  - workbook with Employees, Departments and Notes sheets
    employees_messy.csv   - the Employees sheet as CSV
    sales_messy.csv       - a sales dataset with its own problems

Every name, email and number is made up. The random seed is fixed, so the files
are identical every time and tests can rely on them.
"""

from __future__ import annotations

import random
import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from config.settings import SAMPLE_DIR  # noqa: E402

FIRST = ["Aarav", "Diya", "Kabir", "Meera", "Rohan", "Ananya", "Vikram", "Isha", "Arjun", "Sneha",
         "Neha", "Rahul", "Priya", "Karan", "Pooja", "Siddharth", "Tara", "Nikhil", "Riya", "Aditya"]
LAST = ["Sharma", "Patel", "Iyer", "Kulkarni", "Deshmukh", "Reddy", "Nair", "Joshi", "Gupta", "Menon"]

# Canonical value -> messy variants that will be mixed in.
DEPARTMENTS = {
    "Finance": ["FINANCE", "finance", "Fin.", "Fin", " Finance"],
    "Human Resources": ["HR", "hr", "Human resources", "H.R."],
    "Sales": ["SALES", "sales ", "Sale"],
    "Engineering": ["Engg", "engineering", "ENGINEERING", "Engineering "],
    "Operations": ["Ops", "operations", "Operation"],
}
LOCATIONS = {
    "Pune": ["pune", "PUNE", "Pune ", "Puné", "Poona"],
    "Mumbai": ["Mumbai ", "mumbai", "Mumbaai", "Bombay"],
    "Bengaluru": ["Bangalore", "Bengaluru ", "Banglore", "bengaluru"],
    "Hyderabad": ["Hyderbad", "hyderabad", "HYDERABAD"],
    "Chennai": ["chennai", "Chenai"],
}
STATUSES = {"Active": ["active", "ACTIVE", "Y"], "On Leave": ["on leave", "Leave"], "Resigned": ["resigned", "Left"]}


def messy(rng: random.Random, canonical: str, variants: list[str], p: float = 0.35) -> str:
    """Return the canonical value, or (with probability p) a messy variant."""
    return rng.choice(variants) if rng.random() < p else canonical


def messy_date(rng: random.Random, d: date) -> object:
    """Format a date in one of several styles, or return an invalid value."""
    r = rng.random()
    if r < 0.30:
        return d.strftime("%Y-%m-%d")
    if r < 0.50:
        return d.strftime("%d/%m/%Y")
    if r < 0.65:
        return d.strftime("%m-%d-%Y")
    if r < 0.78:
        return d.strftime("%d-%b-%Y")
    if r < 0.88:
        return d.strftime("%B %d, %Y")
    if r < 0.93:
        return pd.Timestamp(d)  # a real Excel date cell
    return rng.choice(["31/02/2021", "2023-13-05", "not available", "00/00/0000", ""])


def messy_salary(rng: random.Random, value: int) -> object:
    r = rng.random()
    if r < 0.40:
        return value
    if r < 0.55:
        return f"₹{value:,}"
    if r < 0.65:
        return f"{value:,}"
    if r < 0.72:
        return f"Rs. {value}"
    if r < 0.78:
        return str(value)
    if r < 0.82:
        return f"{value / 100000:.1f} lakh"
    if r < 0.86:
        return -value  # unexpected negative
    if r < 0.89:
        return value * 100  # outlier (typo with extra zeros)
    if r < 0.94:
        return rng.choice(["TBD", "confidential", "N/A"])
    return None


def messy_email(rng: random.Random, first: str, last: str) -> object:
    good = f"{first.lower()}.{last.lower()}@example.com"
    r = rng.random()
    if r < 0.75:
        return good
    if r < 0.82:
        return good.replace("@", "")
    if r < 0.87:
        return good.replace(".com", "")
    if r < 0.91:
        return f" {good.upper()} "
    if r < 0.95:
        return good.replace("@", "@@")
    return None


def build_employees(rng: random.Random, n: int = 120) -> pd.DataFrame:
    rows = []
    for i in range(1, n + 1):
        first, last = rng.choice(FIRST), rng.choice(LAST)
        dept = rng.choice(list(DEPARTMENTS))
        loc = rng.choice(list(LOCATIONS))
        status = rng.choice(list(STATUSES))
        joined = date(2015, 1, 1) + timedelta(days=rng.randint(0, 3600))
        name = f"{first} {last}"
        if rng.random() < 0.15:
            name = rng.choice([name.upper(), name.lower(), f"  {name}", f"{first}  {last}"])
        rows.append({
            "Employee_ID": None if rng.random() < 0.05 else f"EMP{i:04d}",
            "Employee_Name": name,
            "Department": messy(rng, dept, DEPARTMENTS[dept]),
            "Joining_Date": messy_date(rng, joined),
            "Annual_Salary": messy_salary(rng, rng.randrange(300000, 2500000, 5000)),
            "Location": messy(rng, loc, LOCATIONS[loc]),
            "Email": messy_email(rng, first, last),
            "Employment_Status": None if rng.random() < 0.08 else messy(rng, status, STATUSES[status], 0.3),
        })
    df = pd.DataFrame(rows)
    # Exact duplicates and near-duplicates (same person, slightly different text).
    exact = df.sample(6, random_state=1)
    near = df.sample(4, random_state=2).copy()
    near["Employee_Name"] = near["Employee_Name"].str.upper()
    near["Location"] = near["Location"].astype(str) + " "
    df = pd.concat([df, exact, near], ignore_index=True)
    return df.sample(frac=1, random_state=3).reset_index(drop=True)


def build_sales(rng: random.Random, n: int = 200) -> pd.DataFrame:
    regions = {"North": ["north", "NORTH", "N."], "South": ["south", "Sth"], "West": ["west", "W"], "East": ["east "]}
    products = ["Laptop", "Monitor", "Keyboard", "Mouse", "Headset"]
    rows = []
    for i in range(1, n + 1):
        region = rng.choice(list(regions))
        qty = rng.randint(1, 40)
        price = rng.choice([45000, 12000, 1500, 800, 3500])
        d = date(2024, 1, 1) + timedelta(days=rng.randint(0, 364))
        rows.append({
            "Order_ID": f"SO-{10000 + i}",
            "Order_Date": messy_date(rng, d),
            "Customer": f"Customer {rng.randint(1, 60):03d}",
            "Region": messy(rng, region, regions[region]),
            "Product": rng.choice(products) if rng.random() > 0.1 else rng.choice(products).lower() + " ",
            "Quantity": qty if rng.random() > 0.05 else rng.choice(["ten", "-3", ""]),
            "Unit_Price": price if rng.random() > 0.3 else f"${price:,.2f}",
            "Paid": rng.choice(["Yes", "No", "Y", "N", "TRUE", "false", "yes", ""]),
        })
    df = pd.DataFrame(rows)
    return pd.concat([df, df.sample(5, random_state=4)], ignore_index=True)


def main() -> None:
    rng = random.Random(7)
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    employees = build_employees(rng)
    sales = build_sales(rng)
    departments = pd.DataFrame({
        "Department": list(DEPARTMENTS),
        "Cost_Centre": ["CC-100", "CC-200", "CC-300", "CC-400", "CC-500"],
    })
    notes = pd.DataFrame({"Notes": [
        "Synthetic data for testing the AI Excel Data Cleaning Assistant.",
        "All names, emails and figures are fictitious.",
    ]})

    xlsx_path = SAMPLE_DIR / "employees_messy.xlsx"
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        employees.to_excel(writer, sheet_name="Employees", index=False)
        departments.to_excel(writer, sheet_name="Departments", index=False)
        notes.to_excel(writer, sheet_name="Notes", index=False)

    employees.to_csv(SAMPLE_DIR / "employees_messy.csv", index=False)
    sales.to_csv(SAMPLE_DIR / "sales_messy.csv", index=False)
    print(f"Wrote {len(employees)} employee rows and {len(sales)} sales rows to {SAMPLE_DIR}")


if __name__ == "__main__":
    main()
