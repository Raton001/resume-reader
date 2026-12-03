"""Generators for fictional test resumes in every supported format (PDF, DOCX, DOC, TXT, ZIP, RAR).

All people, companies, emails and phone numbers here are fictional (example.com / example.org domains).
"""

import io
import stat
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Person:
    name: str
    email: str
    phone: str
    location: str
    title: str = "Software Engineer"
    referee_name: str = "Dr. Lim Chee Keong"
    referee_email: str = "lim.ck@globex-example.com"
    referee_phone: str = "+60 19-888 7777"
    employer: str = "Globex Example Sdn Bhd"
    extra: list[str] = field(default_factory=list)


PEOPLE = [
    Person("Nur Aisyah binti Ahmad", "nur.aisyah@example.com", "+60 12-345 6789", "Petaling Jaya, Selangor",
           "Data Analyst"),
    Person("Rajesh a/l Kumar", "rajesh.kumar@example.org", "012-987 6543", "Kuala Lumpur, Malaysia",
           "Backend Developer"),
    Person("Tan Wei Ming", "weiming.tan@example.net", "+65 9123 4567", "Singapore", "Product Designer"),
    Person("Emily Johnson", "emily.johnson@example.com", "+44 7911 123456", "London, United Kingdom",
           "Marketing Manager"),
    Person("Carlos Mendes", "carlos.mendes@example.org", "+1 415 555 2671", "San Francisco, United States",
           "DevOps Engineer"),
    Person("Siti Hajar Ismail", "siti.hajar@example.com", "019-222 3344", "Johor Bahru, Johor", "Accountant"),
]


def resume_lines(p: Person) -> list[tuple[str, float, bool]]:
    """(text, font size, bold) lines of a realistic resume, including a References section."""
    return [
        ("CURRICULUM VITAE", 10, False),
        (p.name.upper() if "bin" not in p.name else p.name, 22, True),
        (p.title, 13, False),
        (f"{p.location} | {p.phone} | {p.email}", 10, False),
        ("", 10, False),
        ("PROFESSIONAL SUMMARY", 12, True),
        (f"{p.title} with 6 years of experience delivering measurable results.", 10, False),
        ("", 10, False),
        ("WORK EXPERIENCE", 12, True),
        (f"{p.employer} - Senior {p.title} (2019 - 2024)", 10, False),
        ("Office: +60 3-7890 1234", 10, False),
        ("Led a team of 5 and improved reporting accuracy by 30%.", 10, False),
        ("", 10, False),
        ("EDUCATION", 12, True),
        ("Universiti Example Malaysia - Bachelor of Computer Science (2014 - 2018)", 10, False),
        ("", 10, False),
        ("REFERENCES", 12, True),
        (p.referee_name, 10, False),
        (f"Head of Department, {p.employer}", 10, False),
        (f"{p.referee_email} | {p.referee_phone}", 10, False),
        *[(e, 10, False) for e in p.extra],
    ]


def resume_text(p: Person) -> str:
    return "\n".join(t for t, _, _ in resume_lines(p))


# --------------------------------------------------------------------------- PDF
def make_pdf(path: Path, p: Person) -> Path:
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    y = 60.0
    for text, size, bold in resume_lines(p):
        if text:
            page.insert_text((60, y), text, fontsize=size, fontname="hebo" if bold else "helv")
        y += size * 1.7
    doc.save(str(path))
    doc.close()
    return path


def make_scanned_like_pdf(path: Path) -> Path:
    """A PDF page without any text layer (like a scanned image)."""
    import pymupdf

    doc = pymupdf.open()
    page = doc.new_page()
    page.draw_rect(pymupdf.Rect(50, 50, 300, 300), color=(0, 0, 0), fill=(0.8, 0.8, 0.8))
    doc.save(str(path))
    doc.close()
    return path


