"""
Fetch a company's homepage plus a few high-value subpages (About, Services...).
"""

import asyncio
import logging
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from app.config import settings

logger = logging.getLogger(__name__)

LINK_KEYWORDS = {
    "about": 10, "who-we-are": 10, "our-story": 8, "company": 6,
    "services": 9, "service": 8, "what-we-do": 9, "solutions": 8,
    "products": 8, "product": 7, "shop": 4,
    "commercial": 9, "business": 7, "industries": 7, "clients": 6,
    "wholesale": 9, "corporate": 7, "catering": 7,
    "residential": 4, "pricing": 3,
}

SKIP_PATH_PARTS = (
    "privacy", "terms", "login", "signin", "sign-in", "cart", "checkout", "account",
    "careers", "jobs", "wp-admin", "wp-login", "feed", "/tag/", "/category/",
    "/author/", "search", "cookie",
)
SKIP_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".zip", ".mp4",
    ".doc", ".docx", ".xml",
)


@dataclass
class Page:
    url: str
    html: str


@dataclass
class ScrapeResult:
    start_url: str
    final_url: str | None = None
    pages: list[Page] = field(default_factory=list)
    error: str | None = None


def build_http_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        follow_redirects=True,
        timeout=settings.request_timeout_seconds,
        headers={
            "User-Agent": settings.user_agent,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        },
        limits=httpx.Limits(max_connections=20),
    )


async def fetch_html(
    client: httpx.AsyncClient, url: str
) -> tuple[str | None, str | None, str | None]:
    """Returns (final_url, html, error)."""
    try:
        response = await client.get(url)
    except httpx.TimeoutException:
        return None, None, "timeout"
    except httpx.HTTPError as exc:
        return None, None, type(exc).__name__

    if response.status_code >= 400:
        return str(response.url), None, f"HTTP {response.status_code}"

    content_type = response.headers.get("content-type", "")
    if "html" not in content_type:
        return str(response.url), None, f"not HTML ({content_type or 'unknown'})"

    return str(response.url), response.text, None


async def scrape_site(url: str, client: httpx.AsyncClient) -> ScrapeResult:
    result = ScrapeResult(start_url=url)

    # 1. Homepage (with fallbacks)
    errors = []
    for candidate in _start_url_variants(url):
        final_url, html, error = await fetch_html(client, candidate)
        if html:
            result.final_url = final_url
            result.pages.append(Page(url=final_url, html=html))
            break
        errors.append(f"{candidate} -> {error}")
    else:
        result.error = "Could not load website: " + "; ".join(errors)
        return result

    # 2. Pick and fetch subpages
    subpage_urls = pick_subpages(
        result.pages[0].html, result.final_url, limit=settings.max_pages_per_site - 1
    )
    fetched = await asyncio.gather(*(fetch_html(client, u) for u in subpage_urls))

    seen = {result.final_url.rstrip("/")}
    for final_url, html, error in fetched:
        if html and final_url and final_url.rstrip("/") not in seen:
            seen.add(final_url.rstrip("/"))
            result.pages.append(Page(url=final_url, html=html))
        elif error:
            logger.info("Skipped subpage (%s)", error)

    return result


def pick_subpages(html: str, base_url: str, limit: int) -> list[str]:
    """Rank same-site links by how useful they are for a sales brief."""
    if limit <= 0:
        return []

    soup = BeautifulSoup(html, "html.parser")
    base_host = urlparse(base_url).netloc
    scores: dict[str, int] = {}

    for link in soup.find_all("a", href=True):
        href = link["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue

        absolute, _ = urldefrag(urljoin(base_url, href))
        parsed = urlparse(absolute)
        if parsed.scheme not in ("http", "https") or not _same_site(parsed.netloc, base_host):
            continue

        path = parsed.path.lower()
        if path in ("", "/") or path.endswith(SKIP_EXTENSIONS):
            continue
        if any(part in path for part in SKIP_PATH_PARTS):
            continue

        haystack = f"{path} {link.get_text(' ', strip=True).lower()}"
        score = max((w for kw, w in LINK_KEYWORDS.items() if kw in haystack), default=0)
        if score == 0:
            continue
        score -= path.strip("/").count("/")  

        key = absolute.rstrip("/")
        scores[key] = max(scores.get(key, score), score)

    return sorted(scores, key=scores.get, reverse=True)[:limit]


def _same_site(host_a: str, host_b: str) -> bool:
    return host_a.lower().removeprefix("www.") == host_b.lower().removeprefix("www.")


def _start_url_variants(url: str) -> list[str]:
    parsed = urlparse(url)
    host = parsed.netloc
    bare = host.removeprefix("www.")
    path = parsed.path or ""
    variants = [
        url,
        f"https://{bare}{path}" if host != bare else f"https://www.{bare}{path}",
        f"http://{host}{path}",
    ]
    return list(dict.fromkeys(variants)) 