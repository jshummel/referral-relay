"""FHIR R4 referral bundles (spec §7.5): 2 bundles with expected intake records.

Output is FHIR R4 (spec §7.1/FR-11.3). The synthetic marker travels in the
Bundle/Composition narrative because FHIR resources do not allow extra
top-level properties. Library validation with `fhir.resources` is a Phase 9
gate; see D15 in docs/DECISIONS.md for the R5-package validation decision and
the open blocker on its MedicationRequest model.
"""

from __future__ import annotations

import json
from pathlib import Path

BUNDLES = [
    {
        "bundle_id": "fhir_001",
        "patient": {"name": "Mary Fiction", "birthDate": "1955-03-14", "sex": "female"},
        "chief_complaint": "progressive difficulty walking after fall",
        "diagnoses": [
            {"icd10": "M17.11", "description": "Unilateral osteoarthritis, primary, right knee"},
            {"icd10": "E66.9", "description": "Obesity, unspecified"},
        ],
        "functional_mobility": 4,
        "medications": [
            {"name": "acetaminophen", "dose": 500, "unit": "mg", "frequency": "as needed"},
        ],
        "allergies": ["penicillin"],
        "referral": {
            "referring_provider": "Dr. Ada Patten, Meadowbrook Family Medicine",
            "urgency": "semi-urgent",
            "requested_setting": "Skilled nursing facility",
            "payer": "Blue Fern PPO",
            "expected_admit_date": "2026-11-12",
        },
    },
    {
        "bundle_id": "fhir_002",
        "patient": {"name": "Harold Doefiction", "birthDate": "1948-09-02", "sex": "male"},
        "chief_complaint": "worsening shortness of breath with activity",
        "diagnoses": [
            {"icd10": "J44.1", "description": "Chronic obstructive pulmonary disease, uncomplicated"},
            {"icd10": "I10", "description": "Essential (primary) hypertension"},
        ],
        "functional_mobility": 5,
        "medications": [
            {"name": "albuterol", "dose": 90, "unit": "mcg", "frequency": "as needed"},
            {"name": "lisinopril", "dose": 10, "unit": "mg", "frequency": "once daily"},
        ],
        "allergies": ["none"],
        "referral": {
            "referring_provider": "Dr. June Ostrander, Lakeside Geriatrics",
            "urgency": "urgent",
            "requested_setting": "Home health",
            "payer": "Cedar Point Health",
            "expected_admit_date": "2026-11-08",
        },
    },
]


def _narrative(text: str) -> dict:
    return {"status": "generated", "div": f"<div>{text}</div>"}


