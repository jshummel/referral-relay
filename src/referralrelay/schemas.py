"""Core Pydantic schemas for ReferralRelay (spec §3, FR-3/FR-4/FR-5/FR-6/FR-7)."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Shared provenance types
# ---------------------------------------------------------------------------

class ProvenanceField(BaseModel):
    """Provenance for a single extracted field (FR-3.4)."""

    value: Any
    confidence: float = Field(ge=0.0, le=1.0)
    source_span: str
    page: int | None = None


# ---------------------------------------------------------------------------
# FR-3: IntakeRecord
# ---------------------------------------------------------------------------

class Patient(BaseModel):
    name: str | None = None
    dob: date | None = None
    age: int | None = Field(default=None, ge=0)
    sex: str | None = None


class Diagnosis(BaseModel):
    icd10: str
    description: str | None = None


class Medication(BaseModel):
    name: str
    dose: float | None = None
    unit: str | None = None
    frequency: str | None = None


class Clinical(BaseModel):
    chief_complaint: str | None = None
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    # Functional mobility 1-6 (spec Appendix A); None when not stated.
    functional_mobility: int | None = Field(default=None, ge=1, le=6)
    medications: list[Medication] = Field(default_factory=list)
    # Names, or the explicit value "none"; never blank (V-5).
    allergies: list[str] = Field(default_factory=list)


class Referral(BaseModel):
    referring_provider: str | None = None
    urgency: str | None = None
    requested_setting: str | None = None
    payer: str | None = None
    expected_admit_date: date | None = None


class IntakeRecord(BaseModel):
    patient: Patient
    clinical: Clinical
    referral: Referral
    provenance: dict[str, ProvenanceField] = Field(default_factory=dict)
    missing_information: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# FR-1: IngestedDoc
# ---------------------------------------------------------------------------

class IngestRoute(StrEnum):
    PROCESS = "process"
    IMAGE_ONLY_UNSUPPORTED = "image_only_unsupported"


class PageText(BaseModel):
    """One page of extracted text (FR-1.2)."""

    page: int = Field(ge=1)
    text: str
    image_only: bool = False


class IngestedDoc(BaseModel):
    """Output of ingestion (FR-1). text is the full pre-redaction source text."""

    doc_id: str
    source_type: str  # "pdf" | "fhir"
    sha256: str
    pages: list[PageText] = Field(default_factory=list)
    text: str
    route: IngestRoute = IngestRoute.PROCESS


# ---------------------------------------------------------------------------
# FR-2: RedactedDoc
# ---------------------------------------------------------------------------

class RedactionSpan(BaseModel):
    """One detected PHI span with its replacement token and rule (FR-2.4)."""

    start: int = Field(ge=0)
    end: int = Field(ge=1)
    phi_type: str
    token: str
    rule_id: str


class RedactedDoc(BaseModel):
    """Output of PHI redaction (FR-2). Only redacted_text may reach a model."""

    doc_id: str
    redacted_text: str
    redaction_count: int = Field(ge=0)
    blocked: bool = False
    spans: list[RedactionSpan] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# FR-4: ValidatedRecord
# ---------------------------------------------------------------------------

class Route(StrEnum):
    READY = "ready"
    REVIEW = "review"


class Issue(BaseModel):
    code: str          # one of the V-1..V-6 issue codes
    severity: str      # "error" | "warning"
    detail: str


class ValidatedRecord(BaseModel):
    record: IntakeRecord
    issues: list[Issue] = Field(default_factory=list)
    template_id: str | None = None
    route: Route = Route.REVIEW


# ---------------------------------------------------------------------------
# FR-5: RetrievedChunk
# ---------------------------------------------------------------------------

class RetrievedChunk(BaseModel):
    chunk_id: str
    doc_id: str
    section: str
    text: str
    score: float


# ---------------------------------------------------------------------------
# FR-6: DraftLetter
# ---------------------------------------------------------------------------

class Claim(BaseModel):
    text: str
    section: str
    # Intake field paths (e.g. "clinical.functional_mobility") or KB citation keys.
    sources: list[str] = Field(default_factory=list)


class DraftLetter(BaseModel):
    body_markdown: str
    claims: list[Claim] = Field(default_factory=list)
    template_id: str
    attempt: int = Field(ge=1)
    prompt_version: str
    model_id: str


# ---------------------------------------------------------------------------
# FR-7: QAReport
# ---------------------------------------------------------------------------

class QAFailure(BaseModel):
    check: str      # "QA-1" | "QA-2" | "QA-3"
    target: str     # claim index / field path / section name
    reason: str


class QAReport(BaseModel):
    status: str     # "pass" | "qa_failed"
    failures: list[QAFailure] = Field(default_factory=list)
