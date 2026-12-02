# 1. Parquet files and DuckDB, not a database server

Date: 2026-12-02. Status: accepted.

## Context

300 million rows of append-mostly data, updated once a month, read by analytical queries (group by month, state, occupation). It has to run on a laptop and in CI.

## Options

| Option | For | Against |
| --- | --- | --- |
| PostgreSQL | familiar, concurrent writers | 300 M rows need tuning and ~40 GB on disk; aggregations scan row by row; a server to run in every environment |
| pandas | ubiquitous | loads everything in memory (one month as strings is 2.4 GB); no lazy evaluation |
| **Polars to write Parquet, DuckDB to query it** | columnar, compressed (4 GB for everything), streaming, both embedded: no server | two libraries to know; DuckDB allows one writer at a time |

## Decision

Polars converts each source file to Parquet with a declared schema, streaming, so memory stays bounded. DuckDB reads the Parquet files to build small marts (6 MB) in its own file, which the API opens read-only.

## Consequences

- Full rebuild of the marts from 300 M rows: about 10 s. Full ingest of 80 months: about 2.5 minutes on 6 cores.
- The single-writer limit does not matter: the monthly job is the only writer and swaps the database file atomically.
- Ad-hoc questions go straight to the Parquet files (`duckdb -c "SELECT … FROM 'data/parquet/**/*.parquet'"`), not to the API.