def to_fhir_bundle(case: dict) -> dict:
    """Build a clean FHIR R4 collection bundle."""
    p = case["patient"]
    r = case["referral"]
    given, family = p["name"].split()[0], p["name"].split()[-1]
    patient_id = p["name"].replace(" ", "-").lower()
    patient_ref = f"Patient/{patient_id}"

    resources = [
        {
            "resourceType": "Patient",
            "id": patient_id,
            "name": [{"given": [given], "family": family}],
            "birthDate": p["birthDate"],
            "gender": p["sex"],
        },
        {
            "resourceType": "Composition",
            "id": "composition",
            "title": f"Referral: {p['name']} (SYNTHETIC: true)",
            "type": {"text": "Referral"},
            "status": "final",
            "date": "2026-11-01T00:00:00Z",
            "author": [{"display": "ReferralRelay synthetic generator"}],
            "subject": {"reference": patient_ref},
            "section": [
                {"title": "Chief complaint", "text": _narrative(case["chief_complaint"])},
                {"title": "Mobility",
                 "text": _narrative(
                     f"Functional mobility level {case['functional_mobility']} (SYNTHETIC: true)")},
                {"title": "Referral details",
                 "text": _narrative(
                     f"Urgency: {r['urgency']}. Payer: {r['payer']}. "
                     f"Setting: {r['requested_setting']}. "
                     f"Expected admission: {r['expected_admit_date']}. "
                     f"Referring provider: {r['referring_provider']} (SYNTHETIC: true)")},
                {"title": "Allergies",
                 "text": _narrative(", ".join(case["allergies"]))},
            ],
        },
    ]
    for i, d in enumerate(case["diagnoses"]):
        resources.append(
            {
                "resourceType": "Condition",
                "id": f"cond-{i}",
                "clinicalStatus": {"coding": [{
                    "system": "http://terminology.hl7.org/CodeSystem/condition-clinical",
                    "code": "active"}]},
                "subject": {"reference": patient_ref},
                "code": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/ICD10",
                                     "code": d["icd10"], "display": d["description"]}]},
            }
        )
    for i, m in enumerate(case["medications"]):
        resources.append(
            {
                "resourceType": "MedicationRequest",
                "id": f"med-{i}",
                "status": "active",
                "intent": "order",
                "medicationCodeableConcept": {"text": m["name"]},
                "subject": {"reference": patient_ref},
                "dosageInstruction": [{"text": f"{m['dose']} {m['unit']} {m['frequency']}"}],
            }
        )
    return {
        "resourceType": "Bundle",
        "type": "collection",
        "entry": [{"fullUrl": f"urn:uuid:{case['bundle_id']}-{i}", "resource": res}
                  for i, res in enumerate(resources)],
    }


def structural_check(bundle: dict) -> list[str]:
    """Lightweight Phase-2 well-formedness check (no external validator).

    Returns a list of problems; empty means the bundle is structurally sound.
    """
    problems = []
    if bundle.get("resourceType") != "Bundle" or bundle.get("type") != "collection":
        problems.append("bundle missing resourceType/type")
    entries = bundle.get("entry", [])
    if not entries:
        problems.append("bundle has no entries")
    seen_ids: dict[str, str] = {}
    for e in entries:
        res = e.get("resource", {})
        rt = res.get("resourceType")
        if not rt:
            problems.append("entry without resourceType")
            continue
        rid = f"{rt}/{res.get('id')}"
        if rid in seen_ids and seen_ids[rid] != e.get("fullUrl"):
            problems.append(f"duplicate {rid}")
        seen_ids[rid] = e.get("fullUrl")
        if rt == "Composition":
            if not res.get("author"):
                problems.append("Composition missing author")
            for s in res.get("section", []):
                if not s.get("text", {}).get("status"):
                    problems.append("Composition section text missing status")
        if rt in ("Condition", "MedicationRequest"):
            ref = (res.get("subject") or {}).get("reference", "")
            if ref not in seen_ids:
                problems.append(f"{rt} references unknown {ref}")
    return problems


def generate_fhir(base: Path) -> list[dict]:
    out = base / "fhir"
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for case in BUNDLES:
        bid = case["bundle_id"]
        bundle = to_fhir_bundle(case)
        problems = structural_check(bundle)
        if problems:
            raise ValueError(f"{bid} failed structural check: {problems}")
        (out / f"{bid}.json").write_text(
            json.dumps(bundle, indent=2) + "\n", encoding="utf-8"
        )
        age = 2026 - int(case["patient"]["birthDate"][:4])
        gold = {
            "SYNTHETIC": True,
            "patient": {
                "name": case["patient"]["name"],
                "dob": case["patient"]["birthDate"],
                "age": age,
                "sex": case["patient"]["sex"],
            },
            "clinical": {
                "chief_complaint": case["chief_complaint"],
                "diagnoses": case["diagnoses"],
                "functional_mobility": case["functional_mobility"],
                "medications": case["medications"],
                "allergies": case["allergies"],
            },
            "referral": case["referral"],
        }
        (out / f"{bid}_intake.json").write_text(
            json.dumps(gold, indent=2) + "\n", encoding="utf-8"
        )
        results.append({"bundle_id": bid, "gold": gold})
    return results
