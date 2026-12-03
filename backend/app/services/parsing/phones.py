"""Phone number extraction using Google's libphonenumber (``phonenumbers``).

The first number in a resume is not assumed to be the candidate's: numbers are scored by position,
section (references are penalised), labels (mobile/phone vs fax/office) and number type.
A number that parses as *valid* for its region is only syntactically valid — it is never "verified".
"""

import re

import phonenumbers
from phonenumbers import Leniency, PhoneNumberFormat, PhoneNumberMatcher, PhoneNumberType

from app.services.parsing.sections import REFERENCE_CONTEXT, Line, line_at_offset
from app.services.parsing.types import Candidate, clamp

MOBILE_LABEL = re.compile(r"\b(mobile|mob|cell|cellphone|hp|h/p|handphone|whatsapp|wa)\b", re.I)
PHONE_LABEL = re.compile(r"\b(phone|tel|telephone|contact|contact no|ph|no\. tel|t)\b\.?\s*[:\-]?", re.I)
FAX_LABEL = re.compile(r"\b(fax|facsimile)\b", re.I)
OFFICE_LABEL = re.compile(r"\b(office|company|main line|switchboard|ext\.?|extension)\b", re.I)


def format_phone(num: phonenumbers.PhoneNumber) -> dict:
    return {
        "e164": phonenumbers.format_number(num, PhoneNumberFormat.E164),
        "international": phonenumbers.format_number(num, PhoneNumberFormat.INTERNATIONAL),
        "country_code": f"+{num.country_code}",
        "region": phonenumbers.region_code_for_number(num),
        "type": _type_name(phonenumbers.number_type(num)),
    }


def _type_name(t: int) -> str:
    return {
        PhoneNumberType.MOBILE: "mobile",
        PhoneNumberType.FIXED_LINE: "fixed_line",
        PhoneNumberType.FIXED_LINE_OR_MOBILE: "fixed_or_mobile",
        PhoneNumberType.TOLL_FREE: "toll_free",
        PhoneNumberType.VOIP: "voip",
    }.get(t, "other")


def parse_phone(raw: str, region: str) -> dict | None:
    """Parse a single user-entered phone number. Returns formatted info or None if invalid."""
    if not raw or not raw.strip():
        return None
    try:
        num = phonenumbers.parse(raw, region.upper() if region else None)
    except phonenumbers.NumberParseException:
        return None
    if not phonenumbers.is_valid_number(num):
        return None
    return format_phone(num)


def normalize_phone(raw: str | None, region: str) -> str | None:
    info = parse_phone(raw or "", region)
    return info["e164"] if info else None


def find_phones(text: str, lines: list[Line], region: str) -> list[Candidate]:
    results: dict[str, Candidate] = {}
    total = max(len(text), 1)
    for match in PhoneNumberMatcher(text, region.upper() if region else "ZZ", leniency=Leniency.VALID):
        num = match.number
        info = format_phone(num)
        line = line_at_offset(lines, match.start)
        before = text[max(0, match.start - 40): match.start]
        context = line.text + " " + before
        score = 0.55
        rel = match.start / total
        if rel < 0.2 or line.section in ("header", "contact"):
            score += 0.25
        elif rel < 0.5:
            score += 0.05
        if MOBILE_LABEL.search(before) or MOBILE_LABEL.search(line.text):
            score += 0.15
        elif PHONE_LABEL.search(before):
            score += 0.08
        if FAX_LABEL.search(before[-20:]) or FAX_LABEL.search(line.text):
            score -= 0.6
        if OFFICE_LABEL.search(before[-25:]):
            score -= 0.2
        if info["type"] == "mobile":
            score += 0.05
        elif info["type"] in ("toll_free", "other"):
            score -= 0.2
        if line.section == "references":
            score -= 0.55
        elif line.section == "experience" or REFERENCE_CONTEXT.search(context):
            score -= 0.25
        # Year ranges / dates that happen to look like numbers are usually not explicit "+" numbers.
        if re.fullmatch(r"\(?\d{4}\)?\s*[-–]\s*\(?\d{4}\)?", match.raw_string.strip()):
            continue
        cand = Candidate(value=info["international"], score=clamp(score), source="phonenumbers",
                         line_index=line.index, extra={**info, "section": line.section, "raw": match.raw_string})
        key = info["e164"]
        if key not in results or results[key].score < cand.score:
            results[key] = cand
    return sorted(results.values(), key=lambda c: c.score, reverse=True)


def choose_phone(cands: list[Candidate]) -> tuple[Candidate | None, list[str]]:
    if not cands:
        return None, ["No valid phone number found"]
    best = cands[0]
    notes: list[str] = []
    if best.extra.get("section") == "references" or best.score < 0.35:
        return None, ["Only referee/office phone numbers found; candidate number not identified"]
    if len(cands) > 1:
        notes.append(f"{len(cands)} phone numbers found; selected the most likely candidate number")
        if cands[1].score >= best.score - 0.05:
            best.score = clamp(best.score - 0.15)
            notes.append("Phone selection is ambiguous")
    return best, notes
