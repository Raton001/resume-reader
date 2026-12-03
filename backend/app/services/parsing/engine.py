"""Resume information extraction engine.

Pipeline: rules (regex + libphonenumber + structural name detection) -> optional AI fallback for
low-confidence / missing fields -> verification of AI output against the source text -> confidence scoring.
Missing information is returned as ``None``; values are never invented.
"""

import logging
import re
from dataclasses import dataclass, field

from app.core.config import settings
from app.services.ai import AIError, AIProvider, AITransientError
from app.services.parsing.emails import choose_email, find_emails, syntactically_valid
from app.services.parsing.locations import find_locations
from app.services.parsing.names import choose_name, clean_name, find_names, is_plausible_name
from app.services.parsing.phones import choose_phone, find_phones, parse_phone
from app.services.parsing.sections import split_lines
from app.services.parsing.types import FieldResult
from app.services.text_extraction import ExtractedDocument

log = logging.getLogger(__name__)

WEIGHTS = {"full_name": 0.4, "email": 0.3, "phone": 0.3}


@dataclass
class ParsedResume:
    full_name: FieldResult = field(default_factory=FieldResult)
    email: FieldResult = field(default_factory=FieldResult)
    phone: FieldResult = field(default_factory=FieldResult)
    location: FieldResult = field(default_factory=FieldResult)
    notes: list[str] = field(default_factory=list)
    method: str = "rules"
    ai_error: str | None = None

    @property
    def phone_e164(self) -> str | None:
        return self.phone.extra.get("e164")

    @property
    def phone_country_code(self) -> str | None:
        return self.phone.extra.get("country_code")

    def field_confidence(self) -> dict:
        return {
            "full_name": self.full_name.confidence if self.full_name.value else 0.0,
            "email": self.email.confidence if self.email.value else 0.0,
            "phone": self.phone.confidence if self.phone.value else 0.0,
            "location": self.location.confidence if self.location.value else 0.0,
        }

    def overall_confidence(self) -> float:
        fc = self.field_confidence()
        return round(sum(fc[k] * w for k, w in WEIGHTS.items()), 3)

    def needs_review(self, threshold: float) -> bool:
        fc = self.field_confidence()
        return any(fc[k] < threshold for k in WEIGHTS)


def _norm_ws(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().lower()


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def parse_resume(
    doc: ExtractedDocument,
    *,
    region: str = settings.DEFAULT_PHONE_REGION,
    ai: AIProvider | None = None,
    ai_threshold: float = settings.AI_FALLBACK_THRESHOLD,
) -> ParsedResume:
    text = doc.text
    lines = split_lines(text)
    result = ParsedResume()

    email_cands = find_emails(text, lines)
    phone_cands = find_phones(text, lines, region)
    name_cands = find_names(lines, doc.blocks, [c.value for c in email_cands])

    name, notes = choose_name(name_cands)
    result.notes += notes
    email, notes = choose_email(email_cands, name.value if name else None)
    result.notes += notes
    phone, notes = choose_phone(phone_cands)
    result.notes += notes
    loc_cands = find_locations(lines)

    result.full_name = FieldResult.from_candidate(name)
    result.email = FieldResult.from_candidate(email)
    result.phone = FieldResult.from_candidate(phone)
    result.location = FieldResult.from_candidate(loc_cands[0] if loc_cands else None)

    if ai is not None:
        weak = [
            k for k in ("full_name", "email", "phone")
            if getattr(result, k).value is None or getattr(result, k).confidence < ai_threshold
        ]
        if weak:
            _apply_ai(result, ai, text, region, email_cands, phone_cands, weak)

    if result.full_name.value and result.full_name.confidence < settings.REVIEW_CONFIDENCE_THRESHOLD:
        result.notes.append("Candidate name detected with low confidence")
    # De-duplicate notes, preserve order
    result.notes = list(dict.fromkeys(result.notes))
    return result


def _apply_ai(result: ParsedResume, ai: AIProvider, text: str, region: str, email_cands, phone_cands, weak: list[str]) -> None:
    try:
        out = ai.extract_contact(text)
    except AITransientError:
        raise
    except AIError as exc:
        result.ai_error = str(exc)
        result.notes.append("AI-assisted extraction failed; rule-based results kept")
        log.warning("AI extraction failed: %s", exc)
        return

    used = False
    norm_text = _norm_ws(text)
    text_digits = _digits(text)

    # Name: must literally appear in the resume and look like a person's name.
    if "full_name" in weak and out.full_name:
        candidate = clean_name(out.full_name)
        if _norm_ws(out.full_name) in norm_text and is_plausible_name(out.full_name):
            agrees = result.full_name.value and _norm_ws(result.full_name.value) == _norm_ws(candidate)
            conf = 0.92 if agrees else 0.75
            if not result.full_name.value or conf > result.full_name.confidence:
                result.full_name = FieldResult(value=candidate, confidence=conf, source="ai")
                used = True
        else:
            result.notes.append("AI-suggested name was rejected (not found in resume text)")

    # Email: must be one of the addresses actually present in the text.
    if "email" in weak and out.email:
        valid = syntactically_valid(out.email)
        present = {c.value.lower(): c for c in email_cands}
        if valid and valid.lower() in present:
            src = present[valid.lower()]
            if src.extra.get("section") != "references":
                conf = max(0.8, src.score)
                if not result.email.value or conf > result.email.confidence:
                    result.email = FieldResult(value=src.value, confidence=conf, source="ai", extra=src.extra)
                    used = True
        else:
            result.notes.append("AI-suggested email was rejected (not found in resume text)")

    # Phone: must parse as a valid number and its digits must appear in the text.
    if "phone" in weak and out.phone:
        info = parse_phone(out.phone, region)
        if info and (_digits(out.phone) in text_digits or _digits(info["e164"]) in text_digits):
            match = next((c for c in phone_cands if c.extra.get("e164") == info["e164"]), None)
            conf = max(0.8, match.score) if match else 0.7
            if not result.phone.value or conf > result.phone.confidence:
                result.phone = FieldResult(value=info["international"], confidence=conf, source="ai", extra=info)
                used = True
        else:
            result.notes.append("AI-suggested phone number was rejected (not found / invalid)")

    if not result.location.value and out.location and _norm_ws(out.location) in norm_text:
        result.location = FieldResult(value=out.location[:300], confidence=0.7, source="ai")
        used = True

    if used:
        result.method = "rules+ai"
