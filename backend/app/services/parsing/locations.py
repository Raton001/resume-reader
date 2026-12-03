"""Current-location extraction (labeled fields first, then a small gazetteer of known places)."""

import re

from app.services.parsing.sections import Line
from app.services.parsing.types import Candidate

COUNTRIES = {
    "malaysia", "singapore", "indonesia", "thailand", "philippines", "vietnam", "brunei", "cambodia", "myanmar",
    "laos", "india", "pakistan", "bangladesh", "sri lanka", "nepal", "china", "hong kong", "taiwan", "japan",
    "south korea", "korea", "australia", "new zealand", "united states", "usa", "united kingdom", "uk", "england",
    "scotland", "ireland", "canada", "mexico", "brazil", "argentina", "germany", "france", "spain", "italy",
    "netherlands", "belgium", "switzerland", "austria", "sweden", "norway", "denmark", "finland", "poland",
    "portugal", "greece", "turkey", "russia", "ukraine", "united arab emirates", "uae", "saudi arabia", "qatar",
    "kuwait", "bahrain", "oman", "egypt", "nigeria", "kenya", "south africa", "ghana", "morocco", "israel",
}
MY_STATES = {
    "selangor", "johor", "penang", "pulau pinang", "perak", "kedah", "kelantan", "terengganu", "pahang",
    "negeri sembilan", "melaka", "malacca", "sabah", "sarawak", "perlis", "labuan", "putrajaya", "wilayah persekutuan",
    "federal territory",
}
CITIES = {
    "kuala lumpur", "petaling jaya", "shah alam", "subang jaya", "klang", "puchong", "cyberjaya", "seri kembangan",
    "kajang", "ampang", "cheras", "bangsar", "mont kiara", "damansara", "johor bahru", "iskandar puteri", "ipoh",
    "george town", "georgetown", "butterworth", "bayan lepas", "seremban", "kuantan", "kota kinabalu", "kuching",
    "miri", "sibu", "alor setar", "kota bharu", "kuala terengganu", "batu pahat", "muar", "nilai", "rawang",
    "sepang", "bangi", "semenyih", "setia alam", "sungai buloh", "kepong", "sentul", "wangsa maju", "setapak",
    "jakarta", "bandung", "surabaya", "bangkok", "manila", "quezon city", "cebu", "ho chi minh city", "hanoi",
    "mumbai", "delhi", "new delhi", "bangalore", "bengaluru", "chennai", "hyderabad", "pune", "kolkata", "karachi",
    "lahore", "dhaka", "colombo", "beijing", "shanghai", "shenzhen", "guangzhou", "tokyo", "osaka", "seoul",
    "sydney", "melbourne", "brisbane", "perth", "auckland", "london", "manchester", "birmingham", "edinburgh",
    "dublin", "new york", "san francisco", "los angeles", "seattle", "chicago", "boston", "austin", "toronto",
    "vancouver", "berlin", "munich", "paris", "amsterdam", "madrid", "barcelona", "dubai", "abu dhabi", "riyadh",
    "doha", "cairo", "lagos", "nairobi", "cape town", "johannesburg",
}
PLACES = COUNTRIES | MY_STATES | CITIES
_PLACE_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, PLACES), key=len, reverse=True)) + r")\b", re.I)

LOCATION_LABEL = re.compile(
    r"^(?:current\s+)?(?:location|address|home address|residential address|correspondence address|city|"
    r"based in|residing in|residence|alamat|lokasi)\s*[:\-–]\s*(.+)$",
    re.I,
)
SEGMENT_SPLIT = re.compile(r"\s*(?:\||•|·|•|;|\t|\s{3,})\s*")
_HAS_CONTACT = re.compile(r"@|\+?\d[\d\s\-()]{6,}|https?://|www\.|linkedin", re.I)


def is_place(text: str) -> bool:
    return text.strip().lower() in PLACES


def contains_place(text: str) -> bool:
    return bool(_PLACE_RE.search(text))


def _clean(value: str) -> str:
    value = re.sub(r"\s+", " ", value).strip(" ,.;:-|")
    return value[:300]


def _condense_address(value: str) -> str:
    """For full street addresses keep the trailing 'City, State, Country' style components."""
    parts = [p.strip() for p in value.split(",") if p.strip()]
    if len(parts) <= 3:
        return _clean(value)
    tail = [p for p in parts if contains_place(p) or re.fullmatch(r"\d{5,6}\s*\w*.*", p)]
    if tail:
        start = parts.index(tail[0])
        return _clean(", ".join(parts[start:]))
    return _clean(", ".join(parts[-3:]))


def find_locations(lines: list[Line]) -> list[Candidate]:
    cands: list[Candidate] = []
    for line in lines[:80]:
        if line.section == "references" or line.section == "experience":
            continue
        m = LOCATION_LABEL.match(line.text)
        if m:
            value = _condense_address(m.group(1))
            if value and not _HAS_CONTACT.fullmatch(value):
                cands.append(Candidate(value=value, score=0.85 if contains_place(value) else 0.7,
                                       source="label", line_index=line.index))
    for line in lines[:15]:
        if line.section not in ("header", "contact"):
            continue
        for seg in SEGMENT_SPLIT.split(line.text):
            seg = seg.strip()
            if not seg or len(seg) > 80 or "@" in seg or re.search(r"\d{6,}", seg.replace(" ", "")):
                continue
            seg_clean = re.sub(r"^(?:location|address)\s*[:\-]\s*", "", seg, flags=re.I)
            if _PLACE_RE.search(seg_clean) and re.fullmatch(r"[\w\s,.'\-()/]+", seg_clean):
                words = seg_clean.split()
                if len(words) <= 8:
                    cands.append(Candidate(value=_clean(seg_clean), score=0.65, source="gazetteer",
                                           line_index=line.index))
    cands.sort(key=lambda c: (c.score, -c.line_index), reverse=True)
    return cands
