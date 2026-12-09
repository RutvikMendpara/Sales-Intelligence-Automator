import uuid
from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class JobStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class LeadStatus(StrEnum):
    PENDING = "pending"
    RESOLVING = "resolving"   
    SCRAPING = "scraping"
    ANALYZING = "analyzing"  
    DONE = "done"
    NOT_FOUND = "not_found"  
    FAILED = "failed" 


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    status: Mapped[str] = mapped_column(String(20), default=JobStatus.PENDING)
    total: Mapped[int] = mapped_column(Integer, default=0)
    completed: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    leads: Mapped[list["Lead"]] = relationship(
        back_populates="job",
        order_by="Lead.position",
        cascade="all, delete-orphan",
    )


class Lead(Base):
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(ForeignKey("jobs.id"), index=True)
    position: Mapped[int] = mapped_column(Integer) 

    raw_input: Mapped[str] = mapped_column(Text)
    company_name: Mapped[str | None] = mapped_column(String(255))
    location: Mapped[str | None] = mapped_column(String(255))
    input_url: Mapped[str | None] = mapped_column(String(500))

    resolved_url: Mapped[str | None] = mapped_column(String(500))
    resolution_source: Mapped[str | None] = mapped_column(String(20))
    pages_scraped: Mapped[list[str]] = mapped_column(JSON, default=list)

    status: Mapped[str] = mapped_column(String(20), default=LeadStatus.PENDING)
    error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )

    job: Mapped[Job] = relationship(back_populates="leads")
    brief: Mapped["Brief | None"] = relationship(
        back_populates="lead", uselist=False, cascade="all, delete-orphan"
    )


class Brief(Base):
    __tablename__ = "briefs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id"), unique=True)

    company_name: Mapped[str] = mapped_column(String(255))
    company_overview: Mapped[str] = mapped_column(Text)
    core_offering: Mapped[str] = mapped_column(Text)
    target_customer: Mapped[str] = mapped_column(Text)
    customer_type: Mapped[str] = mapped_column(String(20))
    b2b_qualified: Mapped[bool] = mapped_column(Boolean)
    qualification_reasoning: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list[str]] = mapped_column(JSON, default=list)
    confidence: Mapped[str] = mapped_column(String(10))
    data_quality: Mapped[str] = mapped_column(String(20))   
    sales_questions: Mapped[list[str]] = mapped_column(JSON, default=list)

    model_used: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    lead: Mapped[Lead] = relationship(back_populates="brief")


class SearchCache(Base):
    __tablename__ = "search_cache"

    query: Mapped[str] = mapped_column(String(500), primary_key=True)
    result_url: Mapped[str | None] = mapped_column(String(500))
    result_title: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)