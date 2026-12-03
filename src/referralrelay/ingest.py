"""FR-1 ingestion: PDF and FHIR R4 collection bundles.

- PDFs: per-page text via pymupdf with page numbers (FR-1.2); a PDF with a
  text-less page is routed `image_only_unsupported` (FR-1.3, no recognition).
- FHIR bundles: structural validation plus a deterministic mapping of
  Patient, Composition, Condition, MedicationStatement/MedicationRequest, and
  AllergyIntolerance into the internal text representation (FR-1.4).
  Model-level R5 validation via fhir.resources is deliberately deferred to
  the Phase 9 publish gate (D16); the fixture bundles are R4 and the
  installed fhir-resources 8.x (R5) rejects them at Bundle level.
- Every input gets a SHA-256 hash (FR-1.5); unparseable input raises
  IngestionError (FR-1.6) — never recovered silently.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

import pymupdf

from referralrelay.schemas import IngestedDoc, IngestRoute, PageText


class IngestionError(Exception):
    """Typed ingestion failure (FR-1.6). `reason` is a stable machine code."""

    def __init__(self, reason: str, detail: str = ""):
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ingest_file(path: Path | str, doc_id: str | None = None) -> IngestedDoc:
    """Ingest a PDF or FHIR bundle by file type (FR-1.1)."""
    path = Path(path)
    doc_id = doc_id or path.stem
    raw = path.read_bytes()
    if path.suffix.lower() == ".pdf":
        return ingest_pdf(path, doc_id=doc_id, raw=raw)
    if path.suffix.lower() == ".json":
        return ingest_fhir(path, doc_id=doc_id, raw=raw)
    raise IngestionError("unsupported_type", f"file type {path.suffix!r} is not PDF or FHIR JSON")


def ingest_pdf(
    path: Path | str, doc_id: str | None = None, raw: bytes | None = None
) -> IngestedDoc:
    """Extract per-page text from a PDF (FR-1.2, FR-1.3, FR-1.5)."""
    path = Path(path)
    doc_id = doc_id or path.stem
    raw = raw if raw is not None else path.read_bytes()
    try:
        doc = pymupdf.open(stream=raw, filetype="pdf")
    except Exception as e:  # pymupdf raises many types for bad input
        raise IngestionError("unparseable_pdf", str(e)) from e

    pages: list[PageText] = []
    with doc:
        for i, page in enumerate(doc, start=1):
            text = page.get_text()
            pages.append(PageText(page=i, text=text, image_only=not text.strip()))
    route = (
        IngestRoute.IMAGE_ONLY_UNSUPPORTED
        if any(p.image_only for p in pages)
        else IngestRoute.PROCESS
    )
    return IngestedDoc(
        doc_id=doc_id,
        source_type="pdf",
        sha256=_sha256(raw),
        pages=pages,
        text="\n".join(p.text for p in pages),
        route=route,
    )


# ---------------------------------------------------------------------------
# FHIR collection bundles
# ---------------------------------------------------------------------------

_TAG_RE = re.compile(r"<[^>]+>")


def _strip_div(div: str) -> str:
    return html.unescape(_TAG_RE.sub(" ", div)).strip()


def _fhir_problems(bundle: dict) -> list[str]:
    """Structural validation of a collection bundle (D16)."""
    problems: list[str] = []
    if bundle.get("resourceType") != "Bundle":
        problems.append("root resourceType is not Bundle")
        return problems
    if bundle.get("type") != "collection":
        problems.append(f"bundle type {bundle.get('type')!r} is not collection")
    entries = bundle.get("entry")
    if not isinstance(entries, list) or not entries:
        problems.append("bundle has no entries")
        return problems
    patient_ids: set[str] = set()
    for i, entry in enumerate(entries):
        res = entry.get("resource") if isinstance(entry, dict) else None
        if not isinstance(res, dict) or not res.get("resourceType"):
            problems.append(f"entry {i} has no resource.resourceType")
            continue
        rt = res["resourceType"]
        if rt == "Patient":
            pid = res.get("id")
            if pid:
                patient_ids.add(pid)
        elif rt in ("Condition", "MedicationStatement", "MedicationRequest", "AllergyIntolerance"):
            ref = (res.get("subject") or {}).get("reference", "")
            ref_id = ref.split("/", 1)[-1] if ref else ""
            if patient_ids and ref_id not in patient_ids:
                problems.append(f"entry {i} ({rt}) references unknown Patient {ref!r}")
    if not patient_ids:
        problems.append("bundle has no Patient resource")
    return problems


def _fhir_to_text(bundle: dict) -> str:
    """Deterministic mapping of bundle resources into the internal text
    representation (FR-1.4). Resource order: Patient, Composition sections
    (as authored), Conditions, Medications, Allergies."""
    entries = [
        e["resource"]
        for e in bundle["entry"]
        if isinstance(e, dict) and isinstance(e.get("resource"), dict)
    ]
    lines: list[str] = []

    for res in entries:
        if res.get("resourceType") != "Patient":
            continue
        names = res.get("name") or [{}]
        given = " ".join(names[0].get("given") or [])
        family = names[0].get("family") or ""
        full = " ".join(part for part in (given, family) if part)
        if full:
            lines.append(f"Patient: {full}")
        if res.get("birthDate"):
            lines.append(f"DOB {res['birthDate']}")
        if res.get("gender"):
            lines.append(f"sex {res['gender']}")

    for res in entries:
        if res.get("resourceType") != "Composition":
            continue
        # D16: the letter's "Date:" line is the pipeline's referral-date
        # source (resolve_referral_date); without it V-4 would compare
        # against the wall clock.
        raw_date = res.get("date")
        if raw_date:
            lines.append(f"Date: {str(raw_date)[:10]}")
        for section in res.get("section") or []:
            title = section.get("title") or section.get("header") or "Section"
            div = (section.get("text") or {}).get("div", "")
            body = _strip_div(div)
            lines.append(f"{title}: {body}" if body else title)

    for res in entries:
        if res.get("resourceType") != "Condition":
            continue
        coding = ((res.get("code") or {}).get("coding") or [{}])[0]
        code = coding.get("code") or coding.get("display") or "unspecified"
        display = coding.get("display")
        lines.append(f"Diagnosis: {code}" + (f" - {display}" if display else ""))

    for res in entries:
        if res.get("resourceType") not in ("MedicationStatement", "MedicationRequest"):
            continue
        med = res.get("medicationCodeableConcept") or res.get("medication") or {}
        name = med.get("text") or (((med.get("coding") or [{}])[0]).get("display") or "")
        dosage = ((res.get("dosageInstruction") or [{}])[0]).get("text")
        if name:
            lines.append(f"Medication: {name}" + (f" ({dosage})" if dosage else ""))

    for res in entries:
        if res.get("resourceType") != "AllergyIntolerance":
            continue
        code = res.get("code") or {}
        name = code.get("text") or (((code.get("coding") or [{}])[0]).get("display") or "")
        if name:
            lines.append(f"Allergy: {name}")
    return "\n".join(lines)


def ingest_fhir(
    path: Path | str, doc_id: str | None = None, raw: bytes | None = None
) -> IngestedDoc:
    """Parse a FHIR R4 collection bundle into the internal text
    representation (FR-1.4, FR-1.5)."""
    path = Path(path)
    doc_id = doc_id or path.stem
    raw = raw if raw is not None else path.read_bytes()
    try:
        bundle = json.loads(raw)
    except json.JSONDecodeError as e:
        raise IngestionError("unparseable_json", str(e)) from e
    if not isinstance(bundle, dict):
        raise IngestionError("not_a_bundle", "top-level JSON is not an object")
    problems = _fhir_problems(bundle)
    if problems:
        raise IngestionError("invalid_bundle", "; ".join(problems))
    text = _fhir_to_text(bundle)
    return IngestedDoc(
        doc_id=doc_id,
        source_type="fhir",
        sha256=_sha256(raw),
        pages=[PageText(page=1, text=text, image_only=False)],
        text=text,
        route=IngestRoute.PROCESS,
    )
