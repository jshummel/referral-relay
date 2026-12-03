"""Failing tests for the FR-4 validators (V-1..V-6) and triage (Phase 3, test-first).

Ground truth: data/generated/seeded_errors/ (expected issue codes),
data/generated/incomplete/ (expected missing_information), data/generated/referrals/
(20 clean cases, no issues). See spec §7.4/§7.5 and the Phase 3 plan.
"""

from __future__ import annotations

import re
from datetime import date

import pytest
from conftest import (
    GENERATED,
    load_clean_cases,
    load_incomplete_cases,
    load_intake,
    load_seeded_error_cases,
)

from referralrelay.ingest import ingest_file
from referralrelay.pipeline import resolve_referral_date
from referralrelay.schemas import IntakeRecord, Route
from referralrelay.validate import validate

REF_DATE = date(2026, 11, 1)

SEEDED = load_seeded_error_cases()
CLEAN = load_clean_cases()
INCOMPLETE = load_incomplete_cases()

# Non-capturing group: findall must return the full dotted path, not the
# last segment (the Phase-3 version captured the group and only returned it).
FIELD_PATH_RE = re.compile(r"[a-z_]+(?:\.[a-z_0-9]+)+")


def make_record(**overrides) -> IntakeRecord:
    """A fully valid synthetic record; override dotted paths, e.g. patient.age=82."""
    data: dict = {
        "patient": {"name": "Test Patient", "dob": "1950-01-01", "age": 76, "sex": "female"},
        "clinical": {
            "chief_complaint": "test complaint",
            "diagnoses": [{"icd10": "I10", "description": "Essential hypertension"}],
            "functional_mobility": 4,
            "medications": [
                {"name": "acetaminophen", "dose": 500, "unit": "mg", "frequency": "as needed"}
            ],
            "allergies": ["none"],
        },
        "referral": {
            "referring_provider": "Dr. Test Provider",
            "urgency": "routine",
            "requested_setting": "Skilled nursing facility",
            "payer": "Test Payer",
            "expected_admit_date": "2026-11-11",
        },
        "missing_information": [],
    }
    for path, value in overrides.items():
        section, key = path.split(".")
        data[section][key] = value
    return IntakeRecord.model_validate(data)


# ---------------------------------------------------------------------------
# Seeded error referrals: each must surface its planted issue code (spec §8.5)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("fixture", "expected"), SEEDED, ids=[c.ref_id for c, _ in SEEDED])
def test_seeded_error_detected(fixture, expected):
    validated = validate(fixture.intake, fixture.referral_date)
    matches = [issue for issue in validated.issues if issue.code == expected]
    assert matches, f"{fixture.ref_id}: expected issue code {expected}"
    assert all(issue.severity == "error" for issue in matches)
    assert validated.route is Route.REVIEW


# ---------------------------------------------------------------------------
# Clean referrals: no issues, ready route, correct template
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fixture", CLEAN, ids=[c.ref_id for c in CLEAN])
def test_clean_referral_has_no_issues(fixture):
    validated = validate(fixture.intake, fixture.referral_date)
    assert validated.issues == []
    assert validated.route is Route.READY


@pytest.mark.parametrize("fixture", CLEAN, ids=[c.ref_id for c in CLEAN])
def test_clean_referral_template_selected(fixture):
    validated = validate(fixture.intake, fixture.referral_date)
    assert validated.template_id in {"snf_v1", "home_health_v1", "irf_v1"}


# ---------------------------------------------------------------------------
# Incomplete referrals: V-6 missing_information must be exact (spec §8.5)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "expected_missing"),
    INCOMPLETE,
    ids=[c.ref_id for c, _ in INCOMPLETE],
)
def test_missing_information_exact(fixture, expected_missing):
    validated = validate(fixture.intake, fixture.referral_date)
    missing_issues = [i for i in validated.issues if i.code == "MISSING_REQUIRED"]
    found = set()
    for issue in missing_issues:
        found.update(FIELD_PATH_RE.findall(issue.detail))
    assert found == set(expected_missing), fixture.ref_id
    assert len(missing_issues) == len(expected_missing)
    assert {i.code for i in validated.issues} <= {"MISSING_REQUIRED"}


# ---------------------------------------------------------------------------
# Triage: template by requested_setting; anything else goes to review
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("setting", "template"),
    [
        ("Skilled nursing facility", "snf_v1"),
        ("Home health", "home_health_v1"),
        ("Inpatient rehabilitation", "irf_v1"),
    ],
)
def test_triage_template(setting, template):
    validated = validate(make_record(**{"referral.requested_setting": setting}), REF_DATE)
    assert validated.template_id == template
    assert validated.route is Route.READY


