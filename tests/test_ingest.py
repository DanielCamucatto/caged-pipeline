import json
import subprocess
from pathlib import Path

import polars as pl
import pytest

from caged.ingest import IngestError, ingest, parquet_path, read_manifest
from caged.layout import LAYOUT, FileType, LayoutError
from tests.synthetic import Row, csv_text, mov, write_archive, write_files


def test_types_are_declared_not_inferred(data_dir: Path) -> None:
    df = pl.read_parquet(parquet_path(data_dir / "parquet", mov(202503)))
    assert df.schema["uf"] == pl.String  # a code, not a number
    assert df.schema["competencia_mov"] == pl.Int32
    assert df.schema["saldo_movimentacao"] == pl.Int8
    assert df["salario"].to_list() == [5000.0, 5000.0]  # "5000,00"
    assert df.columns == [c.name for c in LAYOUT[FileType.MOV]]


def test_empty_files_are_valid(data_dir: Path) -> None:
    manifest = read_manifest(data_dir / "parquet")
    assert manifest["CAGEDFOR202503.7z"].rows == 0


def test_second_run_does_nothing_and_changed_files_are_redone(tmp_path: Path) -> None:
    write_files(tmp_path / "raw", {mov(202501): [Row(202501, 1)], mov(202502): [Row(202502, 1)]})
    assert len(ingest(tmp_path / "raw", tmp_path / "out", workers=1)) == 2
    assert ingest(tmp_path / "raw", tmp_path / "out", workers=1) == []

    write_files(tmp_path / "raw", {mov(202502): [Row(202502, 1), Row(202502, -1)]})
    redone = ingest(tmp_path / "raw", tmp_path / "out", workers=1)
    assert [(r.file, r.rows) for r in redone] == [("CAGEDMOV202502.7z", 2)]


def test_layout_drift_stops_the_pipeline(tmp_path: Path) -> None:
    header = [c.source for c in LAYOUT[FileType.MOV]] + ["novacoluna"]
    write_archive(tmp_path / "raw", mov(202501), csv_text(mov(202501), [], header=header))
    with pytest.raises(LayoutError, match=r"CAGEDMOV202501.7z.*unexpected \['novacoluna'\]"):
        ingest(tmp_path / "raw", tmp_path / "out", workers=1)


def test_a_bad_value_fails_without_leaving_partial_output(tmp_path: Path) -> None:
    text = csv_text(mov(202501), [Row(202501, 1)]).replace(";1;212405;", ";x;212405;")
    write_archive(tmp_path / "raw", mov(202501), text)
    with pytest.raises(IngestError, match="does not match the declared type"):
        ingest(tmp_path / "raw", tmp_path / "out", workers=1)
    assert not parquet_path(tmp_path / "out", mov(202501)).exists()
    assert not list((tmp_path / "out").glob(".tmp-*"))
    assert read_manifest(tmp_path / "out") == {}


def test_rows_are_counted_against_the_source(tmp_path: Path) -> None:
    # A stray quote would make a CSV reader merge lines; quoting is disabled and rows are counted.
    text = csv_text(mov(202501), [Row(202501, 1), Row(202501, 1)])
    text = text.replace("8000,00;", '"8000,00;', 1)
    write_archive(tmp_path / "raw", mov(202501), text)
    with pytest.raises(IngestError):
        ingest(tmp_path / "raw", tmp_path / "out", workers=1)


def test_archives_with_more_than_one_file_are_rejected(tmp_path: Path) -> None:
    archive = write_archive(tmp_path / "raw", mov(202501), csv_text(mov(202501), []))
    extra = tmp_path / "extra.txt"
    extra.write_text("x")
    subprocess.run(["7z", "a", "-bso0", str(archive), str(extra)], check=True)
    with pytest.raises(IngestError, match="expected one file"):
        ingest(tmp_path / "raw", tmp_path / "out", workers=1)


def test_manifest_records_the_source_digest(data_dir: Path) -> None:
    raw = json.loads((data_dir / "parquet" / "_manifest.json").read_text())
    assert set(raw) == {p.name for p in (data_dir / "raw").glob("*.7z")}
    assert all(len(v["sha256"]) == 64 for v in raw.values())
