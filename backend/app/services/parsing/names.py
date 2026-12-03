"""Candidate name detection.

Signals (combined): explicit "Name:" labels, document structure (largest / title-styled / bold text near
the top), position in the header area, agreement with the email local part, and proximity to contact
details. Company names, job titles, section headings, locations and anything in a References section
are rejected so that employers, recruiters and referees are not mistaken for the candidate.
"""

import re
import statistics

from app.services.parsing.locations import is_place
from app.services.parsing.sections import REFERENCE_CONTEXT, Line, heading_section
from app.services.parsing.types import Candidate, clamp
from app.services.text_extraction import TextBlock

NAME_LABEL = re.compile(r"^(?:full\s*name|name|candidate(?:'s)?\s*name|applicant\s*name|nama(?:\s*penuh)?)\s*[:\-–]\s*(.+)$", re.I)
HONORIFICS = re.compile(
    r"^(?:mr|mrs|ms|miss|mx|dr|prof|ir|ts|sr|cik|encik|puan|tuan|dato'?|datuk|datin|tan sri|haji|hajah)\.?\s+",
    re.I,
)
CONNECTORS = {
    "bin", "binti", "bte", "bt", "b.", "bt.", "a/l", "a/p", "s/o", "d/o", "al", "el", "van", "von", "de", "da",
    "del", "der", "den", "di", "dos", "das", "du", "la", "le", "ibn", "binte", "y", "e",
}
STOPWORDS = {
    "resume", "curriculum", "vitae", "cv", "profile", "summary", "objective", "experience", "education", "skills",
    "contact", "address", "phone", "email", "mobile", "page", "references", "reference", "career", "professional",
    "personal", "details", "information", "declaration", "portfolio", "linkedin", "github", "website", "languages",
    "projects", "certifications", "achievements", "interests", "hobbies", "about", "me", "work", "employment",
    "history", "qualifications", "academic", "confidential", "private", "updated", "date", "nationality",
    "birth", "gender", "religion", "status", "marital", "expected", "salary", "availability", "notice", "period",
    "biodata", "application", "position", "applied", "for", "the", "and", "of", "in", "at", "to", "with",
}
COMPANY_WORDS = {
    "sdn", "bhd", "berhad", "ltd", "limited", "inc", "llc", "llp", "corp", "corporation", "company", "co", "plc",
    "gmbh", "pte", "pty", "group", "holdings", "technologies", "technology", "solutions", "consulting",
    "consultancy", "services", "bank", "university", "universiti", "college", "kolej", "school", "sekolah",
    "institute", "institut", "academy", "hospital", "enterprise", "enterprises", "industries", "international",
    "global", "systems", "software", "agency", "recruitment", "partners", "associates", "trading", "ventures",
    "media", "studio", "labs", "capital", "foundation", "ministry", "department", "jabatan", "council",
}
TITLE_WORDS = {
    "engineer", "developer", "manager", "executive", "analyst", "designer", "consultant", "officer", "assistant",
    "intern", "internship", "specialist", "director", "accountant", "administrator", "architect", "lead", "senior",
    "junior", "technician", "coordinator", "supervisor", "sales", "marketing", "data", "scientist", "teacher",
    "lecturer", "nurse", "clerk", "programmer", "associate", "head", "chief", "president", "vice", "trainee",
    "graduate", "student", "fresh", "representative", "advisor", "auditor", "operator", "recruiter", "writer",
    "editor", "full", "stack", "frontend", "backend", "devops", "cloud", "product", "project", "business",
    "finance", "financial", "human", "resources", "operations", "customer", "service", "support", "quality",
    "assurance", "mechanical", "electrical", "civil", "chemical", "web", "mobile", "ui", "ux", "it", "hr",
}
_TOKEN_OK = re.compile(r"^[^\W\d_](?:[^\W\d_]|['’\-.])*\.?$|^[a-z]/[a-z]$", re.I)


def _strip_label_and_honorific(s: str) -> str:
    s = s.strip().strip("|•·-–:,").strip()
    m = NAME_LABEL.match(s)
    if m:
        s = m.group(1)
    for _ in range(2):
        s = HONORIFICS.sub("", s).strip()
    # Cut trailing credential noise such as ", MBA" or "(PhD)" or " | Software Engineer"
    s = re.split(r"\s*[|•·]\s*|\s{2,}|\s+[-–]\s+", s)[0]
    s = re.sub(r",\s*(?:[A-Z]{2,6}\.?\s*)+$", "", s)
    s = re.sub(r"\s*\((?:[A-Za-z.]{2,8})\)$", "", s)
    return s.strip().strip(",.")