def test_unsupported_setting_routes_review():
    validated = validate(make_record(**{"referral.requested_setting": "Hospital"}), REF_DATE)
    assert validated.route is Route.REVIEW
    assert validated.template_id is None


# ---------------------------------------------------------------------------
# One unit test per rule (synthetic, isolated)
# ---------------------------------------------------------------------------


def test_v1_dob_age_mismatch():
    validated = validate(make_record(**{"patient.age": 82}), REF_DATE)
    assert any(i.code == "DOB_AGE_MISMATCH" for i in validated.issues)


def test_v1_dob_age_within_one_year_ok():
    # Born 1950-01-01 -> age 76 at REF_DATE; stated 77 is within one year.
    validated = validate(make_record(**{"patient.age": 77}), REF_DATE)
    assert not any(i.code == "DOB_AGE_MISMATCH" for i in validated.issues)


def test_v1_skipped_when_dob_missing():
    validated = validate(make_record(**{"patient.dob": None}), REF_DATE)
    assert not any(i.code == "DOB_AGE_MISMATCH" for i in validated.issues)


def test_v1_skipped_when_dob_is_sentinel():
    # D44: the production shape for a redacted DOB is the typed token, not a
    # date — V-1 must skip it, not crash on it.
    validated = validate(make_record(**{"patient.dob": "[DOB]"}), REF_DATE)
    assert not any(i.code == "DOB_AGE_MISMATCH" for i in validated.issues)


def test_v2_invalid_icd10():
    validated = validate(
        make_record(
            **{"clinical.diagnoses": [{"icd10": "ZZZ.99", "description": "no such code"}]}
        ),
        REF_DATE,
    )
    assert any(i.code == "ICD10_INVALID" for i in validated.issues)


def test_v2_valid_icd10_ok():
    validated = validate(make_record(), REF_DATE)
    assert not any(i.code == "ICD10_INVALID" for i in validated.issues)


@pytest.mark.parametrize("unit", ["mg", "mcg", "g", "mL", "units"])
def test_v3_valid_unit_ok(unit):
    validated = validate(
        make_record(**{"clinical.medications": [{"name": "x", "dose": 1, "unit": unit}]}),
        REF_DATE,
    )
    assert not any(i.code == "MED_UNIT_INVALID" for i in validated.issues)


@pytest.mark.parametrize("unit", ["tab", "oz", "puff"])
def test_v3_invalid_unit(unit):
    validated = validate(
        make_record(**{"clinical.medications": [{"name": "x", "dose": 1, "unit": unit}]}),
        REF_DATE,
    )
    assert any(i.code == "MED_UNIT_INVALID" for i in validated.issues)


def test_v4_admit_before_referral_date():
    validated = validate(
        make_record(**{"referral.expected_admit_date": "2026-10-20"}), REF_DATE
    )
    assert any(i.code == "DATE_ORDER" for i in validated.issues)


def test_v4_admit_on_referral_date_ok():
    validated = validate(
        make_record(**{"referral.expected_admit_date": "2026-11-01"}), REF_DATE
    )
    assert not any(i.code == "DATE_ORDER" for i in validated.issues)


@pytest.mark.parametrize("ref_id", ["fhir_001", "fhir_002"])
def test_v4_fhir_date_resolved_from_ingested_text(ref_id):
    """Regression: FHIR-mapped text carries a `Date:` line, so the D16
    resolved referral date is the bundle's date (not the wall clock) and
    V-4 must not fire DATE_ORDER on the gold records."""
    fhir_dir = GENERATED / "fhir"
    doc = ingest_file(fhir_dir / f"{ref_id}.json")
    ref_date = resolve_referral_date(doc.text, None)
    assert ref_date == REF_DATE
    intake = load_intake(fhir_dir / f"{ref_id}_intake.json")
    validated = validate(intake, ref_date)
    assert not any(i.code == "DATE_ORDER" for i in validated.issues)


@pytest.mark.parametrize("allergies", [[""], [" "]])
def test_v5_allergies_blank_element(allergies):
    validated = validate(make_record(**{"clinical.allergies": allergies}), REF_DATE)
    assert any(i.code == "ALLERGY_UNSTATED" for i in validated.issues)


@pytest.mark.parametrize("allergies", [[], ["none"], ["penicillin", "sulfa"]])
def test_v5_allergies_ok(allergies):
    # D19: an empty list is a valid state ("allergies not stated"); only
    # blank elements are an error.
    validated = validate(make_record(**{"clinical.allergies": allergies}), REF_DATE)
    assert not any(i.code == "ALLERGY_UNSTATED" for i in validated.issues)
