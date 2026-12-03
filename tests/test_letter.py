"""FR-6 drafter tests (Phase 7).

Deterministic tests cover the agent configuration contract (FR-6.1), the
one-revision-round mechanics (FR-6.5/FR-6.6) with a monkeypatched drafter,
and PDF rendering (FR-6.7). One integration test drafts ref_001 end-to-end
(gold intake record + real retrieved chunks) against the local servers;
skipped when a server is down. Ground truth: data/generated/ (seed 42).
"""

from __future__ import annotations

import re
import socket

import pymupdf
import pytest
from conftest import GENERATED, load_intake
from test_qa import INTAKE, SOURCE_TEXT, make_clean_letter

from referralrelay import letter
from referralrelay.llm import AgentCall, AgentCallMetrics, load_config
from referralrelay.qa import REQUIRED_SECTIONS
from referralrelay.schemas import DraftLetter, RedactionSpan, RetrievedChunk

# ---------------------------------------------------------------------------
# Agent configuration contract (FR-6.1)
# ---------------------------------------------------------------------------


def test_drafter_agent_configured_per_spec():
    cfg = load_config()["llm"]
    assert "127.0.0.1" in cfg["base_url"]
    agent = letter.build_drafter_agent()
    assert agent.output_type is DraftLetter
    assert agent.model.model_name == cfg["model"]
    assert agent.model_settings == {"temperature": 0.0, "max_tokens": cfg["max_tokens"]}


# ---------------------------------------------------------------------------
# Revision mechanics (FR-6.5/FR-6.6) — monkeypatched drafter, no server
# ---------------------------------------------------------------------------

CHUNKS = [
    RetrievedChunk(chunk_id="snf_policy_v1#criteria-1", doc_id="snf_policy_v1",
                   section="criteria-1", text="Medical necessity criteria...", score=0.9),
]


def test_revision_round_mechanics(monkeypatch):
    from test_qa import CLEAN_BODY

    dl1 = make_clean_letter(CLEAN_BODY)
    dl1.claims[2].sources = ["clinical.nonexistent_field"]  # fails QA-1

    attempts = [dl1, make_clean_letter(CLEAN_BODY)]
    prompts = []

    def fake(agent, prompt, deps, **kwargs):
        prompts.append(prompt)
        return AgentCall(data=attempts.pop(0), model_id="test", prompt_version="test",
                         metrics=AgentCallMetrics(latency_ms=1.0, requests=1,
                                                  input_tokens=10, output_tokens=20))

    monkeypatch.setattr(letter, "run_agent", fake)
    result = letter.draft_letter(INTAKE, CHUNKS, SOURCE_TEXT, "snf_v1")
    assert len(result.attempts) == 2
    assert result.status == "pass"
    # FR-6.5: the revision prompt carries the failure list and the prior draft.
    assert "QA-1" in prompts[1]
    assert CLEAN_BODY in prompts[1]  # prior draft carried into the revision prompt


def test_second_failure_yields_qa_failed_no_third_attempt(monkeypatch):
    from test_qa import CLEAN_BODY

    bad = make_clean_letter(CLEAN_BODY)
    bad.claims[0].sources = []  # both attempts fail QA-1

    calls = {"n": 0}

    def fake(agent, prompt, deps, **kwargs):
        calls["n"] += 1
        return AgentCall(data=bad.model_copy(deep=True), model_id="test", prompt_version="test",
                         metrics=AgentCallMetrics(latency_ms=1.0, requests=1,
                                                  input_tokens=10, output_tokens=20))

    monkeypatch.setattr(letter, "run_agent", fake)
    result = letter.draft_letter(INTAKE, CHUNKS, SOURCE_TEXT, "snf_v1")
    assert calls["n"] == 2  # FR-6.6: no third attempt
    assert result.status == "qa_failed"
    assert any(f.check == "QA-1" for f in result.final_report.failures)


# ---------------------------------------------------------------------------
# PDF rendering (FR-6.7)
# ---------------------------------------------------------------------------


