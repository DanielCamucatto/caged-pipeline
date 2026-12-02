"""Download against a real FTP server on localhost, laid out like the Ministry's."""

import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from pyftpdlib.authorizers import DummyAuthorizer
from pyftpdlib.handlers import FTPHandler
from pyftpdlib.servers import FTPServer

from caged import sources
from caged.layout import FileType, SourceFile


@pytest.fixture
def ftp_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    root = tmp_path / "ftp"
    base = root / "pdet" / "microdados" / "NOVO CAGED"
    for name, size in [("CAGEDMOV202512.7z", 300), ("CAGEDEXC202512.7z", 10), ("CAGEDMOV202601.7z", 200)]:
        month = name[8:14]
        d = base / month[:4] / month
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(bytes(i % 251 for i in range(size)))
    (base / "2025" / "202512" / "LEIAME.txt").write_text("not a data file")
    (base / "Layout").mkdir()

    auth = DummyAuthorizer()
    auth.add_anonymous(str(root))
    handler = type("Handler", (FTPHandler,), {"authorizer": auth, "banner": "test"})
    server = FTPServer(("127.0.0.1", 0), handler)
    monkeypatch.setattr(sources, "HOST", "127.0.0.1")
    monkeypatch.setattr(sources, "PORT", server.socket.getsockname()[1])
    thread = threading.Thread(target=server.serve_forever, kwargs={"timeout": 0.1}, daemon=True)
    thread.start()
    yield base
    server.close_all()


def test_lists_only_data_files_with_their_sizes(ftp_root: Path) -> None:
    remote = sources.list_remote()
    assert [(r.source, r.size) for r in remote] == [
        (SourceFile(FileType.EXC, 202512), 10),
        (SourceFile(FileType.MOV, 202512), 300),
        (SourceFile(FileType.MOV, 202601), 200),
    ]


def test_plan_skips_complete_files_and_refetches_replaced_ones(ftp_root: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "CAGEDEXC202512.7z").write_bytes(b"x" * 10)  # same size: done
    (raw / "CAGEDMOV202512.7z").write_bytes(b"x" * 299)  # replaced on the server
    names = [r.source.name for r in sources.plan(sources.list_remote(), raw)]
    assert names == ["CAGEDMOV202512.7z", "CAGEDMOV202601.7z"]
    assert [r.source.name for r in sources.plan(sources.list_remote(), raw, since=202601)] == [
        "CAGEDMOV202601.7z"
    ]


def test_download_resumes_a_partial_file(ftp_root: Path, tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    raw.mkdir()
    original = (ftp_root / "2025" / "202512" / "CAGEDMOV202512.7z").read_bytes()
    (raw / "CAGEDMOV202512.7z.part").write_bytes(original[:120])  # an interrupted download
    todo = [r for r in sources.list_remote() if r.source.month == 202512]
    sources.download(todo, raw)
    assert (raw / "CAGEDMOV202512.7z").read_bytes() == original
    assert not list(raw.glob("*.part"))
    assert sources.plan(sources.list_remote(), raw) == [
        r for r in sources.list_remote() if r.source.month == 202601
    ]
