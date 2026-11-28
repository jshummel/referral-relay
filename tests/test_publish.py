"""Minimal publish (FR-11.1/FR-11.2 Phase-8 scope; FHIR bundle is Phase 9).

Publish runs only on approve: letter QA must have passed and no
error-severity issues may remain (FR-8.4 precondition, enforced here too).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import pymupdf

from referralrelay import audit, pipeline, publish
from referralrelay.schemas import (
    DraftLetter,
    IngestedDoc,
    Issue,
    QAReport,
    RedactionSpan,
)

GENERATED = Path(__file__).resolve().parents[1] / "data" / "generated"


def ready_letter() -> DraftLetter:
    body = "\n\n".join(f"## {s}\nText." for s in ("Request", "Clinical Summary",
                                                  "Medical Necessity Criteria",
                                                  "Requested Setting", "Closing"))
    return DraftLetter(body_markdown=body, claims=[], template_id="snf",
                       attempt=1, prompt_version="draft_v1", model_id="fake")


@pytest.fixture
def conn(tmp_path):
    from referralrelay import audit

    c = audit.init_db(tmp_path / "rr.sqlite")
    pipeline.init_pipeline_tables(c)
    yield c
    c.close()


def seed(conn, doc_id, *, letter=None, qa_status="pass", issues=()):
    record = json.loads(
        (GENERATED / "referrals" / "ref_001_intake.json").read_text(encoding="utf-8"))
    pipeline.save_state(
        conn, doc_id,
        status=pipeline.STATUS_REVIEW, source_type="pdf", sha256="x" * 64,
        record=record,
        issues=list(issues),
        letter=letter,
        qa_report=QAReport(status=qa_status, failures=[]) if letter else None,
    )


def test_publish_writes_records_row_and_letter_pdf(conn, tmp_path):
    seed(conn, "p1", letter=ready_letter())
    out = publish.publish(conn, "p1", published_dir=tmp_path / "published")
    row = conn.execute(
        "SELECT status, published_at FROM records WHERE doc_id = 'p1'"
    ).fetchone()
    assert row is not None and row[0] == "published" and row[1]
    assert pipeline.load_state(conn, "p1")["status"] == pipeline.STATUS_PUBLISHED
    letter_pdf = tmp_path / "published" / "p1" / "letter.pdf"
    assert out == letter_pdf and letter_pdf.exists() and letter_pdf.read_bytes()
    stages = [r[0] for r in conn.execute(
        "SELECT stage FROM audit WHERE run_id = 'p1' AND stage = 'publish'")]
    assert stages == ["publish"]


def test_publish_requires_letter(conn):
    seed(conn, "p2", letter=None)
    with pytest.raises(publish.PublishError):
        publish.publish(conn, "p2", published_dir=None)


def test_publish_requires_qa_pass(conn):
    seed(conn, "p3", letter=ready_letter(), qa_status="qa_failed")
    with pytest.raises(publish.PublishError):
        publish.publish(conn, "p3", published_dir=None)


def test_publish_blocks_error_issues(conn):
    seed(conn, "p4", letter=ready_letter(),
         issues=[Issue(code="V-2", severity="error", detail="bad icd10")])
    with pytest.raises(publish.PublishError):
        publish.publish(conn, "p4", published_dir=None)
    assert pipeline.load_state(conn, "p4")["status"] == pipeline.STATUS_REVIEW


def test_publish_unknown_doc(conn):
    with pytest.raises(publish.PublishError):
        publish.publish(conn, "ghost", published_dir=None)


def test_publish_letter_pdf_is_clean(conn, tmp_path):
    """FR-6.8: letter.pdf carries the clean body — no citation tags, PHI
    restored from the stored spans — while the stored body keeps its tags."""
    source_text = "Patient: Mary Example\nDOB: 1948-03-12\n"
    ingested = IngestedDoc(doc_id="p5", source_type="pdf",
                           sha256="y" * 64, text=source_text)
    name_start = source_text.index("Mary Example")
    span = RedactionSpan(start=name_start, end=name_start + len("Mary Example"),
                         phi_type="name", token="[PATIENT_NAME]", rule_id="name-label-1")
    body = ("## Request\n\n[PATIENT_NAME] needs SNF admission "
            "[referral.requested_setting] per policy [kb:snf_policy_v1#criteria-1].\n\n"
            "## Clinical Summary\n\n.\n\n## Medical Necessity Criteria\n\n.\n\n"
            "## Requested Setting\n\n.\n\n## Closing\n\n.")
    pipeline.save_state(
        conn, "p5", status=pipeline.STATUS_REVIEW, source_type="pdf", sha256="y" * 64,
        ingested=ingested,
        record=json.loads(
            (GENERATED / "referrals" / "ref_001_intake.json").read_text(encoding="utf-8")),
        letter=DraftLetter(body_markdown=body, claims=[], template_id="snf",
                           attempt=1, prompt_version="draft_v1", model_id="fake"),
        qa_report=QAReport(status="pass", failures=[]))
    audit.record_span(conn, span, doc_id="p5")

    out = publish.publish(conn, "p5", published_dir=tmp_path / "published")
    text = pymupdf.open(out).load_page(0).get_text()
    assert "[kb:snf_policy_v1#criteria-1]" not in text
    assert "[referral.requested_setting]" not in text
    assert "[PATIENT_NAME]" not in text
    assert "Mary Example" in text
    # Stored body is unchanged (traceability source of truth).
    assert "[kb:snf_policy_v1#criteria-1]" in \
        pipeline.load_state(conn, "p5")["letter"]["body_markdown"]
    # Audit row notes the clean render.
    decision = conn.execute(
        "SELECT decision FROM audit WHERE run_id = 'p5' AND stage = 'publish'"
    ).fetchone()[0]
    assert "clean_render" in decision