def test_render_pdf_contains_sections_in_order(tmp_path):
    from test_qa import CLEAN_BODY

    dl = make_clean_letter(CLEAN_BODY)
    out = letter.render_letter_pdf(dl, tmp_path / "letter.pdf")
    text = pymupdf.open(out).load_page(0).get_text()
    # Markdown is an internal representation: rendered PDFs never show `## `.
    assert "## " not in text
    positions = [text.index(name) for name in REQUIRED_SECTIONS]
    assert positions == sorted(positions)


# ---------------------------------------------------------------------------
# Professional PA-letter layout (FR-6.7, spec v1.6): letterhead, payer
# addressee, RE: block, styled headings, signature block, SYNTHETIC footer.
# ---------------------------------------------------------------------------

PRO_RECORD = load_intake(GENERATED / "referrals" / "ref_002_intake.json")


def test_render_pro_layout_frame(tmp_path):
    from test_qa import CLEAN_BODY

    dl = make_clean_letter(CLEAN_BODY)
    out = letter.render_letter_pdf(dl, tmp_path / "letter.pdf", record=PRO_RECORD)
    text = pymupdf.open(out).load_page(0).get_text()
    assert "## " not in text
    assert "RE: Prior Authorization Request" in text
    assert PRO_RECORD.referral.payer in text
    assert PRO_RECORD.patient.name in text
    assert PRO_RECORD.patient.dob.isoformat() in text
    assert PRO_RECORD.referral.referring_provider in text
    assert "Sincerely" in text
    assert "SYNTHETIC" in text


def test_render_pro_layout_headings_bold(tmp_path):
    from test_qa import CLEAN_BODY

    dl = make_clean_letter(CLEAN_BODY)
    out = letter.render_letter_pdf(dl, tmp_path / "letter.pdf", record=PRO_RECORD)
    page = pymupdf.open(out).load_page(0)
    spans: dict[str, list[dict]] = {}
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                spans.setdefault(span["text"].strip(), []).append(span)
    for name in REQUIRED_SECTIONS:
        assert any("Bold" in s["font"] for s in spans.get(name, [])), \
            f"heading {name!r} not rendered bold"


def test_render_pro_layout_deterministic(tmp_path):
    from test_qa import CLEAN_BODY

    dl = make_clean_letter(CLEAN_BODY)
    out1 = letter.render_letter_pdf(dl, tmp_path / "a.pdf", record=PRO_RECORD)
    out2 = letter.render_letter_pdf(dl, tmp_path / "b.pdf", record=PRO_RECORD)
    assert out1.read_bytes() == out2.read_bytes()


def test_render_pro_layout_restores_frame_phi(tmp_path):
    """Record fields are redaction tokens in production; the letter frame
    restores them from the stored spans, like the clean body does."""
    from test_qa import CLEAN_BODY

    from referralrelay.schemas import IntakeRecord

    src = "Patient: Mary Example\nDOB: 1948-03-12\n"
    rec = IntakeRecord.model_validate({
        # Production shape: extractor emits token strings where the source
        # carried PHI; date fields it cannot parse land as None (D23 repair).
        "patient": {"name": "[PATIENT_NAME]", "dob": None},
        "clinical": {},
        "referral": {"payer": "Blue Fern PPO",
                     "referring_provider": "Dr. Ada P. Test"},
    })
    spans = [
        RedactionSpan(start=src.index("Mary Example"),
                      end=src.index("Mary Example") + len("Mary Example"),
                      phi_type="name", token="[PATIENT_NAME]", rule_id="name-label-1"),
        RedactionSpan(start=src.index("1948-03-12"),
                      end=src.index("1948-03-12") + len("1948-03-12"),
                      phi_type="dob", token="[DOB]", rule_id="dob-label-1"),
    ]
    out = letter.render_letter_pdf(
        make_clean_letter(CLEAN_BODY), tmp_path / "l.pdf",
        record=rec, ingested_text=src, spans=spans)
    text = pymupdf.open(out).load_page(0).get_text()
    assert "Mary Example" in text
    assert "1948-03-12" in text
    assert "[PATIENT_NAME]" not in text and "[DOB]" not in text


