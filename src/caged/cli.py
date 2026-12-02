"""Command line: download → ingest → build → serve."""

import time
from pathlib import Path
from typing import Annotated

import typer

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)

DataDir = Annotated[
    Path, typer.Option("--data", envvar="CAGED_DATA_DIR", help="raw/, parquet/ and caged.duckdb live here")
]


@app.command()
def download(
    data: DataDir = Path("data"),
    since: Annotated[int, typer.Option(help="first month to fetch, YYYYMM")] = 202001,
    dry_run: Annotated[bool, typer.Option(help="only list what would be fetched")] = False,
) -> None:
    """Fetch new or replaced files from the Ministry's FTP server."""
    from caged.sources import download as fetch
    from caged.sources import list_remote, plan

    todo = plan(list_remote(), data / "raw", since)
    typer.echo(f"{len(todo)} files to fetch ({sum(r.size for r in todo) / 1e6:.0f} MB)")
    if todo and not dry_run:
        fetch(todo, data / "raw", on_done=lambda r: typer.echo(f"  {r.source.name}"))


@app.command()
def ingest(
    data: DataDir = Path("data"),
    workers: Annotated[int, typer.Option(min=1, help="files converted in parallel")] = 4,
) -> None:
    """Convert new or changed archives to Parquet, checking the layout contract."""
    from caged.ingest import ingest as run

    started = time.monotonic()
    done = run(
        data / "raw",
        data / "parquet",
        workers,
        on_done=lambda r: typer.echo(f"  {r.file}: {r.rows:,} rows in {r.seconds}s"),
    )
    typer.echo(f"{len(done)} files, {sum(r.rows for r in done):,} rows, {time.monotonic() - started:.0f}s")


@app.command()
def build(data: DataDir = Path("data")) -> None:
    """Build the marts database from the Parquet files."""
    from caged.warehouse import build as run

    started = time.monotonic()
    build_id = run(data / "parquet", data / "caged.duckdb")
    typer.echo(f"build {build_id} in {time.monotonic() - started:.0f}s")


@app.command()
def serve(
    data: DataDir = Path("data"),
    host: str = "127.0.0.1",
    port: int = 8000,
) -> None:
    """Serve the API."""
    import uvicorn

    from caged.api import create_app

    uvicorn.run(create_app(data / "caged.duckdb"), host=host, port=port)


@app.command()
def update(data: DataDir = Path("data"), workers: int = 4) -> None:
    """The monthly job: download, ingest and build. Each step skips work already done."""
    download(data)
    ingest(data, workers)
    build(data)
