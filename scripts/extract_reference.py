"""Extract the code tables the API needs from the Ministry's layout spreadsheet.

    uv run python scripts/extract_reference.py path/to/layout-movimentacao.xlsx

Writes src/caged/reference/{uf,secao,cbo}.csv. Standard library only: the
spreadsheet is read as the zip of XML files it is.
"""

import csv
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterator
from pathlib import Path

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
SHEETS = {"uf": "uf", "seção": "secao", "cbo2002ocupação": "cbo"}
OUT = Path(__file__).resolve().parent.parent / "src" / "caged" / "reference"


def sheets(path: Path) -> Iterator[tuple[str, list[list[str]]]]:
    z = zipfile.ZipFile(path)
    shared: list[str] = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    rels = {r.get("Id"): r.get("Target") or "" for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    workbook = ET.fromstring(z.read("xl/workbook.xml")).find("m:sheets", NS)
    assert workbook is not None
    for sheet in workbook:
        target = rels[sheet.get(REL)].lstrip("/")
        target = target if target.startswith("xl/") else "xl/" + target
        rows = []
        for row in ET.fromstring(z.read(target)).iter(f"{{{NS['m']}}}row"):
            cells = []
            for c in row.findall("m:c", NS):
                v = c.find("m:v", NS)
                value = "" if v is None else (v.text or "")
                if c.get("t") == "s" and v is not None:
                    value = shared[int(value)]
                cells.append(value.strip())
            rows.append(cells)
        yield sheet.get("name") or "", rows


def main() -> None:
    for name, rows in sheets(Path(sys.argv[1])):
        if name not in SHEETS:
            continue
        out = OUT / f"{SHEETS[name]}.csv"
        with out.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["code", "name"])
            w.writerows(sorted((r[0], r[1]) for r in rows[1:] if len(r) >= 2 and r[0]))
        print(f"{out.name}: {len(rows) - 1} codes")


if __name__ == "__main__":
    main()
