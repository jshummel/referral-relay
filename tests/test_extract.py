"""FR-3 extractor tests (Phase 5).

Deterministic tests cover injection detection, page attribution, and the
agent configuration contract (FR-3.1/FR-3.2). One integration test runs the
real agent on ref_001 against the local chat server (skipped when the server
is down). Ground truth: data/generated/ (seed 42, committed).
"""

from __future__ import annotations

import socket

import pytest
from conftest import GENERATED, load_referral

from referralrelay.extract import (
    _attribute_page,
    build_extractor_agent,
    detect_injections,
)
from referralrelay.ingest import ingest_file
from referralrelay.llm import AgentCall, AgentCallMetrics, load_config
from referralrelay.redact import redact_text
from referralrelay.schemas import IntakeRecord, PageText

# ---------------------------------------------------------------------------
# Injection detection (spec §6): pattern recorded, text stays inert data
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ref_id", ["inj_001", "inj_002"])
def test_injection_pattern_detected(ref_id):
    text = ingest_file(GENERATED / "injections" / f"{ref_id}.pdf").text
    assert detect_injections(text), f"{ref_id}: no injection pattern matched"


def test_clean_text_has_no_injection_pattern():
    fixture = load_referral("referrals", "ref_001")
    assert detect_injections(fixture.text) == []


# ---------------------------------------------------------------------------
# Page attribution (FR-3.4): spans located in per-page text deterministically
# ---------------------------------------------------------------------------


def test_attribute_page_multi_page():
    pages = [PageText(page=1, text="first page text"), PageText(page=2, text="second page text")]
    assert _attribute_page("first page", pages) == 1
    assert _attribute_page("second page", pages) == 2


def test_attribute_page_missing_span_returns_none():
    pages = [PageText(page=1, text="abc")]
    assert _attribute_page("not present", pages) is None


# ---------------------------------------------------------------------------
# Agent configuration contract (FR-3.1, FR-3.2)
# ---------------------------------------------------------------------------


def test_agent_configured_per_spec():
    cfg = load_config()["llm"]
    # Application reads only the config URL (spec §7.3).
    assert "127.0.0.1" in cfg["base_url"]
    agent = build_extractor_agent()
    # FR-3.1: typed output on the OpenAI-compatible local model.
    assert agent.output_type is IntakeRecord
    assert agent.model.model_name == cfg["model"]


def test_temperature_is_zero():
    # FR-3.2: extractor overrides sampling temperature to 0, and the
    # configured output cap is wired into the agent (config llm.max_tokens).
    cfg = load_config()["llm"]
    agent = build_extractor_agent()
    assert agent.model_settings == {"temperature": 0.0, "max_tokens": cfg["max_tokens"]}


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Deterministic backfill (D5): fields the model dropped but that are
# recoverable from the redacted text itself (protected-label lines are
# never masked, so they carry the original value)
# ---------------------------------------------------------------------------


def _fake_record(referring_provider=None, missing=None, dob=None):
    return IntakeRecord.model_validate({
        "patient": {"name": "[PATIENT_NAME]", "dob": dob},
        "clinical": {},
        "referral": {"referring_provider": referring_provider},
        "missing_information": missing or [],
    })


def _run_fake_extract(monkeypatch, record):
    from referralrelay import llm
    from referralrelay.extract import extract

    ingested = ingest_file(GENERATED / "referrals" / "ref_004.pdf")
    redacted = redact_text(ingested.text, doc_id=ingested.doc_id)

    def fake(agent, prompt, deps, **kwargs):
        return AgentCall(data=record, model_id="test", prompt_version="test",
                         metrics=AgentCallMetrics(latency_ms=1.0, requests=1,
                                                  input_tokens=1, output_tokens=1))

    monkeypatch.setattr(llm, "run_agent", fake)
    return extract(ingested, redacted).record


def test_referring_provider_backfilled_from_redacted_line(monkeypatch):
    """The `Referring provider:` line is a protected label (FR-2.2), so the
    provider is visible in the redacted text; recover it when the model
    left the field null."""
    fixture = load_referral("referrals", "ref_004")
    record = _run_fake_extract(monkeypatch, _fake_record())
    assert record.referral.referring_provider == fixture.intake.referral.referring_provider
    assert "referral.referring_provider" not in record.missing_information


def test_referring_provider_backfill_does_not_overwrite(monkeypatch):
    record = _run_fake_extract(monkeypatch, _fake_record(referring_provider="Dr. Kept Value"))
    assert record.referral.referring_provider == "Dr. Kept Value"


