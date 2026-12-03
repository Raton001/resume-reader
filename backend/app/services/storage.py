"""Private file storage. Files are stored under random keys outside any web root and are only
served through authenticated, organization-scoped API endpoints."""

import hashlib
import os
import re
import shutil
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from app.core.config import settings

CHUNK = 1024 * 1024
_KEY_RE = re.compile(r"^[a-zA-Z0-9_\-/]+(\.[a-z0-9]{1,5})?$")


class FileTooLarge(Exception):
    pass


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        (self.root / "tmp").mkdir(exist_ok=True)

    # -- keys ---------------------------------------------------------------
    def new_key(self, org_id: uuid.UUID, area: str, ext: str = "") -> str:
        ext = f".{ext.lower()}" if ext and re.fullmatch(r"[a-z0-9]{1,5}", ext.lower()) else ""
        return f"{area}/{org_id}/{uuid.uuid4().hex}{ext}"

    def path(self, key: str) -> Path:
        if not _KEY_RE.match(key) or ".." in key:
            raise ValueError("Invalid storage key")
        p = (self.root / key).resolve()
        if self.root not in p.parents:
            raise ValueError("Invalid storage key")
        return p

    # -- write --------------------------------------------------------------
    def save_stream(self, src: BinaryIO, key: str, max_bytes: int) -> tuple[int, str]:
        """Copy ``src`` into storage, enforcing ``max_bytes``. Returns (size, sha256)."""
        dest = self.path(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        tmp = dest.with_suffix(dest.suffix + ".part")
        try:
            with open(tmp, "wb") as out:
                while chunk := src.read(CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise FileTooLarge(f"File exceeds limit of {max_bytes // (1024 * 1024)} MB")
                    digest.update(chunk)
                    out.write(chunk)
            os.chmod(tmp, 0o600)
            tmp.replace(dest)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        return size, digest.hexdigest()

    def save_bytes(self, data: bytes, key: str) -> tuple[int, str]:
        import io

        return self.save_stream(io.BytesIO(data), key, max_bytes=len(data) + 1)

    def delete(self, key: str | None) -> None:
        if not key:
            return
        try:
            self.path(key).unlink(missing_ok=True)
        except ValueError:
            pass

    def exists(self, key: str) -> bool:
        return self.path(key).exists()

    # -- temp ---------------------------------------------------------------
    @property
    def tmp_root(self) -> Path:
        d = self.root / "tmp"
        d.mkdir(parents=True, exist_ok=True, mode=0o700)
        return d

    @contextmanager
    def temp_dir(self):
        d = Path(tempfile.mkdtemp(prefix="re_", dir=self.tmp_root))
        try:
            yield d
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def cleanup_temp(self, max_age_minutes: int) -> int:
        removed = 0
        cutoff = time.time() - max_age_minutes * 60
        for p in self.tmp_root.iterdir():
            try:
                if p.stat().st_mtime < cutoff:
                    shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
                    removed += 1
            except FileNotFoundError:
                continue
        # Stale partial uploads
        for p in self.root.rglob("*.part"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink(missing_ok=True)
                    removed += 1
            except FileNotFoundError:
                continue
        return removed


_storage: LocalStorage | None = None


def get_storage() -> LocalStorage:
    global _storage
    if _storage is None or _storage.root != Path(settings.STORAGE_DIR).resolve():
        _storage = LocalStorage(settings.STORAGE_DIR)
    return _storage
