"""Download the published files from the Ministry's FTP server."""

import ftplib
import os
import posixpath
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from caged.layout import SourceFile

HOST = os.environ.get("CAGED_FTP_HOST", "ftp.mtps.gov.br")
PORT = int(os.environ.get("CAGED_FTP_PORT", "21"))
ROOT = "/pdet/microdados/NOVO CAGED"
_MONTH_DIR = re.compile(r"^\d{6}$")


@dataclass(frozen=True, slots=True)
class Remote:
    source: SourceFile
    path: str
    size: int


def _connect() -> ftplib.FTP:
    # Plain FTP is the only protocol the Ministry offers. Integrity is checked by size here and
    # by the layout contract and row counts at ingest; the server publishes no checksums.
    ftp = ftplib.FTP(timeout=60, encoding="latin-1")  # noqa: S321
    ftp.connect(HOST, PORT)
    ftp.login()
    return ftp


def _children(ftp: ftplib.FTP, directory: str, keep: Callable[[str], object]) -> list[str]:
    """Full paths of the entries of a directory whose name passes keep.

    NLST may answer with full paths (the Ministry's server) or bare names (RFC 959 allows both).
    """
    names = (posixpath.basename(n.rstrip("/")) for n in ftp.nlst(directory))
    return sorted(posixpath.join(directory, n) for n in names if keep(n))


def list_remote(ftp: ftplib.FTP | None = None) -> list[Remote]:
    """Every Novo Caged file on the server, with its size."""
    own = ftp is None
    ftp = ftp or _connect()
    try:
        paths = [
            path
            for year in _children(ftp, ROOT, str.isdigit)
            for month_dir in _children(ftp, year, _MONTH_DIR.match)
            for path in _children(ftp, month_dir, lambda n: n.startswith("CAGED"))
        ]
        # NLST switches the session to ASCII; SIZE is only defined in binary mode.
        ftp.voidcmd("TYPE I")
        found = []
        for path in paths:
            try:
                source = SourceFile.parse(path)
            except ValueError:
                continue
            found.append(Remote(source, path, ftp.size(path) or 0))
        return found
    finally:
        if own:
            ftp.quit()


def plan(remote: list[Remote], raw_dir: Path, since: int = 0) -> list[Remote]:
    """Files missing locally or with a different size. Published files can be replaced."""
    todo = []
    for r in remote:
        if r.source.month < since:
            continue
        local = raw_dir / r.source.name
        if not local.exists() or local.stat().st_size != r.size:
            todo.append(r)
    return todo


def download(files: list[Remote], raw_dir: Path, on_done: Callable[[Remote], None] | None = None) -> None:
    """Download with resume; a file only appears under its real name once complete."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    ftp = _connect()
    try:
        for r in files:
            part = raw_dir / (r.source.name + ".part")
            offset = part.stat().st_size if part.exists() else 0
            if offset > r.size:
                part.unlink()
                offset = 0
            with part.open("ab") as f:
                ftp.retrbinary(f"RETR {r.path}", f.write, rest=offset or None)
            if part.stat().st_size != r.size:
                raise OSError(f"{r.source.name}: got {part.stat().st_size} bytes, expected {r.size}")
            part.replace(raw_dir / r.source.name)
            if on_done:
                on_done(r)
    finally:
        ftp.quit()