def test_render_pro_layout_restores_sentinel_dob(tmp_path):
    """D44: the production record carries the `[DOB]` token; the frame must
    restore the original from the stored spans (never crash on
    `"[DOB]".isoformat()`, never print the token)."""
    from test_qa import CLEAN_BODY

    from referralrelay.schemas import IntakeRecord

    src = "Patient: Mary Example\nDOB: 1948-03-12\n"
    rec = IntakeRecord.model_validate({
        "patient": {"name": "[PATIENT_NAME]", "dob": "[DOB]"},
        "clinical": {},
        "referral": {"payer": "Blue Fern PPO",
                     "referring_provider": "Dr. Ada P. Test"},
    })
    spans = [
        RedactionSpan(start=src.index("Mary Example"),
                      end=src.index("Mary Example") + len("Mary Example"),
                      phi_type="name", token="[PATIENT_NAME]", rule_id="name-label-1"),
        RedactionSpan(start=src.index("1948-03-12"),
                      end=src.index("1948-03-12") + len("1948-03-12"),
                      phi_type="dob", token="[DOB]", rule_id="dob-label-1"),
    ]
    out = letter.render_letter_pdf(
        make_clean_letter(CLEAN_BODY), tmp_path / "l.pdf",
        record=rec, ingested_text=src, spans=spans)
    text = pymupdf.open(out).load_page(0).get_text()
    assert "1948-03-12" in text
    assert "[DOB]" not in text


def test_render_pro_never_signs_with_patient_name(tmp_path):
    """When the only name span in the source is the patient's, the provider
    fallback must NOT sign the letter as the patient — the generic signer
    is used instead."""
    from test_qa import CLEAN_BODY

    from referralrelay.schemas import IntakeRecord

    src = "Re: Mary Example, [DOB], age 86, female.\n"
    rec = IntakeRecord.model_validate({
        "patient": {"name": "[PATIENT_NAME]"},
        "clinical": {},
        "referral": {"payer": "Blue Fern PPO", "referring_provider": None},
    })
    spans = [RedactionSpan(start=src.index("Mary Example"),
                           end=src.index("Mary Example") + len("Mary Example"),
                           phi_type="name", token="[PATIENT_NAME]",
                           rule_id="name-general-1")]
    out = letter.render_letter_pdf(
        make_clean_letter(CLEAN_BODY), tmp_path / "l.pdf",
        record=rec, ingested_text=src, spans=spans)
    text = pymupdf.open(out).load_page(0).get_text()
    assert "ReferralRelay" in text
    # The patient's name appears exactly once: in the RE: block, not the
    # letterhead or signature.
    assert text.count("Mary Example") == 1


# ---------------------------------------------------------------------------
# Clean letter body (FR-6.8, spec v1.5) — deterministic output-boundary
# cleaning: PHI tokens restored from the stored original, citation brackets
# stripped, stored body untouched.
# ---------------------------------------------------------------------------

CLEAN_SAMPLE_TEXT = (
    "Date: 2026-11-20\n"
    "Patient: Mary Example\n"                    # name span
    "DOB: 1948-03-12\n"                           # dob span (date value)
    "Address: 42 Elm Street, Stonebridge, ST 12345\n"  # address span
    "Chief complaint: progressive difficulty walking after fall.\n"
)

# Offsets into CLEAN_SAMPLE_TEXT (verified by the tests themselves via slicing).
NAME_SPAN = RedactionSpan(start=len("Date: 2026-11-20\nPatient: "),
                          end=len("Date: 2026-11-20\nPatient: ") + len("Mary Example"),
                          phi_type="name", token="[PATIENT_NAME]", rule_id="name-label-1")
DOB_SPAN = RedactionSpan(
    start=CLEAN_SAMPLE_TEXT.index("1948-03-12"),
    end=CLEAN_SAMPLE_TEXT.index("1948-03-12") + len("1948-03-12"),
    phi_type="dob", token="[DOB]", rule_id="dob-label-1")
ADDR_SPAN = RedactionSpan(
    start=CLEAN_SAMPLE_TEXT.index("42 Elm Street, Stonebridge, ST 12345"),
    end=CLEAN_SAMPLE_TEXT.index("42 Elm Street, Stonebridge, ST 12345")
    + len("42 Elm Street, Stonebridge, ST 12345"),
    phi_type="address", token="[ADDRESS]", rule_id="address-1")
CLEAN_SPANS = [NAME_SPAN, DOB_SPAN, ADDR_SPAN]

