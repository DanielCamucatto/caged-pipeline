# 2. The vintage ("as of" date) is part of the data

Date: 2026-12-02. Status: accepted.

## Context

Late declarations (`FOR` files) and deletions (`EXC` files) keep changing past months. The balance of 2023 was announced as 1,483,598 in January 2024 and was 1,454,124 a year later. A pipeline that keeps only the latest picture cannot reproduce any official figure except the newest, and cannot answer "what did we know then?".

## Options

1. Latest picture only: simplest, but never matches past releases.
2. Snapshot the marts every month: reproduces history only from the day the pipeline started, and multiplies storage.
3. **Compute any vintage from the files themselves**: each file is tagged with the month it was published; the balance of month M at vintage V uses the files published up to V.

## Decision

Option 3. Ingest keeps the publication month as a partition (`file_month`). The national mart is built for every vintage (80 × 80 rows at most); the other marts use the latest vintage.

## Consequences

- The pipeline reproduces the Ministry's monthly and yearly releases exactly (`tests/test_reconciliation.py`).
- The API takes `vintage` as an optional parameter; the default is the latest data.
- A Hypothesis test checks the SQL against a plain-Python reading of the definition, and found a real bug: a vintage whose files were all empty disappeared.
