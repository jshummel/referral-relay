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


# ---------------------------------------------------------------------------
# Phase 11: stage tracking (D43), reprocess reset (D41), manual fields (D42)
# ---------------------------------------------------------------------------


def test_stage_column_tracks_pipeline_steps(conn, gold):
    """D43/FR-8.2: the `stage` column reflects the current pipeline step."""
    record, pdf = gold
    seen = {}

    def spy_extract(ingested, redacted, **kw):
        seen["at_extract"] = pipeline.load_state(conn, "t_stage")["stage"]
        return fake_extract(record)(ingested, redacted, **kw)

    def spy_draft(record_, chunks, source_text, template_id, **kw):
        seen["at_draft"] = pipeline.load_state(conn, "t_stage")["stage"]
        return fake_draft("pass")(record_, chunks, source_text, template_id, **kw)

    pipeline.run_pipeline(
        pdf, doc_id="t_stage", conn=conn, run_id="t_stage",
        referral_date=date(2026, 1, 15),
        extract_fn=spy_extract, draft_fn=spy_draft, search_fn=fake_search,
    )
    assert seen == {"at_extract": "extract", "at_draft": "draft"}
    final = pipeline.load_state(conn, "t_stage")
    assert final["stage"] == "qa"  # last step recorded before the final save
    assert list(pipeline.STAGES) == [
        "ingest", "redact", "extract", "validate", "retrieve", "draft", "qa"]


def test_reset_for_reprocess_clears_derived_state(conn):
    """D41/FR-8.6: reprocess resets derived state, keeps the row."""
    from referralrelay.schemas import Issue

    pipeline.save_state(
        conn, "t_reset", status=pipeline.STATUS_QA_FAILED, source_type="pdf",
        sha256="x" * 64, record={"patient": {}},
        issues=[Issue(code="V-6", severity="warning", detail="m")],
        letter=make_letter(), qa_report=QAReport(status="qa_failed", failures=[]),
        error="boom", stage="draft",
    )
    pipeline.reset_for_reprocess(conn, "t_reset")
    row = pipeline.load_state(conn, "t_reset")
    assert row["status"] == pipeline.STATUS_PROCESSING
    assert row["record"] is None
    assert row["issues"] is None
    assert row["letter"] is None
    assert row["qa_report"] is None
    assert row["error"] is None
    assert row["stage"] is None
    with pytest.raises(ValueError):
        pipeline.reset_for_reprocess(conn, "ghost")


def test_apply_manual_fields_updates_record_and_cleans_provenance(conn, gold):
    """D42/FR-8.7: typed coercion, missing_information shrink, provenance drop."""
    record, _ = gold
    rec = record.model_copy(deep=True)
    rec.clinical.allergies = []
    rec.missing_information = ["clinical.allergies", "referral.expected_admit_date"]
    from referralrelay.schemas import ProvenanceField

    rec.provenance["clinical.functional_mobility"] = ProvenanceField(
        value=rec.clinical.functional_mobility, confidence=0.9,
        source_span="some span", page=1)
    pipeline.save_state(conn, "t_manual", status=pipeline.STATUS_QA_FAILED, record=rec)
    pipeline.apply_manual_fields(
        conn, "t_manual",
        {"clinical.allergies": "Penicillin, Codeine",
         "referral.expected_admit_date": "2026-12-01",
         "clinical.functional_mobility": "4"},
    )
    r = pipeline.load_state(conn, "t_manual")["record"]
    assert r["clinical"]["allergies"] == ["Penicillin", "Codeine"]
    assert r["referral"]["expected_admit_date"] == "2026-12-01"
    assert r["clinical"]["functional_mobility"] == 4
    assert r["missing_information"] == []
    # D42: edited paths lose their provenance entry
    assert "clinical.functional_mobility" not in r["provenance"]


def test_apply_manual_fields_rejects_bad_paths_and_values(conn, gold):
    record, _ = gold
    pipeline.save_state(conn, "t_bad", status=pipeline.STATUS_REVIEW, record=record)
    with pytest.raises(ValueError):
        pipeline.apply_manual_fields(conn, "t_bad", {"no.such.path": "x"})
    with pytest.raises(ValueError):
        pipeline.apply_manual_fields(
            conn, "t_bad", {"referral.expected_admit_date": "not-a-date"})
    with pytest.raises(ValueError):
        pipeline.apply_manual_fields(conn, "t_bad", {"clinical.functional_mobility": "high"})


def test_apply_manual_fields_requires_record(conn):
    pipeline.save_state(conn, "t_norec", status=pipeline.STATUS_REVIEW)
    with pytest.raises(ValueError):
        pipeline.apply_manual_fields(conn, "t_norec", {"patient.name": "x"})


def test_redraft_referral_revalidates_and_redrafts(conn, gold):
    """FR-8.7: manual fields -> validate -> retrieve -> draft -> QA."""
    record, _ = gold
    rec = record.model_copy(deep=True)
    rec.clinical.allergies = []
    rec.missing_information = ["clinical.allergies"]
    ingested = IngestedDoc(
        doc_id="t_redraft", source_type="pdf", sha256="y" * 64,
        text="Patient: Test Person. Referring provider: Dr. A. Date: 2026-10-23.",
    )
    pipeline.save_state(
        conn, "t_redraft", status=pipeline.STATUS_QA_FAILED, source_type="pdf",
        sha256="y" * 64, ingested=ingested, record=rec,
    )
    status = pipeline.redraft_referral(
        conn, "t_redraft",
        fields={"clinical.allergies": "none"},
        draft_fn=fake_draft("pass"), search_fn=fake_search,
    )
    assert status == pipeline.STATUS_REVIEW
    row = pipeline.load_state(conn, "t_redraft")
    assert row["record"]["clinical"]["allergies"] == ["none"]
    assert "clinical.allergies" not in row["record"]["missing_information"]
    assert row["letter"] is not None
    assert row["qa_report"]["status"] == "pass"
    assert row["issues"] == []  # V-5 satisfied after the manual input