# Sanity: the span slices really are the original PHI values (offset contract).
assert CLEAN_SAMPLE_TEXT[NAME_SPAN.start:NAME_SPAN.end] == "Mary Example"
assert CLEAN_SAMPLE_TEXT[DOB_SPAN.start:DOB_SPAN.end] == "1948-03-12"
assert CLEAN_SAMPLE_TEXT[ADDR_SPAN.start:ADDR_SPAN.end] == \
    "42 Elm Street, Stonebridge, ST 12345"

BODY_WITH_TAGS = (
    "## Request\n\n"
    "[PATIENT_NAME] requires prior authorization for SNF admission "
    "[referral.requested_setting].\n\n"
    "## Clinical Summary\n\n"
    "The patient reports progressive difficulty walking after fall, born "
    "[DOB], and resides at [ADDRESS]. Functional mobility is level 4 "
    "[clinical.functional_mobility].\n\n"
    "## Medical Necessity Criteria\n\n"
    "Daily skilled nursing services are required [kb:snf_policy_v1#criteria-1].\n\n"
    "## Requested Setting\n\n"
    "The requested setting is a skilled nursing facility "
    "[referral.requested_setting].\n\n"
    "## Closing\n\n"
    "We appreciate your prompt review of this request."
)


def test_clean_body_strips_kb_citation_tags():
    out = letter.clean_letter_body(BODY_WITH_TAGS, CLEAN_SAMPLE_TEXT, CLEAN_SPANS)
    assert "[kb:snf_policy_v1#criteria-1]" not in out
    assert "[clinical.functional_mobility]" not in out
    assert "[referral.requested_setting]" not in out


def test_clean_body_strips_indexed_field_path_tags():
    body = "Medication [patient.medications[0].drug] is continued [kb:irf_policy_v1#criteria-2]."
    out = letter.clean_letter_body(body, "", [])
    assert "[patient.medications[0].drug]" not in out
    assert "[kb:irf_policy_v1#criteria-2]" not in out


def test_clean_body_restores_phi_from_spans():
    out = letter.clean_letter_body(BODY_WITH_TAGS, CLEAN_SAMPLE_TEXT, CLEAN_SPANS)
    assert "Mary Example" in out
    assert "1948-03-12" in out
    assert "42 Elm Street, Stonebridge, ST 12345" in out
    assert "[PATIENT_NAME]" not in out
    assert "[DOB]" not in out
    assert "[ADDRESS]" not in out


def test_clean_body_restores_each_occurrence_in_order():
    body = ("## Request\n\n[PATIENT_NAME] was referred by [PATIENT_NAME].\n\n"
            "## Clinical Summary\n\n.\n\n## Medical Necessity Criteria\n\n.\n\n"
            "## Requested Setting\n\n.\n\n## Closing\n\n.")
    text = "\n\nPatient: Mary Example referred John Referral doctor.\n"
    s1 = text.index("Mary Example")
    s2 = text.index("John Referral")
    spans = [
        RedactionSpan(start=s1, end=s1 + len("Mary Example"), phi_type="name",
                      token="[PATIENT_NAME]", rule_id="name-label-1"),
        RedactionSpan(start=s2, end=s2 + len("John Referral"), phi_type="name",
                      token="[PATIENT_NAME]", rule_id="name-label-1"),
    ]
    out = letter.clean_letter_body(body, text, spans)
    assert "Mary Example was referred by John Referral" in out
    assert "[PATIENT_NAME]" not in out


def test_clean_body_repeats_token_for_repeated_occurrences():
    """The model may reuse a placeholder more often than the source has
    spans; overflow occurrences repeat the token's original value."""
    body = ("## Request\n\n[PATIENT_NAME] needs SNF admission.\n\n"
            "## Clinical Summary\n\n[PATIENT_NAME] is an 86-year-old female.\n\n"
            "## Medical Necessity Criteria\n\n.\n\n"
            "## Requested Setting\n\n.\n\n## Closing\n\n.")
    text = "Patient: Iris Doe\n"
    s = text.index("Iris Doe")
    span = RedactionSpan(start=s, end=s + len("Iris Doe"), phi_type="name",
                         token="[PATIENT_NAME]", rule_id="name-label-1")
    out = letter.clean_letter_body(body, text, [span])
    assert out.count("Iris Doe") == 2
    assert "[PATIENT_NAME]" not in out


