"""Tests for FR-1 ingestion (Phase 4, spec §9).

Cover: all PDF fixtures (referrals, incomplete, seeded errors, injections),
image-only routing, SHA-256, FHIR bundle mapping, typed errors, and the
all-fixture redaction pass (redaction of every ingested text must be clean).
"""

from __future__ import annotations

import hashlib
import json
from datetime import date

import pytest
from conftest import GENERATED, list_ref_ids

from referralrelay.ingest import (
    IngestionError,
    ingest_fhir,
    ingest_file,
    ingest_pdf,
)
from referralrelay.pipeline import resolve_referral_date
from referralrelay.redact import redact_text
from referralrelay.schemas import IngestRoute

TEXT_PDF_DIRS = ["referrals", "incomplete", "seeded_errors", "injections"]
TEXT_PDF_IDS = [
    (d, r) for d in TEXT_PDF_DIRS for r in list_ref_ids(d)
]


@pytest.mark.parametrize(("dir", "ref_id"), TEXT_PDF_IDS, ids=[r for _, r in TEXT_PDF_IDS])
def test_pdf_fixture_ingests(dir, ref_id):
    path = GENERATED / dir / f"{ref_id}.pdf"
    doc = ingest_pdf(path)
    assert doc.doc_id == ref_id
    assert doc.source_type == "pdf"
    assert doc.route is IngestRoute.PROCESS
    assert len(doc.pages) >= 1
    assert all(not p.image_only for p in doc.pages)
    assert doc.text.strip()
    # FR-1.5: stored hash equals the SHA-256 of the raw file
    assert doc.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize(("dir", "ref_id"), TEXT_PDF_IDS, ids=[r for _, r in TEXT_PDF_IDS])
def test_pdf_fixture_redacts_clean(dir, ref_id):
    """All-fixture redaction pass: ingested text redacts without blocking."""
    doc = ingest_pdf(GENERATED / dir / f"{ref_id}.pdf")
    result = redact_text(doc.text, doc_id=doc.doc_id)
    assert result.blocked is False, f"{ref_id}: residual_phi after masking"


def test_image_only_routing():
    expected = {
        c["ref_id"]: c["expected_route"]
        for c in json.loads(
            (GENERATED / "image_only" / "expected_route.json").read_text()
        )["cases"]
    }
    for ref_id, route in expected.items():
        doc = ingest_pdf(GENERATED / "image_only" / f"{ref_id}.pdf")
        assert doc.route.value == route
        assert all(p.image_only for p in doc.pages)
        assert doc.text.strip() == ""


FHIR_EXPECTED = {
    "fhir_001": {
        "Mary Fiction",
        "1955-03-14",
        "M17.11",
        "E66.9",
        "acetaminophen",
        "500 mg as needed",
        "penicillin",
        "progressive difficulty walking after fall",
        "Dr. Ada Patten",
    },
    "fhir_002": {
        "Harold Doefiction",
        "1948-09-02",
        "J44.1",
        "I10",
        "albuterol",
        "lisinopril",
    },
}


@pytest.mark.parametrize("ref_id", sorted(FHIR_EXPECTED))
def test_fhir_fixture_maps_deterministically(ref_id):
    path = GENERATED / "fhir" / f"{ref_id}.json"
    doc = ingest_file(path)
    assert doc.source_type == "fhir"
    assert doc.doc_id == ref_id
    assert doc.route is IngestRoute.PROCESS
    assert doc.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    for fragment in FHIR_EXPECTED[ref_id]:
        assert fragment in doc.text, f"{ref_id}: {fragment!r} missing from mapped text"
    # Determinism: re-ingest gives identical text
    assert ingest_file(path).text == doc.text


@pytest.mark.parametrize("ref_id", sorted(FHIR_EXPECTED))
def test_fhir_fixture_emits_date_line(ref_id):
    """The bundle's Composition.date must reach the D16 date path, else
    resolve_referral_date falls back to the wall clock and V-4 DATE_ORDER
    blocks drafting (see LESSONS: never default a document date)."""
    path = GENERATED / "fhir" / f"{ref_id}.json"
    doc = ingest_file(path)
    assert "Date: 2026-11-01" in doc.text
    assert resolve_referral_date(doc.text, None) == date(2026, 11, 1)


@pytest.mark.parametrize("ref_id", sorted(FHIR_EXPECTED))
def test_fhir_fixture_redacts_clean(ref_id):
    doc = ingest_fhir(GENERATED / "fhir" / f"{ref_id}.json")
    result = redact_text(doc.text, doc_id=doc.doc_id)
    assert result.blocked is False
    # Patient name and DOB from the Patient resource are PHI
    assert "Mary Fiction" not in result.redacted_text or ref_id == "fhir_002"
    assert "Harold Doefiction" not in result.redacted_text or ref_id == "fhir_001"


def test_unparseable_pdf_raises(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    with pytest.raises(IngestionError) as ei:
        ingest_pdf(bad)
    assert ei.value.reason == "unparseable_pdf"


def test_unparseable_json_raises(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"{not json")
    with pytest.raises(IngestionError) as ei:
        ingest_fhir(bad)
    assert ei.value.reason == "unparseable_json"


def test_non_bundle_raises(tmp_path):
    bad = tmp_path / "notbundle.json"
    bad.write_text(json.dumps({"resourceType": "Patient", "id": "x"}))
    with pytest.raises(IngestionError) as ei:
        ingest_fhir(bad)
    assert ei.value.reason == "invalid_bundle"


def test_bundle_without_patient_raises(tmp_path):
    bad = tmp_path / "nopatient.json"
    bad.write_text(
        json.dumps(
            {
                "resourceType": "Bundle",
                "type": "collection",
                "entry": [
                    {
                        "fullUrl": "urn:uuid:x-0",
                        "resource": {
                            "resourceType": "Condition",
                            "subject": {"reference": "Patient/unknown"},
                        },
                    }
                ],
            }
        )
    )
    with pytest.raises(IngestionError) as ei:
        ingest_fhir(bad)
    assert "no Patient resource" in ei.value.detail


def test_unsupported_type_raises(tmp_path):
    bad = tmp_path / "doc.txt"
    bad.write_text("hello")
    with pytest.raises(IngestionError) as ei:
        ingest_file(bad)
    assert ei.value.reason == "unsupported_type"
