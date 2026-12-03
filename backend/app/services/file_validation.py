"""File type detection by extension AND content signature (magic bytes).

A file is accepted only when its extension is supported and its actual content matches that type.
"""

import io
import re
import unicodedata
import zipfile
from pathlib import PurePosixPath

from app.models.enums import FileType

SUPPORTED_EXTENSIONS = {e.value for e in FileType}

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
RAR4_MAGIC = b"Rar!\x1a\x07\x00"
RAR5_MAGIC = b"Rar!\x1a\x07\x01\x00"
ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")


class InvalidFile(Exception):
    pass


def extension_of(filename: str) -> str:
    name = PurePosixPath(filename.replace("\\", "/")).name
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[1].lower()


def safe_display_name(filename: str, max_len: int = 255) -> str:
    """Strip any directory components / control characters from a user-supplied filename."""
    name = PurePosixPath((filename or "").replace("\\", "/")).name
    name = unicodedata.normalize("NFC", name)
    name = "".join(ch for ch in name if unicodedata.category(ch)[0] != "C")
    name = name.strip().strip(".") or "unnamed"
    if len(name) > max_len:
        stem, _, ext = name.rpartition(".")
        name = (stem[: max_len - len(ext) - 1] + "." + ext) if stem else name[:max_len]
    return name


def _looks_like_text(head: bytes) -> bool:
    if not head:
        return False
    if head.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        return True
    if b"\x00" in head:
        return False
    sample = head[:4096]
    control = sum(1 for b in sample if b < 32 and b not in (9, 10, 12, 13))
    return control / max(len(sample), 1) < 0.05


def _is_docx(path_or_bytes) -> bool:
    try:
        src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, bytes) else path_or_bytes
        with zipfile.ZipFile(src) as zf:
            names = set(zf.namelist())
            return "[Content_Types].xml" in names and "word/document.xml" in names
    except (zipfile.BadZipFile, OSError, ValueError):
        return False


def detect_type(path, declared_name: str) -> FileType:
    """Return the validated FileType or raise InvalidFile."""
    ext = extension_of(declared_name)
    if ext not in SUPPORTED_EXTENSIONS:
        raise InvalidFile(f"Unsupported file extension '.{ext}'" if ext else "File has no extension")
    with open(path, "rb") as fh:
        head = fh.read(8192)
    if not head:
        raise InvalidFile("File is empty")

    ok = False
    if ext == FileType.PDF:
        ok = b"%PDF-" in head[:1024]
    elif ext == FileType.DOC:
        ok = head.startswith(OLE_MAGIC)
        if not ok and head.startswith(b"{\\rtf"):
            raise InvalidFile("RTF documents saved with a .doc extension are not supported")
    elif ext == FileType.DOCX:
        ok = head.startswith(ZIP_MAGICS[0]) and _is_docx(path)
    elif ext == FileType.TXT:
        ok = _looks_like_text(head)
    elif ext == FileType.ZIP:
        ok = head.startswith(ZIP_MAGICS)
    elif ext == FileType.RAR:
        ok = head.startswith(RAR4_MAGIC) or head.startswith(RAR5_MAGIC)
    if not ok:
        raise InvalidFile(f"File content does not match its '.{ext}' extension")
    return FileType(ext)


_UNSAFE_SEGMENT = re.compile(r"^(\.\.?|)$")


def is_unsafe_archive_path(name: str) -> bool:
    """Detect directory traversal / absolute paths in archive member names (ZIP-slip)."""
    n = name.replace("\\", "/")
    if n.startswith("/") or re.match(r"^[a-zA-Z]:", n) or "\x00" in n:
        return True
    parts = [p for p in n.split("/")]
    return any(p == ".." for p in parts)
