"""IntakeRecord before-validator repairs (D23) for nested provenance shapes
the extractor model emits."""

from __future__ import annotations

from datetime import date

from referralrelay.schemas import IntakeRecord, Patient


def test_patient_dob_accepts_dates_and_sentinel():
    # D44: `date | str | None` — an ISO string still coerces to a real date
    # (manual input, FR-8.7), while the redaction sentinel stays a string.
    assert isinstance(Patient.model_validate({"dob": "1950-01-01"}).dob, date)
    assert Patient.model_validate({"dob": "[DOB]"}).dob == "[DOB]"
    assert Patient.model_validate({"dob": None}).dob is None


def _base() -> dict:
    return {
        "patient": {"name": "[PATIENT_NAME]", "age": 86, "sex": "female"},
        "clinical": {"functional_mobility": 4},
        "referral": {"payer": "Blue Fern PPO",
                     "expected_admit_date": "2026-11-04"},
        "missing_information": ["patient.dob"],
    }


def test_repair_section_embedded_provenance():
    """D23: provenance objects inside record sections are lifted to the flat
    map and their `value` replaces the field value."""
    data = _base()
    data["referral"]["payer"] = {
        "value": "Blue Fern PPO", "confidence": 0.9,
        "source_span": "Payer: Blue Fern PPO",
    }
    record = IntakeRecord.model_validate(data)
    assert record.referral.payer == "Blue Fern PPO"
    assert record.provenance["referral.payer"].source_span == "Payer: Blue Fern PPO"


def test_repair_double_nested_provenance_key():
    """D23: the model sometimes wraps the provenance map in an extra
    `provenance` level, producing keys like `provenance.referral.payer`.
    The redundant prefix is stripped so consumers see flat dotted paths."""
    data = _base()
    data["provenance"] = {
        "provenance": {
            "referral": {
                "payer": {"value": "Blue Fern PPO", "confidence": 0.9,
                          "source_span": "Payer: Blue Fern PPO"},
                "expected_admit_date": {"value": "2026-11-04", "confidence": 0.9,
                                        "source_span": "Expected admission date: 2026-11-04"},
            }
        }
    }
    record = IntakeRecord.model_validate(data)
    assert "referral.payer" in record.provenance
    assert "referral.expected_admit_date" in record.provenance
    assert not any(k.startswith("provenance.") for k in record.provenance)
