"""Generate fictional sample resumes in every supported format into ../samples.

    python scripts/generate_samples.py
"""

import shutil
import sys
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests.factory import (  # noqa: E402
    PEOPLE,
    build_rar,
    make_doc,
    make_docx,
    make_pdf,
    make_scanned_like_pdf,
    make_txt,
    resume_text,
    zip_bytes,
)

OUT = Path(__file__).resolve().parents[2] / "samples"


def main() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    single = OUT / "individual"
    single.mkdir(parents=True)
    make_pdf(single / "candidate_001_nur_aisyah.pdf", PEOPLE[0])
    make_docx(single / "candidate_002_rajesh_kumar.docx", PEOPLE[1])
    make_doc(single / "candidate_003_tan_wei_ming.doc", PEOPLE[2], unicode_tail="Languages: English, 中文, Bahasa Melayu")
    make_txt(single / "candidate_004_emily_johnson.txt", PEOPLE[3])
    # Edge cases
    make_scanned_like_pdf(single / "edge_scanned_no_text.pdf")
    (single / "edge_no_contact_details.txt").write_text("Experienced professional seeking new opportunities.\nSkills: SQL\n")
    dup = replace(PEOPLE[0], phone="+60 17-234 5678")  # same email as candidate_001 -> duplicate
    make_txt(single / "edge_duplicate_of_001.txt", dup)

    tmp = OUT / ".tmp"
    tmp.mkdir()
    jan = {
        "january/carlos_mendes.pdf": make_pdf(tmp / "c.pdf", PEOPLE[4]).read_bytes(),
        "january/siti_hajar.docx": make_docx(tmp / "s.docx", PEOPLE[5]).read_bytes(),
        "january/notes.xlsx": b"ignored: unsupported type",
        "january/nested_archive.zip": zip_bytes({"emily_johnson.txt": resume_text(PEOPLE[3]).encode()}),
    }
    (OUT / "resumes_january.zip").write_bytes(zip_bytes(jan))
    feb = {
        "february\\rajesh_kumar.txt": resume_text(PEOPLE[1]).encode(),
        "february\\tan_wei_ming.doc": make_doc(tmp / "t.doc", PEOPLE[2]).read_bytes(),
    }
    (OUT / "resumes_february.rar").write_bytes(build_rar(feb))
    shutil.rmtree(tmp)
    for p in sorted(OUT.rglob("*")):
        if p.is_file():
            print(p.relative_to(OUT))


if __name__ == "__main__":
    main()
