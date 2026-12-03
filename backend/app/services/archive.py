"""Safe archive extraction (ZIP / RAR, nested).

Security properties:
* Member names are never used as filesystem paths: every entry is written to a random filename
  inside a dedicated temp directory, so directory traversal (ZIP-slip) is impossible by construction.
  Traversal / absolute names are additionally detected, rejected and reported.
* Symlinks, encrypted entries and device files are skipped.
* Zip-bomb protection: limits on entry count, nesting depth, per-file size, total uncompressed
  bytes and compression ratio. Sizes are enforced on the bytes actually read, not header claims.
"""

import logging
import stat
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import rarfile

from app.core.config import settings
from app.models.enums import ARCHIVE_TYPES, RESUME_TYPES, FileType
from app.services.file_validation import (
    InvalidFile,
    detect_type,
    extension_of,
    is_unsafe_archive_path,
    safe_display_name,
)

log = logging.getLogger(__name__)
CHUNK = 256 * 1024
JUNK_PREFIXES = ("__MACOSX/",)
JUNK_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


class ArchiveError(Exception):
    """The archive as a whole cannot be processed."""


class LimitExceeded(ArchiveError):
    pass


@dataclass
class ArchiveLimits:
    max_depth: int = settings.ARCHIVE_MAX_DEPTH
    max_entries: int = settings.ARCHIVE_MAX_ENTRIES
    max_total_bytes: int = settings.ARCHIVE_MAX_TOTAL_UNCOMPRESSED_MB * 1024 * 1024
    max_file_bytes: int = settings.MAX_RESUME_FILE_SIZE_MB * 1024 * 1024
    max_ratio: int = settings.ARCHIVE_MAX_COMPRESSION_RATIO

    @classmethod
    def from_settings(cls) -> "ArchiveLimits":
        return cls(
            max_depth=settings.ARCHIVE_MAX_DEPTH,
            max_entries=settings.ARCHIVE_MAX_ENTRIES,
            max_total_bytes=settings.ARCHIVE_MAX_TOTAL_UNCOMPRESSED_MB * 1024 * 1024,
            max_file_bytes=settings.MAX_RESUME_FILE_SIZE_MB * 1024 * 1024,
            max_ratio=settings.ARCHIVE_MAX_COMPRESSION_RATIO,
        )


@dataclass
class ExtractedEntry:
    path: Path
    filename: str
    archive_path: str
    file_type: FileType


@dataclass
class ArchiveReport:
    entries: list[ExtractedEntry] = field(default_factory=list)
    ignored: list[tuple[str, str]] = field(default_factory=list)  # (member path, reason)
    total_bytes: int = 0
    entries_seen: int = 0


@dataclass
class _Member:
    name: str
    size: int
    compressed: int
    is_dir: bool
    is_symlink: bool
    encrypted: bool
    handle: object


def _zip_members(zf: zipfile.ZipFile):
    for info in zf.infolist():
        mode = (info.external_attr >> 16) & 0xFFFF
        yield _Member(
            name=info.filename,
            size=info.file_size,
            compressed=info.compress_size,
            is_dir=info.is_dir(),
            is_symlink=stat.S_ISLNK(mode),
            encrypted=bool(info.flag_bits & 0x1),
            handle=info,
        )


def _rar_members(rf: rarfile.RarFile):
    for info in rf.infolist():
        yield _Member(
            name=info.filename,
            size=info.file_size or 0,
            compressed=info.compress_size or 0,
            is_dir=info.is_dir(),
            is_symlink=info.is_symlink(),
            encrypted=info.needs_password(),
            handle=info,
        )


def _open_archive(path: Path, ftype: FileType):
    try:
        if ftype == FileType.ZIP:
            zf = zipfile.ZipFile(path)
            return zf, _zip_members(zf)
        rf = rarfile.RarFile(str(path))
        if rf.needs_password():
            raise ArchiveError("Archive is password protected")
        return rf, _rar_members(rf)
    except zipfile.BadZipFile as exc:
        raise ArchiveError(f"Corrupt or invalid ZIP archive: {exc}") from exc
    except rarfile.Error as exc:
        raise ArchiveError(f"Corrupt or unsupported RAR archive: {exc}") from exc