# --------------------------------------------------------------------------- DOCX
def make_docx(path: Path, p: Person) -> Path:
    import docx
    from docx.shared import Pt

    d = docx.Document()
    d.sections[0].header.paragraphs[0].text = "Confidential"
    d.add_paragraph(p.name, style="Title")
    d.add_paragraph(p.title)
    table = d.add_table(rows=1, cols=3)
    table.rows[0].cells[0].text = p.location
    table.rows[0].cells[1].text = p.phone
    table.rows[0].cells[2].text = p.email
    for text, size, bold in resume_lines(p)[4:]:
        para = d.add_paragraph()
        if text:
            run = para.add_run(text)
            run.bold = bold
            run.font.size = Pt(size)
    d.save(str(path))
    return path


# --------------------------------------------------------------------------- DOC (Word 97 binary, OLE2/CFB)
_FREE, _END, _FATSECT = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD


def _dir_entry(name: str, typ: int, left: int, right: int, child: int, start: int, size: int) -> bytes:
    if not name:  # 64 name + 4 + 12 siblings/child + 48 (clsid, state, times, start, size) = 128
        return b"\x00" * 64 + struct.pack("<HBB", 0, 0, 0) + struct.pack("<III", _FREE, _FREE, _FREE) + b"\x00" * 48
    enc = name.encode("utf-16-le") + b"\x00\x00"
    out = enc.ljust(64, b"\x00") + struct.pack("<HBB", len(enc), typ, 1)
    out += struct.pack("<III", left, right, child) + b"\x00" * 16 + struct.pack("<I", 0) + b"\x00" * 16
    out += struct.pack("<IQ", start, size)
    assert len(out) == 128
    return out


