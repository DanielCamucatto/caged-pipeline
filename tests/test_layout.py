import pytest

from caged.layout import LAYOUT, FileType, LayoutError, SourceFile, check_header


def test_file_names_give_type_and_month() -> None:
    assert SourceFile.parse("/x/CAGEDFOR202502.7z") == SourceFile(FileType.FOR, 202502)
    assert SourceFile(FileType.EXC, 202012).name == "CAGEDEXC202012.7z"


@pytest.mark.parametrize("name", ["CAGEDMOV202513.7z", "CAGEDXYZ202501.7z", "CAGEDMOV202501.zip", "x.7z"])
def test_rejects_other_names(name: str) -> None:
    with pytest.raises(ValueError, match="not a Novo Caged file name"):
        SourceFile.parse(name)


def test_deletions_have_two_extra_columns() -> None:
    mov = {c.name for c in LAYOUT[FileType.MOV]}
    exc = {c.name for c in LAYOUT[FileType.EXC]}
    assert exc - mov == {"competencia_exc", "ind_exclusao"}
    assert LAYOUT[FileType.MOV] == LAYOUT[FileType.FOR]


def _header(t: FileType) -> list[str]:
    return [c.source for c in LAYOUT[t]]


def test_accepts_the_published_header() -> None:
    check_header(FileType.EXC, _header(FileType.EXC), "f")


def test_names_a_missing_and_an_unexpected_column() -> None:
    header = _header(FileType.MOV)
    header[header.index("salário")] = "salárionovo"
    with pytest.raises(LayoutError, match=r"missing \['salário'\]; unexpected \['salárionovo'\]"):
        check_header(FileType.MOV, header, "CAGEDMOV202501.7z")


def test_detects_reordered_columns() -> None:
    header = _header(FileType.MOV)
    header[0], header[1] = header[1], header[0]
    with pytest.raises(LayoutError, match="out of order"):
        check_header(FileType.MOV, header, "f")
