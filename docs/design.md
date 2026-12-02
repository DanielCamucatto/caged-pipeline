# Design

Written before the code. When the code disagrees with this document, one of them is wrong and gets fixed in the same pull request.

## Goal

Turn the monthly microdata of Brazil's formal employment register (Novo Caged, published by the Ministry of Labour) into tables and an HTTP API that answer questions such as "how many software developer jobs were created in 2025, by state?" — with numbers that **match the Ministry's official releases to the unit**.

Constraints that shape the design:

- **Volume.** About 4.4 million rows (450 MB of text) per month, 80 months since January 2020: 330 million rows. It must run on a laptop.
- **The data changes after it is published.** Employers declare late (files `FOR`) and correct or delete declarations (files `EXC`). The same month has a different balance depending on when you ask.
- **The source is an FTP server with 7-Zip files and a semicolon CSV in Latin-American number format** (`1800,00`). The layout is documented in a spreadsheet, not in a schema.

## The three file types

| File | Contains | Effect on the balance of its reference month (`competencia_mov`) |
| --- | --- | --- |
| `CAGEDMOV<YYYYMM>` | movements declared on time for month `YYYYMM` | added |
| `CAGEDFOR<YYYYMM>` | movements of earlier months declared late, received in `YYYYMM` | added |
| `CAGEDEXC<YYYYMM>` | earlier declarations deleted in `YYYYMM` | **subtracted** |

Each row is one admission (`saldo_movimentacao = +1`) or one separation (`−1`).

**The balance of month M as known at vintage V** (a month, the "as of" date) is

```
  Σ saldo of MOV rows with competencia_mov = M and file month ≤ V
+ Σ saldo of FOR rows with competencia_mov = M and file month ≤ V
− Σ saldo of EXC rows with competencia_mov = M and file month ≤ V
```

- The figure the Ministry announces for a month is that formula with V = M (only the on-time file exists yet).
- The yearly figure announced in January ("with adjustments up to December") is the sum over the year's months with V = December.
- The latest view is V = the newest file.

Making the vintage an explicit parameter is what lets the pipeline reproduce every official number instead of "almost" matching them.

## Pipeline

```
 FTP (7z)  ──download──▶  data/raw/        immutable, one file per (type, month), size checked
                              │
                           ingest           7z → temporary CSV → Polars lazy scan with a declared
                              │             schema → Parquet (zstd), streaming, bounded memory
                              ▼
                         data/parquet/type=MOV/file_month=202509/part.parquet
                              │
                           build            DuckDB SQL over the Parquet files
                              ▼
                         data/caged.duckdb  marts (small tables), opened read-only by the API
                              │
                            serve           FastAPI
```

### Ingest rules

- **Contract first.** The header of every file must equal the expected column list for its type, in order. A new, missing or renamed column stops the pipeline with a message naming the file and the difference. Silent drift is the main risk with government data.
- **Declared types, no inference.** Codes stay strings (`"0101"` keeps its zero); counts are integers; money and hours are decimals parsed from the comma format. A value that does not parse fails the file.
- **Row count check.** Rows written to Parquet = lines in the CSV − 1.
- **Atomic and idempotent.** Each file is written to a temporary path and renamed. A manifest stores the SHA-256 of the source `.7z`; ingesting an unchanged file is a no-op, a changed file is reprocessed. Running the pipeline twice gives identical output.
- **Bounded memory.** A month is never held in memory as Python objects: Polars streams the CSV into Parquet.

### Marts

Built in one DuckDB transaction from the Parquet files. All marts carry `vintage` so callers choose the "as of" view; the API defaults to the latest.

| Mart | Grain |
| --- | --- |
| `balance_national` | vintage × month: admissions, separations, balance |
| `balance_by_state` | vintage × month × state |
| `balance_by_sector` | vintage × month × CNAE section |
| `balance_by_occupation` | latest vintage × month × CBO occupation |
| `tech_jobs` | latest vintage × month × tech occupation group × state, with median wage of admissions |

Vintages kept in the marts: every month (national only, needed to reproduce releases) and the latest (everything else). This keeps the database small (tens of MB) while the Parquet stays the source of truth for ad-hoc questions.

### API

Read-only FastAPI over `caged.duckdb`, one connection per request from a read-only database file. Responses are typed with Pydantic and documented by OpenAPI. Data changes once a month, so responses carry `ETag` (the build id) and `Cache-Control`.

- `GET /health`
- `GET /balance/national?from=&to=&vintage=`
- `GET /balance/states?month=`
- `GET /balance/sectors?month=`
- `GET /tech-jobs?from=&to=&state=&group=`
- `GET /occupations/{cbo}`
- `GET /meta` — build id, newest file, vintages available

## Proof

| Claim | Test |
| --- | --- |
| The numbers match the Ministry | `tests/test_reconciliation.py` (needs the real data, marked `data`): monthly releases for Dec 2024, Jan 2025, Feb 2025 and the yearly totals of 2024 and 2025 |
| The vintage formula is right | known-answer tests on a synthetic dataset, plus Hypothesis: for random MOV/FOR/EXC rows, the SQL balance equals a plain-Python reference |
| Layout drift is caught | ingest of files with an extra, missing or renamed column fails with the column name |
| Ingest is idempotent and atomic | second run is a no-op; a crash mid-write leaves no partial file |
| The API contract | tests through `httpx` against a database built from the synthetic data |

CI runs everything except the `data` tests (they need 12 GB of source files). A monthly scheduled workflow checks that the newest file on the FTP server still has the expected header.

## Out of scope

- Seasonal adjustment (the Ministry publishes its own; reproducing it needs X-13).
- Joining with RAIS or population data.
- A web dashboard.
