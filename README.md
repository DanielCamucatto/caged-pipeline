# caged-pipeline

[![CI](https://github.com/DanielCamucatto/caged-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/DanielCamucatto/caged-pipeline/actions/workflows/ci.yml)

Brazil's formal employment microdata (**Novo Caged**, Ministry of Labour) turned into typed Parquet files, DuckDB marts and an HTTP API, with numbers that **match the official releases to the unit**.

300 million rows since 2020, about 4 GB on disk, rebuilt on a laptop in under 3 minutes and updated monthly in seconds.

```
 FTP (7z)  ──download──▶  raw/        resumable; only new or replaced files
              │
            ingest        layout contract → declared types → Parquet, streaming, atomic, idempotent
              ▼
          parquet/type=MOV|FOR|EXC/file_month=YYYYMM/part.parquet      (4 GB)
              │
            build         DuckDB SQL: national balance at every vintage, states, sectors,
              ▼                       occupations, tech jobs with median wages
          caged.duckdb    (6 MB)
              │
            serve         FastAPI, read-only, ETag per build
```

## It matches the Ministry

The Ministry publishes three kinds of files every month: movements declared on time (`MOV`), late declarations of earlier months (`FOR`) and deletions (`EXC`). The same month therefore has a different balance depending on *when* you ask. The pipeline keeps that publication month (the **vintage**) so it can reproduce any release, not only the latest picture ([ADR 0002](docs/adr/0002-vintage-as-a-dimension.md)).

[`tests/test_reconciliation.py`](tests/test_reconciliation.py) checks these against the real data:

| Official release | Ministry | Pipeline |
| --- | --- | --- |
| Year 2023 (January 2024) | 1,483,598 = 23,257,812 admissions − 21,774,214 separations | same three numbers |
| Year 2023 as revised a year later | 1,454,124 | 1,454,124 |
| Year 2024 | 1,693,673 | 1,693,673 |
| Year 2025 | 1,279,498 | 1,279,498 |
| December 2024 | −535,547 | −535,547 |
| January, February 2025 | 137,303 · 431,995 | 137,303 · 431,995 |
| September 2025 | 213,002 = 2,292,492 − 2,079,490 | same three numbers |
| September 2026 | 121,305 | 121,305 |

How 2023 changed as late declarations and deletions arrived (from `/balance/national?start=202301&end=202312&vintage=…`):

| Known in | Dec 2023 | Jan 2024 | Jun 2024 | Dec 2024 | Dec 2025 |
| --- | --- | --- | --- | --- | --- |
| Balance of 2023 | 1,483,598 | 1,473,893 | 1,458,018 | 1,454,124 | 1,455,279 |

## Run it

Requirements: [uv](https://docs.astral.sh/uv/) and 7-Zip (`apt install 7zip`).

```bash
uv sync
uv run caged update          # download (~12 GB, resumable), ingest and build; later runs only fetch new months
uv run caged serve           # http://127.0.0.1:8000/docs
```

Or with Docker, keeping the data in a volume:

```bash
docker run --rm -v caged:/data ghcr.io/danielcamucatto/caged-pipeline update
docker run -d -p 8000:8000 -v caged:/data ghcr.io/danielcamucatto/caged-pipeline
```

To try the API without downloading anything, build a database from the synthetic test data:

```bash
uv run python scripts/demo_data.py data-demo && uv run caged serve --data data-demo
```

## API

| Endpoint | Returns |
| --- | --- |
| `GET /balance/national?start=&end=&vintage=` | admissions, separations and balance per month, with totals; `vintage` = the data as published up to that month |
| `GET /balance/states?month=` · `/balance/sectors?month=` | the month per state or CNAE section, largest first |
| `GET /tech-jobs?start=&end=&state=&family=` | IT occupations per CBO family, for Brazil or one state, with the median admission wage |
| `GET /occupations/{cbo}` | one occupation per month |
| `GET /meta` | build id, vintages available |

```bash
$ curl -s 'localhost:8000/balance/national?start=202501&end=202512&vintage=202512' | jq .total
{ "admissions": 26599777, "separations": 25320279, "balance": 1279498 }
```

Responses carry an `ETag` (the build id): the data changes once a month, so clients and proxies revalidate with `If-None-Match` and get `304`.

Tech jobs (balance per year, CBO families 2124 analysts, 3171 development technicians, all six IT families; median admission wage of analysts):

| Year | Analysts | Dev. technicians | All IT | Median wage, analysts |
| --- | --- | --- | --- | --- |
| 2021 | 45,760 | 12,029 | 83,248 | R$ 4,300 |
| 2022 | 31,318 | 8,230 | 56,420 | R$ 4,500 |
| 2023 | 8,620 | 1,624 | 13,354 | R$ 4,227 |
| 2024 | 11,470 | 4,295 | 21,865 | R$ 5,000 |
| 2025 | 9,801 | 2,635 | 17,192 | R$ 5,155 |

## Design decisions

The design was written before the code: [docs/design.md](docs/design.md).

- **Parquet + DuckDB, no database server** ([ADR 0001](docs/adr/0001-parquet-and-duckdb.md)). Polars streams each month into Parquet with bounded memory; DuckDB builds the marts in about 10 seconds from 300 M rows; the API opens a 6 MB file read-only.
- **The vintage is data** ([ADR 0002](docs/adr/0002-vintage-as-a-dimension.md)). Keeping the publication month of every file is what makes the official numbers reproducible.
- **Contract-first ingest** ([ADR 0003](docs/adr/0003-contract-first-ingest.md)). The layout is code; a header that differs stops the pipeline naming the columns; types are declared, never inferred; rows written are compared with rows read. A monthly workflow runs the newest files through the contract.
- **Safe to re-run.** Downloads resume and appear only when complete; each Parquet file and the database are written to a temporary path and renamed; a manifest of SHA-256 digests makes a second run a no-op and reprocesses a file the Ministry replaced.

## Tests

```bash
uv run pytest            # 46 tests, about 10 s, no network
uv run pytest -m data    # reconciliation with the official releases; needs `caged update` first
```

- Known-answer tests on a synthetic dataset packed with 7-Zip exactly like the Ministry's files.
- A Hypothesis property test: for random combinations of files, the SQL agrees with a plain-Python reading of the definition.
- Layout drift, bad values, stray quotes and multi-file archives fail with a clear message and leave no partial output.
- Downloads run against a real FTP server on localhost, including resuming an interrupted file.
- The API contract, validation and conditional requests through FastAPI's test client.

CI runs Ruff, mypy in strict mode, the tests with a 90% coverage floor, builds the image, smoke-tests it, scans it with Trivy and publishes it to GitHub Container Registry.

## Repository layout

```
src/caged/layout.py      the published layout as a contract
src/caged/sources.py     FTP listing and resumable download
src/caged/ingest.py      7z → typed Parquet, manifest
src/caged/sql/marts.sql  the marts
src/caged/warehouse.py   builds caged.duckdb atomically
src/caged/api.py         FastAPI
src/caged/cli.py         download · ingest · build · serve · update
src/caged/reference/     code tables from the Ministry's layout spreadsheet
```

## Data

Novo Caged microdata are published by the Ministry of Labour and Employment at `ftp://ftp.mtps.gov.br/pdet/microdados/NOVO CAGED`. This repository contains no data, only code and the public code tables (states, sectors, occupations).

## Related reading (pt-BR)

- [A bolha de TI estourou? O que os dados mostram](https://danielcamucatto.dev.br/artigos/bolha-de-ti-o-que-os-dados-mostram/?utm_source=github&utm_medium=readme&utm_campaign=caged-pipeline)

## Author

Built by [Daniel Camuçatto](https://danielcamucatto.dev.br/?utm_source=github&utm_medium=readme&utm_campaign=caged-pipeline), who writes about software engineering and security with AI agents at [danielcamucatto.dev.br/artigos](https://danielcamucatto.dev.br/artigos/?utm_source=github&utm_medium=readme&utm_campaign=caged-pipeline) (pt-BR).

## License

MIT
