"""Files by content. ``put`` returns a ref; the same bytes are stored once.

A file appears under its final name only when complete: temp file, fsync, rename, directory fsync. Placing and
deleting both happen inside a database write transaction, so garbage collection can never remove a file that another
process is just now storing.

Never deleted, whatever the quota: anything with a reference or a pin, every ingested source, every render a human
approved, and the current render of any clip that is not rejected or retired.
"""
from __future__ import annotations

import contextlib
import hashlib
import mimetypes
import os
import re
import secrets
import shutil
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO

from .config import Config
from .db import Store, fsync_dir
from .host import fsync

GB = 1_000_000_000
_SHA = re.compile(r"^[0-9a-f]{64}$")
_KEPT = """
  SELECT sha256 FROM artifact_refs
  UNION SELECT sha256 FROM artifacts WHERE pinned=1
  UNION SELECT sha256 FROM sources
  UNION SELECT render_sha256 FROM approvals WHERE outcome='approved'
  UNION SELECT render_sha256 FROM clips WHERE render_sha256 IS NOT NULL AND state NOT IN ('rejected', 'retired')
"""


class ArtifactError(RuntimeError):
    pass


class QuotaExceeded(ArtifactError):
    pass


@dataclass(frozen=True)
class ArtifactRef:
    sha256: str
    size: int
    ext: str = ""
    kind: str = "file"

    @property
    def media_type(self) -> str:
        return mimetypes.guess_type("x" + self.ext)[0] or "application/octet-stream"


@dataclass(frozen=True)
class GCReport:
    deleted: list[str] = field(default_factory=list)
    freed_bytes: int = 0
    dry_run: bool = False


