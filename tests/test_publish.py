"""Minimal publish (FR-11.1/FR-11.2 Phase-8 scope; FHIR bundle is Phase 9).

Publish runs only on approve: letter QA must have passed and no
error-severity issues may remain (FR-8.4 precondition, enforced here too).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from referralrelay import pipeline, publish
from referralrelay.schemas import DraftLetter, Issue, QAReport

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
