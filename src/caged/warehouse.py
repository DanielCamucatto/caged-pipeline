"""Parquet files → DuckDB database with the marts the API serves."""

import hashlib
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path

import duckdb

from caged.ingest import MANIFEST
from caged.reference import TECH_FAMILIES, csv_path

MARTS = (
    "balance_national",
    "balance_by_state",
    "balance_by_sector",
    "balance_by_occupation",
    "tech_jobs",
)


class BuildError(Exception):
    pass


def build(parquet_dir: Path, db_path: Path) -> str:
    """Build the database next to db_path and swap it in atomically. Returns the build id."""
    files_glob = sorted(parquet_dir.glob("type=*/file_month=*/part.parquet"))
    if not files_glob:
        raise BuildError(f"no Parquet files under {parquet_dir}; run ingest first")
    manifest = parquet_dir / MANIFEST
    # The build id changes whenever any ingested file changes: it is the API's ETag.
    build_id = hashlib.sha256(manifest.read_bytes() if manifest.exists() else b"").hexdigest()[:16]

    db_path.parent.mkdir(parents=True, exist_ok=True)
    staged = db_path.with_name(db_path.name + ".building")
    staged.unlink(missing_ok=True)
    sql = files("caged").joinpath("sql/marts.sql").read_text()
    glob = (parquet_dir / "type=*" / "file_month=*" / "part.parquet").as_posix().replace("'", "''")

    with duckdb.connect(staged) as con:
        con.execute("BEGIN")
        for table in ("uf", "secao", "cbo"):
            con.execute(
                f"CREATE TABLE ref_{table} AS SELECT * FROM read_csv(?, header = true, all_varchar = true)",
                [str(csv_path(table))],
            )
        con.execute("CREATE TABLE ref_tech_family (code VARCHAR PRIMARY KEY, name VARCHAR)")
        con.executemany("INSERT INTO ref_tech_family VALUES (?, ?)", list(TECH_FAMILIES.items()))
        con.execute(sql.replace("$parquet", glob))
        con.execute(
            """CREATE TABLE meta AS SELECT ? AS build_id, ?::TIMESTAMPTZ AS built_at,
                   (SELECT max(vintage) FROM vintages) AS latest_vintage,
                   (SELECT min(month) FROM balance_national) AS first_month,
                   ? AS files""",
            [build_id, datetime.now(UTC), len(files_glob)],
        )
        con.execute("COMMIT")
        con.execute("CHECKPOINT")
    staged.replace(db_path)
    return build_id
