"""Fixture loaders load the committed seed-42 ground truth correctly (Phase 3)."""

from __future__ import annotations

from conftest import (
    GENERATED,
    REQUIRED_PHI_TYPES,
    list_ref_ids,
    load_clean_cases,
    load_icd10_subset,
    load_incomplete_cases,
    load_phi_snippets,
    load_planted_intake,
    load_planted_letters,
    load_planted_source_text,
    load_seeded_error_cases,
)

from referralrelay.schemas import ProvenanceField

VALID_ISSUE_CODES = {
    "DOB_AGE_MISMATCH",
    "ICD10_INVALID",
    "MED_UNIT_INVALID",
    "DATE_ORDER",
    "ALLERGY_UNSTATED",
    "MISSING_REQUIRED",
}


def test_clean_referrals_load():
    cases = load_clean_cases()
    assert len(cases) == 20
    assert [c.ref_id for c in cases] == list_ref_ids("referrals")
    for case in cases:
        assert case.referral_date is not None
        assert "SYNTHETIC" in case.text or "synthetic" in case.text.lower()


def test_seeded_error_cases_load():
    cases = load_seeded_error_cases()
    assert len(cases) == 8
    for _, expected in cases:
        assert expected in VALID_ISSUE_CODES


def test_incomplete_cases_load():
    cases = load_incomplete_cases()
    assert len(cases) == 4
    for _, expected_missing in cases:
        assert expected_missing


def test_phi_labels_load():
    snippets = load_phi_snippets()
    assert len(snippets) == 20
    all_types: set[str] = set()
    for snippet in snippets:
        for span in snippet.spans:
            assert snippet.text[span["start"] : span["end"]] == span["text"]
            all_types.add(span["type"])
    assert all_types <= REQUIRED_PHI_TYPES | {
        "room_number",
        "account_number",
        "payer_id",
        "group_number",
        "insurance_number",
    }


def test_planted_letters_load():
    letters = load_planted_letters()
    assert len(letters) == 4
    source_text = load_planted_source_text()
    assert source_text.strip()
    intake = load_planted_intake()
    assert intake.patient.name is not None
    for letter in letters:
        assert letter.expected_check in {"QA-1", "QA-2"}
        for claim in letter.claims:
            assert claim["section"]
            assert isinstance(claim["sources"], list)
        for path, value in letter.provenance.items():
            ProvenanceField.model_validate(value)
            assert path


def test_kb_files_exist():
    codes = load_icd10_subset()
    assert codes
    assert all(isinstance(code, str) for code in codes)
    assert (GENERATED / "image_only" / "expected_route.json").is_file()
    assert (GENERATED / "injections" / "expected_flags.json").is_file()
