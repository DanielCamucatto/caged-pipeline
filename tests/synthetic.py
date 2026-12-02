"""Small, deterministic Novo Caged files with known answers, packed with 7z like the real ones."""

import subprocess
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from caged.layout import LAYOUT, FileType, SourceFile


@dataclass(frozen=True)
class Row:
    """The fields the marts use; everything else gets a plausible constant."""

    month: int  # competência da movimentação
    saldo: int  # +1 admission, -1 separation
    uf: str = "35"
    secao: str = "J"
    cbo: str = "212405"
    salario: str = "8000,00"


_DEFAULTS = {
    "regiao": "3", "municipio": "355030", "subclasse": "6201501", "categoria": "101",
    "grau_instrucao": "9", "idade": "30", "horas_contratuais": "40,00", "raca_cor": "1",
    "sexo": "1", "tipo_empregador": "0", "tipo_estabelecimento": "1", "tipo_movimentacao": "20",
    "tipo_deficiencia": "0", "ind_trab_intermitente": "0", "ind_trab_parcial": "0",
    "tam_estab_jan": "5", "ind_aprendiz": "0", "origem_informacao": "1",
    "ind_fora_prazo": "0", "unidade_salario_codigo": "5", "ind_exclusao": "1",
}  # fmt: skip


def csv_text(file: SourceFile, rows: Iterable[Row], header: Sequence[str] | None = None) -> str:
    columns = LAYOUT[file.type]
    lines = [";".join(header if header is not None else [c.source for c in columns])]
    for r in rows:
        values = {
            **_DEFAULTS,
            "competencia_mov": str(r.month),
            "uf": r.uf,
            "secao": r.secao,
            "saldo_movimentacao": str(r.saldo),
            "cbo2002_ocupacao": r.cbo,
            "salario": r.salario,
            "valor_salario_fixo": r.salario,
            "competencia_dec": str(r.month if file.type is FileType.MOV else file.month),
            "competencia_exc": str(file.month),
        }
        lines.append(";".join(values[c.name] for c in columns))
    return "\n".join(lines) + "\n"


def write_archive(raw_dir: Path, file: SourceFile, text: str) -> Path:
    """Pack text as the single CSV inside CAGED<type><month>.7z, like the Ministry does."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    target = raw_dir / file.name
    target.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        inner = Path(tmp) / file.name.replace(".7z", ".txt")
        inner.write_text(text, encoding="utf-8")
        subprocess.run(["7z", "a", "-bd", "-bso0", str(target), str(inner)], check=True)
    return target


def write_files(raw_dir: Path, files: dict[SourceFile, list[Row]]) -> None:
    for file, rows in files.items():
        write_archive(raw_dir, file, csv_text(file, rows))


def mov(month: int) -> SourceFile:
    return SourceFile(FileType.MOV, month)


def fora(month: int) -> SourceFile:
    return SourceFile(FileType.FOR, month)


def exc(month: int) -> SourceFile:
    return SourceFile(FileType.EXC, month)
