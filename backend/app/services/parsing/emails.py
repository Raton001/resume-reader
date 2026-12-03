"""Email address extraction and candidate-email selection.

A syntactically valid address is NOT a verified address: we only ever report syntax validity.
"""

import re

from email_validator import EmailNotValidError, validate_email

from app.services.parsing.sections import REFERENCE_CONTEXT, Line, line_at_offset
from app.services.parsing.types import Candidate, clamp

EMAIL_RE = re.compile(
    r"(?<![A-Za-z0-9._%+\-])([A-Za-z0-9][A-Za-z0-9._%+\-]{0,63}@[A-Za-z0-9](?:[A-Za-z0-9\-]{0,62}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]{0,62}[A-Za-z0-9])?)*\.[A-Za-z]{2,24})(?![A-Za-z0-9\-])"
)
EMAIL_LABEL = re.compile(r"\b(e-?mail|email address|mail)\b\s*[:\-]?", re.I)
ROLE_LOCALPARTS = {
    "info", "hr", "careers", "career", "jobs", "job", "recruit", "recruitment", "recruiting", "talent", "admin",
    "noreply", "no-reply", "support", "contact", "hello", "sales", "office", "enquiry", "enquiries", "hiring",
    "humanresources", "resume", "cv", "apply", "webmaster", "marketing",
}


def normalize_email(email: str | None) -> str | None:
    if not email:
        return None
    return email.strip().lower()


def syntactically_valid(email: str) -> str | None:
    """Return the normalized address if its syntax is valid (no DNS / deliverability check)."""
    try:
        info = validate_email(email, check_deliverability=False)
    except EmailNotValidError:
        return None
    return info.normalized


def find_emails(text: str, lines: list[Line]) -> list[Candidate]:
    results: dict[str, Candidate] = {}
    total = max(len(text), 1)
    for m in EMAIL_RE.finditer(text):
        raw = m.group(1).rstrip(".")
        valid = syntactically_valid(raw)
        if not valid:
            continue
        key = valid.lower()
        line = line_at_offset(lines, m.start())
        score = 0.6
        rel = m.start() / total
        if rel < 0.2 or line.section in ("header", "contact"):
            score += 0.25
        elif rel < 0.5:
            score += 0.1
        if EMAIL_LABEL.search(line.text):
            score += 0.1
        if line.section == "references":
            score -= 0.55
        elif REFERENCE_CONTEXT.search(line.text):
            score -= 0.3
        local = key.split("@", 1)[0]
        if local in ROLE_LOCALPARTS or local.split(".")[0] in ROLE_LOCALPARTS:
            score -= 0.35
        cand = Candidate(value=valid, score=clamp(score), source="regex", line_index=line.index,
                         extra={"section": line.section})
        if key not in results or results[key].score < cand.score:
            results[key] = cand
    return sorted(results.values(), key=lambda c: c.score, reverse=True)


def name_tokens_match_email(email: str, name: str | None) -> bool:
    if not name:
        return False
    local = re.sub(r"[^a-z]", "", email.split("@", 1)[0].lower())
    tokens = [t for t in re.split(r"[^a-z]+", name.lower()) if len(t) >= 3]
    return any(t in local for t in tokens)


def choose_email(cands: list[Candidate], name: str | None) -> tuple[Candidate | None, list[str]]:
    notes: list[str] = []
    if not cands:
        return None, ["No email address found"]
    for c in cands:
        if name_tokens_match_email(c.value, name):
            c.score = clamp(c.score + 0.1)
    cands.sort(key=lambda c: c.score, reverse=True)
    best = cands[0]
    if best.extra.get("section") == "references" or best.score < 0.55:
        return None, ["Only referee/company email addresses found; candidate email not identified"]
    if len(cands) > 1:
        notes.append(f"{len(cands)} email addresses found; selected the most likely candidate address")
        if cands[1].score >= best.score - 0.05:
            best.score = clamp(best.score - 0.15)
            notes.append("Email selection is ambiguous")
    return best, notes
