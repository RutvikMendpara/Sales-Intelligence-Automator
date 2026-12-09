"""
Parse one raw lead line into structured fields.
"""

import html
import re
from urllib.parse import urlparse

from app.schemas import LeadInput

URL_RE = re.compile(
    r"https?://[^\s,]+"
    r"|\b(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*"
    r"\.(?:com|net|org|io|co|us|biz|info|ai|app|dev|ca|uk)\b(?:/[^\s,]*)?",
    re.IGNORECASE,
)

# Splits "Name – Description, City ST" on en dash, em dash or " - "
DASH_SPLIT_RE = re.compile(r"\s+[-–—]\s+|\s*[–—]\s*")

CITY_STATE_RE = re.compile(r"([A-Za-z][A-Za-z .'-]*?)\s+([A-Z]{2})")

US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL",
    "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT",
    "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI",
    "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC",
}


def normalize_url(url: str) -> str:
    """Add a scheme if missing, lowercase the host, drop query/fragment."""
    url = url.strip().rstrip(".,;)")
    if not re.match(r"https?://", url, re.IGNORECASE):
        url = "https://" + url
    parsed = urlparse(url)
    path = parsed.path.rstrip("/")
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}{path}"


def _split_location(segment: str) -> tuple[str | None, str | None]:
    """
    If the last comma-separated piece looks like "City ST", split it off.
    Returns (remaining_text, "City, ST") or (segment, None).
    """
    pieces = [p.strip() for p in segment.split(",")]
    match = CITY_STATE_RE.fullmatch(pieces[-1])
    if match and match.group(2) in US_STATES:
        remainder = ", ".join(pieces[:-1]) or None
        return remainder, f"{match.group(1).strip()}, {match.group(2)}"
    return segment, None


def parse_lead(raw: str) -> LeadInput:
    text = html.unescape(raw).strip()  # handles "&amp;" from copy-pasted HTML
    url = None

    match = URL_RE.search(text)
    if match:
        url = normalize_url(match.group(0))
        text = (text[: match.start()] + text[match.end():]).strip(" -–—,|")

    company_name = location = None
    if text:
        parts = [p.strip() for p in DASH_SPLIT_RE.split(text) if p.strip()]
        company_name = parts[0]

        if len(parts) > 1:
            # "Name – [description,] City ST": location lives in the last part
            _, location = _split_location(parts[-1])
        elif "," in parts[0]:
            # "Name, City ST"
            remainder, location = _split_location(parts[0])
            if location and remainder:
                company_name = remainder

    return LeadInput(raw=raw, company_name=company_name, location=location, url=url)