"""Split resume text into lines annotated with the section they belong to.

Knowing the section lets us ignore contact details that belong to referees, previous employers etc.
"""

import re
from dataclasses import dataclass

SECTION_ALIASES: dict[str, tuple[str, ...]] = {
    "references": (
        "references", "reference", "referees", "referee", "professional references", "references available",
        "character references", "rujukan",
    ),
    "experience": (
        "experience", "work experience", "professional experience", "employment history", "employment",
        "work history", "career history", "relevant experience", "internship", "internships", "pengalaman kerja",
    ),
    "education": ("education", "academic background", "academic qualifications", "qualifications", "pendidikan"),
    "skills": ("skills", "technical skills", "key skills", "core competencies", "competencies", "kemahiran"),
    "summary": ("summary", "professional summary", "profile", "career objective", "objective", "about me",
                "career summary", "personal statement"),
    "contact": ("contact", "contact information", "contact details", "personal details", "personal information",
                "personal particulars", "maklumat peribadi"),
    "projects": ("projects", "key projects"),
    "certifications": ("certifications", "certificates", "licenses", "awards", "achievements"),
    "languages": ("languages",),
    "interests": ("interests", "hobbies", "activities", "extracurricular activities"),
    "declaration": ("declaration",),
}
_ALIAS_TO_SECTION = {alias: sec for sec, aliases in SECTION_ALIASES.items() for alias in aliases}
_HEADING_CLEAN = re.compile(r"[^a-z ]+")


@dataclass
class Line:
    index: int
    text: str
    section: str  # "header" for everything before the first recognised heading
    offset: int   # character offset in the full text


def heading_section(line: str) -> str | None:
    if not line or len(line) > 45:
        return None
    key = _HEADING_CLEAN.sub(" ", line.lower()).strip()
    key = re.sub(r"\s+", " ", key)
    return _ALIAS_TO_SECTION.get(key)


def split_lines(text: str) -> list[Line]:
    lines: list[Line] = []
    section = "header"
    offset = 0
    for i, raw in enumerate(text.split("\n")):
        stripped = raw.strip()
        sec = heading_section(stripped)
        if sec:
            section = sec
        lines.append(Line(index=i, text=stripped, section=section, offset=offset))
        offset += len(raw) + 1
    return lines


def line_at_offset(lines: list[Line], offset: int) -> Line:
    lo, hi = 0, len(lines) - 1
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if lines[mid].offset <= offset:
            lo = mid
        else:
            hi = mid - 1
    return lines[lo]


REFERENCE_CONTEXT = re.compile(
    r"\b(referee|reference|supervisor|manager|reporting to|reported to|contact person|hr dept|"
    r"human resources|recruiter|agency|consultant:|prepared by|presented by)\b",
    re.I,
)
