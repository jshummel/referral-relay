"""Shared fixtures for synthetic data generation (spec §7.5, C4).

All names, payers, and facilities are fictional. Every generated artifact
carries SYNTHETIC: true. Generation is deterministic under seed 42.
"""

from __future__ import annotations

import random

SEED = 42

BANNER = "SYNTHETIC: true -- fictional data, not a real referral"

PATIENT_FIRST = [
    "Mary", "Harold", "Gloria", "Wendell", "Ruth", "Clarence", "Dorothy", "Earl",
    "Vivian", "Otis", "Pearl", "Bernard", "Estelle", "Reginald", "Mae", "Hubert",
    "Lola", "Floyd", "Nora", "Cecil", "Iris", "Gustav", "Opal", "Milton",
    "Rosa", "Emmett", "Tessa", "Alton",
]
PATIENT_LAST = [
    "Example", "Fiction", "Ficticia", "Doe", "Smithson", "Patten", "Quill", "Mason",
    "Bramble", "Ostrander", "Pickle", "Wren", "Hazelwood", "Tilford", "Grimble",
    "Nock", "Farrow", "Larkspur", "Mott", "Sallow",
]

REFERRING_PROVIDERS = [
    "Dr. Ada Patten, Meadowbrook Family Medicine",
    "Dr. Leo Bramble, Riverton Internal Medicine",
    "Dr. June Ostrander, Lakeside Geriatrics",
    "Dr. Sam Quill, Hilltop Primary Care",
    "Dr. Ida Wren, Cedar Hollow Clinic",
    "Dr. Paul Farrow, Stonebridge General",
]

PAYERS = [
    "Blue Fern PPO",
    "Cedar Point Health",
    "Harbor Light Mutual",
    "Stonebridge Select",
]

SETTINGS = {
    "Skilled nursing facility": ["Cypress Grove SNF", "Maplewood Post-Acute"],
    "Home health": ["Willow Creek Home Health", "Bright Path Visiting Care"],
    "Inpatient rehabilitation": ["Pinehurst IRF", "Summit Ridge Rehab"],
}

URGENCIES = ["routine", "semi-urgent", "urgent"]

# Valid ICD-10 codes from the bundled subset (see kb.py).
DIAGNOSES = {
    "I10": "Essential (primary) hypertension",
    "E11.9": "Type 2 diabetes mellitus without complications",
    "M17.11": "Unilateral osteoarthritis, primary, right knee",
    "J44.1": "Chronic obstructive pulmonary disease, uncomplicated",
    "I50.9": "Heart failure, unspecified",
    "Z96.82": "Presence of artificial ankle and foot joints",
    "M54.5": "Low back pain",
    "E66.9": "Obesity, unspecified",
}

MEDICATIONS = [
    {"name": "lisinopril", "dose": 10, "unit": "mg", "frequency": "once daily"},
    {"name": "metformin", "dose": 500, "unit": "mg", "frequency": "twice daily"},
    {"name": "atorvastatin", "dose": 20, "unit": "mg", "frequency": "at bedtime"},
    {"name": "albuterol", "dose": 90, "unit": "mcg", "frequency": "as needed"},
    {"name": "furosemide", "dose": 40, "unit": "mg", "frequency": "once daily"},
    {"name": "warfarin", "dose": 5, "unit": "mg", "frequency": "once daily"},
    {"name": "insulin glargine", "dose": 20, "unit": "units", "frequency": "at bedtime"},
    {"name": "acetaminophen", "dose": 500, "unit": "mg", "frequency": "as needed"},
]

ALLERGY_SETS = [
    [],
    ["penicillin"],
    ["sulfamethoxazole", "codeine"],
    ["none"],
    ["aspirin"],
]

MOBILITY = [1, 2, 3, 4, 5, 6]

# D39 (data-alt adoption): realistic clinical context for the 20 complete
# referrals. These lines are distractors for extraction (the gold record
# schema has no such fields) and grounding context for the PA drafter.
COMORBIDITIES = [
    "osteoporosis",
    "hypothyroidism",
    "anemia",
    "obstructive sleep apnea",
    "chronic kidney disease stage 3",
    "hyperlipidemia",
]

HOSPITALIZATION_REASONS = [
    "pneumonia",
    "heart failure exacerbation",
    "fall-related hip fracture",
    "diabetic ketoacidosis",
]

