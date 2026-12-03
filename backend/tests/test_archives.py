"""ZIP / RAR extraction, nesting, limits and ZIP-slip protection."""

import pytest

from app.models.enums import FileType
from app.services.archive import ArchiveError, ArchiveLimits, LimitExceeded, extract_archive
from app.services.file_validation import InvalidFile, detect_type, is_unsafe_archive_path, safe_display_name
from tests.factory import PEOPLE, build_rar, make_pdf, make_rar, make_zip, resume_text, zip_bytes

TXT = resume_text(PEOPLE[0]).encode()


def run(path, ftype, tmp, **limits):
    out = tmp / "out"
    out.mkdir(exist_ok=True)
    return extract_archive(path, ftype, out, ArchiveLimits(**limits) if limits else None, label=path.name), out


def test_zip_extracts_supported_and_ignores_others(tmp):
    pdf = make_pdf(tmp / "a.pdf", PEOPLE[1]).read_bytes()
    z = make_zip(tmp / "r.zip", {"a/jane.txt": TXT, "b/raj.pdf": pdf, "notes.xlsx": b"PK..", "photo.jpg": b"\xff\xd8",
                                 "__MACOSX/._jane.txt": b"junk", "dir/": b""})
    report, out = run(z, FileType.ZIP, tmp)
    assert sorted(e.filename for e in report.entries) == ["jane.txt", "raj.pdf"]
    assert {r[0].split("/")[-1] for r in report.ignored} == {"notes.xlsx", "photo.jpg"}
    # Files are written under random names inside the output dir only.
    for e in report.entries:
        assert e.path.parent == out and e.path.name != e.filename


def test_rar_extraction(tmp):
    r = make_rar(tmp / "r.rar", {"folder\\jane.txt": TXT, "raj.txt": resume_text(PEOPLE[1]).encode()})
    report, _ = run(r, FileType.RAR, tmp)
    assert sorted(e.filename for e in report.entries) == ["jane.txt", "raj.txt"]
    assert report.entries[0].archive_path.startswith("r.rar/")


def test_nested_zip_and_rar(tmp):
    inner = zip_bytes({"deep/inner.txt": TXT})
    rar = build_rar({"in_rar.txt": TXT, "inner.zip": inner})
    z = make_zip(tmp / "outer.zip", {"level1.rar": rar, "top.txt": TXT})
    report, _ = run(z, FileType.ZIP, tmp)
    paths = sorted(e.archive_path for e in report.entries)
    assert paths == [
        "outer.zip/level1.rar/in_rar.txt",
        "outer.zip/level1.rar/inner.zip/deep/inner.txt",
        "outer.zip/top.txt",
    ]


def test_nesting_depth_limit(tmp):
    lvl3 = zip_bytes({"d3.txt": TXT})
    lvl2 = zip_bytes({"l3.zip": lvl3, "d2.txt": TXT})
    z = make_zip(tmp / "l1.zip", {"l2.zip": lvl2, "d1.txt": TXT})
    report, _ = run(z, FileType.ZIP, tmp, max_depth=2)
    assert sorted(e.filename for e in report.entries) == ["d1.txt", "d2.txt"]
    assert any("depth" in reason for _, reason in report.ignored)


@pytest.mark.parametrize("name", ["../evil.txt", "../../etc/cron.d/evil.txt", "/abs/evil.txt", "C:/evil.txt", "a/../../evil.txt"])
def test_zip_slip_rejected(tmp, name):
    z = make_zip(tmp / "slip.zip", {name: TXT, "good.txt": TXT})
    report, out = run(z, FileType.ZIP, tmp)
    assert [e.filename for e in report.entries] == ["good.txt"]
    assert any("Unsafe path" in reason for _, reason in report.ignored)
    assert not (tmp / "evil.txt").exists() and not (tmp.parent / "evil.txt").exists()
    assert all(p.parent == out for p in out.iterdir())


