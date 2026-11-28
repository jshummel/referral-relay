"""REST API tests (FR-8, §8.4 check 4).

Unit tests use a fake pipeline runner (no model servers). One real
end-to-end test uploads a fixture PDF through the full pipeline and is
skipif-gated on the chat/embedding servers (each run costs minutes on CPU).
"""

from __future__ import annotations

import json
import socket
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from referralrelay import api as api_mod
from referralrelay import pipeline
from referralrelay.schemas import DraftLetter, QAReport

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "data" / "generated"
REF_001_PDF = GENERATED / "referrals" / "ref_001.pdf"
REF_002_PDF = GENERATED / "referrals" / "ref_002.pdf"  # admit 2026-12-05 (future: happy path)
FHIR_BUNDLE = GENERATED / "fhir" / "fhir_001.json"


def _servers_up(ports=(8080, 8081)) -> bool:
    for port in ports:
        with socket.socket() as s:
            s.settimeout(1)
            try:
                s.connect(("127.0.0.1", port))
            except OSError:
                return False
    return True


def ready_letter() -> DraftLetter:
    body = "\n\n".join(f"## {s}\nText." for s in ("Request", "Clinical Summary",
                                                  "Medical Necessity Criteria",
                                                  "Requested Setting", "Closing"))
    return DraftLetter(body_markdown=body, claims=[], template_id="snf",
                       attempt=1, prompt_version="draft_v1", model_id="fake")


def make_fake_runner(qa_status: str = "pass", issues=None):
    """Fake run_pipeline: records a ready-state referral for any upload."""
    record = json.loads(
        (GENERATED / "referrals" / "ref_001_intake.json").read_text(encoding="utf-8"))
    status = pipeline.STATUS_REVIEW if qa_status == "pass" else pipeline.STATUS_QA_FAILED

    def fake_runner(source_path, *, doc_id, conn, run_id=None, **kw):
        pipeline.save_state(
            conn, doc_id, status=status, source_type="pdf", sha256="z" * 64,
            record=record, issues=issues or [],
            letter=ready_letter() if qa_status == "pass" else None,
            qa_report=QAReport(status=qa_status, failures=[]),
        )
        return status

    return fake_runner


@pytest.fixture
def client(tmp_path):
    from referralrelay import audit

    db = tmp_path / "rr.sqlite"
    audit.init_db(db)
    app = api_mod.create_app(
        db_path=db,
        published_dir=tmp_path / "published",
        run_pipeline_fn=make_fake_runner(),
    )
    with TestClient(app) as c:
        yield c


@pytest.fixture
def client_db(tmp_path):
    return tmp_path / "rr.sqlite"


def upload(client, path: Path, filename: str | None = None) -> dict:
    with open(path, "rb") as f:
        r = client.post("/referrals", files={"file": (filename or path.name, f)})
    return {"status": r.status_code, "body": r.json()}


# ---------------------------------------------------------------------------
# FR-8.1 / 8.2
# ---------------------------------------------------------------------------


def test_upload_pdf_returns_202_and_processing(client):
    out = upload(client, REF_001_PDF)
    assert out["status"] == 202
    assert out["body"]["doc_id"] == "ref_001"
    assert out["body"]["status"] == "processing"
    detail = client.get("/referrals/ref_001")
    assert detail.status_code == 200
    body = detail.json()
    # fake runner completes almost instantly; poll briefly for the state
    for _ in range(50):
        if body["status"] != "processing":
            break
        time.sleep(0.1)
        body = client.get("/referrals/ref_001").json()
    assert body["status"] == "review"
    assert body["record"]["patient"]["name"]
    assert body["qa_report"]["status"] == "pass"
    assert body["letter"]["template_id"] == "snf"


def test_upload_fhir_json_accepted(client):
    out = upload(client, FHIR_BUNDLE)
    assert out["status"] == 202
    assert out["body"]["doc_id"] == "fhir_001"


def test_upload_duplicate_doc_id_conflicts(client):
    assert upload(client, REF_001_PDF)["status"] == 202
    wait_status(client, "ref_001")  # let the first run land before re-checking
    assert upload(client, REF_001_PDF)["status"] == 409


def test_get_unknown_referral_404(client):
    assert client.get("/referrals/ghost").status_code == 404