def _copy_limited(src, dest: Path, limit: int, report: ArchiveReport, limits: ArchiveLimits) -> int:
    written = 0
    with open(dest, "wb") as out:
        while chunk := src.read(CHUNK):
            written += len(chunk)
            if written > limit:
                raise _EntryTooLarge()
            if report.total_bytes + written > limits.max_total_bytes:
                raise LimitExceeded("Archive exceeds the maximum total uncompressed size")
            out.write(chunk)
    return written


class _EntryTooLarge(Exception):
    pass


def extract_archive(
    archive_path: Path,
    file_type: FileType,
    out_dir: Path,
    limits: ArchiveLimits | None = None,
    *,
    label: str = "",
) -> ArchiveReport:
    """Extract supported resumes from an archive (recursively) into ``out_dir``."""
    limits = limits or ArchiveLimits.from_settings()
    report = ArchiveReport()
    _extract(archive_path, file_type, out_dir, limits, report, depth=1, prefix=label)
    return report


def _extract(path: Path, ftype: FileType, out_dir: Path, limits: ArchiveLimits, report: ArchiveReport, *, depth: int, prefix: str) -> None:
    archive, members = _open_archive(path, ftype)
    try:
        for m in members:
            display = f"{prefix}/{m.name}" if prefix else m.name
            if m.is_dir:
                continue
            report.entries_seen += 1
            if report.entries_seen > limits.max_entries:
                raise LimitExceeded(f"Archive contains more than {limits.max_entries} entries")
            norm = m.name.replace("\\", "/")
            base = norm.rsplit("/", 1)[-1]
            if norm.startswith(JUNK_PREFIXES) or base in JUNK_NAMES or base.startswith("~$") or base.startswith("._"):
                continue
            if is_unsafe_archive_path(m.name):
                report.ignored.append((display, "Unsafe path rejected (directory traversal / absolute path)"))
                log.warning("Rejected unsafe archive member path: %r", m.name)
                continue
            if m.is_symlink:
                report.ignored.append((display, "Symbolic links are not allowed"))
                continue
            ext = extension_of(base)
            if ext not in {t.value for t in RESUME_TYPES | ARCHIVE_TYPES}:
                report.ignored.append((display, f"Unsupported file type '.{ext}'" if ext else "No file extension"))
                continue
            if m.encrypted:
                report.ignored.append((display, "Encrypted / password-protected entry"))
                continue
            is_nested = ext in {t.value for t in ARCHIVE_TYPES}
            if is_nested and depth >= limits.max_depth:
                report.ignored.append((display, f"Nested archive exceeds maximum depth of {limits.max_depth}"))
                continue
            per_file_limit = limits.max_total_bytes if is_nested else limits.max_file_bytes
            if m.size > per_file_limit:
                report.ignored.append((display, "File exceeds the maximum allowed size"))
                continue
            if m.compressed and m.size / max(m.compressed, 1) > limits.max_ratio and m.size > 1024 * 1024:
                raise LimitExceeded(f"Suspicious compression ratio for '{display}' (possible zip bomb)")

            dest = out_dir / f"{uuid.uuid4().hex}.{ext}"
            try:
                src = archive.open(m.handle)
                with src:
                    written = _copy_limited(src, dest, per_file_limit, report, limits)
            except _EntryTooLarge:
                dest.unlink(missing_ok=True)
                report.ignored.append((display, "File exceeds the maximum allowed size"))
                continue
            except LimitExceeded:
                dest.unlink(missing_ok=True)
                raise
            except (rarfile.Error, zipfile.BadZipFile, OSError, RuntimeError, EOFError) as exc:
                dest.unlink(missing_ok=True)
                if isinstance(exc, rarfile.RarCannotExec):
                    raise ArchiveError(
                        "RAR extraction tool not available on the server (install unrar, unar or bsdtar)"
                    ) from exc
                report.ignored.append((display, f"Could not extract entry: {exc}"))
                continue
            report.total_bytes += written

            try:
                detected = detect_type(dest, base)
            except InvalidFile as exc:
                dest.unlink(missing_ok=True)
                report.ignored.append((display, str(exc)))
                continue

            if detected in ARCHIVE_TYPES:
                try:
                    _extract(dest, detected, out_dir, limits, report, depth=depth + 1, prefix=display)
                except LimitExceeded:
                    raise
                except ArchiveError as exc:
                    report.ignored.append((display, str(exc)))
                finally:
                    dest.unlink(missing_ok=True)
                continue

            report.entries.append(
                ExtractedEntry(path=dest, filename=safe_display_name(base), archive_path=display[:1000], file_type=detected)
            )
    finally:
        archive.close()
