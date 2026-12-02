"""Raw .7z files → typed Parquet, one file per published file.

Each published file becomes data/parquet/type=<T>/file_month=<YYYYMM>/part.parquet.
The work is atomic (temporary path, then rename) and idempotent (a manifest keyed
by the SHA-256 of the source archive).
"""

import hashlib
import json
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass
from pathlib import Path

import polars as pl

from caged.layout import LAYOUT, LayoutError, SourceFile, check_header

LAYOUT_VERSION = 1  # bump when LAYOUT changes, to force a reingest
MANIFEST = "_manifest.json"


@dataclass(frozen=True, slots=True)
class Ingested:
    file: str
    sha256: str
    rows: int
    layout_version: int
    seconds: float


class IngestError(Exception):
    pass


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def parquet_path(out_dir: Path, source: SourceFile) -> Path:
    return out_dir / f"type={source.type}" / f"file_month={source.month}" / "part.parquet"


def _extract(archive: Path, into: Path) -> Path:
    """Decompress the single CSV inside the archive into a directory."""
    listing = subprocess.run(
        ["7z", "l", "-ba", "-slt", str(archive)], capture_output=True, text=True, check=False
    )
    if listing.returncode != 0:
        raise IngestError(f"{archive.name}: 7z cannot read the archive: {listing.stderr.strip()}")
    entries = [line[7:] for line in listing.stdout.splitlines() if line.startswith("Path = ")]
    if len(entries) != 1:
        raise IngestError(f"{archive.name}: expected one file in the archive, found {entries}")
    target = into / "data.csv"
    with target.open("wb") as out:
        done = subprocess.run(
            ["7z", "e", "-so", str(archive)], stdout=out, stderr=subprocess.PIPE, check=False
        )
    if done.returncode != 0:
        raise IngestError(f"{archive.name}: 7z failed: {done.stderr.decode(errors='replace')}")
    return target


def _count_data_lines(csv: Path) -> int:
    """Lines after the header, accepting a missing final newline."""
    lines, last = 0, b"\n"
    with csv.open("rb") as f:
        while chunk := f.read(1 << 24):
            lines += chunk.count(b"\n")
            last = chunk[-1:]
    if last != b"\n":
        lines += 1
    return lines - 1


def ingest_file(archive: Path, out_dir: Path) -> Ingested:
    """Convert one archive. Raises LayoutError or IngestError, never writes a partial file."""
    started = time.monotonic()
    source = SourceFile.parse(archive)
    columns = LAYOUT[source.type]
    digest = sha256(archive)
    target = parquet_path(out_dir, source)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Temporary files live next to the target so the final rename is atomic.
    with tempfile.TemporaryDirectory(dir=out_dir, prefix=".tmp-") as tmp:
        csv = _extract(archive, Path(tmp))
        with csv.open("rb") as f:
            header = f.readline().decode("utf-8").rstrip("\r\n").split(";")
        check_header(source.type, header, archive.name)
        expected_rows = _count_data_lines(csv)

        staged = Path(tmp) / "part.parquet"
        try:
            (
                pl.scan_csv(
                    csv,
                    separator=";",
                    has_header=True,
                    schema={c.source: c.dtype for c in columns},
                    decimal_comma=True,
                    quote_char=None,
                )
                .rename({c.source: c.name for c in columns})
                .sink_parquet(staged, compression="zstd", statistics=True)
            )
        except pl.exceptions.PolarsError as e:
            raise IngestError(f"{archive.name}: a value does not match the declared type: {e}") from e

        rows = pl.scan_parquet(staged).select(pl.len()).collect().item()
        if rows != expected_rows:
            raise IngestError(f"{archive.name}: {expected_rows} rows in the CSV, {rows} written")
        staged.replace(target)
    return Ingested(archive.name, digest, rows, LAYOUT_VERSION, round(time.monotonic() - started, 2))


def read_manifest(out_dir: Path) -> dict[str, Ingested]:
    path = out_dir / MANIFEST
    if not path.exists():
        return {}
    return {k: Ingested(**v) for k, v in json.loads(path.read_text()).items()}


def _write_manifest(out_dir: Path, manifest: dict[str, Ingested]) -> None:
    path = out_dir / MANIFEST
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: asdict(v) for k, v in sorted(manifest.items())}, indent=1))
    tmp.replace(path)


def pending(archives: Iterable[Path], out_dir: Path) -> list[Path]:
    """Archives that are new, changed, or were ingested with an older layout."""
    manifest = read_manifest(out_dir)
    todo = []
    for a in archives:
        done = manifest.get(a.name)
        if (
            done is None
            or done.layout_version != LAYOUT_VERSION
            or not parquet_path(out_dir, SourceFile.parse(a)).exists()
            or done.sha256 != sha256(a)
        ):
            todo.append(a)
    return todo


def ingest(
    raw_dir: Path,
    out_dir: Path,
    workers: int = 4,
    on_done: Callable[[Ingested], None] | None = None,
) -> list[Ingested]:
    """Ingest every pending archive in raw_dir. Stops at the first failure."""
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob(".tmp-*"):  # left behind by a killed run
        shutil.rmtree(stale, ignore_errors=True)
    archives = sorted(p for p in raw_dir.glob("CAGED*.7z"))
    todo = pending(archives, out_dir)
    manifest = read_manifest(out_dir)
    results: list[Ingested] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(ingest_file, a, out_dir) for a in todo]
        try:
            for fut in as_completed(futures):
                result = fut.result()
                manifest[result.file] = result
                _write_manifest(out_dir, manifest)
                results.append(result)
                if on_done:
                    on_done(result)
        except LayoutError, IngestError:
            for f in futures:
                f.cancel()
            raise
    return results
