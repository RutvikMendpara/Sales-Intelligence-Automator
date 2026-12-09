"""
Resolve a lead to a website URL.
"""

import logging
import math
import re
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from app.config import settings
from app.db import SessionLocal
from app.models import SearchCache
from app.schemas import LeadInput

logger = logging.getLogger(__name__)

SERPAPI_URL = "https://serpapi.com/search.json"

DIRECTORY_DOMAINS = {
    "yelp.com", "facebook.com", "instagram.com", "linkedin.com", "twitter.com", "x.com",
    "yellowpages.com", "bbb.org", "angi.com", "angieslist.com", "homeadvisor.com",
    "thumbtack.com", "nextdoor.com", "houzz.com", "porch.com", "mapquest.com",
    "manta.com", "tripadvisor.com", "google.com", "chamberofcommerce.com",
    "bizapedia.com", "buildzoom.com", "youtube.com", "indeed.com", "glassdoor.com",
    "superpages.com", "birdeye.com", "zoominfo.com", "dnb.com", "opencorporates.com",
}

NAME_STOPWORDS = {"the", "and", "of", "llc", "inc", "co", "company", "corp", "ltd"}


@dataclass
class Resolution:
    url: str | None
    source: str | None = None   # "input" | "search"
    error: str | None = None
    title: str | None = None


async def resolve_url(lead: LeadInput, client: httpx.AsyncClient) -> Resolution:
    if lead.url:
        return Resolution(url=lead.url, source="input")

    if not lead.company_name:
        return Resolution(url=None, error="No URL or company name found in the input")

    query = " ".join(filter(None, [lead.company_name, lead.location]))

    cached = _get_cached(query)
    if cached is not None:
        url, title = cached
        if url:
            return Resolution(url=url, source="search", title=title)
        return Resolution(url=None, error="No matching website found (cached search)")

    if not settings.serpapi_key:
        return Resolution(url=None, error="SERPAPI_KEY not set; cannot search name-only leads")

    try:
        data = await _serpapi_search(client, query)
    except httpx.HTTPStatusError as exc:
        return Resolution(url=None, error=f"Search failed: HTTP {exc.response.status_code}")
    except httpx.HTTPError as exc:
        return Resolution(url=None, error=f"Search failed: {type(exc).__name__}")

    url, title = _pick_website(data, lead.company_name)
    _save_cache(query, url, title)

    if url:
        return Resolution(url=url, source="search", title=title)
    return Resolution(url=None, error="No matching website found in search results")


async def _serpapi_search(client: httpx.AsyncClient, query: str) -> dict:
    response = await client.get(
        SERPAPI_URL,
        params={
            "engine": "google",
            "q": query,
            "api_key": settings.serpapi_key,
            "num": 10,
            "hl": "en",
            "gl": "us",
        },
    )
    response.raise_for_status()
    return response.json()


def _pick_website(data: dict, company_name: str) -> tuple[str | None, str | None]:
    """Prefer Google's knowledge panel, then local results, then organic results."""
    candidates: list[tuple[str | None, str]] = []

    knowledge = data.get("knowledge_graph") or {}
    if knowledge.get("website"):
        candidates.append((knowledge["website"], knowledge.get("title", "")))

    local = data.get("local_results") or {}
    places = local.get("places", []) if isinstance(local, dict) else local
    for place in places or []:
        site = (place.get("links") or {}).get("website") or place.get("website")
        candidates.append((site, place.get("title", "")))

    for result in data.get("organic_results", []):
        candidates.append((result.get("link"), result.get("title", "")))

    for url, title in candidates:
        if not url:
            continue
        host = urlparse(url).netloc.lower().removeprefix("www.")
        if not host or _is_directory(host):
            continue
        if _name_matches(company_name, host, title):
            return _homepage(url), title

    return None, None


def _is_directory(host: str) -> bool:
    return any(host == d or host.endswith("." + d) for d in DIRECTORY_DOMAINS)


def _name_matches(company_name: str, host: str, title: str) -> bool:
    """At least half of the meaningful name words must appear in the domain or title."""
    tokens = [
        t for t in re.findall(r"[a-z0-9]+", company_name.lower().replace("'", ""))
        if len(t) >= 3 and t not in NAME_STOPWORDS
    ]
    if not tokens:
        return True
    haystack = re.sub(r"[^a-z0-9]", "", f"{host} {title}".lower())
    hits = sum(1 for t in tokens if t in haystack)
    return hits >= math.ceil(len(tokens) / 2)


def _homepage(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.scheme}://{parsed.netloc}"

def _get_cached(query: str) -> tuple[str | None, str | None] | None:
    with SessionLocal() as db:
        row = db.get(SearchCache, query.lower())
        if row is None:
            return None
        return row.result_url, row.result_title


def _save_cache(query: str, url: str | None, title: str | None) -> None:
    with SessionLocal() as db:
        db.merge(SearchCache(query=query.lower(), result_url=url, result_title=title))
        db.commit()