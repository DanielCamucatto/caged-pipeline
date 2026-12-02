from collections import defaultdict
from pathlib import Path

import duckdb
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from caged.ingest import ingest
from caged.layout import FileType, SourceFile
from caged.warehouse import build
from tests.synthetic import Row, write_files


def _q(db: Path, sql: str) -> list[tuple[object, ...]]:
    with duckdb.connect(db, read_only=True) as con:
        return con.execute(sql).fetchall()


def test_balance_depends_on_the_vintage(data_dir: Path) -> None:
    rows = _q(
        data_dir / "caged.duckdb",
        "SELECT vintage, month, admissions, separations, balance FROM balance_national ORDER BY 1, 2",
    )
    assert rows == [
        (202501, 202501, 3, 1, 2),  # the figure announced for January
        (202502, 202501, 4, 1, 3),  # + a late admission
        (202502, 202502, 1, 2, -1),
        (202503, 202501, 3, 1, 2),  # - a deleted admission
        (202503, 202502, 1, 2, -1),
        (202503, 202503, 2, 0, 2),
    ]


def test_state_and_sector_marts_use_all_files(data_dir: Path) -> None:
    db = data_dir / "caged.duckdb"
    assert _q(db, "SELECT state_code, state, balance FROM balance_by_state WHERE month = 202501") == [
        ("33", "Rio de Janeiro", 1),
        ("35", "São Paulo", 1),
    ]
    assert _q(db, "SELECT sector_code, balance FROM balance_by_sector WHERE month = 202503") == [("C", 2)]


def test_unknown_codes_are_kept_with_no_name(data_dir: Path) -> None:
    db = data_dir / "caged.duckdb"
    assert _q(
        db, "SELECT occupation, balance FROM balance_by_occupation WHERE occupation_code = '123456'"
    ) == [(None, -1)]


def test_tech_jobs_national_and_per_state(data_dir: Path) -> None:
    db = data_dir / "caged.duckdb"
    national = _q(
        db,
        """SELECT month, family_code, balance, median_admission_wage FROM tech_jobs
           WHERE state_code IS NULL ORDER BY 1, 2""",
    )
    # January: 4 admissions (3 on time + 1 late at 12000) - 1 deleted, 1 separation.
    # The median ignores deletions: admissions at 8000, 8000, 8000, 12000.
    assert national == [
        (202501, "2124", 2, 8000.0),
        (202502, "2124", 0, 8000.0),  # 123456 is not a tech occupation
        (202503, "3171", 2, 5000.0),
    ]
    per_state = _q(
        db, "SELECT state_code, balance FROM tech_jobs WHERE month = 202503 AND state_code IS NOT NULL"
    )
    assert per_state == [("33", 2)]


# For random files, the SQL must agree with a plain-Python reading of the definition.
_months = st.sampled_from([202501, 202502, 202503])
_rows = st.lists(st.builds(Row, month=_months, saldo=st.sampled_from([1, -1])), max_size=6)
_files = st.dictionaries(
    st.builds(SourceFile, st.sampled_from(list(FileType)), _months), _rows, min_size=1, max_size=6
)


def _reference(files: dict[SourceFile, list[Row]]) -> dict[tuple[int, int], tuple[int, int]]:
    out: dict[tuple[int, int], list[int]] = defaultdict(lambda: [0, 0])
    vintages = {f.month for f in files}
    for v in vintages:
        for f, rows in files.items():
            if f.month > v:
                continue
            sign = -1 if f.type is FileType.EXC else 1
            for r in rows:
                if r.month <= v:
                    out[(v, r.month)][0 if r.saldo == 1 else 1] += sign
    return {k: (a, s) for k, (a, s) in out.items()}


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(files=_files)
def test_vintage_balance_matches_the_definition(
    files: dict[SourceFile, list[Row]], tmp_path_factory: pytest.TempPathFactory
) -> None:
    d = tmp_path_factory.mktemp("prop")
    write_files(d / "raw", files)
    ingest(d / "raw", d / "parquet", workers=2)
    build(d / "parquet", d / "caged.duckdb")
    got = {
        (v, m): (a, s)
        for v, m, a, s in _q(
            d / "caged.duckdb", "SELECT vintage, month, admissions, separations FROM balance_national"
        )
    }
    assert got == _reference(files)
