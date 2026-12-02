# 3. A declared layout contract, checked on every file

Date: 2026-12-02. Status: accepted.

## Context

The source is a semicolon CSV inside 7-Zip archives, with Brazilian number format and a layout documented in a spreadsheet. Government layouts change without notice; a renamed column or a new code type must not silently become nulls or shifted columns.

## Decision

- The layout is code (`caged/layout.py`): every column, in order, with its type. The header of every file must match exactly, or ingest stops naming the file and the columns that differ.
- No type inference: codes stay strings, decimals are parsed from the comma format, a value that does not parse fails the file. Quoting is disabled (the format has none) and rows written are compared with rows read.
- A monthly scheduled workflow downloads the newest files and runs them through the contract, so a layout change is found before it breaks anything.
- The archives are read with the 7-Zip command-line tool instead of a Python library: it is several times faster, and the image ships it.

## Consequences

- A layout change means a code change with a test, and `LAYOUT_VERSION` forces the reingest of every file.
- Python-only environments need 7-Zip installed (it is in the Docker image and on GitHub's runners).
