"""FR-6 drafter tests (Phase 7).

Deterministic tests cover the agent configuration contract (FR-6.1), the
one-revision-round mechanics (FR-6.5/FR-6.6) with a monkeypatched drafter,
and PDF rendering (FR-6.7). One integration test drafts ref_001 end-to-end
(gold intake record + real retrieved chunks) against the local servers;
skipped when a server is down. Ground truth: data/generated/ (seed 42).
"""

from __future__ import annotations

import socket

import pymupdf
import pytest
from conftest import GENERATED, load_intake
from test_qa import INTAKE, SOURCE_TEXT, make_clean_letter

from referralrelay import letter
from referralrelay.llm import AgentCall, AgentCallMetrics, load_config
from referralrelay.qa import REQUIRED_SECTIONS
from referralrelay.schemas import DraftLetter, RetrievedChunk

# ---------------------------------------------------------------------------
# Agent configuration contract (FR-6.1)
# ---------------------------------------------------------------------------


def test_drafter_agent_configured_per_spec():
    cfg = load_config()["llm"]
    assert "127.0.0.1" in cfg["base_url"]
    agent = letter.build_drafter_agent()
    assert agent.output_type is DraftLetter
    assert agent.model.model_name == cfg["model"]
    assert agent.model_settings == {"temperature": 0.0}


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
    positions = [text.index(f"## {name}") for name in REQUIRED_SECTIONS]
    assert positions == sorted(positions)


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
