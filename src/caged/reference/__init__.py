"""Code tables from the Ministry's layout spreadsheet (scripts/extract_reference.py)."""

from pathlib import Path

HERE = Path(__file__).parent

# CBO families of information technology occupations (CBO 2002).
TECH_FAMILIES: dict[str, str] = {
    "1425": "Gerentes de tecnologia da informação",
    "2122": "Engenheiros em computação",
    "2123": "Administradores de tecnologia da informação",
    "2124": "Analistas de tecnologia da informação",
    "3171": "Técnicos de desenvolvimento de sistemas e aplicações",
    "3172": "Técnicos em operação e monitoração de computadores",
}


def csv_path(table: str) -> Path:
    return HERE / f"{table}.csv"
