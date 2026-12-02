"""The file layout published by the Ministry, as a contract.

Column names in the files carry accents and no separators ("graudeinstrução").
Each entry maps the published name to a snake_case name and a declared type.
Nothing is inferred: a file whose header differs from this list is rejected.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import polars as pl


class FileType(StrEnum):
    MOV = "MOV"  # movements declared on time
    FOR = "FOR"  # movements of earlier months declared late
    EXC = "EXC"  # earlier declarations deleted


@dataclass(frozen=True, slots=True)
class Column:
    source: str
    name: str
    dtype: pl.DataType


_STRING = pl.String()


def _c(source: str, name: str, dtype: pl.DataType = _STRING) -> Column:
    return Column(source, name, dtype)


_COMMON_HEAD = (
    _c("competênciamov", "competencia_mov", pl.Int32()),
    _c("região", "regiao"),
    _c("uf", "uf"),
    _c("município", "municipio"),
    _c("seção", "secao"),
    _c("subclasse", "subclasse"),
    _c("saldomovimentação", "saldo_movimentacao", pl.Int8()),
    _c("cbo2002ocupação", "cbo2002_ocupacao"),
    _c("categoria", "categoria"),
    _c("graudeinstrução", "grau_instrucao"),
    _c("idade", "idade", pl.Int16()),
    _c("horascontratuais", "horas_contratuais", pl.Float64()),
    _c("raçacor", "raca_cor"),
    _c("sexo", "sexo"),
    _c("tipoempregador", "tipo_empregador"),
    _c("tipoestabelecimento", "tipo_estabelecimento"),
    _c("tipomovimentação", "tipo_movimentacao"),
    _c("tipodedeficiência", "tipo_deficiencia"),
    _c("indtrabintermitente", "ind_trab_intermitente"),
    _c("indtrabparcial", "ind_trab_parcial"),
    _c("salário", "salario", pl.Float64()),
    _c("tamestabjan", "tam_estab_jan"),
    _c("indicadoraprendiz", "ind_aprendiz"),
    _c("origemdainformação", "origem_informacao"),
    _c("competênciadec", "competencia_dec", pl.Int32()),
)
_COMMON_TAIL = (
    _c("indicadordeforadoprazo", "ind_fora_prazo"),
    _c("unidadesaláriocódigo", "unidade_salario_codigo"),
    _c("valorsaláriofixo", "valor_salario_fixo", pl.Float64()),
)
_EXC_ONLY = (
    _c("competênciaexc", "competencia_exc", pl.Int32()),
    _c("indicadordeexclusão", "ind_exclusao"),
)

LAYOUT: dict[FileType, tuple[Column, ...]] = {
    FileType.MOV: _COMMON_HEAD + _COMMON_TAIL,
    FileType.FOR: _COMMON_HEAD + _COMMON_TAIL,
    FileType.EXC: _COMMON_HEAD + _EXC_ONLY + _COMMON_TAIL,
}

_FILE_NAME = re.compile(r"^CAGED(MOV|FOR|EXC)(\d{4})(\d{2})\.7z$")


@dataclass(frozen=True, slots=True)
class SourceFile:
    """A published file: its type and the month it was published for (YYYYMM)."""

    type: FileType
    month: int

    @property
    def name(self) -> str:
        return f"CAGED{self.type}{self.month}.7z"

    @classmethod
    def parse(cls, path: Path | str) -> SourceFile:
        name = Path(path).name
        m = _FILE_NAME.match(name)
        if not m or not 1 <= int(m.group(3)) <= 12:
            raise ValueError(f"not a Novo Caged file name: {name}")
        return cls(FileType(m.group(1)), int(m.group(2) + m.group(3)))


class LayoutError(Exception):
    """The file does not follow the published layout."""


def check_header(file_type: FileType, header: list[str], file_name: str) -> None:
    """Fail with a precise message if the header is not the expected one."""
    expected = [c.source for c in LAYOUT[file_type]]
    if header == expected:
        return
    missing = [c for c in expected if c not in header]
    extra = [c for c in header if c not in expected]
    if missing or extra:
        detail = "; ".join(
            part
            for part in (
                f"missing {missing}" if missing else "",
                f"unexpected {extra}" if extra else "",
            )
            if part
        )
    else:
        detail = f"columns out of order: expected {expected}, got {header}"
    raise LayoutError(f"{file_name}: header differs from the {file_type} layout: {detail}")
