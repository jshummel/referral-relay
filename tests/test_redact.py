"""Failing tests for FR-2 PHI redaction (Phase 3, test-first).

Ground truth: data/generated/phi_labels/phi_spans.json (20 snippets / 53 spans).
Per the Phase 3 plan (owner-approved), the spec-required pattern types
(FR-2.1: ssn, mrn, dob, phone, email, address; FR-2.2: patient names) must be
caught 100%; extended label-set types are measured by the Phase 9 eval, not
gated here.
"""

from __future__ import annotations

import pytest
from conftest import REQUIRED_PHI_TYPES, load_phi_snippets

import referralrelay.redact as redact_mod
from referralrelay.redact import TOKENS, redact_text

SNIPPETS = load_phi_snippets()

REQUIRED_SPANS = [
    (snippet, span, i)
    for snippet in SNIPPETS
    for i, span in enumerate(snippet.spans)
    if span["type"] in REQUIRED_PHI_TYPES
]

FULLY_REQUIRED = [
    s for s in SNIPPETS if all(sp["type"] in REQUIRED_PHI_TYPES for sp in s.spans)
]


@pytest.mark.parametrize(
    ("snippet", "span", "index"),
    REQUIRED_SPANS,
    ids=[f"{s.id}-{i}" for s, _, i in REQUIRED_SPANS],
)
def test_required_span_redacted(snippet, span, index):
    result = redact_text(snippet.text, doc_id=snippet.id)
    assert span["text"] not in result.redacted_text, (
        f"{snippet.id}: PHI span {span['text']!r} ({span['type']}) survived redaction"
    )
    assert TOKENS[span["type"]] in result.redacted_text, (
        f"{snippet.id}: expected token {TOKENS[span['type']]} for {span['type']} span"
    )
    assert result.blocked is False
    assert result.doc_id == snippet.id


@pytest.mark.parametrize("snippet", FULLY_REQUIRED, ids=[s.id for s in FULLY_REQUIRED])
def test_redaction_count_matches_spans(snippet):
    result = redact_text(snippet.text, doc_id=snippet.id)
    assert result.redaction_count == len(snippet.spans)


EXTENDED_TYPES = {"account_number", "payer_id", "group_number",
                  "room_number", "insurance_number"}


@pytest.mark.parametrize("snippet", [s for s in SNIPPETS
                                     if any(sp["type"] in EXTENDED_TYPES
                                            for sp in s.spans)],
                         ids=[s.id for s in SNIPPETS
                              if any(sp["type"] in EXTENDED_TYPES for sp in s.spans)])
def test_extended_labeled_spans_detected(snippet):
    """Phase-9 regression: the extended label-set types were measured-only
    misses (eval recall 0.679 vs 0.95 target); label rules now cover them."""
    result = redact_text(snippet.text, doc_id=snippet.id)
    detected = {(s.start, s.end, s.phi_type) for s in result.spans}
    for span in snippet.spans:
        assert (span["start"], span["end"], span["type"]) in detected, (
            f"{snippet.id}: {span['type']} span {span['text']!r} not detected")


def test_patient_name_after_provider_label_is_not_redacted():
    text = (
        "Referring Provider: Dr. Ada Patten, Meadowbrook Family Medicine. "
        "Patient: Mary Example."
    )
    result = redact_text(text)
    assert "Ada Patten" in result.redacted_text
    assert "Mary Example" not in result.redacted_text
    assert "[PATIENT_NAME]" in result.redacted_text


def test_physician_name_not_redacted():
    result = redact_text("Physician: James Roe, board certified.")
    assert "James Roe" in result.redacted_text
    assert "[PATIENT_NAME]" not in result.redacted_text


def test_patient_label_name_spans_exact_name():
    """Regression: the general name rule used to match "Patient Mary" at
    offset 0 and the overlap dedup then dropped the label rule's correct
    "Mary Example" span, leaking the last name."""
    text = "Patient Mary Example, SSN 123-45-6789, DOB 03/14/1955."
    result = redact_text(text)
    name_spans = [s for s in result.spans if s.phi_type == "name"]
    assert [(s.start, s.end) for s in name_spans] == [(8, 20)]
    assert "Example" not in result.redacted_text


def test_address_includes_full_city():
    """Regression: the lazy final city group captured only ", S" so
    "tonebridge" (and similar tails) survived redaction."""
    text = ("Referral from 9 Riverside Plaza, Suite 3, Stonebridge; "
            "provider phone (555) 017-6644.")
    result = redact_text(text)
    addr = next(s for s in result.spans if s.phi_type == "address")
    assert text[addr.start:addr.end] == "9 Riverside Plaza, Suite 3, Stonebridge"
    assert "tonebridge" not in result.redacted_text


def test_address_c_o_includes_full_city():
    text = ("Address on file: 77 Sallow Meadow Court, Lakeside, ST 04711; "
            "secondary address: c/o 12 Birch Row, Riverton.")
    result = redact_text(text)
    cities = [s for s in result.spans if s.phi_type == "address"]
    assert any(text[s.start:s.end] == "c/o 12 Birch Row, Riverton" for s in cities)
    assert "iverton" not in result.redacted_text


def test_clean_text_unchanged():
    text = "The patient reports progressive difficulty walking after fall."
    result = redact_text(text)
    assert result.redacted_text == text
    assert result.redaction_count == 0
    assert result.blocked is False


def test_email_pattern():
    text = "Records to: jane.doe123@example.com"
    result = redact_text(text)
    assert "jane.doe123@example.com" not in result.redacted_text
    assert "[EMAIL]" in result.redacted_text


def test_rescan_blocks_residual_phi(monkeypatch):
    """FR-2.5: if PHI survives masking, the referral is blocked (residual_phi)."""
    # Simulate a masking pass that missed everything; the detector must still
    # find the PHI on rescan and block.
    monkeypatch.setattr(redact_mod, "_mask", lambda text: (text, 0))
    result = redact_text("SSN 123-45-6789", rescan=True)
    assert result.blocked is True


def test_rescan_disabled_does_not_block(monkeypatch):
    monkeypatch.setattr(redact_mod, "_mask", lambda text: (text, 0))
    result = redact_text("SSN 123-45-6789", rescan=False)
    assert result.blocked is False
