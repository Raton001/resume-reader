"""Email, phone, name and location extraction + AI fallback safety."""

import pytest

from app.services.ai import AIError, AIExtraction, AIProvider, AITransientError
from app.services.parsing.emails import find_emails, syntactically_valid
from app.services.parsing.engine import parse_resume
from app.services.parsing.names import clean_name, is_plausible_name
from app.services.parsing.phones import parse_phone
from app.services.parsing.sections import split_lines
from app.services.text_extraction import ExtractedDocument, _blocks_from_text, normalize_text


def parse(text: str, region: str = "MY", ai: AIProvider | None = None):
    t = normalize_text(text)
    return parse_resume(ExtractedDocument(text=t, blocks=_blocks_from_text(t)), region=region, ai=ai)


# --------------------------------------------------------------------------- emails
def test_email_basic_and_normalization():
    r = parse("Jane Doe\nEmail: Jane.Doe@Example.COM\n+60 12-345 6789")
    assert r.email.value.lower() == "jane.doe@example.com"


def test_email_invalid_syntax_ignored():
    t = "Jane Doe\njane@@example..com\njane@localhost\n"
    assert find_emails(t, split_lines(t)) == []


def test_email_syntax_validation_only():
    assert syntactically_valid("someone@example.com")
    assert syntactically_valid("bad@") is None


def test_referee_email_not_selected():
    r = parse("Jane Doe\njane.doe@example.com\n\nREFERENCES\nJohn Smith\njohn.smith@corp-example.com\n")
    assert r.email.value == "jane.doe@example.com"


def test_only_referee_email_returns_none():
    r = parse("Jane Doe\n+60 12-345 6789\n\nREFERENCES\nJohn Smith\njohn.smith@corp-example.com\n")
    assert r.email.value is None
    assert any("referee" in n.lower() for n in r.notes)


def test_company_role_email_not_selected():
    r = parse("Jane Doe\nApplied via careers@acme-example.com\n")
    assert r.email.value is None


# --------------------------------------------------------------------------- phones
@pytest.mark.parametrize(
    "raw,e164,cc",
    [
        ("+60 12-345 6789", "+60123456789", "+60"),
        ("012-345 6789", "+60123456789", "+60"),
        ("(+65) 9123 4567", "+6591234567", "+65"),
        ("+44 7911 123456", "+447911123456", "+44"),
        ("+1 (415) 555-2671", "+14155552671", "+1"),
        ("+91 98765 43210", "+919876543210", "+91"),
    ],
)
def test_international_phones(raw, e164, cc):
    r = parse(f"Jane Doe\nMobile: {raw}\njane@example.com")
    assert r.phone_e164 == e164
    assert r.phone_country_code == cc


def test_first_phone_is_not_assumed():
    text = (
        "Jane Doe\njane@example.com\nFax: +60 3-2222 3333\nMobile: +60 12-345 6789\n\n"
        "WORK EXPERIENCE\nAcme Example Sdn Bhd, Office: +60 3-7890 1234\n"
    )
    assert parse(text).phone_e164 == "+60123456789"


def test_referee_phone_not_selected():
    r = parse("Jane Doe\njane@example.com\n\nREFERENCES\nJohn Smith\n+60 19-888 7777\n")
    assert r.phone.value is None


def test_invalid_phone_and_years_not_matched():
    r = parse("Jane Doe\njane@example.com\nWorked 2015 - 2019 on 123456 widgets\n")
    assert r.phone.value is None


def test_parse_phone_manual_entry():
    assert parse_phone("0123456789", "MY")["e164"] == "+60123456789"
    assert parse_phone("12345", "MY") is None


# --------------------------------------------------------------------------- names
@pytest.mark.parametrize(
    "line,ok",
    [
        ("Jane Doe", True),
        ("Nur Aisyah binti Ahmad", True),
        ("Rajesh a/l Kumar", True),
        ("Mary-Jane O'Neil", True),
        ("MUHAMMAD HAFIZ BIN ABDULLAH", True),
        ("Acme Technologies Sdn Bhd", False),
        ("Globex Corporation", False),
        ("Senior Software Engineer", False),
        ("Curriculum Vitae", False),
        ("Work Experience", False),
        ("Kuala Lumpur", False),
        ("jane doe", False),
        ("Jane", False),
        ("Jane Doe 2024", False),
        ("Universiti Malaya", False),
    ],
)
def test_name_plausibility(line, ok):
    assert is_plausible_name(line) is ok


