"""Pipeline state machine and orchestration (FR-8.1 backend, NFR-4).

Model-free: extract / draft / retrieval are injected fakes so the status
machine, routing rules, and audit rows are tested without model servers.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from referralrelay import pipeline
from referralrelay.letter import DraftResult
from referralrelay.schemas import (
    DraftLetter,
    IngestedDoc,
    IntakeRecord,
    Issue,
    QAReport,
    RetrievedChunk,
)

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "data" / "generated"


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------


def make_letter(status: str = "pass") -> DraftLetter:
    body = "\n\n".join(f"## {s}\nText." for s in ("Request", "Clinical Summary",
                                                  "Medical Necessity Criteria",
                                                  "Requested Setting", "Closing"))
    return DraftLetter(
        body_markdown=body,
        claims=[],
        template_id="snf",
        attempt=1,
        prompt_version="draft_v1",
        model_id="fake-model",
    )


def make_extract_result(intake_path: Path) -> IntakeRecord:
    return IntakeRecord.model_validate_json(intake_path.read_text(encoding="utf-8"))


def fake_extract(record: IntakeRecord):
    """Factory: returns a callable matching extract.extract(ingested, redacted)."""
    from referralrelay.extract import ExtractResult

    def fn(ingested, redacted, **kw):
        return ExtractResult(
            record=record,
            injection_patterns=[],
            model_id="fake-model",
            prompt_version="extract_v5",
            latency_ms=1.0,
            requests=1,
            input_tokens=10,
            output_tokens=10,
        )

    return fn


def fake_draft(status: str = "pass"):
    def draft(record, chunks, source_text, template_id, *, agent=None,
              conn=None, run_id=None, redacted_text=None):
        report = QAReport(status=status, failures=[])
        return DraftResult(letter=make_letter(), attempts=[make_letter()],
                           final_report=report, status=status)
    return draft


def fake_search(record, top_k: int = 5):
    return [
        RetrievedChunk(chunk_id="c1", doc_id="snf_policy_v1", section="criteria-1",
                       text="Synthetic policy text.", score=0.9),
    ]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def conn(tmp_path):
    from referralrelay import audit

    c = audit.init_db(tmp_path / "rr.sqlite")
    pipeline.init_pipeline_tables(c)
    yield c
    c.close()


@pytest.fixture
def gold(conn):
    intake = GENERATED / "referrals" / "ref_001_intake.json"
    record = make_extract_result(intake)
    pdf = GENERATED / "referrals" / "ref_001.pdf"
    return record, pdf


# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------


def test_save_load_roundtrip(conn):
    state = IntakeRecord.model_validate_json(
        (GENERATED / "referrals" / "ref_001_intake.json").read_text(encoding="utf-8"))
    ingested = IngestedDoc(doc_id="d1", source_type="pdf", sha256="x" * 64, text="t")
    pipeline.save_state(
        conn, "d1",
        status=pipeline.STATUS_REVIEW, source_type="pdf", sha256="x" * 64,
        ingested=ingested, record=state,
        issues=[Issue(code="V-1", severity="warning", detail="d")],
    )
    row = pipeline.load_state(conn, "d1")
    assert row["status"] == "review"
    assert row["record"]["patient"]["name"] == state.patient.name
    assert row["issues"][0]["code"] == "V-1"
    assert row["ingested"]["sha256"] == "x" * 64
    assert row["letter"] is None
    assert pipeline.load_state(conn, "nope") is None


def test_queue_listing_order(conn):
    for i, (status, ts) in enumerate([
        ("processing", "2026-01-01T00:00:00+00:00"),
        ("review", "2026-01-02T00:00:00+00:00"),
        ("qa_failed", "2026-01-01T12:00:00+00:00"),
        ("published", "2026-01-03T00:00:00+00:00"),
        ("rejected", "2026-01-04T00:00:00+00:00"),
    ]):
        pipeline.save_state(conn, f"doc_{i}", status=status, created_at=ts)
    queue = pipeline.list_queue(conn)
    assert [r["doc_id"] for r in queue] == ["doc_2", "doc_1"]  # oldest first


# ---------------------------------------------------------------------------
# Pipeline status machine
# ---------------------------------------------------------------------------


def test_happy_path_reaches_review_with_ready_letter(conn, gold):
    record, pdf = gold
    status = pipeline.run_pipeline(
        pdf, doc_id="t_happy", conn=conn, run_id="t_happy",
        referral_date=date(2026, 1, 15),
        extract_fn=fake_extract(record),
        draft_fn=fake_draft("pass"),
        search_fn=fake_search,
    )
    assert status == pipeline.STATUS_REVIEW
    row = pipeline.load_state(conn, "t_happy")
    assert row["letter"]["template_id"] == "snf"
    assert row["qa_report"]["status"] == "pass"
    assert row["record"]["patient"]["name"] == record.patient.name
    # audit rows for the non-model stages (draft is logged by draft_letter itself)
    stages = {r[0] for r in conn.execute(
        "SELECT stage FROM audit WHERE run_id = 't_happy'")}
    assert {"ingest", "extract", "validate", "retrieval"} <= stages
    # redaction rows exist for the fixture's PHI
    n = conn.execute("SELECT COUNT(*) FROM audit_redactions WHERE doc_id = 't_happy'").fetchone()[0]
    assert n > 0


def test_letter_date_used_when_no_explicit_referral_date(conn, gold):
    # Regression (2026-11-28): ref_001's letter is dated 2026-10-23 with admit
    # 2026-11-04, which is in the past relative to today. The old code
    # defaulted referral_date to date.today() and raised DATE_ORDER, blocking
    # the draft. The letter's own "Date:" line must be the reference (D16).
    record, pdf = gold
    status = pipeline.run_pipeline(
        pdf, doc_id="t_letterdate", conn=conn, run_id="t_letterdate",
        extract_fn=fake_extract(record),
        draft_fn=fake_draft("pass"),
        search_fn=fake_search,
    )
    row = pipeline.load_state(conn, "t_letterdate")
    assert status == pipeline.STATUS_REVIEW
    assert [i["code"] for i in row["issues"]] == []
    assert row["letter"]["template_id"] == "snf"  # drafting was not blocked


def test_resolve_referral_date():
    text = "Referral letter (SYNTHETIC: true). Date: 2026-10-23."
    assert pipeline.resolve_referral_date(text, date(2020, 1, 1)) == date(2020, 1, 1)
    assert pipeline.resolve_referral_date(text, None) == date(2026, 10, 23)
    assert pipeline.resolve_referral_date("no date line", None) == date.today()


def test_qa_failed_status(conn, gold):
    record, pdf = gold
    status = pipeline.run_pipeline(
        pdf, doc_id="t_qa", conn=conn, run_id="t_qa",
        referral_date=date(2026, 1, 15),
        extract_fn=fake_extract(record),
        draft_fn=fake_draft("qa_failed"),
        search_fn=fake_search,
    )
    assert status == pipeline.STATUS_QA_FAILED
    assert pipeline.load_state(conn, "t_qa")["qa_report"]["status"] == "qa_failed"


def test_error_issues_block_drafting(conn, gold, monkeypatch):
    record, pdf = gold
    bad = record.model_copy(deep=True)
    bad.clinical.diagnoses = [type(bad.clinical.diagnoses[0])(icd10="ZZZ", description="bad")]
    called = []

    def no_draft(*a, **kw):
        called.append(1)

    status = pipeline.run_pipeline(
        pdf, doc_id="t_err", conn=conn, run_id="t_err",
        referral_date=date(2026, 1, 15),
        extract_fn=fake_extract(bad),
        draft_fn=no_draft,
        search_fn=fake_search,
    )
    assert status == pipeline.STATUS_REVIEW
    assert not called  # FR-4: error severity blocks automatic advancement
    row = pipeline.load_state(conn, "t_err")
    assert row["letter"] is None
    assert row["status"] == pipeline.STATUS_REVIEW  # terminal status persisted
    assert any(i["severity"] == "error" for i in row["issues"])


def test_image_only_routes_to_review(conn, monkeypatch):
    pdf = GENERATED / "image_only" / "img_001.pdf"
    called = []

    def no_extract(*a, **kw):
        called.append(1)

    status = pipeline.run_pipeline(
        pdf, doc_id="t_img", conn=conn, run_id="t_img",
        extract_fn=no_extract,
    )
    assert status == pipeline.STATUS_REVIEW
    assert not called
    row = pipeline.load_state(conn, "t_img")
    assert row["error"] == "image_only_unsupported"
    assert row["record"] is None


def test_residual_phi_blocks_and_routes_to_review(conn, gold, monkeypatch):
    from referralrelay.schemas import RedactedDoc

    def blocking_redact(text, doc_id="test", rescan=True, spans=None):
        return RedactedDoc(doc_id=doc_id, redacted_text="[x]", redaction_count=1,
                           blocked=True, spans=[])

    monkeypatch.setattr(pipeline, "redact_text", blocking_redact)
    record, pdf = gold
    status = pipeline.run_pipeline(
        pdf, doc_id="t_blocked", conn=conn, run_id="t_blocked",
        extract_fn=fake_extract(record),
    )
    assert status == pipeline.STATUS_REVIEW
    assert pipeline.load_state(conn, "t_blocked")["error"] == "residual_phi"


def test_failure_isolation_marks_failed(conn, gold):
    _record, pdf = gold

    def boom(*a, **kw):
        raise RuntimeError("model down")

    status = pipeline.run_pipeline(
        pdf, doc_id="t_fail", conn=conn, run_id="t_fail",
        extract_fn=boom,
    )
    assert status == pipeline.STATUS_FAILED
    row = pipeline.load_state(conn, "t_fail")
    assert "model down" in row["error"]
    # the failure is logged (NFR-4)
    n = conn.execute(
        "SELECT COUNT(*) FROM audit WHERE run_id = 't_fail' AND stage = 'pipeline_error'"
    ).fetchone()[0]
    assert n == 1


def test_injection_patterns_logged(conn, gold):
    record, pdf = gold

    def extract_with_injection(ingested, redacted, **kw):
        from referralrelay.extract import ExtractResult

        return ExtractResult(
            record=record, injection_patterns=["inj_ignore_instructions"],
            model_id="m", prompt_version="extract_v5",
            latency_ms=1.0, requests=1, input_tokens=1, output_tokens=1,
        )

    status = pipeline.run_pipeline(
        pdf, doc_id="t_inj", conn=conn, run_id="t_inj",
        referral_date=date(2026, 1, 15),
        extract_fn=extract_with_injection,
        draft_fn=fake_draft("pass"),
        search_fn=fake_search,
    )
    rows = conn.execute(
        "SELECT decision FROM audit WHERE run_id = 't_inj' AND decision LIKE "
        "'%injection_pattern_detected%'"
    ).fetchall()
    assert rows and "inj_ignore_instructions" in rows[0][0]
    assert status == pipeline.STATUS_REVIEW