def build_cfb(streams: dict[str, bytes]) -> bytes:
    """Minimal Compound File Binary writer (v3, 512-byte sectors). Streams must be >= 4096 bytes."""
    names = list(streams)
    assert len(names) == 2, "this tiny writer supports exactly two streams"
    sec = 512
    data_sectors = []
    for n in names:
        s = streams[n]
        assert len(s) >= 4096
        data_sectors.append((len(s) + sec - 1) // sec)
    fat_sector, dir_sector = 0, 1
    starts, cur = [], 2
    for count in data_sectors:
        starts.append(cur)
        cur += count
    total = cur
    fat = [_FREE] * 128
    fat[fat_sector] = _FATSECT
    fat[dir_sector] = _END
    for st, count in zip(starts, data_sectors, strict=False):
        for i in range(count):
            fat[st + i] = st + i + 1 if i < count - 1 else _END
    assert total <= 128
    # Directory: root(0) -> child = entry 1; entry 1 left sibling = entry 2 (shorter name sorts first).
    longer, shorter = sorted(range(2), key=lambda i: (len(names[i]), names[i].upper()), reverse=True)
    entries = [
        _dir_entry("Root Entry", 5, _FREE, _FREE, 1, _END, 0),
        _dir_entry(names[longer], 2, 2, _FREE, _FREE, starts[longer], len(streams[names[longer]])),
        _dir_entry(names[shorter], 2, _FREE, _FREE, _FREE, starts[shorter], len(streams[names[shorter]])),
        _dir_entry("", 0, 0, 0, 0, 0, 0),
    ]
    header = bytearray(512)
    header[0:8] = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    struct.pack_into("<HHHHH", header, 24, 0x003E, 0x0003, 0xFFFE, 9, 6)
    struct.pack_into("<IIIIIIIII", header, 40, 0, 1, dir_sector, 0, 4096, _END, 0, _END, 0)
    difat = [fat_sector] + [_FREE] * 108
    struct.pack_into("<109I", header, 76, *difat)
    body = bytearray(header)
    body += struct.pack("<128I", *fat)
    body += b"".join(entries)
    for n in names:
        s = streams[n]
        body += s + b"\x00" * ((-len(s)) % sec)
    return bytes(body)


def build_doc(text_ascii: str, text_unicode: str = "") -> bytes:
    """Build a Word 97 .doc whose text is split into a compressed (cp1252) piece and a UTF-16 piece."""
    csw, cslw, cb_fclcb = 14, 22, 93
    fib_len = 32 + 2 + csw * 2 + 2 + cslw * 4 + 2 + cb_fclcb * 8 + 2
    text_off = 1024
    a = text_ascii.replace("\n", "\r").encode("cp1252")
    u = text_unicode.replace("\n", "\r").encode("utf-16-le")
    u_off = text_off + len(a) + (len(a) % 2)
    wd = bytearray(max(4096, u_off + len(u) + 16))
    struct.pack_into("<HH", wd, 0, 0xA5EC, 0x00C1)
    struct.pack_into("<H", wd, 0x0A, 0x0200)  # fWhichTblStm = 1 -> "1Table"
    struct.pack_into("<H", wd, 0x20, csw)
    pos = 0x22 + csw * 2
    struct.pack_into("<H", wd, pos, cslw)
    lw_pos = pos + 2
    ccp_text = len(a) + len(u) // 2
    struct.pack_into("<i", wd, lw_pos + 3 * 4, ccp_text)
    pos = lw_pos + cslw * 4
    struct.pack_into("<H", wd, pos, cb_fclcb)
    fclcb_pos = pos + 2
    wd[text_off: text_off + len(a)] = a
    wd[u_off: u_off + len(u)] = u
    assert fib_len < text_off

    pieces = [(len(a), (text_off * 2) | 0x40000000)]
    if u:
        pieces.append((len(u) // 2, u_off))
    cps = [0]
    for cch, _ in pieces:
        cps.append(cps[-1] + cch)
    plc = struct.pack(f"<{len(cps)}I", *cps) + b"".join(struct.pack("<HIH", 0, fc, 0) for _, fc in pieces)
    clx = b"\x02" + struct.pack("<I", len(plc)) + plc
    table = bytearray(4096)
    table[0: len(clx)] = clx
    struct.pack_into("<II", wd, fclcb_pos + 33 * 8, 0, len(clx))
    return build_cfb({"WordDocument": bytes(wd), "1Table": bytes(table)})


def make_doc(path: Path, p: Person, unicode_tail: str = "") -> Path:
    path.write_bytes(build_doc(resume_text(p) + "\n", unicode_tail))
    return path


# --------------------------------------------------------------------------- TXT
def make_txt(path: Path, p: Person, encoding: str = "utf-8") -> Path:
    path.write_bytes(resume_text(p).encode(encoding))
    return path


# --------------------------------------------------------------------------- ZIP / RAR
def make_zip(path: Path, members: dict[str, bytes], *, symlinks: dict[str, str] | None = None) -> Path:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            info = zipfile.ZipInfo(name)  # explicit ZipInfo keeps unsafe names (../, /abs) verbatim
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, data)
        for name, target in (symlinks or {}).items():
            info = zipfile.ZipInfo(name)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, target)
    return path


def zip_bytes(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _rar_block(head_type: int, flags: int, body: bytes, add: bytes = b"") -> bytes:
    size = 7 + len(body)
    without_crc = struct.pack("<BHH", head_type, flags, size) + body
    crc = zlib.crc32(without_crc) & 0xFFFF
    return struct.pack("<H", crc) + without_crc + add


def build_rar(members: dict[str, bytes]) -> bytes:
    """RAR 4.x archive with 'stored' (uncompressed) entries."""
    out = b"Rar!\x1a\x07\x00"
    out += _rar_block(0x73, 0x0000, b"\x00\x00" + b"\x00\x00\x00\x00")
    for name, data in members.items():
        fname = name.replace("/", "\\").encode("utf-8")
        body = struct.pack(
            "<IIBIIBBHI",
            len(data), len(data), 2, zlib.crc32(data) & 0xFFFFFFFF, 0x5A210000, 20, 0x30, len(fname), 0x20,
        ) + fname
        out += _rar_block(0x74, 0x8000, body, data)
    out += _rar_block(0x7B, 0x4000, b"")
    return out


def make_rar(path: Path, members: dict[str, bytes]) -> Path:
    path.write_bytes(build_rar(members))
    return path