HOSPITALIZATION_MONTHS = [(2025, 3), (2025, 6), (2025, 9), (2025, 11),
                          (2026, 1), (2026, 4)]


class Fixture:
    """Deterministic fixture sampler: same seed -> same sequence."""

    def __init__(self, seed: int = SEED):
        self.rng = random.Random(seed)

    def name(self) -> str:
        return f"{self.rng.choice(PATIENT_FIRST)} {self.rng.choice(PATIENT_LAST)}"

    def pick(self, options):
        return self.rng.choice(options)

    def date(self, year: int, start_month: int = 1, end_month: int = 12) -> str:
        m = self.rng.randint(start_month, end_month)
        d = self.rng.randint(1, 28)
        return f"{year:04d}-{m:02d}-{d:02d}"


def referral_text(
    name: str,
    dob: str,
    age: int,
    sex: str,
    chief_complaint: str,
    diagnoses: list[dict],
    mobility: int | None,
    medications: list[dict],
    allergies: list[str],
    provider: str,
    urgency: str,
    setting: str,
    facility: str,
    payer: str,
    admit_date: str,
    referral_date: str,
    comorbidities: list[str] | None = None,
    prior_hospitalizations: list[str] | None = None,
    weight_kg: float | None = None,
    height_cm: float | None = None,
) -> str:
    """Render one synthetic referral letter body (fields in plain text).

    The D39 enrichment lines (comorbidities, prior hospitalizations, vitals)
    are rendered only when given; omitted fields leave no line."""
    diag = "; ".join(f"{d['icd10']} - {d['description']}" for d in diagnoses) if diagnoses else "not stated"
    meds = (
        "; ".join(f"{m['name']} {m['dose']} {m['unit']} {m['frequency']}" for m in medications)
        if medications
        else "not stated"
    )
    allergies_txt = ", ".join(allergies) if allergies else "allergies not stated"
    mobility_txt = f"Functional mobility level {mobility} (see scale)." if mobility else "Functional mobility not stated."
    comorb_txt = f"Comorbidities: {', '.join(comorbidities)}." if comorbidities else ""
    hosp_txt = ""
    if prior_hospitalizations is not None:
        hosp = "; ".join(prior_hospitalizations) if prior_hospitalizations else "none reported"
        hosp_txt = f"Prior hospitalizations: {hosp}."
    vitals_parts = []
    if weight_kg is not None:
        vitals_parts.append(f"weight {weight_kg:g} kg")
    if height_cm is not None:
        vitals_parts.append(f"height {height_cm:g} cm")
    vitals_txt = f"Vitals: {', '.join(vitals_parts)}." if vitals_parts else ""
    enrichment = "\n".join(line for line in (comorb_txt, hosp_txt, vitals_txt) if line)
    return (
        f"Referral letter (SYNTHETIC: true). Date: {referral_date}.\n\n"
        f"To: {facility}\n"
        f"Re: {name}, DOB {dob}, age {age}, {sex}.\n\n"
        f"I am referring the above patient for admission to {setting}.\n"
        f"Urgency: {urgency}. Payer: {payer}. Expected admission date: {admit_date}.\n\n"
        f"Chief complaint: {chief_complaint}\n"
        f"Diagnoses: {diag}\n"
        + (f"{enrichment}\n" if enrichment else "")
        + f"{mobility_txt}\n"
        f"Medications: {meds}\n"
        f"Allergies: {allergies_txt}\n\n"
        f"Please proceed with prior authorization where required.\n"
        f"Referring provider: {provider}\n"
    )


def intake_json(
    name: str, dob: str, age: int, sex: str, chief_complaint: str,
    diagnoses: list[dict], mobility: int | None, medications: list[dict],
    allergies: list[str], provider: str, urgency: str, setting: str,
    payer: str, admit_date: str, **_ignored: object,
) -> dict:
    """Gold IntakeRecord (field-level truth; provenance omitted from gold)."""
    return {
        "SYNTHETIC": True,
        "patient": {"name": name, "dob": dob, "age": age, "sex": sex},
        "clinical": {
            "chief_complaint": chief_complaint,
            "diagnoses": diagnoses,
            "functional_mobility": mobility,
            "medications": medications,
            "allergies": allergies,
        },
        "referral": {
            "referring_provider": provider,
            "urgency": urgency,
            "requested_setting": setting,
            "payer": payer,
            "expected_admit_date": admit_date,
        },
    }
