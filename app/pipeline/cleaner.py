"""
Turn raw HTML pages into clean, de-duplicated text for the LLM.
"""

import re
from dataclasses import dataclass

import trafilatura
from bs4 import BeautifulSoup

from app.config import settings
from app.pipeline.scraper import Page

MIN_MAIN_CONTENT_CHARS = 200

NOISE_TAGS = ["script", "style", "noscript", "svg", "iframe", "nav", "header",
              "footer", "aside", "form", "button"]

NOISE_ATTR_RE = re.compile(
    r"cookie|consent|gdpr|popup|modal|newsletter|subscribe|breadcrumb|"
    r"footer|sidebar|social|share|skip-link",
    re.IGNORECASE,
)


@dataclass
class CleanPage:
    url: str
    title: str
    description: str
    text: str


def clean_page(page: Page) -> CleanPage:
    soup = BeautifulSoup(page.html, "html.parser")
    title, description = _metadata(soup)

    text = trafilatura.extract(
        page.html,
        url=page.url,
        include_comments=False,
        include_tables=True,
        favor_recall=True,
        deduplicate=True,
    ) or ""

    if len(text) < MIN_MAIN_CONTENT_CHARS:
        fallback = _fallback_extract(soup)
        if len(fallback) > len(text):
            text = fallback

    return CleanPage(url=page.url, title=title, description=description, text=text)


def build_llm_content(pages: list[Page], max_chars: int | None = None) -> str:
    """Clean all pages, drop cross-page duplicates, and fit into a char budget."""
    max_chars = max_chars or settings.max_content_chars
    cleaned = [clean_page(p) for p in pages]
    per_page_budget = max_chars // max(len(cleaned), 1)

    seen_lines: set[str] = set()
    blocks: list[str] = []

    for page in cleaned:
        unique_lines = []
        for line in page.text.splitlines():
            line = re.sub(r"\s+", " ", line).strip()
            key = line.lower()
            if len(line) < 3 or key in seen_lines:
                continue
            seen_lines.add(key)
            unique_lines.append(line)

        body = "\n".join(unique_lines)[:per_page_budget]
        if not body and not page.description:
            continue

        header = [f"### Page: {page.url}"]
        if page.title:
            header.append(f"Title: {page.title}")
        if page.description:
            header.append(f"Meta description: {page.description}")
        blocks.append("\n".join(header) + "\n" + body)

    return "\n\n".join(blocks)[:max_chars]


def _metadata(soup: BeautifulSoup) -> tuple[str, str]:
    title = soup.title.get_text(strip=True) if soup.title else ""
    meta = soup.find("meta", attrs={"name": "description"}) or soup.find(
        "meta", attrs={"property": "og:description"}
    )
    description = meta.get("content", "").strip() if meta else ""
    return title, description


def _fallback_extract(soup: BeautifulSoup) -> str:
    for tag in soup(NOISE_TAGS):
        tag.decompose()

    noisy = [
        el for el in soup.find_all(True)
        if el.attrs is not None
        and NOISE_ATTR_RE.search(f"{el.get('id', '')} {' '.join(el.get('class', []))}")
    ]
    for el in noisy:
        el.decompose()

    lines = (line.strip() for line in soup.get_text("\n").splitlines())
    return "\n".join(line for line in lines if line)