def test_rar_traversal_rejected(tmp):
    r = make_rar(tmp / "slip.rar", {"..\\..\\evil.txt": TXT, "ok.txt": TXT})
    report, _ = run(r, FileType.RAR, tmp)
    assert [e.filename for e in report.entries] == ["ok.txt"]


def test_symlinks_rejected(tmp):
    z = make_zip(tmp / "s.zip", {"ok.txt": TXT}, symlinks={"link.txt": "/etc/passwd"})
    report, _ = run(z, FileType.ZIP, tmp)
    assert [e.filename for e in report.entries] == ["ok.txt"]
    assert any("Symbolic" in reason for _, reason in report.ignored)


def test_zip_bomb_ratio_rejected(tmp):
    z = make_zip(tmp / "bomb.zip", {"bomb.txt": b"0" * (20 * 1024 * 1024)})
    with pytest.raises(LimitExceeded, match="compression ratio"):
        run(z, FileType.ZIP, tmp, max_ratio=100, max_file_bytes=50 * 1024 * 1024)


def test_total_size_limit(tmp):
    z = make_zip(tmp / "big.zip", {f"f{i}.txt": TXT * 50 for i in range(10)})
    with pytest.raises(LimitExceeded, match="total uncompressed"):
        run(z, FileType.ZIP, tmp, max_total_bytes=len(TXT) * 50 * 3)


def test_entry_count_limit(tmp):
    z = make_zip(tmp / "many.zip", {f"f{i}.txt": TXT for i in range(30)})
    with pytest.raises(LimitExceeded, match="more than 20"):
        run(z, FileType.ZIP, tmp, max_entries=20)


def test_oversized_member_skipped(tmp):
    z = make_zip(tmp / "o.zip", {"huge.txt": b"x" * 3000, "ok.txt": TXT[:500]})
    report, _ = run(z, FileType.ZIP, tmp, max_file_bytes=1000)
    assert [e.filename for e in report.entries] == ["ok.txt"]


def test_mismatched_content_ignored(tmp):
    z = make_zip(tmp / "m.zip", {"fake.pdf": b"MZ\x90\x00 this is an exe", "ok.txt": TXT})
    report, _ = run(z, FileType.ZIP, tmp)
    assert [e.filename for e in report.entries] == ["ok.txt"]
    assert any("does not match" in reason for _, reason in report.ignored)


def test_corrupt_archive_errors(tmp):
    bad = tmp / "bad.zip"
    bad.write_bytes(b"PK\x03\x04garbage-not-a-zip")
    with pytest.raises(ArchiveError):
        run(bad, FileType.ZIP, tmp)


# --------------------------------------------------------------------------- file validation
def test_detect_type_checks_magic_bytes(tmp):
    p = tmp / "x.pdf"
    p.write_bytes(b"%PDF-1.4 ...")
    assert detect_type(p, "x.pdf") == FileType.PDF
    p2 = tmp / "evil.pdf"
    p2.write_bytes(b"MZ\x90\x00")
    with pytest.raises(InvalidFile):
        detect_type(p2, "evil.pdf")
    p3 = tmp / "zip_as_docx.docx"
    p3.write_bytes(zip_bytes({"a.txt": b"hi"}))
    with pytest.raises(InvalidFile):
        detect_type(p3, "zip_as_docx.docx")
    with pytest.raises(InvalidFile, match="Unsupported"):
        detect_type(p, "x.exe")
    bin_txt = tmp / "b.txt"
    bin_txt.write_bytes(b"\x00\x01\x02binary")
    with pytest.raises(InvalidFile):
        detect_type(bin_txt, "b.txt")


def test_safe_display_name_and_traversal_detection():
    assert safe_display_name("../../etc/passwd.pdf") == "passwd.pdf"
    assert safe_display_name("C:\\Users\\x\\cv.pdf") == "cv.pdf"
    assert safe_display_name("a\x00b\x1f.pdf") == "ab.pdf"
    assert is_unsafe_archive_path("../a") and is_unsafe_archive_path("/a") and is_unsafe_archive_path("a\\..\\..\\b")
    assert not is_unsafe_archive_path("folder/a..b.pdf")
