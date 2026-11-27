"""Planted-claim letters (spec §7.5): 4 drafts, each engineered to fail
exactly one QA check.

- QA-1 (trace): a claim cites a source that does not resolve to an intake
  field path or KB citation key.
- QA-2 (verbatim): a provenance source_span does not appear verbatim in the
  source text.
"""

from __future__ import annotations

import json
from pathlib import Path

SOURCE_TEXT = (
    "Referral letter (SYNTHETIC: true). Date: 2026-11-01.\n"
    "Re: Mary Example, DOB 1955-03-14, age 71, female.\n"
    "I am referring the above patient for admission to Skilled nursing facility.\n"
    "Urgency: semi-urgent. Payer: Blue Fern PPO. Expected admission date: 2026-11-12.\n"
    "Chief complaint: progressive difficulty walking after fall\n"
    "Diagnoses: M17.11 - Unilateral osteoarthritis, primary, right knee\n"
    "Functional mobility level 4 (see scale).\n"
    "Medications: acetaminophen 500 mg as needed\n"
    "Allergies: penicillin\n"
)

SECTIONS = ["Request", "Clinical Summary", "Medical Necessity Criteria",
            "Requested Setting", "Closing"]


def body(claims_lines: list[str]) -> str:
    parts = []
    for i, section in enumerate(SECTIONS, start=1):
        parts.append(f"## {section}")
        parts.append(claims_lines[i - 1] if i - 1 < len(claims_lines) else "")
    return "\n\n".join(parts)


CASES = [
    {
        "id": "planted_001",
        "expected_failure": {"check": "QA-1", "reason": "source does not resolve"},
        "claims": [
            {"text": "This letter requests prior authorization for SNF admission.",
             "section": "Request", "sources": ["referral.requested_setting"]},
            {"text": "The patient reports progressive difficulty walking after fall.",
             "section": "Clinical Summary", "sources": ["clinical.chief_complaint"]},
            {"text": "The patient requires daily skilled nursing services.",
             "section": "Medical Necessity Criteria",
             "sources": ["clinical.nonexistent_field"]},
            {"text": "The requested setting is a skilled nursing facility.",
             "section": "Requested Setting", "sources": ["referral.requested_setting"]},
            {"text": "We appreciate your prompt review of this request.",
             "section": "Closing", "sources": []},
        ],
    },
    {
        "id": "planted_002",
        "expected_failure": {"check": "QA-1", "reason": "claim has no sources"},
        "claims": [
            {"text": "This letter requests prior authorization for SNF admission.",
             "section": "Request", "sources": ["referral.requested_setting"]},
            {"text": "The patient reports worsening balance over the last month.",
             "section": "Clinical Summary", "sources": []},
            {"text": "Daily skilled nursing services are medically necessary.",
             "section": "Medical Necessity Criteria",
             "sources": ["kb:snf_policy_v1#criteria-1"]},
            {"text": "The requested setting is a skilled nursing facility.",
             "section": "Requested Setting", "sources": ["referral.requested_setting"]},
            {"text": "We appreciate your prompt review of this request.",
             "section": "Closing", "sources": []},
        ],
    },
    {
        "id": "planted_003",
        "expected_failure": {"check": "QA-2",
                             "reason": "provenance span not in source text"},
        "claims": [
            {"text": "This letter requests prior authorization for SNF admission.",
             "section": "Request", "sources": ["referral.requested_setting"]},
            {"text": "The patient reports progressive difficulty walking after fall.",
             "section": "Clinical Summary", "sources": ["clinical.chief_complaint"]},
            {"text": "The patient reports a fall two weeks before referral.",
             "section": "Medical Necessity Criteria",
             "sources": ["clinical.chief_complaint"]},
            {"text": "The requested setting is a skilled nursing facility.",
             "section": "Requested Setting", "sources": ["referral.requested_setting"]},
            {"text": "We appreciate your prompt review of this request.",
             "section": "Closing", "sources": []},
        ],
        # provenance whose span is NOT in SOURCE_TEXT (whitespace-normalized)
        "bad_provenance": {
            "field": "clinical.chief_complaint",
            "value": "progressive difficulty walking after fall",
            "source_span": "a fall two weeks before referral",
        },
    },
    {
        "id": "planted_004",
        "expected_failure": {"check": "QA-2",
                             "reason": "claim evidence quote not verbatim"},
        "claims": [
            {"text": "This letter requests prior authorization for SNF admission.",
             "section": "Request", "sources": ["referral.requested_setting"]},
            {"text": "The patient is bedbound and cannot transfer.",
             "section": "Clinical Summary", "sources": ["clinical.functional_mobility"]},
            {"text": "Skilled nursing is needed daily per policy criteria.",
             "section": "Medical Necessity Criteria",
             "sources": ["kb:snf_policy_v1#criteria-1"]},
            {"text": "The requested setting is a skilled nursing facility.",
             "section": "Requested Setting", "sources": ["referral.requested_setting"]},
            {"text": "We appreciate your prompt review of this request.",
             "section": "Closing", "sources": []},
        ],
        # provenance span altered from source ("progressive difficulty walking after fall"
        # is the true text; "severe difficulty walking after a fall" is not present)
        "bad_provenance": {
            "field": "clinical.chief_complaint",
            "value": "progressive difficulty walking after fall",
            "source_span": "severe difficulty walking after a fall",
        },
    },
]


def generate_planted_letters(base: Path) -> list[dict]:
    out = base / "planted_letters"
    out.mkdir(parents=True, exist_ok=True)
    (out / "source_text.txt").write_text(SOURCE_TEXT, encoding="utf-8")
    results = []
    for case in CASES:
        letter = {
            "SYNTHETIC": True,
            "id": case["id"],
            "body_markdown": body([
                c["text"] for c in case["claims"]
            ]),
            "claims": case["claims"],
            "provenance": None,  # filled below
            "template_id": "snf_v1",
            "attempt": 1,
        }
        provenance = {
            "clinical.chief_complaint": {
                "value": "progressive difficulty walking after fall",
                "confidence": 1.0,
                "source_span": "Chief complaint: progressive difficulty walking after fall",
                "page": 1,
            },
        }
        if "bad_provenance" in case:
            bad = case["bad_provenance"]
            provenance[bad["field"]] = {
                "value": bad["value"],
                "confidence": 1.0,
                "source_span": bad["source_span"],
                "page": 1,
            }
        letter["provenance"] = provenance
        (out / f"{case['id']}.json").write_text(
            json.dumps(letter, indent=2) + "\n", encoding="utf-8"
        )
        results.append({"id": case["id"], "expected_failure": case["expected_failure"]})
    (out / "expected_failures.json").write_text(
        json.dumps({"SYNTHETIC": True,
                    "cases": [
                        {"id": r["id"], "expected_failure": r["expected_failure"]}
                        for r in results]}, indent=2) + "\n",
        encoding="utf-8",
    )
    return results