def is_plausible_name(raw: str) -> bool:
    s = _strip_label_and_honorific(raw)
    if not (3 <= len(s) <= 70):
        return False
    # '/' is only allowed in the Malaysian/Indian patronymic connectors a/l, a/p, s/o, d/o.
    without_connectors = re.sub(r"(?<!\w)(?:a/l|a/p|s/o|d/o)(?!\w)", " ", s, flags=re.I)
    if re.search(r"[\d@:\\#&+=_<>{}\[\]|;!?%$*/(),\"]", without_connectors):
        return False
    if heading_section(s) or is_place(s):
        return False
    tokens = s.split()
    if not 2 <= len(tokens) <= 6:
        return False
    lowered = [t.lower().strip(".,") for t in tokens]
    if any(t in STOPWORDS for t in lowered if t not in CONNECTORS):
        return False
    if any(t in COMPANY_WORDS for t in lowered):
        return False
    title_hits = sum(1 for t in lowered if t in TITLE_WORDS)
    if title_hits >= 1:
        return False
    main = [t for t in tokens if t.lower() not in CONNECTORS]
    if len(main) < 2 and not (len(main) == 1 and len(tokens) >= 3):
        return False
    for t in tokens:
        if t.lower() in CONNECTORS:
            continue
        if not _TOKEN_OK.match(t):
            return False
        if len(t.strip(".")) == 0:
            return False
    is_upper = s.isupper()
    if not is_upper and not all(t[0].isupper() for t in main):
        return False
    # Single-letter initials are fine, but not all tokens can be initials.
    if all(len(t.strip(".")) <= 1 for t in main):
        return False
    return True


def smart_case(name: str) -> str:
    """Title-case names written in ALL CAPS ('JOHN O'NEIL-SMITH' -> "John O'Neil-Smith")."""
    if not name.isupper():
        return name

    def cap(word: str) -> str:
        if word.lower() in CONNECTORS and "/" in word:
            return word.lower()
        parts = re.split(r"([\-'’])", word.lower())
        return "".join(p.capitalize() if p not in "-'’" else p for p in parts)

    return " ".join(cap(w) for w in name.split())


def clean_name(raw: str) -> str:
    return smart_case(re.sub(r"\s+", " ", _strip_label_and_honorific(raw)))


def find_names(lines: list[Line], blocks: list[TextBlock], emails: list[str]) -> list[Candidate]:
    cands: dict[str, Candidate] = {}

    def add(raw: str, score: float, source: str, idx: int) -> None:
        if not is_plausible_name(raw):
            return
        name = clean_name(raw)
        key = name.lower()
        existing = cands.get(key)
        if existing:
            # Agreement between independent signals increases confidence.
            existing.score = clamp(max(existing.score, score) + 0.07)
            existing.extra.setdefault("signals", []).append(source)
        else:
            cands[key] = Candidate(value=name, score=score, source=source, line_index=idx, extra={"signals": [source]})

    # 1) Explicit labels (outside the references section)
    for line in lines[:120]:
        if line.section == "references":
            continue
        m = NAME_LABEL.match(line.text)
        if m and not REFERENCE_CONTEXT.search(line.text):
            add(m.group(1), 0.9, "label", line.index)

    # 2) Layout: largest font / Title style / bold text among the first blocks
    top_blocks = [b for b in blocks[:25] if b.text and heading_section(b.text) is None]
    sizes = [b.size for b in top_blocks if b.size]
    if sizes:
        median = statistics.median(sizes)
        biggest = max(sizes)
        for b in top_blocks[:15]:
            if b.size and b.size == biggest and biggest >= median * 1.15:
                add(b.text, 0.85, "layout:largest-font", b.order)
    for b in top_blocks[:10]:
        if b.style and b.style.lower() in ("title", "heading 1", "name"):
            add(b.text, 0.8, f"layout:style:{b.style}", b.order)
        elif b.bold and b.order <= 3:
            add(b.text, 0.7, "layout:bold-top", b.order)

    # 3) Position: plausible name lines in the header area
    position = 0
    for line in lines[:20]:
        if not line.text:
            continue
        if line.section not in ("header", "contact"):
            break
        position += 1
        score = max(0.72 - 0.06 * (position - 1), 0.4)
        add(line.text, score, "position", line.index)
        # Lines like "Jane Doe | jane@x.com | +60..." -> try the first segment
        first_seg = re.split(r"\s*[|•·,]\s*|\s{2,}", line.text)[0]
        if first_seg != line.text:
            add(first_seg, score - 0.05, "position:segment", line.index)

    # 4) Email local-part agreement
    for c in cands.values():
        for email in emails[:2]:
            local = re.sub(r"[^a-z]", "", email.split("@")[0].lower())
            tokens = [t for t in re.split(r"[^a-z]+", c.value.lower()) if len(t) >= 3 and t not in CONNECTORS]
            if tokens and sum(1 for t in tokens if t in local) >= 1:
                c.score = clamp(c.score + 0.1)
                c.extra.setdefault("signals", []).append("email-match")
                break

    return sorted(cands.values(), key=lambda c: (c.score, -c.line_index), reverse=True)


def choose_name(cands: list[Candidate]) -> tuple[Candidate | None, list[str]]:
    if not cands:
        return None, ["Candidate name could not be identified"]
    best = cands[0]
    notes = []
    if len(cands) > 1 and cands[1].score >= best.score - 0.03 and cands[1].value.lower() != best.value.lower():
        best.score = clamp(best.score - 0.15)
        notes.append("Several possible names found; please confirm the candidate name")
    return best, notes