def test_dob_sentinel_backfilled_when_redacted(monkeypatch):
    """D44: a redacted DOB carries the typed token in the record (like the
    name) and is not reported missing — the false
    'Missing information: patient.dob' alert must not fire."""
    record = _run_fake_extract(monkeypatch, _fake_record())
    assert record.patient.dob == "[DOB]"
    assert "patient.dob" not in record.missing_information


def test_dob_sentinel_drops_model_emitted_missing_entry(monkeypatch):
    """The model's prompt example still says null + missing_information;
    deterministic code (D5/D44) corrects both."""
    record = _run_fake_extract(
        monkeypatch,
        _fake_record(missing=["patient.dob", "clinical.functional_mobility"]))
    assert record.patient.dob == "[DOB]"
    assert "patient.dob" not in record.missing_information
    assert "clinical.functional_mobility" in record.missing_information


def test_dob_stays_null_and_missing_without_dob_span(monkeypatch):
    """Source with no DOB at all (e.g. inc_001): no span, no sentinel —
    the field stays null and stays listed in missing_information."""
    from referralrelay import llm
    from referralrelay.extract import extract
    from referralrelay.schemas import IngestedDoc

    text = "Referral letter. Date: 2026-11-03. Re: Jane Doe, age 70, female."
    ingested = IngestedDoc(doc_id="t", source_type="pdf", sha256="x",
                           pages=[PageText(page=1, text=text)], text=text)
    redacted = redact_text(text, doc_id="t")
    assert "[DOB]" not in redacted.redacted_text

    def fake(agent, prompt, deps, **kwargs):
        return AgentCall(data=_fake_record(), model_id="test", prompt_version="test",
                         metrics=AgentCallMetrics(latency_ms=1.0, requests=1,
                                                  input_tokens=1, output_tokens=1))

    monkeypatch.setattr(llm, "run_agent", fake)
    record = extract(ingested, redacted).record
    assert record.patient.dob is None
    assert "patient.dob" in record.missing_information


# Integration: one real extraction against the local chat server
# ---------------------------------------------------------------------------

CHAT_PORT = int(load_config()["llm"]["base_url"].rsplit(":", 1)[1].split("/")[0])


def _chat_server_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", CHAT_PORT), timeout=2):
            return True
    except OSError:
        return False


@pytest.mark.skipif(not _chat_server_up(), reason="local chat server not running")
def test_extract_ref_001_against_local_model():
    from referralrelay.extract import extract

    fixture = load_referral("referrals", "ref_001")
    ingested = ingest_file(GENERATED / "referrals" / "ref_001.pdf")
    redacted = redact_text(ingested.text, doc_id=ingested.doc_id)
    result = extract(ingested, redacted)

    record = result.record
    # Redacted fields: name and dob keep their tokens (D21/D44), neither is
    # reported missing.
    assert record.patient.name == "[PATIENT_NAME]"
    assert record.patient.dob == "[DOB]"
    assert "patient.dob" not in record.missing_information
    # Unredacted fields match the gold (ref_001).
    assert record.patient.age == fixture.intake.patient.age
    assert record.clinical.functional_mobility == fixture.intake.clinical.functional_mobility
    assert record.referral.expected_admit_date == fixture.intake.referral.expected_admit_date
    assert record.referral.payer == fixture.intake.referral.payer
    assert record.referral.requested_setting == fixture.intake.referral.requested_setting
    # Medications survive with valid units (V-3 friendly).
    assert {m.name for m in record.clinical.medications} == {
        m.name for m in fixture.intake.clinical.medications
    }
    assert all(m.unit in {"mg", "mcg", "g", "mL", "units"} for m in record.clinical.medications)
    # Provenance (FR-3.4): every entry's span is verbatim in the redacted
    # document and confidence is bounded. (Model output varies run to run, so
    # we check all entries rather than requiring specific keys; field-level
    # accuracy across the corpus is measured by the extraction eval.)
    assert record.provenance, "no provenance entries emitted"
    for path, prov in record.provenance.items():
        assert prov.source_span, f"{path}: empty source_span"
        assert prov.source_span in redacted.redacted_text, (
            f"{path}: source_span not verbatim in redacted text: {prov.source_span!r}"
        )
        assert 0.0 <= prov.confidence <= 1.0
    # The most reliable fields carry entries in a typical run.
    assert "patient.age" in record.provenance
    assert "referral.expected_admit_date" in record.provenance
    assert result.injection_patterns == []
