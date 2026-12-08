"""Mail-merge templates: ``{{ name }}`` placeholders with an optional fallback, ``{{ company | your company }}``.

Deliberately not a template engine (no expressions, loops or attribute access), so user-written templates
cannot execute code. Unknown placeholders are reported to the user before sending.
"""

import re
from dataclasses import dataclass

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z0-9_]+)\s*(?:\|\s*([^{}]*?)\s*)?\}\}")
_HEADER_UNSAFE = re.compile(r"[\r\n\x00]+")

STANDARD_FIELDS = ("name", "first_name", "email", "company", "position")

DEFAULT_SUBJECT = "{{ position | Career opportunity }} at {{ company | our client }}"
DEFAULT_BODY = """Hi {{ first_name | there }},

I came across your profile and wanted to reach out about the {{ position | open }} role at {{ company | our client }}.

If you are open to a conversation, simply reply to this email and I will share the details.

Best regards,
"""


@dataclass
class Rendered:
    subject: str
    body: str
    missing: list[str]  # placeholders with no value and no fallback for this recipient


def first_name(full_name: str | None) -> str:
    return (full_name or "").strip().split(" ")[0] if full_name else ""


def recipient_values(*, email: str, name: str | None, company: str | None, position: str | None,
                     fields: dict[str, str]) -> dict[str, str]:
    values = {k: v for k, v in fields.items() if v}
    values.update({k: v for k, v in {
        "email": email, "name": name or "", "first_name": first_name(name),
        "company": company or "", "position": position or "",
    }.items() if v})
    return values


def placeholders(template: str) -> set[str]:
    return {m.group(1).lower() for m in PLACEHOLDER.finditer(template or "")}


def unknown_placeholders(templates: list[str], columns: list[str]) -> list[str]:
    known = set(STANDARD_FIELDS) | set(columns)
    found: set[str] = set()
    for t in templates:
        found |= placeholders(t)
    return sorted(found - known)


def _render(template: str, values: dict[str, str], missing: set[str]) -> str:
    def sub(m: re.Match) -> str:
        key, fallback = m.group(1).lower(), m.group(2)
        value = values.get(key)
        if value:
            return value
        if fallback is None:
            missing.add(key)
            return ""
        return fallback

    return PLACEHOLDER.sub(sub, template or "")


def render(subject_template: str, body_template: str, values: dict[str, str]) -> Rendered:
    missing: set[str] = set()
    # Header values must stay on one line: a newline in a spreadsheet cell must not inject headers.
    subject = _HEADER_UNSAFE.sub(" ", _render(subject_template, values, missing)).strip()
    body = _render(body_template, values, missing)
    return Rendered(subject=subject[:998], body=body, missing=sorted(missing))
