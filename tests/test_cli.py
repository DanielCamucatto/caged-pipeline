from pathlib import Path

from typer.testing import CliRunner

from caged.cli import app
from tests.conftest import SCENARIO
from tests.synthetic import write_files

runner = CliRunner()


def test_ingest_then_build_from_the_command_line(tmp_path: Path) -> None:
    write_files(tmp_path / "raw", SCENARIO)
    first = runner.invoke(app, ["ingest", "--data", str(tmp_path), "--workers", "2"])
    assert first.exit_code == 0, first.output
    assert "6 files, 11 rows" in first.output
    again = runner.invoke(app, ["ingest", "--data", str(tmp_path)])
    assert "0 files" in again.output
    built = runner.invoke(app, ["build", "--data", str(tmp_path)])
    assert built.exit_code == 0, built.output
    assert (tmp_path / "caged.duckdb").exists()


def test_build_without_data_explains_what_to_do(tmp_path: Path) -> None:
    result = runner.invoke(app, ["build", "--data", str(tmp_path)])
    assert result.exit_code != 0
    assert "run ingest first" in str(result.exception)
