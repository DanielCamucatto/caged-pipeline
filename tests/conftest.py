from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from caged.api import create_app
from caged.ingest import ingest
from caged.warehouse import build
from tests.synthetic import Row, exc, fora, mov, write_files

# Known answers, worked out by hand:
#
# month 202501: MOV202501 has 3 admissions and 1 separation   → balance +2 at vintage 202501
#               FOR202502 adds 1 late admission                → +3 at vintage 202502
#               EXC202503 deletes 1 admission                  → +2 at vintage 202503
# month 202502: MOV202502 has 1 admission and 2 separations   → -1 from vintage 202502 on
# month 202503: MOV202503 has 2 admissions in Rio (33), sector C, occupation 317110
SCENARIO = {
    mov(202501): [Row(202501, 1), Row(202501, 1), Row(202501, 1, uf="33"), Row(202501, -1)],
    mov(202502): [Row(202502, 1), Row(202502, -1), Row(202502, -1, cbo="123456")],
    fora(202502): [Row(202501, 1, salario="12000,00")],
    mov(202503): [Row(202503, 1, uf="33", secao="C", cbo="317110", salario="5000,00")] * 2,
    fora(202503): [],
    exc(202503): [Row(202501, 1)],
}


@pytest.fixture(scope="session")
def data_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    d = tmp_path_factory.mktemp("data")
    write_files(d / "raw", SCENARIO)
    ingest(d / "raw", d / "parquet", workers=2)
    build(d / "parquet", d / "caged.duckdb")
    return d


@pytest.fixture(scope="session")
def client(data_dir: Path) -> Iterator[TestClient]:
    with TestClient(create_app(data_dir / "caged.duckdb")) as c:
        yield c
