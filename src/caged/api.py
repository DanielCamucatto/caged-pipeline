"""Read-only HTTP API over the marts."""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

import duckdb
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from pydantic import AfterValidator, BaseModel


def _year_month(value: int) -> int:
    if not (2020 <= value // 100 <= 2100 and 1 <= value % 100 <= 12):
        raise ValueError("expected a month as YYYYMM, from 202001")
    return value


YearMonth = Annotated[int, AfterValidator(_year_month)]


class Meta(BaseModel):
    build_id: str
    built_at: str
    first_month: int
    latest_vintage: int
    vintages: list[int]


class MonthBalance(BaseModel):
    month: int
    admissions: int
    separations: int
    balance: int


class Totals(BaseModel):
    admissions: int
    separations: int
    balance: int


class NationalBalance(BaseModel):
    vintage: int
    total: Totals
    months: list[MonthBalance]


class GroupBalance(BaseModel):
    code: str
    name: str | None
    admissions: int
    separations: int
    balance: int


class TechJobsRow(BaseModel):
    month: int
    family_code: str
    family: str
    state_code: str | None
    admissions: int
    separations: int
    balance: int
    median_admission_wage: float | None


class Occupation(BaseModel):
    code: str
    name: str | None
    months: list[MonthBalance]


def _one(cur: duckdb.DuckDBPyConnection, sql: str, params: list[Any]) -> tuple[Any, ...] | None:
    # fetchall, not fetchone: DuckDB 2 refuses new work on a cursor with an unfinished result.
    rows = cur.execute(sql, params).fetchall()
    return rows[0] if rows else None


def _rows(cur: duckdb.DuckDBPyConnection, sql: str, params: list[Any]) -> list[dict[str, Any]]:
    cur.execute(sql, params)
    names = [d[0] for d in cur.description or []]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def _cursor(request: Request) -> duckdb.DuckDBPyConnection:
    # One cursor per request: a DuckDB connection is not shared across threads, its cursors are.
    cur: duckdb.DuckDBPyConnection = request.app.state.con.cursor()
    return cur


Cur = Annotated[duckdb.DuckDBPyConnection, Depends(_cursor)]


def create_app(db_path: Path) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        con = duckdb.connect(db_path, read_only=True)
        app.state.con = con
        app.state.build_id = con.execute("SELECT build_id FROM meta").fetchall()[0][0]
        yield
        con.close()

    app = FastAPI(
        title="Novo Caged API",
        summary="Formal employment in Brazil, from the Ministry of Labour microdata.",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def etag(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        # The data changes only when the database is rebuilt, so the build id is a strong ETag.
        tag = f'"{request.app.state.build_id}"'
        if request.method == "GET" and request.headers.get("if-none-match") == tag:
            return Response(status_code=304, headers={"ETag": tag})
        response = await call_next(request)
        if response.status_code == 200:
            response.headers["ETag"] = tag
            response.headers["Cache-Control"] = "public, max-age=3600"
        return response

    @app.get("/health")
    def health(cur: Cur) -> dict[str, str]:
        cur.execute("SELECT 1")
        return {"status": "ok"}

    @app.get("/meta")
    def meta(cur: Cur) -> Meta:
        row = _rows(
            cur, "SELECT build_id, built_at::VARCHAR AS built_at, first_month, latest_vintage FROM meta", []
        )[0]
        vintages = [r["vintage"] for r in _rows(cur, "SELECT vintage FROM vintages ORDER BY 1", [])]
        return Meta(**row, vintages=vintages)

    def _vintage(cur: duckdb.DuckDBPyConnection, vintage: int | None) -> int:
        if vintage is None:
            return int(cur.execute("SELECT latest_vintage FROM meta").fetchall()[0][0])
        if not _one(cur, "SELECT 1 FROM vintages WHERE vintage = ?", [vintage]):
            raise HTTPException(404, f"no data published as of {vintage}; see /meta for vintages")
        return vintage

    @app.get("/balance/national")
    def balance_national(
        cur: Cur,
        start: Annotated[YearMonth, Query(description="first month, YYYYMM")] = 202001,
        end: Annotated[YearMonth | None, Query(description="last month, YYYYMM")] = None,
        vintage: Annotated[
            YearMonth | None,
            Query(description="the data as published up to this month; default: the latest"),
        ] = None,
    ) -> NationalBalance:
        """Admissions, separations and balance per month, as known at a vintage.

        With vintage equal to the month, the balance is the figure the Ministry announced
        for that month; the latest vintage includes every late declaration and deletion.
        """
        v = _vintage(cur, vintage)
        rows = _rows(
            cur,
            """SELECT month, admissions, separations, balance FROM balance_national
               WHERE vintage = ? AND month BETWEEN ? AND ? ORDER BY month""",
            [v, start, end or v],
        )
        months = [MonthBalance(**r) for r in rows]
        total = Totals(
            admissions=sum(m.admissions for m in months),
            separations=sum(m.separations for m in months),
            balance=sum(m.balance for m in months),
        )
        return NationalBalance(vintage=v, total=total, months=months)

    def _groups(
        cur: duckdb.DuckDBPyConnection, table: str, code: str, name: str, month: int
    ) -> list[GroupBalance]:
        rows = _rows(
            cur,
            f"""SELECT {code} AS code, {name} AS name, admissions, separations, balance
                FROM {table} WHERE month = ? ORDER BY balance DESC""",
            [month],
        )
        if not rows:
            raise HTTPException(404, f"no data for {month}")
        return [GroupBalance(**r) for r in rows]

    @app.get("/balance/states")
    def balance_states(cur: Cur, month: YearMonth) -> list[GroupBalance]:
        """Balance per state in one month, latest vintage, largest first."""
        return _groups(cur, "balance_by_state", "state_code", "state", month)

    @app.get("/balance/sectors")
    def balance_sectors(cur: Cur, month: YearMonth) -> list[GroupBalance]:
        """Balance per CNAE section in one month, latest vintage, largest first."""
        return _groups(cur, "balance_by_sector", "sector_code", "sector", month)

    @app.get("/tech-jobs")
    def tech_jobs(
        cur: Cur,
        start: YearMonth = 202001,
        end: YearMonth = 210012,
        state: Annotated[
            str | None, Query(pattern=r"^\d{2}$", description="IBGE state code, e.g. 35")
        ] = None,
        family: Annotated[str | None, Query(pattern=r"^\d{4}$", description="CBO family, e.g. 2124")] = None,
    ) -> list[TechJobsRow]:
        """Information technology occupations per month and CBO family, for Brazil or one state."""
        rows = _rows(
            cur,
            """SELECT month, family_code, family, state_code, admissions, separations, balance,
                      median_admission_wage
               FROM tech_jobs
               WHERE month BETWEEN ? AND ?
                 AND state_code IS NOT DISTINCT FROM ?
                 AND (? IS NULL OR family_code = ?)
               ORDER BY month, family_code""",
            [start, end, state, family, family],
        )
        return [TechJobsRow(**r) for r in rows]

    @app.get("/occupations/{code}")
    def occupation(
        cur: Cur,
        code: Annotated[str, PathParam(pattern=r"^\d{5,6}$", description="CBO occupation, e.g. 212405")],
        start: YearMonth = 202001,
        end: YearMonth = 210012,
    ) -> Occupation:
        """One CBO occupation per month, latest vintage."""
        name = _one(cur, "SELECT name FROM ref_cbo WHERE code = ?", [code])
        rows = _rows(
            cur,
            """SELECT month, admissions, separations, balance FROM balance_by_occupation
               WHERE occupation_code = ? AND month BETWEEN ? AND ? ORDER BY month""",
            [code, start, end],
        )
        if name is None and not rows:
            raise HTTPException(404, f"unknown occupation {code}")
        return Occupation(code=code, name=name[0] if name else None, months=[MonthBalance(**r) for r in rows])

    return app