def test_name_cleaning():
    assert clean_name("Name: Dr. JANE O'NEIL-SMITH") == "Jane O'Neil-Smith"
    assert clean_name("Jane Doe, MBA") == "Jane Doe"


def test_company_header_not_taken_as_name():
    text = "Acme Recruitment Sdn Bhd\nCandidate Profile\nJane Doe\njane.doe@example.com\n+60 12-345 6789"
    assert parse(text).full_name.value == "Jane Doe"


def test_referee_name_not_taken():
    text = "Software Engineer\njane@example.com\n\nREFERENCES\nJohn Smith\nManager, Acme Example Ltd\n"
    r = parse(text)
    assert r.full_name.value is None
    assert r.needs_review(0.6)


def test_labeled_name():
    r = parse("RESUME\nFull Name: Ahmad Faiz bin Rahman\nE-mail: faiz@example.com\nH/P: 013-111 2222")
    assert r.full_name.value == "Ahmad Faiz bin Rahman"
    assert r.full_name.confidence >= 0.9


def test_missing_info_returns_none_not_invented():
    r = parse("Experienced professional seeking new opportunities.\nSkills: Python, SQL")
    assert r.full_name.value is None and r.email.value is None and r.phone.value is None
    assert r.overall_confidence() == 0
    assert r.needs_review(0.6)


# --------------------------------------------------------------------------- location
def test_location_labeled_address():
    r = parse("Jane Doe\nAddress: 12, Jalan Bukit Bintang, 55100 Kuala Lumpur, Malaysia\njane@example.com")
    assert "Kuala Lumpur" in r.location.value


def test_location_from_contact_line():
    r = parse("Jane Doe\nPenang, Malaysia | +60 12-345 6789 | jane@example.com")
    assert r.location.value == "Penang, Malaysia"


# --------------------------------------------------------------------------- AI fallback
class FakeAI(AIProvider):
    name = "fake"

    def __init__(self, out: AIExtraction | Exception):
        self.out = out
        self.calls = 0

    def extract_contact(self, text: str) -> AIExtraction:
        self.calls += 1
        if isinstance(self.out, Exception):
            raise self.out
        return self.out


NO_NAME_TEXT = "PROFILE\nzainal.abidin@example.com\n+60 12-555 0000\nZainal Abidin Yusof is a logistics professional."


def test_ai_fills_missing_name_when_present_in_text():
    ai = FakeAI(AIExtraction(full_name="Zainal Abidin Yusof"))
    r = parse(NO_NAME_TEXT, ai=ai)
    assert ai.calls == 1
    assert r.full_name.value == "Zainal Abidin Yusof"
    assert r.full_name.source == "ai"
    assert r.method == "rules+ai"


def test_ai_hallucinations_rejected():
    ai = FakeAI(AIExtraction(full_name="Invented Person", email="invented@example.com", phone="+60 17-000 0000"))
    r = parse("PROFILE\nSkills: Logistics\n", ai=ai)
    assert r.full_name.value is None and r.email.value is None and r.phone.value is None
    assert any("rejected" in n for n in r.notes)


def test_ai_not_called_when_rules_confident():
    ai = FakeAI(AIExtraction(full_name="Someone Else"))
    r = parse("Jane Doe\njane.doe@example.com\nMobile: +60 12-345 6789", ai=ai)
    assert ai.calls == 0
    assert r.full_name.value == "Jane Doe"


def test_ai_permanent_error_keeps_rule_results():
    r = parse(NO_NAME_TEXT, ai=FakeAI(AIError("bad key")))
    assert r.email.value == "zainal.abidin@example.com"
    assert r.ai_error == "bad key"


def test_ai_transient_error_propagates_for_retry():
    with pytest.raises(AITransientError):
        parse(NO_NAME_TEXT, ai=FakeAI(AITransientError("timeout")))