@contextlib.contextmanager
def atomic_writer(path: str | Path, mode: int = 0o644) -> Iterator[BinaryIO]:
    """Write a file that is either completely there or not there at all."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name[:100]}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "xb") as f:
            yield f
            f.flush()
            fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
        fsync_dir(path.parent)
    finally:
        tmp.unlink(missing_ok=True)


def atomic_write(path: str | Path, data: bytes | str) -> Path:
    with atomic_writer(path) as f:
        f.write(data.encode() if isinstance(data, str) else data)
    return Path(path)


class Artifacts:
    def __init__(self, root: str | Path, store: Store, *, quota_bytes: int = 200 * GB, min_free_bytes: int = 0,
                 grace_s: float = 24 * 3600) -> None:
        self.root = Path(root)
        self.store = store
        self.quota_bytes, self.min_free_bytes, self.grace_s = quota_bytes, min_free_bytes, grace_s
        self.objects, self.tmp = self.root / "objects", self.root / "tmp"
        self.objects.mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(exist_ok=True)

    @classmethod
    def open(cls, cfg: Config, store: Store) -> Artifacts:
        a = cfg.artifacts
        return cls(cfg.paths.resolved("artifacts"), store, quota_bytes=int(a.quota_gb * GB), min_free_bytes=int(a.min_free_gb * GB),
                   grace_s=a.gc_grace_hours * 3600)

    def _path(self, sha: str, ext: str) -> Path:
        if not _SHA.match(sha):
            raise ArtifactError("not an artifact hash")
        return self.objects / sha[:2] / f"{sha}{ext}"

    # -------------------------------------------------------------- store and read
    def put(self, data: bytes | str | Path, *, kind: str = "file", ext: str | None = None, owner: str | None = None, role: str = "output",
            move: bool = False) -> ArtifactRef:
        """Store bytes, or the file at a path (a ``str`` is a path). ``owner`` adds a reference, which protects it from GC.

        ``move=True`` gives the file away: it is renamed in when it is on the same disk, and gone from its old place.
        """
        source = None if isinstance(data, bytes) else Path(data)
        ext = (source.suffix if source and ext is None else ext or "").lower()
        if ext and not re.fullmatch(r"\.[a-z0-9]{1,10}", ext):
            raise ArtifactError("an extension looks like '.mp4'")
        size = len(data) if isinstance(data, bytes) else source.stat().st_size  # type: ignore[union-attr]
        self._make_room(size)
        tmp = self.tmp / f"{os.getpid()}-{secrets.token_hex(8)}"
        try:
            sha, size = self._stage(data if isinstance(data, bytes) else None, source, tmp, move)
            ref = self._place(tmp, sha, size, ext, kind, owner, role)
        except BaseException:
            if move and source is not None and tmp.exists() and not source.exists():
                os.replace(tmp, source)                  # hand the caller's only copy back
            raise
        finally:
            tmp.unlink(missing_ok=True)
        if move and source is not None:
            source.unlink(missing_ok=True)
        return ref

    def _stage(self, data: bytes | None, source: Path | None, tmp: Path, move: bool) -> tuple[str, int]:
        if move and source is not None:
            try:
                os.rename(source, tmp)
            except OSError:
                pass                                     # another disk: copy below, remove afterwards
        digest, size = hashlib.sha256(), 0
        if tmp.exists():
            with open(tmp, "rb") as f:
                while block := f.read(1 << 20):
                    digest.update(block)
                    size += len(block)
                fsync(f.fileno())
            return digest.hexdigest(), size
        with open(tmp, "xb") as out:
            if data is not None:
                digest.update(data)
                size = out.write(data)
            else:
                with open(source, "rb") as f:            # type: ignore[arg-type]
                    while block := f.read(1 << 20):
                        digest.update(block)
                        size += out.write(block)
            out.flush()
            fsync(out.fileno())
        return digest.hexdigest(), size

    def _place(self, tmp: Path, sha: str, size: int, ext: str, kind: str, owner: str | None, role: str) -> ArtifactRef:
        now = self.store.clock()
        with self.store.tx() as c:
            row = c.execute("SELECT * FROM artifacts WHERE sha256=?", (sha,)).fetchone()
            if row:
                ext, kind = row["ext"], row["kind"]      # first name wins; the bytes are the same
            elif self.total_bytes() + size > self.quota_bytes:
                raise QuotaExceeded("another worker filled the clip storage quota first")
            path = self._path(sha, ext)
            # A file that is there is trusted only after reading it: bytes can rot without changing the length.
            if not (path.exists() and path.stat().st_size == size and _hash(path) == sha):
                path.parent.mkdir(exist_ok=True)
                os.chmod(tmp, 0o444)
                os.replace(tmp, path)
                fsync_dir(path.parent)
                fsync_dir(self.objects)
            c.execute("INSERT INTO artifacts (sha256, size, ext, kind, created_at, used_at) VALUES (?,?,?,?,?,?) "
                      "ON CONFLICT DO UPDATE SET used_at=excluded.used_at", (sha, size, ext, kind, now, now))
            if owner:
                self.ref(sha, owner, role)
        return ArtifactRef(sha, size, ext, kind)

    def find(self, sha256: str) -> ArtifactRef | None:
        r = self.store.conn.execute("SELECT * FROM artifacts WHERE sha256=?", (sha256,)).fetchone()
        return ArtifactRef(r["sha256"], r["size"], r["ext"], r["kind"]) if r else None

    def get(self, ref: ArtifactRef | str, *, verify: bool = False) -> Path:
        """The path of a stored file. Read-only; copy it before changing it."""
        sha = ref if isinstance(ref, str) else ref.sha256
        found = self.find(sha)
        path = self._path(sha, found.ext) if found else None
        if found is None or path is None or not path.exists():
            raise ArtifactError(f"artifact {sha[:12]} is not in the store")
        if path.stat().st_size != found.size or (verify and _hash(path) != sha):
            raise ArtifactError(f"artifact {sha[:12]} is damaged on disk")
        if self.store.clock() - self.store.conn.execute("SELECT used_at FROM artifacts WHERE sha256=?", (sha,)).fetchone()[0] > 3600:
            with self.store.tx() as c:
                c.execute("UPDATE artifacts SET used_at=? WHERE sha256=?", (self.store.clock(), sha))
        return path

    # -------------------------------------------------------------- references
    def ref(self, sha256: str, owner: str, role: str = "output") -> None:
        with self.store.tx() as c:
            c.execute("INSERT OR IGNORE INTO artifact_refs VALUES (?,?,?,?)", (owner, role, sha256, self.store.clock()))

    def unref(self, owner: str, role: str | None = None, sha256: str | None = None) -> int:
        with self.store.tx() as c:
            return c.execute("DELETE FROM artifact_refs WHERE owner=? AND (? IS NULL OR role=?) AND (? IS NULL OR sha256=?)",
                             (owner, role, role, sha256, sha256)).rowcount

    def refs(self, owner: str) -> dict[str, ArtifactRef]:
        rows = self.store.conn.execute("SELECT r.role, a.* FROM artifact_refs r JOIN artifacts a USING (sha256) WHERE owner=? ORDER BY r.created_at", (owner,))
        return {r["role"]: ArtifactRef(r["sha256"], r["size"], r["ext"], r["kind"]) for r in rows}

    def pin(self, sha256: str, pinned: bool = True) -> None:
        with self.store.tx() as c:
            c.execute("UPDATE artifacts SET pinned=? WHERE sha256=?", (int(pinned), sha256))

    # -------------------------------------------------------------- space
    def usage(self) -> dict[str, object]:
        c = self.store.conn
        kinds = {r["kind"]: {"files": r["n"], "bytes": r["b"]}
                 for r in c.execute("SELECT kind, count(*) n, sum(size) b FROM artifacts GROUP BY kind")}
        free = c.execute(f"SELECT coalesce(sum(size),0) FROM artifacts WHERE sha256 NOT IN ({_KEPT})").fetchone()[0]
        return {"bytes": self.total_bytes(), "quota_bytes": self.quota_bytes, "reclaimable_bytes": free,
                "disk_free_bytes": shutil.disk_usage(self.root).free, "by_kind": kinds}

    def total_bytes(self) -> int:
        return self.store.conn.execute("SELECT coalesce(sum(size),0) FROM artifacts").fetchone()[0]

    def _make_room(self, size: int) -> None:
        over = self.total_bytes() + size - self.quota_bytes
        short = self.min_free_bytes + size - shutil.disk_usage(self.root).free
        need = max(over, short)
        if need <= 0:
            return
        freed = self.gc(target_bytes=need).freed_bytes
        if freed < need:
            limit = "the clip storage quota" if over >= short else "the free space kept for the rest of this machine"
            raise QuotaExceeded(f"storing {size / 1e6:.1f} MB would break {limit}; {need / 1e6:.1f} MB had to go and only "
                                f"{freed / 1e6:.1f} MB was safe to delete. Reject or retire clips, or raise the limit.")

    def gc(self, *, target_bytes: int | None = None, grace_s: float | None = None, dry_run: bool = False) -> GCReport:
        """Delete unprotected files unused for ``grace_s``, least recently used first, until ``target_bytes`` are free."""
        cutoff = self.store.clock() - (self.grace_s if grace_s is None else grace_s)
        rows = self.store.conn.execute(f"SELECT sha256, size, ext FROM artifacts WHERE used_at<=? AND sha256 NOT IN ({_KEPT}) ORDER BY used_at",
                                       (cutoff,)).fetchall()
        deleted, freed = [], 0
        for r in rows:
            if target_bytes is not None and freed >= target_bytes:
                break
            if not dry_run:
                with self.store.tx() as c:               # ask again: it may have been claimed a moment ago
                    if not c.execute(f"DELETE FROM artifacts WHERE sha256=? AND used_at<=? AND sha256 NOT IN ({_KEPT})", (r["sha256"], cutoff)).rowcount:
                        continue
                    self._path(r["sha256"], r["ext"]).unlink(missing_ok=True)
            deleted.append(r["sha256"])
            freed += r["size"]
        return GCReport(deleted, freed, dry_run)

    def sweep(self, older_than_s: float = 3600) -> int:
        """Remove what a killed process left behind: old temp files, and objects no database row knows."""
        removed, limit = 0, time.time() - older_than_s
        for path in [*self.tmp.iterdir(), *self.objects.glob("??/*")]:
            with contextlib.suppress(FileNotFoundError), self.store.tx() as c:
                known = path.parent != self.tmp and c.execute("SELECT 1 FROM artifacts WHERE sha256=?", (path.name[:64],)).fetchone()
                if not known and path.stat().st_mtime < limit:
                    path.unlink()
                    removed += 1
        return removed

    def check(self, *, verify: bool = False) -> list[str]:
        """Hashes of recorded files that are missing or damaged."""
        bad = []
        for r in self.store.conn.execute("SELECT sha256, size, ext FROM artifacts").fetchall():
            path = self._path(r["sha256"], r["ext"])
            if not path.exists() or path.stat().st_size != r["size"] or (verify and _hash(path) != r["sha256"]):
                bad.append(r["sha256"])
        return bad


def _hash(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
