"""The marts must reproduce the Ministry's announcements to the unit.

Needs the real data (`caged update`, about 12 GB of downloads), so it is skipped
when data/caged.duckdb does not exist. Sources: the Ministry's executive
summaries ("sumário executivo") for each release, on gov.br.
"""

import os
from pathlib import Path

import duckdb
import pytest

DB = Path(os.environ.get("CAGED_DATA_DIR", "data")) / "caged.duckdb"

pytestmark = [
    pytest.mark.data,
    pytest.mark.skipif(not DB.exists(), reason="needs the real data: run `caged update` first"),
]

# (month, admissions, separations, balance) as announced for that month: vintage = month.
MONTHLY = [
    (202412, None, None, -535_547),
    (202501, None, None, 137_303),
    (202502, 2_579_192, 2_147_197, 431_995),
    (202509, 2_292_492, 2_079_490, 213_002),
    (202609, None, None, 121_305),
]

# (year, vintage, admissions, separations, balance). The yearly release in January uses the
# data published up to December; the same year is revised by later files.
YEARLY = [
    (2023, 202312, 23_257_812, 21_774_214, 1_483_598),  # release of January 2024
    (2023, 202412, None, None, 1_454_124),  # 2023 as compared in the release of January 2025
    (2024, 202412, None, None, 1_693_673),
    (2025, 202512, None, None, 1_279_498),
]


@pytest.fixture(scope="module")
def con() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(DB, read_only=True)


@pytest.mark.parametrize(("month", "admissions", "separations", "balance"), MONTHLY)
def test_monthly_release(
    con: duckdb.DuckDBPyConnection, month: int, admissions: int | None, separations: int | None, balance: int
) -> None:
    row = con.execute(
        "SELECT admissions, separations, balance FROM balance_national WHERE vintage = ? AND month = ?",
        [month, month],
    ).fetchone()
    assert row is not None
    assert row[2] == balance
    if admissions is not None:
        assert row[:2] == (admissions, separations)


@pytest.mark.parametrize(("year", "vintage", "admissions", "separations", "balance"), YEARLY)
def test_yearly_release(
    con: duckdb.DuckDBPyConnection,
    year: int,
    vintage: int,
    admissions: int | None,
    separations: int | None,
    balance: int,
) -> None:
    row = con.execute(
        """SELECT sum(admissions), sum(separations), sum(balance) FROM balance_national
           WHERE vintage = ? AND month // 100 = ?""",
        [vintage, year],
    ).fetchone()
    assert row is not None
    assert row[2] == balance
    if admissions is not None:
        assert row[:2] == (admissions, separations)
