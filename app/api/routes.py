"""
REST API.

POST /api/jobs                  start a job from a JSON list of leads
POST /api/jobs/upload           start a job from a .txt or .csv file
GET  /api/jobs                  list recent jobs
GET  /api/jobs/{id}             job status + all leads + briefs (UI polls this)
GET  /api/jobs/{id}/export      download results as CSV or JSON
GET  /api/sample-leads          the assignment's leads (for the "Load sample" button)
"""

import csv
import io
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.db import get_db
from app.models import Job, Lead
from app.pipeline.orchestrator import create_job, run_job
from app.schemas import JobCreate, JobCreated, JobOut, JobSummary

router = APIRouter(prefix="/api", tags=["jobs"])

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SAMPLE_LEADS_FILE = PROJECT_ROOT / "data" / "sample_leads.txt"
MAX_UPLOAD_BYTES = 1_000_000  # 1 MB is plenty for a lead list

CSV_HEADER_HINTS = ("company", "name", "url", "website", "lead")


@router.post("/jobs", response_model=JobCreated, status_code=202)
def start_job(payload: JobCreate, background_tasks: BackgroundTasks) -> JobCreated:
    """Start processing leads in the background; returns immediately with a job id."""
    return _start(payload.leads, background_tasks)


@router.post("/jobs/upload", response_model=JobCreated, status_code=202)
async def start_job_from_file(
    background_tasks: BackgroundTasks, file: UploadFile = File(...)
) -> JobCreated:
    """Accepts .txt (one lead per line) or .csv (cells in a row are joined)."""
    raw = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="File too large (max 1 MB)")

    text = raw.decode("utf-8-sig", errors="replace")
    lines = _lines_from_upload(text, file.filename or "")

    try:
        payload = JobCreate(leads=lines)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=[e["msg"] for e in exc.errors()])

    return _start(payload.leads, background_tasks)


def _start(leads: list[str], background_tasks: BackgroundTasks) -> JobCreated:
    job_id = create_job(leads)
    background_tasks.add_task(run_job, job_id)
    return JobCreated(job_id=job_id, total=len(leads))


def _lines_from_upload(text: str, filename: str) -> list[str]:
    if not filename.lower().endswith(".csv"):
        return [line.strip() for line in text.splitlines() if line.strip()]

    rows = csv.reader(io.StringIO(text))
    lines = [" – ".join(c.strip() for c in row if c.strip()) for row in rows]
    lines = [line for line in lines if line]

    # Drop a header row like "company,location,url"
    if lines and "." not in lines[0] and any(h in lines[0].lower() for h in CSV_HEADER_HINTS):
        lines = lines[1:]
    return lines



@router.get("/jobs", response_model=list[JobSummary])
def list_jobs(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    return db.scalars(select(Job).order_by(Job.created_at.desc()).limit(limit)).all()


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str, db: Session = Depends(get_db)):
    return _load_job(db, job_id)


@router.get("/jobs/{job_id}/export")
def export_job(
    job_id: str,
    fmt: Literal["csv", "json"] = Query("csv", alias="format"),
    db: Session = Depends(get_db),
) -> Response:
    job = JobOut.model_validate(_load_job(db, job_id))
    filename = f"sales-briefs-{job_id[:8]}.{fmt}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}

    if fmt == "json":
        return Response(job.model_dump_json(indent=2), media_type="application/json", headers=headers)
    return Response(_to_csv(job), media_type="text/csv", headers=headers)


@router.get("/sample-leads", response_model=list[str])
def sample_leads() -> list[str]:
    if not SAMPLE_LEADS_FILE.exists():
        return []
    return [line.strip() for line in SAMPLE_LEADS_FILE.read_text().splitlines() if line.strip()]


def _load_job(db: Session, job_id: str) -> Job:
    stmt = (
        select(Job)
        .where(Job.id == job_id)
        .options(selectinload(Job.leads).selectinload(Lead.brief))
    )
    job = db.scalars(stmt).first()
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


CSV_COLUMNS = [
    "position", "input", "company_name", "location", "website", "status",
    "customer_type", "b2b_qualified", "confidence", "data_quality",
    "company_overview", "core_offering", "target_customer", "qualification_reasoning",
    "question_1", "question_2", "question_3", "error",
]


def _to_csv(job: JobOut) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS)
    writer.writeheader()

    for lead in job.leads:
        brief = lead.brief
        questions = (brief.sales_questions if brief else []) + ["", "", ""]
        writer.writerow({
            "position": lead.position + 1,
            "input": lead.raw_input,
            "company_name": brief.company_name if brief else lead.company_name,
            "location": lead.location,
            "website": lead.resolved_url,
            "status": lead.status,
            "customer_type": brief.customer_type if brief else "",
            "b2b_qualified": ("Yes" if brief.b2b_qualified else "No") if brief else "",
            "confidence": brief.confidence if brief else "",
            "data_quality": brief.data_quality if brief else "",
            "company_overview": brief.company_overview if brief else "",
            "core_offering": brief.core_offering if brief else "",
            "target_customer": brief.target_customer if brief else "",
            "qualification_reasoning": brief.qualification_reasoning if brief else "",
            "question_1": questions[0],
            "question_2": questions[1],
            "question_3": questions[2],
            "error": lead.error or "",
        })
    return buffer.getvalue()