def test_detail_letter_gains_body_clean(client, client_db):
    """FR-6.8/FR-10.5: the detail letter dict carries a clean body (PHI
    restored, citation brackets stripped); body_markdown keeps its tags."""
    from referralrelay import audit
    from referralrelay.schemas import IngestedDoc, RedactionSpan

    text = "Patient: Mary Example\n"
    conn = audit.init_db(client_db)
    pipeline.init_pipeline_tables(conn)
    pipeline.save_state(
        conn, "ref_001", status=pipeline.STATUS_REVIEW, source_type="pdf",
        sha256="w" * 64,
        ingested=IngestedDoc(doc_id="ref_001", source_type="pdf",
                             sha256="w" * 64, text=text),
        record=json.loads(
            (GENERATED / "referrals" / "ref_001_intake.json").read_text(encoding="utf-8")),
        letter=DraftLetter(
            body_markdown=(
                "## Request\n\n[PATIENT_NAME] needs SNF admission "
                "[referral.requested_setting] per [kb:snf_policy_v1#criteria-1].\n\n"
                "## Clinical Summary\n\n.\n\n## Medical Necessity Criteria\n\n.\n\n"
                "## Requested Setting\n\n.\n\n## Closing\n\n."),
            claims=[], template_id="snf", attempt=1,
            prompt_version="draft_v1", model_id="fake"),
        qa_report=QAReport(status="pass", failures=[]),
    )
    audit.record_span(
        conn, RedactionSpan(start=9, end=21, phi_type="name",
                            token="[PATIENT_NAME]", rule_id="name-label-1"),
        doc_id="ref_001")
    conn.close()

    r = client.get("/referrals/ref_001")
    assert r.status_code == 200
    letter = r.json()["letter"]
    assert "[PATIENT_NAME]" in letter["body_markdown"]
    assert "[kb:snf_policy_v1#criteria-1]" in letter["body_markdown"]
    assert "Mary Example" in letter["body_clean"]
    assert "[PATIENT_NAME]" not in letter["body_clean"]
    assert "[referral.requested_setting]" not in letter["body_clean"]
    assert "[kb:snf_policy_v1#criteria-1]" not in letter["body_clean"]


# ---------------------------------------------------------------------------
# FR-8.3
# ---------------------------------------------------------------------------


def test_queue_lists_review_and_qa_failed_oldest_first(tmp_path):
    from referralrelay import audit

    db = tmp_path / "q.sqlite"
    c = audit.init_db(db)
    pipeline.init_pipeline_tables(c)
    pipeline.save_state(c, "new_review", status="review", created_at="2026-01-03T00:00:00+00:00")
    pipeline.save_state(c, "old_qa", status="qa_failed", created_at="2026-01-01T00:00:00+00:00")
    pipeline.save_state(c, "done", status="published", created_at="2026-01-02T00:00:00+00:00")
    pipeline.save_state(c, "busy", status="processing", created_at="2026-01-01T01:00:00+00:00")
    c.close()
    app = api_mod.create_app(db_path=db, published_dir=tmp_path / "p",
                             run_pipeline_fn=make_fake_runner())
    with TestClient(app) as tc:
        q = tc.get("/queue").json()
    assert [item["doc_id"] for item in q] == ["old_qa", "new_review"]


# ---------------------------------------------------------------------------
# FR-8.4
# ---------------------------------------------------------------------------


