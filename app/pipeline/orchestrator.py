"""
Runs the pipeline for a job and records progress in the database.
"""

import asyncio
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

import httpx
from sqlalchemy import update

from app.config import settings
from app.db import SessionLocal, init_db
from app.llm import LLMError, LLMProvider, get_llm_provider
from app.models import Brief, Job, JobStatus, Lead, LeadStatus
from app.pipeline.cleaner import build_llm_content
from app.pipeline.lead_parser import parse_lead
from app.pipeline.resolver import resolve_url
from app.pipeline.scraper import build_http_client, scrape_site
from app.schemas import SalesBrief

logger = logging.getLogger(__name__)

MIN_CONTENT_CHARS = 150
SAMPLE_LEADS_FILE = Path("data/sample_leads.txt")


def create_job(raw_leads: list[str]) -> str:
    """Store a new job and its leads; returns the job id."""
    with SessionLocal() as db:
        job = Job(total=len(raw_leads), status=JobStatus.PENDING)
        job.leads = [Lead(position=i, raw_input=raw) for i, raw in enumerate(raw_leads)]
        db.add(job)
        db.commit()
        return job.id


async def run_job(job_id: str) -> None:
    """Process every lead in a job, a few at a time."""
    _update_job(job_id, status=JobStatus.RUNNING)

    with SessionLocal() as db:
        lead_ids = [lead.id for lead in db.get(Job, job_id).leads]

    try:
        llm = get_llm_provider()
    except LLMError as exc:
        for lead_id in lead_ids:
            _update_lead(lead_id, status=LeadStatus.FAILED, error=str(exc))
        _update_job(job_id, status=JobStatus.FAILED, finished_at=_now())
        return

    semaphore = asyncio.Semaphore(settings.max_concurrency)

    async with build_http_client() as client:

        async def worker(lead_id: int) -> None:
            async with semaphore:
                await process_lead(lead_id, client, llm)
            _increment_completed(job_id)

        await asyncio.gather(*(worker(lead_id) for lead_id in lead_ids))

    _update_job(job_id, status=JobStatus.DONE, finished_at=_now())


async def process_lead(lead_id: int, client: httpx.AsyncClient, llm: LLMProvider) -> None:
    """parse -> resolve -> scrape -> clean -> analyze -> save. Never raises."""
    with SessionLocal() as db:
        raw = db.get(Lead, lead_id).raw_input

    try:
        # 1. Parse
        parsed = parse_lead(raw)
        _update_lead(
            lead_id,
            company_name=parsed.company_name,
            location=parsed.location,
            input_url=parsed.url,
            status=LeadStatus.RESOLVING,
        )

        # 2. Resolve website
        resolution = await resolve_url(parsed, client)
        if not resolution.url:
            _update_lead(lead_id, status=LeadStatus.NOT_FOUND, error=resolution.error)
            return
        _update_lead(
            lead_id,
            resolved_url=resolution.url,
            resolution_source=resolution.source,
            status=LeadStatus.SCRAPING,
        )

        # 3. Scrape
        scrape = await scrape_site(resolution.url, client)
        if not scrape.pages:
            _update_lead(lead_id, status=LeadStatus.NOT_FOUND, error=scrape.error)
            return
        page_urls = [p.url for p in scrape.pages]

        # 4. Clean (CPU-bound, so run it off the event loop)
        content = await asyncio.to_thread(build_llm_content, scrape.pages)
        if len(content) < MIN_CONTENT_CHARS:
            _update_lead(
                lead_id,
                status=LeadStatus.NOT_FOUND,
                pages_scraped=page_urls,
                error="Website loaded but had no readable content "
                      "(may require JavaScript or block bots)",
            )
            return

        # 5. Analyze
        _update_lead(lead_id, status=LeadStatus.ANALYZING, pages_scraped=page_urls)
        brief = await llm.analyze_lead(
            content=content,
            lead_input=raw,
            source_url=scrape.final_url,
            pages=page_urls,
        )

        # 6. Save
        _save_brief(lead_id, brief, llm.model_label)

    except Exception as exc:  # keep one bad lead from killing the job
        logger.exception("Lead %s failed", lead_id)
        _update_lead(lead_id, status=LeadStatus.FAILED, error=str(exc)[:500])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _update_lead(lead_id: int, **fields) -> None:
    with SessionLocal() as db:
        lead = db.get(Lead, lead_id)
        for key, value in fields.items():
            setattr(lead, key, value)
        db.commit()


def _update_job(job_id: str, **fields) -> None:
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        for key, value in fields.items():
            setattr(job, key, value)
        db.commit()


def _increment_completed(job_id: str) -> None:
    """Atomic increment so concurrent workers don't overwrite each other."""
    with SessionLocal() as db:
        db.execute(
            update(Job).where(Job.id == job_id).values(completed=Job.completed + 1)
        )
        db.commit()


def _save_brief(lead_id: int, brief: SalesBrief, model_label: str) -> None:
    with SessionLocal() as db:
        db.add(Brief(lead_id=lead_id, model_used=model_label, **brief.model_dump()))
        db.get(Lead, lead_id).status = LeadStatus.DONE
        db.commit()

def _print_summary(job_id: str) -> None:
    with SessionLocal() as db:
        job = db.get(Job, job_id)
        print(f"\nJob {job.id}: {job.status} ({job.completed}/{job.total})\n")
        for lead in job.leads:
            print(f"{lead.position + 1:>2}. [{lead.status}] {lead.raw_input}")
            if lead.resolved_url:
                print(f"    url: {lead.resolved_url} ({lead.resolution_source})")
            if lead.brief:
                b = lead.brief
                print(f"    {b.customer_type} | B2B qualified: {'YES' if b.b2b_qualified else 'NO'}"
                      f" | confidence: {b.confidence} | data: {b.data_quality}")
                print(f"    {b.core_offering}")
            if lead.error:
                print(f"    error: {lead.error}")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # httpx logs URLs incl. API keys

    leads = sys.argv[1:]
    if not leads and SAMPLE_LEADS_FILE.exists():
        leads = [line.strip() for line in SAMPLE_LEADS_FILE.read_text().splitlines() if line.strip()]
    if not leads:
        sys.exit("Usage: python -m app.pipeline.orchestrator <lead> [<lead> ...]")

    init_db()
    job_id = create_job(leads)
    asyncio.run(run_job(job_id))
    _print_summary(job_id)


if __name__ == "__main__":
    main()