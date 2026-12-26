"""Central configuration for the AI Excel Data Cleaning Assistant.

Every tunable value lives here so the rest of the code never hard-codes limits.
Values can be overridden with environment variables (see .env.example).
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

# Load variables from a local .env file if one exists. Real secrets (API keys)
# belong in .env, which is git-ignored, never in source code.
load_dotenv()

# --- Paths -------------------------------------------------------------------
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
SAMPLE_DIR = DATA_DIR / "sample_files"
OUTPUT_DIR = BASE_DIR / "outputs"

# --- App identity ------------------------------------------------------------
APP_NAME = "AI Excel Data Cleaning Assistant"
APP_TAGLINE = "Profile, clean and validate messy spreadsheets with AI you stay in control of."
APP_VERSION = "1.0.0"

# --- File upload -------------------------------------------------------------
# Extensions we accept. .xls needs the optional `xlrd` package.
SUPPORTED_EXTENSIONS = (".csv", ".xlsx", ".xlsm", ".xls")
MAX_FILE_SIZE_MB = int(os.getenv("MAX_FILE_SIZE_MB", "50"))
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024

# --- Preview -----------------------------------------------------------------
# Only this many rows are ever sent to the browser, however large the file is.
DEFAULT_PREVIEW_ROWS = 100
MAX_PREVIEW_ROWS = 1000

# --- Type inference ----------------------------------------------------------
# How many non-missing values per column are sampled to infer its type.
TYPE_INFERENCE_SAMPLE_SIZE = 2000
# Share of values that must agree before a column gets a single type label.
TYPE_DOMINANCE_THRESHOLD = 0.90

# Text tokens that mean "no value" even though the cell is not technically empty.
MISSING_TOKENS = frozenset(
    {"", "na", "n/a", "nan", "null", "none", "nil", "-", "--", "?", "#n/a", "missing"}
)

# Text tokens that represent Boolean values.
BOOLEAN_TOKENS = frozenset({"true", "false", "yes", "no", "y", "n", "t", "f"})

# --- AI ----------------------------------------------------------------------
# "openai" uses OpenAI when a key is set; "offline" always uses the built-in rule engine (no data leaves the app).
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "openai").strip().lower()
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")


def ai_enabled() -> bool:
    """True when recommendations and plain-English requests should go to OpenAI."""
    return LLM_PROVIDER == "openai" and bool(OPENAI_API_KEY)

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-6-luna")  # OpenAI's cost-efficient model (Dec 2026)

# --- Issue detection ---------------------------------------------------------
# Missing values: share of rows above which a column's gaps are "medium"/"high".
MISSING_MEDIUM_PCT = 10.0
MISSING_HIGH_PCT = 40.0
# Outliers use Tukey's fences: below Q1 - k*IQR or above Q3 + k*IQR.
# k=3 flags only "far out" values, which avoids flooding skewed columns like salaries.
OUTLIER_IQR_MULTIPLIER = 3.0
OUTLIER_MIN_VALUES = 10  # do not look for outliers in tiny columns
# Fuzzy matching (RapidFuzz scores are 0-100).
CATEGORY_FUZZY_THRESHOLD = 85  # 'Hyderbad' vs 'Hyderabad' = 94
CATEGORY_MAX_DISTINCT = 100  # columns with more distinct values are not treated as categories
DUPLICATE_FUZZY_THRESHOLD = 92  # whole-row similarity for "possible duplicate"
FUZZY_DUPLICATE_MAX_ROWS = 5000  # above this, fuzzy row matching is skipped (needs chunking)
# Dates: plausible range for real-world business dates.
DATE_MIN_YEAR = 1900
DATE_MAX_YEAR = 2100
# How many example values / row numbers to keep per issue (keeps the UI and AI prompt small).
ISSUE_MAX_EXAMPLES = 8
ISSUE_MAX_ROWS = 500
OPENAI_TIMEOUT_SECONDS = float(os.getenv("OPENAI_TIMEOUT_SECONDS", "90"))
# Privacy: what the AI is allowed to see.
AI_SAMPLE_VALUES_PER_COLUMN = 12  # distinct example values per column, never whole columns
AI_MAX_CATEGORY_VALUES = 60  # full value list (with counts) for small categorical columns
AI_MAX_COLUMNS_PER_REQUEST = 20  # wider tables are sent in batches of columns
AI_REDACT_PERSONAL_DATA = os.getenv("AI_REDACT_PERSONAL_DATA", "true").lower() != "false"
AI_MAX_VALUE_LENGTH = 80  # long text values are truncated before sending

# --- Quality score ------------------------------------------------------------
# Weights for the overall score. They are re-normalised over the dimensions that
# apply, so a dataset with no numeric columns is not penalised for "accuracy".
QUALITY_WEIGHTS = {
    "Completeness": 0.30,
    "Uniqueness": 0.20,
    "Validity": 0.25,
    "Consistency": 0.15,
    "Accuracy": 0.10,
}

# --- History and templates -----------------------------------------------------
# Only run metadata (file name, counts, scores) and saved templates are stored;
# never the uploaded data itself.
HISTORY_ENABLED = os.getenv("HISTORY_ENABLED", "true").lower() != "false"
HISTORY_DB_PATH = Path(os.getenv("HISTORY_DB_PATH", str(DATA_DIR / "history.db")))
BATCH_MAX_FILES = 20
