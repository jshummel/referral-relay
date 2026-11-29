"""Failing tests for the FR-7 QA gate (Phase 3, test-first).

Ground truth: data/generated/planted_letters/ (4 letters, one expected
QA-1/QA-2 failure each) + source_text.txt, against the ref_001 intake record
the letters were generated from.
"""

from __future__ import annotations

import pytest
from conftest import (
    PlantedLetterFixture,
    load_planted_intake,
    load_planted_letters,
    load_planted_source_text,
)

from referralrelay.qa import REQUIRED_SECTIONS, run_qa
from referralrelay.schemas import (
    Claim,
    DraftLetter,
    ProvenanceField,
)

LETTERS = load_planted_letters()
SOURCE_TEXT = load_planted_source_text()
INTAKE = load_planted_intake()

SECTION_HEADINGS = {
    "Request": "## Request",
    "Clinical Summary": "## Clinical Summary",
    "Medical Necessity Criteria": "## Medical Necessity Criteria",
    "Requested Setting": "## Requested Setting",
    "Closing": "## Closing",
}


def build_letter(fx: PlantedLetterFixture) -> DraftLetter:
    """DraftLetter from a planted fixture (test prompt/model ids fill the stubs)."""
    return DraftLetter.model_validate(
        {
            "body_markdown": fx.body_markdown,
            "claims": fx.claims,
            "template_id": fx.template_id,
            "attempt": 1,
            "prompt_version": "test",
            "model_id": "test",
        }
    )


def letter_provenance(fx: PlantedLetterFixture) -> dict[str, ProvenanceField]:
    return {
        path: ProvenanceField.model_validate(value)
        for path, value in fx.provenance.items()
    }


def make_clean_letter(body_markdown: str) -> DraftLetter:
    return DraftLetter(
        body_markdown=body_markdown,
        claims=[
            Claim(text="Requests SNF admission.", section="Request",
                  sources=["referral.requested_setting"]),
            Claim(text="Progressive difficulty walking after fall.",
                  section="Clinical Summary", sources=["clinical.chief_complaint"]),
            Claim(text="Functional mobility level 4.", section="Medical Necessity Criteria",
                  sources=["clinical.functional_mobility"]),
            Claim(text="The requested setting is a skilled nursing facility.",
                  section="Requested Setting", sources=["referral.requested_setting"]),
            Claim(text="We appreciate your prompt review of this request.",
                  section="Closing", sources=["referral.requested_setting"]),
        ],
        template_id="snf_v1",
        attempt=1,
        prompt_version="test",
        model_id="test",
    )


CLEAN_BODY = "\n\n".join(
    f"{SECTION_HEADINGS[name]}\n\n{text}"
    for name, text in [
        ("Request", "This letter requests prior authorization for SNF admission."),
        ("Clinical Summary", "The patient reports progressive difficulty walking after fall."),
        ("Medical Necessity Criteria", "The patient requires daily skilled nursing services."),
        ("Requested Setting", "The requested setting is a skilled nursing facility."),
        ("Closing", "We appreciate your prompt review of this request."),
    ]
)

CLEAN_PROVENANCE = {
    "clinical.chief_complaint": ProvenanceField(
        value="progressive difficulty walking after fall",
        confidence=1.0,
        source_span="Chief complaint: progressive difficulty walking after fall",
        page=1,
    )
}


# ---------------------------------------------------------------------------
# Planted letters: the expected check must fire on the first pass (spec §8.5)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "letter_fx", LETTERS, ids=[l.id for l in LETTERS]
)
def test_planted_failure_caught(letter_fx):
    report = run_qa(
        build_letter(letter_fx),
        INTAKE,
        SOURCE_TEXT,
        provenance=letter_provenance(letter_fx),
    )
    assert report.status == "qa_failed", (
        f"{letter_fx.id}: expected {letter_fx.expected_check} failure but gate passed"
    )
    assert any(f.check == letter_fx.expected_check for f in report.failures), (
        f"{letter_fx.id}: expected check {letter_fx.expected_check} among "
        f"{[f.check for f in report.failures]}"
    )


def test_planted_failures_carry_reasons():
    for letter_fx in LETTERS:
        report = run_qa(
            build_letter(letter_fx),
            INTAKE,
            SOURCE_TEXT,
            provenance=letter_provenance(letter_fx),
        )
        for failure in report.failures:
            assert failure.target
            assert failure.reason


# ---------------------------------------------------------------------------
# Clean letter: all three checks pass
# ---------------------------------------------------------------------------


def test_clean_letter_passes():
    report = run_qa(make_clean_letter(CLEAN_BODY), INTAKE, SOURCE_TEXT,
                    provenance=CLEAN_PROVENANCE)
    assert report.status == "pass"
    assert report.failures == []


# ---------------------------------------------------------------------------
# QA-1: trace
# ---------------------------------------------------------------------------


def test_body_literal_null_fails():
    """A redacted field arrives at the drafter as null; the letter must use
    the typed token (restored at the FR-6.8 boundary), never the word null."""
    bad = CLEAN_BODY.replace(
        "This letter requests prior authorization for SNF admission.",
        "We request prior authorization for [PATIENT_NAME], DOB: null.")
    report = run_qa(make_clean_letter(bad), INTAKE, SOURCE_TEXT)
    assert report.status == "qa_failed"
    assert any(f.check == "QA-1" and f.target == "body" for f in report.failures)


