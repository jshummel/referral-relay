"""FHIR bundle export (FR-11.3-11.6).

Builds a FHIR R4-style `Bundle` (type `collection`) from an
`IntakeRecord`: one `Patient`, one `Condition` per diagnosis, one
`MedicationStatement` per medication (FR-11.3).

Validation (FR-11.4) runs through the installed `fhir.resources` 8.x
(R5 line) per D15. Two-tier per D33: the R5 model's
`MedicationStatement.medication` type (`CodeableReferenceType`) rejects
every real input form, so tier 1 validates the full shell (Bundle, all
entries, and every MedicationStatement field except `medication`) with
the payload swapped to `{}`; tier 2 carries the medication payload
(R4-style coding dict) verbatim in the written bundle as the documented
exemption. `validate_bundle` returns the tier-1 errors; a non-empty
result aborts publish (FR-11.4).

Omission (FR-11.5): any field whose value is `None` or a redaction
token (D32) is left out of the bundle — no placeholders, no sentinels.
A medication whose only identifying value is a token drops its entire
entry. R5-required fields the record does not carry get disclosed
standard values (D33): `MedicationStatement.status="active"`,
`Condition.clinicalStatus="active"`, `Condition.verificationStatus="confirmed"`.
"""

from __future__ import annotations

import copy
import re
from datetime import date

from fhir.resources.bundle import Bundle
from pydantic import ValidationError

from referralrelay.schemas import IntakeRecord

ICD10_SYSTEM = "http://hl7.org/fhir/sid/icd-10"
# Fictional medication system (C4: synthetic data only; real code systems
# are out of scope).
MEDICATION_SYSTEM = "https://synthetic.example/medications"
CLINICAL_STATUS_SYSTEM = "http://terminology.hl7.org/CodeSystem/clinical-act-status"
CONDITION_VER_STATUS_SYSTEM = "http://terminology.hl7.org/CodeSystem/condition-ver-status"

GENDER_MAP = {"male": "male", "female": "female"}

_TOKEN_RE = re.compile(r"^\[[A-Z_]+\]$")
_SLUG_RE = re.compile(r"[^a-z0-9]+")


def is_token(value: object) -> bool:
    """True when `value` is a redaction sentinel like `[PATIENT_NAME]`."""
    return isinstance(value, str) and bool(_TOKEN_RE.match(value))


def _split_name(full: str) -> dict:
    parts = full.split()
    if len(parts) == 1:
        return {"given": parts}
    return {"given": parts[:-1], "family": parts[-1]}


def build_bundle(record: IntakeRecord) -> dict:
    """Build the FR-11.3 bundle dict for a record. Omission per FR-11.5/D32."""
    entries: list[dict] = []

    # -- Patient ---------------------------------------------------------
    patient: dict = {"resourceType": "Patient", "id": "P1"}
    if record.patient.name and not is_token(record.patient.name):
        patient["name"] = [_split_name(record.patient.name)]
    if isinstance(record.patient.dob, date):  # D44: omit the "[DOB]" sentinel (FR-11.5/D32)
        patient["birthDate"] = record.patient.dob.isoformat()
    if record.patient.sex in GENDER_MAP:
        patient["gender"] = GENDER_MAP[record.patient.sex]
    entries.append({"id": "patient", "resource": patient})

    # -- Condition (one per diagnosis) ------------------------------------
    for i, dx in enumerate(record.clinical.diagnoses):
        code: dict = {"coding": [{"system": ICD10_SYSTEM, "code": dx.icd10}]}
        if dx.description:
            code["text"] = dx.description
        entries.append({"id": f"condition-{i}", "resource": {
            "resourceType": "Condition",
            "clinicalStatus": {"coding": [
                {"system": CLINICAL_STATUS_SYSTEM, "code": "active"}]},
            "verificationStatus": {"coding": [
                {"system": CONDITION_VER_STATUS_SYSTEM, "code": "confirmed"}]},
            "code": code,
            "subject": {"reference": "Patient/P1"},
        }})

    # -- MedicationStatement (one per medication) --------------------------
    for i, med in enumerate(record.clinical.medications):
        if not med.name or is_token(med.name):
            continue  # no supported value -> omit the entry (FR-11.5/D32)
        ms: dict = {
            "resourceType": "MedicationStatement",
            "status": "active",  # D33 disclosed standard value
            "medication": {"coding": [{
                "system": MEDICATION_SYSTEM,
                "code": _SLUG_RE.sub("-", med.name.lower()).strip("-"),
                "display": med.name,
            }]},
            "subject": {"reference": "Patient/P1"},
        }
        # R5 has no `doseQuantity`; the human-readable instruction goes in
        # `dosage[].text` (validates in R5). All supported values kept as text.
        detail = " ".join(filter(None, [
            f"{med.dose:g} {med.unit}" if med.dose is not None and med.unit else None,
            med.frequency,
        ]))
        if detail:
            ms["dosage"] = [{"text": detail}]
        entries.append({"id": f"medication-{i}", "resource": ms})

    return {"resourceType": "Bundle", "type": "collection", "entry": entries}


def validate_bundle(bundle: dict) -> list[str]:
    """Validate the bundle shell through fhir.resources 8.x (D15/D33).

    Returns a list of error strings; empty means pass. The
    `MedicationStatement.medication` payload is the documented exemption
    (swapped to `{}` for the shell pass, carried verbatim in the bundle).
    """
    shell = copy.deepcopy(bundle)
    for entry in shell["entry"]:
        resource = entry["resource"]
        if resource.get("resourceType") == "MedicationStatement":
            resource["medication"] = {}
    try:
        Bundle.model_validate(shell)
    except ValidationError as err:
        return [error["msg"] + " (" + " > ".join(map(str, error["loc"])) + ")"
                for error in err.errors()]
    return []
