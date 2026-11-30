"""FR-4 validation and triage.

Deterministic checks V-1..V-6 (spec FR-4) plus rule-based template triage.
The validator is not an agent: it has final say over whether a record may
advance to drafting. Any error-severity issue routes the referral to review.
"""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache

from referralrelay.llm import ROOT
from referralrelay.schemas import (
    IntakeRecord,
    Issue,
    Route,
    ValidatedRecord,
)

KB_PATH = ROOT / "data" / "kb" / "icd10_subset.json"

VALID_UNITS = frozenset({"mg", "mcg", "g", "mL", "units"})

TEMPLATES = {
    "Skilled nursing facility": "snf_v1",
    "Home health": "home_health_v1",
    "Inpatient rehabilitation": "irf_v1",
}

# D20: required field paths (12). clinical.allergies is not required — an
# empty list is a valid state ("allergies not stated", D19).
REQUIRED_FIELDS = (
    "patient.name",
    "patient.dob",
    "patient.age",
    "patient.sex",
    "clinical.chief_complaint",
    "clinical.diagnoses",
    "clinical.functional_mobility",
    "referral.referring_provider",
    "referral.urgency",
    "referral.requested_setting",
    "referral.payer",
    "referral.expected_admit_date",
)


@lru_cache(maxsize=1)
def _icd10_subset() -> frozenset[str]:
    return frozenset(json.loads(KB_PATH.read_text(encoding="utf-8"))["codes"])


def field_value(record: IntakeRecord, path: str):
    section, key = path.split(".", 1)
    return getattr(getattr(record, section), key)


def is_blank(value) -> bool:
    return value is None or (isinstance(value, (list, str)) and len(value) == 0)


def required_fields_missing(record: IntakeRecord) -> list[str]:
    """D20: required field paths with no value (single source of truth for V-6
    and the extractor's missing_information backfill)."""
    return [p for p in REQUIRED_FIELDS if is_blank(field_value(record, p))]


def _years_since(d: date, ref: date) -> int:
    return ref.year - d.year - ((ref.month, ref.day) < (d.month, d.day))


def _v1_dob_age(record: IntakeRecord, ref: date) -> list[Issue]:
    dob = record.patient.dob
    age = record.patient.age
    # D44: a redacted DOB is the sentinel string "[DOB]", not a date — skip.
    if not isinstance(dob, date) or age is None:
        return []
    actual = _years_since(dob, ref)
    if abs(actual - age) > 1:
        return [
            Issue(
                code="DOB_AGE_MISMATCH",
                severity="error",
                detail=f"DOB {dob.isoformat()} implies age {actual} at referral "
                f"date {ref.isoformat()}, stated age is {age}",
            )
        ]
    return []


def _v2_icd10(record: IntakeRecord) -> list[Issue]:
    subset = _icd10_subset()
    return [
        Issue(code="ICD10_INVALID", severity="error",
              detail=f"ICD-10 code {d.icd10!r} not in data/kb/icd10_subset.json")
        for d in record.clinical.diagnoses
        if d.icd10 not in subset
    ]


def _v3_med_units(record: IntakeRecord) -> list[Issue]:
    return [
        Issue(
            code="MED_UNIT_INVALID",
            severity="error",
            detail=f"medication {m.name!r} unit {m.unit!r} not in "
            f"{sorted(VALID_UNITS)}",
        )
        for m in record.clinical.medications
        if m.unit is not None and m.unit not in VALID_UNITS
    ]


def _v4_date_order(record: IntakeRecord, ref: date) -> list[Issue]:
    admit = record.referral.expected_admit_date
    if admit is None:
        return []
    if admit < ref:
        return [
            Issue(
                code="DATE_ORDER",
                severity="error",
                detail=f"expected_admit_date {admit.isoformat()} is before "
                f"referral date {ref.isoformat()}",
            )
        ]
    return []


def _v5_allergies(record: IntakeRecord) -> list[Issue]:
    # D19: element-level — a blank element is an error; an empty list is a
    # valid clean state ("allergies not stated").
    if any(a is None or not a.strip() for a in record.clinical.allergies):
        return [
            Issue(
                code="ALLERGY_UNSTATED",
                severity="error",
                detail="allergies contains a blank value; names or the "
                "explicit value 'none' are required",
            )
        ]
    return []


def _v6_missing_required(record: IntakeRecord) -> list[Issue]:
    missing = set(record.missing_information)
    return [
        Issue(
            code="MISSING_REQUIRED",
            severity="error",
            detail=f"required field {path} has no value and is not listed "
            f"in missing_information",
        )
        for path in required_fields_missing(record)
        if path not in missing
    ]


def _triage(record: IntakeRecord) -> tuple[str | None, list[Issue]]:
    setting = record.referral.requested_setting
    template = TEMPLATES.get(setting or "")
    if template is None:
        return None, [
            Issue(
                code="UNSUPPORTED_SETTING",
                severity="warning",
                detail=f"reason: unsupported_setting ({setting!r})",
            )
        ]
    return template, []


def validate(record: IntakeRecord, referral_date: date | None = None) -> ValidatedRecord:
    """Validate an intake record against V-1..V-6 and select a letter template.

    Args:
        record: extracted intake record.
        referral_date: reference date from the letter's "Date:" line; V-1
            (DOB vs stated age) and V-4 (admit date on/after referral date)
            need it. Skips those checks when absent.
    """
    issues: list[Issue] = []
    if referral_date is not None:
        issues += _v1_dob_age(record, referral_date)
        issues += _v4_date_order(record, referral_date)
    issues += _v2_icd10(record)
    issues += _v3_med_units(record)
    issues += _v5_allergies(record)
    issues += _v6_missing_required(record)

    template, triage_issues = _triage(record)
    issues += triage_issues

    has_errors = any(i.severity == "error" for i in issues)
    route = Route.REVIEW if (has_errors or template is None) else Route.READY
    return ValidatedRecord(
        record=record, issues=issues, template_id=template, route=route
    )
