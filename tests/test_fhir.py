"""FR-11.3-11.6 FHIR bundle export (Phase 9, test-first).

Gold: data/generated/referrals/ and data/generated/fhir/ intake JSON.
Validation target: `fhir.resources` 8.x (R5 line) per D15. Two-tier
validation per D33: the shell (Bundle + every entry, MedicationStatement
`medication` payload swapped to `{}`) validates through fhir.resources;
the medication payload is the documented library-blocker exemption.
Redaction tokens are unsupported values (D32): the field or entry is
omitted, never emitted as a sentinel (FR-11.5).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from referralrelay import pipeline, publish
from referralrelay.fhir_bundle import (
    build_bundle,
    is_token,
    validate_bundle,
)
from referralrelay.schemas import DraftLetter, IntakeRecord, QAReport

GENERATED = Path(__file__).resolve().parents[1] / "data" / "generated"
TOKEN_RE = re.compile(r"\[[A-Z_]+\]")


def gold_record(subdir: str, ref_id: str) -> IntakeRecord:
    path = GENERATED / subdir / f"{ref_id}_intake.json"
    return IntakeRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))


def with_updates(record: IntakeRecord, **sections) -> IntakeRecord:
    data = record.model_dump()
    data.update(sections)
    return IntakeRecord.model_validate(data)


# ---------------------------------------------------------------------------
# Build
# ---------------------------------------------------------------------------

def test_bundle_omits_dob_sentinel():
    """D44/D32: a redacted DOB is the token `[DOB]`, not a date — FR-11.5
    omission applies (never emit a sentinel), so birthDate is left out."""
    record = gold_record("referrals", "ref_002")
    data = record.model_dump()
    data["patient"]["dob"] = "[DOB]"
    bundle = build_bundle(IntakeRecord.model_validate(data))
    patients = [e["resource"] for e in bundle["entry"]
                if e["resource"]["resourceType"] == "Patient"]
    assert len(patients) == 1
    assert "birthDate" not in patients[0]


def test_bundle_structure_on_gold():
    record = gold_record("referrals", "ref_002")
    bundle = build_bundle(record)
    assert bundle["resourceType"] == "Bundle"
    assert bundle["type"] == "collection"

    by_type: dict[str, list[dict]] = {}
    for entry in bundle["entry"]:
        by_type.setdefault(entry["resource"]["resourceType"], []).append(entry["resource"])

    patients = by_type["Patient"]
    assert len(patients) == 1
    patient = patients[0]
    assert patient["id"] == "P1"
    assert patient["name"][0]["family"] == "Larkspur"
    assert patient["name"][0]["given"] == ["Opal"]
    assert patient["birthDate"] == "1940-07-08"
    assert patient["gender"] == "female"

    conditions = by_type["Condition"]
    assert len(conditions) == 1
    assert conditions[0]["code"]["coding"][0]["code"] == "I10"
    assert conditions[0]["subject"]["reference"] == "Patient/P1"

    meds = by_type["MedicationStatement"]
    assert len(meds) == 2
    displays = [m["medication"]["coding"][0]["display"] for m in meds]
    assert displays == ["furosemide", "metformin"]
    texts = [m["dosage"][0]["text"] for m in meds]
    assert texts == ["40 mg once daily", "500 mg twice daily"]
    for m in meds:
        assert m["subject"]["reference"] == "Patient/P1"


def test_bundle_covers_all_gold_records():
    for ref_id in sorted(p.stem.split("_intake")[0]
                         for p in (GENERATED / "referrals").glob("*_intake.json")):
        record = gold_record("referrals", ref_id)
        bundle = build_bundle(record)
        n_diag = len(record.clinical.diagnoses)
        n_meds = len(record.clinical.medications)
        entries = [e["resource"] for e in bundle["entry"]]
        assert sum(1 for r in entries if r["resourceType"] == "Patient") == 1
        assert sum(1 for r in entries if r["resourceType"] == "Condition") == n_diag
        assert sum(1 for r in entries if r["resourceType"] == "MedicationStatement") == n_meds


# ---------------------------------------------------------------------------
# Omission (FR-11.5 / D32)
# ---------------------------------------------------------------------------

def test_redaction_token_fields_omitted():
    # Only string fields can carry tokens (typed fields like dob/age cannot
    # hold a sentinel; extract.py backfills [PATIENT_NAME] into name).
    record = with_updates(gold_record("referrals", "ref_002"),
                          patient={"name": "[PATIENT_NAME]", "dob": None,
                                   "age": 86, "sex": "female"})
    bundle = build_bundle(record)
    patient = next(e["resource"] for e in bundle["entry"]
                   if e["resource"]["resourceType"] == "Patient")
    assert "name" not in patient
    assert "birthDate" not in patient
    assert "gender" in patient  # real value survives
    assert not TOKEN_RE.search(json.dumps(bundle)), "token leaked into bundle"


def test_medication_with_token_name_drops_entry():
    base = gold_record("referrals", "ref_002")
    record = with_updates(base, clinical={
        "chief_complaint": "x", "diagnoses": base.clinical.diagnoses,
        "functional_mobility": 4,
        "medications": [{"name": "[PATIENT_NAME]", "dose": None, "unit": None,
                         "frequency": None}],
        "allergies": base.clinical.allergies,
    })
    bundle = build_bundle(record)
    meds = [e["resource"] for e in bundle["entry"]
            if e["resource"]["resourceType"] == "MedicationStatement"]
    assert meds == []
    assert not TOKEN_RE.search(json.dumps(bundle))


def test_none_fields_omitted():
    record = with_updates(gold_record("referrals", "ref_002"),
                          patient={"name": None, "dob": None, "age": None,
                                   "sex": None})
    bundle = build_bundle(record)
    patient = next(e["resource"] for e in bundle["entry"]
                   if e["resource"]["resourceType"] == "Patient")
    assert "name" not in patient and "birthDate" not in patient and "gender" not in patient


def test_dose_instruction_as_text():
    base = gold_record("referrals", "ref_002")
    record = with_updates(base, clinical={
        "chief_complaint": "x", "diagnoses": base.clinical.diagnoses,
        "functional_mobility": 4,
        "medications": [{"name": "aspirin", "dose": 1, "unit": "units",
                         "frequency": "daily"}],
        "allergies": [],
    })
    bundle = build_bundle(record)
    med = next(e["resource"] for e in bundle["entry"]
               if e["resource"]["resourceType"] == "MedicationStatement")
    assert med["dosage"] == [{"text": "1 units daily"}]
    assert med["medication"]["coding"][0]["display"] == "aspirin"


def test_is_token():
    assert is_token("[PATIENT_NAME]")
    assert is_token("[DOB]")
    assert not is_token("Mary Example")
    assert not is_token("a [b] c")


# ---------------------------------------------------------------------------
# Validation (FR-11.4, two-tier per D33)
# ---------------------------------------------------------------------------

def test_validation_passes_on_all_gold_bundles():
    for subdir in ("referrals", "fhir"):
        for ref_id in sorted(p.stem.split("_intake")[0]
                             for p in (GENERATED / subdir).glob("*_intake.json")):
            bundle = build_bundle(gold_record(subdir, ref_id))
            assert validate_bundle(bundle) == [], f"{subdir}/{ref_id}"


def test_validation_catches_malformed_shell():
    record = gold_record("referrals", "ref_002")
    bundle = build_bundle(record)
    patient = next(e["resource"] for e in bundle["entry"]
                   if e["resource"]["resourceType"] == "Patient")
    patient["birthDate"] = "not-a-date"  # real type error (R5 model enforced)
    errors = validate_bundle(bundle)
    assert errors and "birthDate" in json.dumps(errors)


# ---------------------------------------------------------------------------
# Publish integration (FR-11.6 / FR-11.4 abort)
# ---------------------------------------------------------------------------

@pytest.fixture
def conn(tmp_path):
    from referralrelay import audit

    c = audit.init_db(tmp_path / "rr.sqlite")
    pipeline.init_pipeline_tables(c)
    yield c
    c.close()


def ready_letter() -> DraftLetter:
    body = "\n\n".join(f"## {s}\nText." for s in ("Request", "Clinical Summary",
                                                  "Medical Necessity Criteria",
                                                  "Requested Setting", "Closing"))
    return DraftLetter(body_markdown=body, claims=[], template_id="snf",
                       attempt=1, prompt_version="draft_v1", model_id="fake")


def seed(conn, doc_id, *, letter=None):
    record = gold_record("referrals", "ref_002").model_dump(mode="json")
    pipeline.save_state(
        conn, doc_id,
        status=pipeline.STATUS_REVIEW, source_type="pdf", sha256="x" * 64,
        record=record, issues=[],
        letter=letter,
        qa_report=QAReport(status="pass", failures=[]) if letter else None,
    )


def test_publish_writes_bundle_json(conn, tmp_path):
    seed(conn, "f1", letter=ready_letter())
    publish.publish(conn, "f1", published_dir=tmp_path / "published")
    bundle_path = tmp_path / "published" / "f1" / "bundle.json"
    assert bundle_path.exists()
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    assert bundle["type"] == "collection"
    assert not TOKEN_RE.search(bundle_path.read_text(encoding="utf-8"))


def test_publish_aborts_when_bundle_fails_validation(conn, tmp_path, monkeypatch):
    seed(conn, "f2", letter=ready_letter())
    monkeypatch.setattr("referralrelay.publish.validate_bundle",
                        lambda b: ["forced validation failure"])
    with pytest.raises(publish.PublishError, match="bundle"):
        publish.publish(conn, "f2", published_dir=tmp_path / "published")
    assert not (tmp_path / "published" / "f2" / "bundle.json").exists()
    assert not (tmp_path / "published" / "f2" / "letter.pdf").exists()
    assert pipeline.load_state(conn, "f2")["status"] == pipeline.STATUS_REVIEW
    assert conn.execute("SELECT COUNT(*) FROM records").fetchone()[0] == 0