def test_body_literal_none_fails():
    bad = CLEAN_BODY.replace(
        "The patient reports progressive difficulty walking after fall.",
        "The patient reports None as chief complaint.")
    report = run_qa(make_clean_letter(bad), INTAKE, SOURCE_TEXT)
    assert report.status == "qa_failed"
    assert any(f.check == "QA-1" and f.target == "body" for f in report.failures)


def test_body_without_null_literals_is_not_flagged():
    report = run_qa(make_clean_letter(CLEAN_BODY), INTAKE, SOURCE_TEXT)
    assert not any(f.target == "body" for f in report.failures)


def test_qa1_unresolvable_source_fails():
    letter = make_clean_letter(CLEAN_BODY)
    letter.claims[0].sources = ["clinical.nonexistent_field"]
    report = run_qa(letter, INTAKE, SOURCE_TEXT, provenance=CLEAN_PROVENANCE)
    assert report.status == "qa_failed"
    assert any(f.check == "QA-1" for f in report.failures)


def test_qa1_sourceless_claim_fails():
    letter = make_clean_letter(CLEAN_BODY)
    letter.claims[2].sources = []
    report = run_qa(letter, INTAKE, SOURCE_TEXT, provenance=CLEAN_PROVENANCE)
    assert report.status == "qa_failed"
    assert any(f.check == "QA-1" for f in report.failures)


def test_qa1_kb_citation_key_resolves():
    letter = make_clean_letter(CLEAN_BODY)
    letter.claims[2].sources = ["kb:snf_policy_v1#criteria-1"]
    report = run_qa(letter, INTAKE, SOURCE_TEXT, provenance=CLEAN_PROVENANCE)
    assert not any(f.check == "QA-1" for f in report.failures)


# ---------------------------------------------------------------------------
# QA-2: verbatim
# ---------------------------------------------------------------------------


def test_qa2_tampered_span_fails():
    bad = dict(CLEAN_PROVENANCE)
    bad["clinical.chief_complaint"] = ProvenanceField(
        value="progressive difficulty walking after fall",
        confidence=1.0,
        source_span="a fall two weeks before referral",  # not in source text
        page=1,
    )
    report = run_qa(make_clean_letter(CLEAN_BODY), INTAKE, SOURCE_TEXT, provenance=bad)
    assert report.status == "qa_failed"
    assert any(f.check == "QA-2" for f in report.failures)


# ---------------------------------------------------------------------------
# QA-3: required sections present, in order
# ---------------------------------------------------------------------------


def test_qa3_missing_section_fails():
    body = CLEAN_BODY.replace(f"{SECTION_HEADINGS['Closing']}\n\nWe appreciate your prompt review of this request.", "")
    report = run_qa(make_clean_letter(body), INTAKE, SOURCE_TEXT, provenance=CLEAN_PROVENANCE)
    assert report.status == "qa_failed"
    assert any(f.check == "QA-3" for f in report.failures)


def test_qa3_out_of_order_sections_fail():
    body = (
        "## Request\n\nThis letter requests prior authorization for SNF admission.\n\n"
        "## Clinical Summary\n\nThe patient reports progressive difficulty walking after fall.\n\n"
        "## Medical Necessity Criteria\n\nThe patient requires daily skilled nursing services.\n\n"
        "## Closing\n\nWe appreciate your prompt review of this request.\n\n"
        "## Requested Setting\n\nThe requested setting is a skilled nursing facility."
    )
    report = run_qa(make_clean_letter(body), INTAKE, SOURCE_TEXT, provenance=CLEAN_PROVENANCE)
    assert report.status == "qa_failed"
    assert any(f.check == "QA-3" for f in report.failures)


def test_required_sections_constant():
    assert REQUIRED_SECTIONS == (
        "Request",
        "Clinical Summary",
        "Medical Necessity Criteria",
        "Requested Setting",
        "Closing",
    )
    assert all(h in CLEAN_BODY for h in SECTION_HEADINGS.values())


def test_qa2_accepts_redaction_token_span():
    """The model only ever sees redacted text, so the provenance span of a
    redacted field cites the token, which exists only in the redacted source
    (D21/D25). QA-2 must accept spans verbatim in the redacted text."""
    prov = {
        **CLEAN_PROVENANCE,
        "patient.name": ProvenanceField(
            value="[PATIENT_NAME]", confidence=0.9, source_span="[PATIENT_NAME]", page=1
        ),
    }
    redacted = "Patient: [PATIENT_NAME]\nChief complaint: progressive difficulty walking after fall"
    report = run_qa(make_clean_letter(CLEAN_BODY), INTAKE, SOURCE_TEXT,
                    provenance=prov, redacted_text=redacted)
    assert report.status == "pass", report.failures


def test_qa2_still_rejects_fabricated_span():
    prov = {
        "patient.name": ProvenanceField(
            value="[PATIENT_NAME]", confidence=0.9, source_span="[TOTALLY_FABRICATED]", page=1
        )
    }
    redacted = "Patient: [PATIENT_NAME]"
    report = run_qa(make_clean_letter(CLEAN_BODY), INTAKE, SOURCE_TEXT,
                    provenance=prov, redacted_text=redacted)
    assert report.status == "qa_failed"
    assert any(f.check == "QA-2" for f in report.failures)
