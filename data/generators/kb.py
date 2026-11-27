"""Knowledge base generation (spec FR-5.1/FR-5.2, §7.5).

Produces four synthetic policy documents in data/kb/, the ICD-10 subset
used by validator V-2, a section index, and 20 gold queries for
retrieval evaluation (Recall@5, §8.5).
"""

from __future__ import annotations

import json
from pathlib import Path

KB_DOCS = [
    {
        "doc_id": "snf_policy_v1",
        "payer": "Blue Fern PPO",
        "title": "Prior Authorization Policy: Skilled Nursing Facility",
        "sections": {
            "coverage": "Blue Fern PPO covers skilled nursing facility (SNF) stays of up to 100 "
                        "days following a qualifying inpatient hospital stay of at least three "
                        "consecutive nights. The stay must be medically necessary and ordered "
                        "by a licensed physician.",
            "criteria-1": "Medical necessity requires at least one of: daily skilled nursing "
                          "services, physical or occupational therapy, or administration of "
                          "intravenous therapy that cannot safely be provided at home.",
            "criteria-2": "The referral must document the patient's functional mobility level "
                          "on the 1-6 scale and the diagnosis or condition driving the "
                          "skilled need. Requests without a stated mobility level are "
                          "returned for clarification.",
            "documentation": "The requesting provider must include diagnosis codes, "
                             "expected length of stay, and functional status. Claims that "
                             "cannot be traced to the source record will be denied.",
        },
    },
    {
        "doc_id": "hh_policy_v1",
        "payer": "Cedar Point Health",
        "title": "Prior Authorization Policy: Home Health",
        "sections": {
            "coverage": "Cedar Point Health authorizes home health services when the patient "
                        "is homebound and requires intermittent skilled nursing, "
                        "physical therapy, or speech therapy, or requires continuous "
                        "home health aide care for up to 14 days.",
            "criteria-1": "Homebound status must be supported by the referral: the patient "
                          "cannot leave home except for medical appointments, or leaving "
                          "requires the assistance of a caregiver or assistive device.",
            "criteria-2": "Home health is not covered when the need is solely custodial "
                          "care. At least one skilled service must be required for the "
                          "authorized episode.",
            "documentation": "Requests must state the primary diagnosis, the required "
                             "service type, and the expected episode length. Requests "
                             "missing the service type are returned to the provider.",
        },
    },
    {
        "doc_id": "irf_policy_v1",
        "payer": "Harbor Light Mutual",
        "title": "Prior Authorization Policy: Inpatient Rehabilitation",
        "sections": {
            "coverage": "Harbor Light Mutual covers inpatient rehabilitation facility (IRF) "
                        "stays when the patient can tolerate and is expected to benefit "
                        "from intensive rehabilitation of at least three hours per day, "
                        "five days per week.",
            "criteria-1": "The primary diagnosis must be a qualifying condition, including "
                          "joint replacement, stroke with residual deficits, "
                          "cardiac rehabilitation, or significant functional decline "
                          "requiring multi-disciplinary therapy.",
            "criteria-2": "A functional mobility level of 3 or higher on the 1-6 scale is "
                          "expected; patients who are fully dependent (level 6) are "
                          "directed to consider SNF placement instead.",
            "documentation": "The referral must include the surgery or qualifying event "
                             "date, the functional mobility level, and a therapy "
                             "goal. Absence of a stated goal routes the request to "
                             "manual review.",
        },
    },
    {
        "doc_id": "mobility_guidance_v1",
        "payer": "ReferralRelay Clinical Reference",
        "title": "Functional Mobility Scale: Coding Guidance",
        "sections": {
            "scale-definition": "The functional mobility scale runs from level 1 (independent) "
                                "to level 6 (dependent or total assistance). One level is "
                                "coded per patient per referral.",
            "levels-1-3": "Level 1: independent. Level 2: independent with an assistive "
                          "device such as a cane or walker. Level 3: requires supervision "
                          "or setup assistance, and can bear weight with partial support.",
            "levels-4-6": "Level 4: limited assistance, one person, partial weight-bearing "
                          "support. Level 5: extensive assistance, one or two persons. "
                          "Level 6: dependent or total assistance.",
            "coding-rules": "Code a level only when the source states it or describes "
                            "behavior that maps to exactly one level. When the description "
                            "is ambiguous between two levels, leave the field blank and "
                            "add it to the missing information list rather than guessing.",
        },
    },
]


def write_kb(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    section_index: dict[str, list[str]] = {}
    for doc in KB_DOCS:
        lines = [
            f"doc_id: {doc['doc_id']}",
            f"payer: {doc['payer']}",
            "version: 1",
            "SYNTHETIC: true",
            "",
            f"# {doc['title']}",
            "",
        ]
        for section, text in doc["sections"].items():
            lines += [f"## {section}", "", text, ""]
        (out_dir / f"{doc['doc_id']}.md").write_text("\n".join(lines), encoding="utf-8")
        section_index[doc["doc_id"]] = list(doc["sections"].keys())

    icd10_subset = {
        "SYNTHETIC": True,
        "codes": {
            "I10": "Essential (primary) hypertension",
            "E11.9": "Type 2 diabetes mellitus without complications",
            "M17.11": "Unilateral osteoarthritis, primary, right knee",
            "J44.1": "Chronic obstructive pulmonary disease, uncomplicated",
            "I50.9": "Heart failure, unspecified",
            "Z96.82": "Presence of artificial ankle and foot joints",
            "M54.5": "Low back pain",
            "E66.9": "Obesity, unspecified",
        },
    }
    (out_dir / "icd10_subset.json").write_text(
        json.dumps(icd10_subset, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "section_index.json").write_text(
        json.dumps({"SYNTHETIC": True, "index": section_index}, indent=2) + "\n", encoding="utf-8"
    )


GOLD_QUERIES = [
    # (query, doc_id) - 20 queries for Recall@5
    ("skilled nursing facility admission after hospital stay", "snf_policy_v1"),
    ("qualifying inpatient stay requirement for SNF", "snf_policy_v1"),
    ("daily skilled nursing services medical necessity", "snf_policy_v1"),
    ("functional mobility level required in SNF referral", "snf_policy_v1"),
    ("SNF documentation requirements diagnosis codes", "snf_policy_v1"),
    ("homebound status evidence for home health", "hh_policy_v1"),
    ("intermittent skilled nursing home health coverage", "hh_policy_v1"),
    ("custodial care exclusion home health", "hh_policy_v1"),
    ("home health service type missing return", "hh_policy_v1"),
    ("home health aide continuous care limit", "hh_policy_v1"),
    ("three hours therapy per day IRF requirement", "irf_policy_v1"),
    ("joint replacement qualifying diagnosis IRF", "irf_policy_v1"),
    ("mobility level 3 or higher IRF criterion", "irf_policy_v1"),
    ("therapy goal missing manual review IRF", "irf_policy_v1"),
    ("stroke with residual deficits rehabilitation", "irf_policy_v1"),
    ("mobility scale levels 1 to 6 definition", "mobility_guidance_v1"),
    ("assistive device independent mobility level", "mobility_guidance_v1"),
    ("total assistance dependent mobility coding", "mobility_guidance_v1"),
    ("ambiguous mobility description missing information", "mobility_guidance_v1"),
    ("partial weight-bearing one person assistance level", "mobility_guidance_v1"),
]


def write_gold_queries(out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "retrieval_queries.json").write_text(
        json.dumps(
            {
                "SYNTHETIC": True,
                "queries": [
                    {"query": q, "expected_doc": d} for q, d in GOLD_QUERIES
                ],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
