"""Build a small database from the synthetic test scenario, for smoke tests without the real data.

uv run python scripts/demo_data.py out-dir
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # for tests.*

from caged.ingest import ingest
from caged.warehouse import build
from tests.conftest import SCENARIO
from tests.synthetic import write_files


def main() -> None:
    out = Path(sys.argv[1])
    if out.exists() and any(out.iterdir()):
        sys.exit(f"{out} is not empty; the demo data would overwrite real files there")
    write_files(out / "raw", SCENARIO)
    ingest(out / "raw", out / "parquet", workers=2)
    print(build(out / "parquet", out / "caged.duckdb"))


if __name__ == "__main__":  # ingest starts worker processes (forkserver re-imports this module)
    main()