def test_clean_body_strips_multi_source_tags_and_tidies_punctuation():
    body = ("## Request\n\nAn 86-year-old female [patient.age, patient.sex] needs "
            "SNF admission [referral.requested_setting] per "
            "[kb:snf_policy_v1#criteria-1].\n\n"
            "## Clinical Summary\n\n.\n\n## Medical Necessity Criteria\n\n.\n\n"
            "## Requested Setting\n\n.\n\n## Closing\n\n.")
    out = letter.clean_letter_body(body, "", [])
    assert "[patient.age, patient.sex]" not in out
    assert "[referral.requested_setting]" not in out
    assert "[kb:snf_policy_v1#criteria-1]" not in out
    assert "female needs" in out  # no leftover space around the removed tag
    assert "SNF admission per." in out  # double space collapsed, period tidied


def test_clean_body_leaves_non_citation_brackets_untouched():
    body = ("## Request\n\nSee [appendix A] and [note: verify with patient] for details.\n\n"
            "## Clinical Summary\n\n.\n\n## Medical Necessity Criteria\n\n.\n\n"
            "## Requested Setting\n\n.\n\n## Closing\n\n.")
    out = letter.clean_letter_body(body, "", [])
    assert "[appendix A]" in out
    assert "[note: verify with patient]" in out


def test_clean_body_is_idempotent():
    once = letter.clean_letter_body(BODY_WITH_TAGS, CLEAN_SAMPLE_TEXT, CLEAN_SPANS)
    twice = letter.clean_letter_body(once, CLEAN_SAMPLE_TEXT, CLEAN_SPANS)
    assert once == twice


def test_clean_body_noop_without_spans_tags_or_headings():
    from test_qa import CLEAN_BODY

    heading_free = re.sub(r"(?m)^## +", "", CLEAN_BODY)
    assert letter.clean_letter_body(heading_free, "", []) == heading_free


# ---------------------------------------------------------------------------
# Markdown heading demotion (D37) — the clean body reads as a letter, not
# markdown; the stored body keeps `## ` headings for QA-3.
# ---------------------------------------------------------------------------


def test_clean_body_demotes_markdown_headings():
    out = letter.clean_letter_body(BODY_WITH_TAGS, CLEAN_SAMPLE_TEXT, CLEAN_SPANS)
    assert "## " not in out
    positions = [out.index(name) for name in REQUIRED_SECTIONS]
    assert positions == sorted(positions)


def test_clean_body_heading_demotion_is_idempotent():
    from test_qa import CLEAN_BODY

    once = letter.clean_letter_body(CLEAN_BODY, "", [])
    assert "## " not in once
    assert letter.clean_letter_body(once, "", []) == once


# ---------------------------------------------------------------------------
# Integration: one real draft of ref_001 (gold record + real chunks)
# ---------------------------------------------------------------------------

CHAT_PORT = int(load_config()["llm"]["base_url"].rsplit(":", 1)[1].split("/")[0])
EMBED_PORT = int(load_config()["embeddings"]["base_url"].rsplit(":", 1)[1].split("/")[0])


def _servers_up() -> bool:
    for port in (CHAT_PORT, EMBED_PORT):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                pass
        except OSError:
            return False
    return True


@pytest.mark.skipif(not _servers_up(), reason="local model servers not running")
def test_draft_ref_001_end_to_end():
    from referralrelay import kb
    from referralrelay.qa import run_qa

    record = load_intake(GENERATED / "referrals" / "ref_001_intake.json")
    chunks = kb.search_policy(kb.build_query(record))
    assert len(chunks) == 5
    result = letter.draft_letter(record, chunks, SOURCE_TEXT, "snf_v1")
    # The gate always ran and at most one revision happened (FR-6.5/6.6).
    assert 1 <= len(result.attempts) <= 2
    assert result.status in ("pass", "qa_failed")
    if result.status == "pass":
        body = result.letter.body_markdown
        positions = [body.index(f"## {name}") for name in REQUIRED_SECTIONS]
        assert positions == sorted(positions)
        # Every claim traced (QA-1) — re-verified with the gate itself.
        assert run_qa(result.letter, record, SOURCE_TEXT).status == "pass"