def wait_status(client, doc_id, terminal=("review", "qa_failed"), timeout=10):
    """Poll until the doc reaches a terminal status (404 = row not yet visible)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/referrals/{doc_id}")
        if r.status_code == 200:
            s = r.json()["status"]
            if s in terminal:
                return s
        time.sleep(0.1)
    raise AssertionError(f"{doc_id} never left processing")


def test_approve_publishes_and_audits(client, tmp_path):
    upload(client, REF_001_PDF)
    wait_status(client, "ref_001")
    r = client.post("/referrals/ref_001/decision",
                    json={"decision": "approve", "reviewer_note": "looks good"})
    assert r.status_code == 200
    assert r.json()["status"] == "published"
    assert client.get("/referrals/ref_001").json()["status"] == "published"
    # FR-11.1/11.2 artifacts
    assert (tmp_path / "published" / "ref_001" / "letter.pdf").exists()
    from referralrelay import audit

    c = audit.init_db(tmp_path / "rr.sqlite")
    rows = c.execute(
        "SELECT stage, decision FROM audit WHERE run_id = 'ref_001' "
        "AND stage IN ('decision', 'publish')").fetchall()
    c.close()
    assert {r[0] for r in rows} == {"decision", "publish"}


def test_reject_requires_note(client):
    upload(client, REF_001_PDF)
    wait_status(client, "ref_001")
    r = client.post("/referrals/ref_001/decision", json={"decision": "reject"})
    assert r.status_code == 422
    r = client.post("/referrals/ref_001/decision",
                    json={"decision": "reject", "reviewer_note": "bad data"})
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"


def test_approve_qa_failed_letter_409(tmp_path):
    from referralrelay import audit

    db = tmp_path / "rr.sqlite"
    audit.init_db(db)
    app = api_mod.create_app(db_path=db, published_dir=tmp_path / "p",
                             run_pipeline_fn=make_fake_runner(qa_status="qa_failed"))
    with TestClient(app) as c:
        upload(c, REF_001_PDF)
        wait_status(c, "ref_001")
        assert c.get("/referrals/ref_001").json()["status"] == "qa_failed"
        r = c.post("/referrals/ref_001/decision", json={"decision": "approve"})
        assert r.status_code == 409
        assert "ready" in r.json()["detail"]


def test_approve_with_error_issues_409(tmp_path):
    from referralrelay import audit
    from referralrelay.schemas import Issue

    db = tmp_path / "rr.sqlite"
    audit.init_db(db)
    app = api_mod.create_app(
        db_path=db, published_dir=tmp_path / "p",
        run_pipeline_fn=make_fake_runner(
            issues=[Issue(code="V-2", severity="error", detail="bad icd10")]),
    )
    with TestClient(app) as c:
        upload(c, REF_001_PDF)
        wait_status(c, "ref_001")
        r = c.post("/referrals/ref_001/decision", json={"decision": "approve"})
        assert r.status_code == 409
        assert "error issues" in r.json()["detail"]


def test_decision_on_non_queued_referral_409(tmp_path):
    from referralrelay import audit

    db = tmp_path / "rr.sqlite"
    c = audit.init_db(db)
    pipeline.init_pipeline_tables(c)
    pipeline.save_state(c, "busy", status="processing")
    c.close()
    app = api_mod.create_app(db_path=db, published_dir=tmp_path / "p",
                             run_pipeline_fn=make_fake_runner())
    with TestClient(app) as tc:
        r = tc.post("/referrals/busy/decision", json={"decision": "reject",
                                                     "reviewer_note": "x"})
        assert r.status_code == 409


# ---------------------------------------------------------------------------
# §8.4 check 4: real end-to-end through REST (needs both model servers)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not _servers_up(), reason="model servers :8080/:8081 down")
def test_real_end_to_end_via_rest(tmp_path):
    from referralrelay import audit

    db = tmp_path / "real.sqlite"
    audit.init_db(db)
    app = api_mod.create_app(db_path=db, published_dir=tmp_path / "published")
    with TestClient(app) as c:
        # ref_002's expected admit date (2026-12-05) is in the future, so the
        # run takes the full happy path (extract -> validate -> draft -> QA).
        out = upload(c, REF_002_PDF)
        assert out["status"] == 202  # FR-8.1
        doc_id = out["body"]["doc_id"]
        deadline = time.time() + 15 * 60
        detail = None
        while time.time() < deadline:
            r = c.get(f"/referrals/{doc_id}")
            assert r.status_code == 200  # FR-8.2
            detail = r.json()
            if detail["status"] != "processing":
                break
            time.sleep(10)
        assert detail["status"] in ("review", "qa_failed")
        # FR-8.4: decision endpoint responds with an expected code either way
        r = c.post(f"/referrals/{doc_id}/decision",
                   json={"decision": "approve", "reviewer_note": "e2e"})
        if detail["letter"] is not None and detail["qa_report"]["status"] == "pass":
            assert r.status_code == 200
            assert (tmp_path / "published" / doc_id / "letter.pdf").exists()
        else:
            assert r.status_code == 409
