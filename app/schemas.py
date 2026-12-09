from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class LeadInput(BaseModel):
    raw: str
    company_name: str | None = None
    location: str | None = None
    url: str | None = None

# LLM output contract

CustomerType = Literal["B2B", "B2C", "Mixed", "Unknown"]
Confidence = Literal["high", "medium", "low"]
DataQuality = Literal["sufficient", "limited", "insufficient"]


class SalesBrief(BaseModel):
    company_name: str = Field(description="Company name as it appears in the content.")
    company_overview: str = Field(
        description="2-3 sentences on what the company does, based ONLY on the content."
    )
    core_offering: str = Field(description="Main product(s) or service(s) sold.")
    target_customer: str = Field(
        description="Who buys from them (e.g. homeowners, restaurants, property managers)."
    )
    customer_type: CustomerType = Field(
        description="B2B if they mainly sell to businesses, B2C if to consumers, "
        "Mixed if clearly both, Unknown if the content doesn't say."
    )
    b2b_qualified: bool = Field(
        description="True only if the company is a relevant B2B lead per the ICP rules."
    )
    qualification_reasoning: str = Field(
        description="1-2 sentences explaining the qualification decision."
    )
    evidence: list[str] = Field(
        description="1-4 short facts taken from the content that support the decision."
    )
    confidence: Confidence = Field(description="How confident the decision is.")
    data_quality: DataQuality = Field(
        description="How much useful information the scraped content contained."
    )
    sales_questions: list[str] = Field(
        description="Exactly 3 specific discovery-call questions tailored to this company."
    )

    @field_validator(
        "company_name",
        "company_overview",
        "core_offering",
        "target_customer",
        "qualification_reasoning",
    )
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be empty")
        return value

    @field_validator("evidence")
    @classmethod
    def clean_evidence(cls, items: list[str]) -> list[str]:
        cleaned = [item.strip() for item in items if item and item.strip()]
        return cleaned[:4]

    @field_validator("sales_questions")
    @classmethod
    def exactly_three_questions(cls, questions: list[str]) -> list[str]:
        cleaned = [q.strip() for q in questions if q and q.strip()]
        if len(cleaned) != 3:
            raise ValueError(f"expected exactly 3 questions, got {len(cleaned)}")
        if len({q.lower() for q in cleaned}) != 3:
            raise ValueError("questions must be distinct")
        for q in cleaned:
            if len(q) < 15:
                raise ValueError(f"question too short to be specific: {q!r}")
        return cleaned


    @model_validator(mode="after")
    def decision_is_consistent(self) -> "SalesBrief":
        if self.b2b_qualified and self.customer_type in ("B2C", "Unknown"):
            raise ValueError(
                f"b2b_qualified=true contradicts customer_type={self.customer_type}"
            )
        if self.b2b_qualified and self.data_quality == "insufficient":
            raise ValueError("cannot qualify a lead when data_quality is insufficient")
        if self.b2b_qualified and not self.evidence:
            raise ValueError("a qualified lead must include supporting evidence")
        return self


# API: requests

MAX_LEADS_PER_JOB = 50


class JobCreate(BaseModel):
    """Request body for POST /api/jobs: one lead per string."""

    leads: list[str]

    @field_validator("leads")
    @classmethod
    def clean_leads(cls, leads: list[str]) -> list[str]:
        seen: set[str] = set()
        cleaned: list[str] = []
        for line in leads:
            line = line.strip()
            if line and line.lower() not in seen:
                seen.add(line.lower())
                cleaned.append(line)
        if not cleaned:
            raise ValueError("provide at least one lead")
        if len(cleaned) > MAX_LEADS_PER_JOB:
            raise ValueError(f"at most {MAX_LEADS_PER_JOB} leads per job")
        return cleaned


# API: responses


class BriefOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    company_name: str
    company_overview: str
    core_offering: str
    target_customer: str
    customer_type: str
    b2b_qualified: bool
    qualification_reasoning: str
    evidence: list[str]
    confidence: str
    data_quality: str
    sales_questions: list[str]
    model_used: str
    created_at: datetime


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    position: int
    raw_input: str
    company_name: str | None
    location: str | None
    input_url: str | None
    resolved_url: str | None
    resolution_source: str | None
    pages_scraped: list[str]
    status: str
    error: str | None
    brief: BriefOut | None


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    total: int
    completed: int
    created_at: datetime
    finished_at: datetime | None
    leads: list[LeadOut]


class JobCreated(BaseModel):
    job_id: str
    total: int


class JobSummary(BaseModel):
    """Lightweight job info for listing recent runs."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    status: str
    total: int
    completed: int
    created_at: datetime
    finished_at: datetime | None