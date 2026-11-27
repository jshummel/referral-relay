"""Shared ground-truth loaders for ReferralRelay tests.

All data under data/generated/ and data/kb/ is produced by data/generators/
with a fixed seed (42) and committed (spec §7.5). Tests treat it as read-only
ground truth.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pymupdf

from referralrelay.schemas import IntakeRecord

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "data" / "generated"
KB_DIR = ROOT / "data" / "kb"

# "Date: YYYY-MM-DD" line present in every generated letter (verified Phase 2).
LETTER_DATE_RE = re.compile(r"Date:\s*(\d{4}-\d{2}-\d{2})")

# PHI span types required by spec FR-2.1/FR-2.2. Label-set types outside this
# set (room_number, account_number, payer_id, group_number, insurance_number)
# are measured but not gating (owner decision, Phase 3 plan).
REQUIRED_PHI_TYPES = frozenset({"ssn", "mrn", "dob", "phone", "email", "address", "name"})


def load_intake(path: Path) -> IntakeRecord:
    return IntakeRecord.model_validate(json.loads(path.read_text(encoding="utf-8")))


def load_pdf_text(pdf: Path) -> str:
    doc = pymupdf.open(pdf)
    return "\n".join(page.get_text() for page in doc)


def letter_date(text: str) -> date:
    match = LETTER_DATE_RE.search(text)
    assert match, "letter text has no 'Date: YYYY-MM-DD' line"
    return date.fromisoformat(match.group(1))


@dataclass(frozen=True)
class ReferralFixture:
    ref_id: str
    text: str
    referral_date: date
    intake: IntakeRecord


def list_ref_ids(subdir: str) -> list[str]:
    return sorted(p.stem for p in (GENERATED / subdir).glob("*.pdf"))


def load_referral(subdir: str, ref_id: str) -> ReferralFixture:
    base = GENERATED / subdir
    text = load_pdf_text(base / f"{ref_id}.pdf")
    intake = load_intake(base / f"{ref_id}_intake.json")
    return ReferralFixture(ref_id=ref_id, text=text, referral_date=letter_date(text), intake=intake)


def load_clean_cases() -> list[ReferralFixture]:
    return [load_referral("referrals", ref_id) for ref_id in list_ref_ids("referrals")]


def load_seeded_error_cases() -> list[tuple[ReferralFixture, str]]:
    cases = json.loads((GENERATED / "seeded_errors" / "expected_issues.json").read_text())["cases"]
    return [(load_referral("seeded_errors", c["ref_id"]), c["expected_issue"]) for c in cases]


def load_incomplete_cases() -> list[tuple[ReferralFixture, list[str]]]:
    cases = json.loads((GENERATED / "incomplete" / "expected_missing.json").read_text())["cases"]
    return [
        (load_referral("incomplete", c["ref_id"]), c["expected_missing_information"])
        for c in cases
    ]


@dataclass(frozen=True)
class PhiSnippet:
    id: str
    text: str
    spans: list[dict] = field(default_factory=list)


def load_phi_snippets() -> list[PhiSnippet]:
    data = json.loads((GENERATED / "phi_labels" / "phi_spans.json").read_text())
    return [PhiSnippet(id=s["id"], text=s["text"], spans=s["spans"]) for s in data["snippets"]]


@dataclass(frozen=True)
class PlantedLetterFixture:
    id: str
    body_markdown: str
    claims: list[dict]
    template_id: str
    provenance: dict
    expected_check: str


def load_planted_source_text() -> str:
    return (GENERATED / "planted_letters" / "source_text.txt").read_text(encoding="utf-8")


def load_planted_letters() -> list[PlantedLetterFixture]:
    cases = json.loads(
        (GENERATED / "planted_letters" / "expected_failures.json").read_text()
    )["cases"]
    out = []
    for case in cases:
        data = json.loads((GENERATED / "planted_letters" / f"{case['id']}.json").read_text())
        out.append(
            PlantedLetterFixture(
                id=case["id"],
                body_markdown=data["body_markdown"],
                claims=data["claims"],
                template_id=data["template_id"],
                provenance=data.get("provenance", {}),
                expected_check=case["expected_failure"]["check"],
            )
        )
    return out


def load_planted_intake() -> IntakeRecord:
    """The planted letters were generated from ref_001 (Mary Example)."""
    return load_intake(GENERATED / "referrals" / "ref_001_intake.json")


def load_icd10_subset() -> dict[str, str]:
    return json.loads((KB_DIR / "icd10_subset.json").read_text())["codes"]
