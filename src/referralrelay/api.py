"""FastAPI REST API (FR-8).

- `POST /referrals`          — upload a PDF or FHIR JSON; starts the
  pipeline in a background thread; 202 {doc_id, status: "processing"}.
- `GET /referrals/{doc_id}`  — full stored state (FR-8.2).
- `GET /queue`               — review/qa_failed referrals, oldest first (FR-8.3).
- `POST /referrals/{doc_id}/decision` — approve/reject (FR-8.4): approve is
  allowed only when the letter is ready and no error issues remain; both
  decisions write an audit row; approve triggers publish.

The pipeline runs on a daemon thread (CPU inference takes minutes; the
client polls via FR-8.2). Each thread opens its own SQLite connection.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from pydantic import BaseModel

from referralrelay import audit, letter, pipeline, publish
from referralrelay.llm import ROOT, load_config

PDF_MAGIC = b"%PDF"


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------


class UploadResponse(BaseModel):
    doc_id: str
    status: str


class ReferralDetail(BaseModel):
    doc_id: str
    status: str
    created_at: str | None = None
    updated_at: str | None = None
    source_type: str | None = None
    sha256: str | None = None
    stage: str | None = None  # D43/FR-8.2: current pipeline step while processing
    ingested: dict | None = None
    record: dict | None = None
    issues: list[dict] | None = None
    letter: dict | None = None
    qa_report: dict | None = None
    error: str | None = None


class QueueItem(BaseModel):
    doc_id: str
    status: str
    created_at: str | None = None
    letter_ready: bool


class DecisionRequest(BaseModel):
    decision: str  # "approve" | "reject"
    reviewer_note: str | None = None


class FieldsRequest(BaseModel):
    fields: dict[str, str]  # FR-8.7: field path -> human-supplied value


class DecisionResponse(BaseModel):
    doc_id: str
    status: str


# ---------------------------------------------------------------------------
# App factory
# ---------------------------------------------------------------------------


def create_app(
    db_path: Path | None = None,
    published_dir: Path | None = None,
    uploads_dir: Path | None = None,
    run_pipeline_fn=None,
    draft_fn=None,
    search_fn=None,
) -> FastAPI:
    paths = load_config()["paths"]
    db_path = db_path or ROOT / paths["db"]
    published_dir = published_dir or ROOT / paths["published"]
    uploads_dir = uploads_dir or ROOT / paths.get("uploads", "data/uploads")
    run_pipeline_fn = run_pipeline_fn or pipeline.run_pipeline
    app = FastAPI(title="ReferralRelay", version="0.1.0")

    def conn() -> sqlite3.Connection:
        c = audit.init_db(db_path)
        pipeline.init_pipeline_tables(c)
        publish.init_publish_tables(c)
        return c

    def _run_background(source_path: Path, doc_id: str) -> None:
        c = conn()
        try:
            run_pipeline_fn(source_path, doc_id=doc_id, conn=c, run_id=doc_id)
        finally:
            c.close()

    def _stored_upload(doc_id: str) -> Path | None:
        for suffix in (".pdf", ".json"):
            candidate = uploads_dir / f"{doc_id}{suffix}"
            if candidate.exists():
                return candidate
        return None

    @app.post("/referrals", response_model=UploadResponse, status_code=202)
    async def post_referrals(file: UploadFile = File(...)) -> UploadResponse:  # noqa: B008
        content = await file.read()
        filename = file.filename or "upload"
        suffix = ".pdf" if (filename.lower().endswith(".pdf") or content[:4] == PDF_MAGIC) else ".json"
        doc_id = Path(filename).stem or "referral"
        c = conn()
        try:
            if pipeline.load_state(c, doc_id) is not None:
                raise HTTPException(409, f"doc_id already exists: {doc_id}")
        finally:
            c.close()
        fd, tmp_name = tempfile.mkstemp(suffix=suffix, prefix=f"{doc_id}_")
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        # D41/FR-8.1: keep the original so FR-8.6 can reprocess without re-upload
        uploads_dir.mkdir(parents=True, exist_ok=True)
        (uploads_dir / f"{doc_id}{suffix}").write_bytes(content)
        threading.Thread(
            target=_run_background, args=(Path(tmp_name), doc_id), daemon=True
        ).start()
        return UploadResponse(doc_id=doc_id, status=pipeline.STATUS_PROCESSING)

    @app.get("/referrals/{doc_id}", response_model=ReferralDetail)
    def get_referral(doc_id: str) -> ReferralDetail:
        c = conn()
        try:
            state = pipeline.load_state(c, doc_id)
            if state is None:
                raise HTTPException(404, f"unknown doc_id: {doc_id}")
            detail = ReferralDetail(**state)
            # FR-6.8/FR-10.5: the letter dict gains a clean body (PHI
            # restored, citation brackets stripped) for the UI letter area.
            # The stored body_markdown with its inline citations is left as
            # the traceability source; claims and sources stay the
            # traceability view.
            if detail.letter is not None:
                detail.letter["body_clean"] = letter.clean_letter_body(
                    detail.letter["body_markdown"],
                    (detail.ingested or {}).get("text") or "",
                    publish.load_redaction_spans(c, doc_id),
                )
        finally:
            c.close()
        return detail

    @app.get("/queue", response_model=list[QueueItem])
    def get_queue() -> list[QueueItem]:
        c = conn()
        try:
            rows = pipeline.list_queue(c)
        finally:
            c.close()
        return [
            QueueItem(
                doc_id=r["doc_id"],
                status=r["status"],
                created_at=r["created_at"],
                letter_ready=(r.get("qa_report") or {}).get("status") == "pass",
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # FR-8.5: delete a referral
    # ------------------------------------------------------------------

    @app.delete("/referrals/{doc_id}", response_model=DecisionResponse)
    def delete_referral(doc_id: str) -> DecisionResponse:
        c = conn()
        try:
            state = pipeline.load_state(c, doc_id)
            if state is None:
                raise HTTPException(404, f"unknown doc_id: {doc_id}")
            if state["status"] == pipeline.STATUS_PROCESSING:
                raise HTTPException(409, "referral is still processing")
            audit.log_event(c, doc_id, "delete")
            c.execute("DELETE FROM referrals WHERE doc_id = ?", (doc_id,))
            c.execute("DELETE FROM records WHERE doc_id = ?", (doc_id,))
            c.commit()
        finally:
            c.close()
        return DecisionResponse(doc_id=doc_id, status="deleted")

    # ------------------------------------------------------------------
    # FR-8.6: reprocess from the stored original file (no re-upload)
    # ------------------------------------------------------------------

    @app.post("/referrals/{doc_id}/reprocess", response_model=UploadResponse,
              status_code=202)
    def post_reprocess(doc_id: str) -> UploadResponse:
        source = _stored_upload(doc_id)
        c = conn()
        try:
            state = pipeline.load_state(c, doc_id)
            if state is None:
                raise HTTPException(404, f"unknown doc_id: {doc_id}")
            if state["status"] == pipeline.STATUS_PROCESSING:
                raise HTTPException(409, "referral is still processing")
            if source is None:
                # Pre-Phase-11 referral: no stored original to re-run
                raise HTTPException(409, "no stored original file for this referral")
            pipeline.reset_for_reprocess(c, doc_id)
        finally:
            c.close()
        threading.Thread(
            target=_run_background, args=(source, doc_id), daemon=True
        ).start()
        return UploadResponse(doc_id=doc_id, status=pipeline.STATUS_PROCESSING)

    # ------------------------------------------------------------------
    # FR-8.7: manual field values -> validate -> draft -> QA (D42)
    # ------------------------------------------------------------------

    @app.post("/referrals/{doc_id}/fields", response_model=UploadResponse,
              status_code=202)
    def post_fields(doc_id: str, body: FieldsRequest) -> UploadResponse:
        c = conn()
        try:
            state = pipeline.load_state(c, doc_id)
            if state is None:
                raise HTTPException(404, f"unknown doc_id: {doc_id}")
            if state["status"] not in pipeline.QUEUE_STATUSES:
                raise HTTPException(
                    409, f"referral is not awaiting a decision (status={state['status']})")
            if state["record"] is None:
                raise HTTPException(409, "no intake record stored for this referral")
            try:  # synchronous: bad paths/values are 422, not a failed run
                pipeline.apply_manual_fields(c, doc_id, body.fields)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
            audit.log_event(c, doc_id, "manual_fields", decision={"fields": body.fields})
        finally:
            c.close()

        def _redraft() -> None:
            c2 = conn()
            try:
                pipeline.redraft_referral(c2, doc_id,
                                          draft_fn=draft_fn, search_fn=search_fn)
            finally:
                c2.close()

        threading.Thread(target=_redraft, daemon=True).start()
        return UploadResponse(doc_id=doc_id, status=pipeline.STATUS_PROCESSING)

    @app.post("/referrals/{doc_id}/decision", response_model=DecisionResponse)
    def post_decision(doc_id: str, body: DecisionRequest) -> DecisionResponse:
        if body.decision not in ("approve", "reject"):
            raise HTTPException(422, "decision must be 'approve' or 'reject'")
        if body.decision == "reject" and not (body.reviewer_note or "").strip():
            raise HTTPException(422, "reject requires a reviewer_note")
        c = conn()
        try:
            state = pipeline.load_state(c, doc_id)
            if state is None:
                raise HTTPException(404, f"unknown doc_id: {doc_id}")
            if state["status"] not in pipeline.QUEUE_STATUSES:
                raise HTTPException(
                    409, f"referral is not awaiting a decision (status={state['status']})"
                )
            if body.decision == "approve":
                ok, reason = publish.can_publish(state)
                if not ok:
                    raise HTTPException(409, f"cannot approve: {reason}")
                status = pipeline.STATUS_PUBLISHED
            else:
                status = pipeline.STATUS_REJECTED
            audit.log_event(
                c, doc_id, "decision",
                decision={"decision": body.decision, "reviewer_note": body.reviewer_note},
            )
            pipeline.save_state(c, doc_id, status=status)
            if body.decision == "approve":
                publish.publish(c, doc_id, published_dir=published_dir)
        finally:
            c.close()
        return DecisionResponse(doc_id=doc_id, status=status)

    return app


def app_for_config() -> FastAPI:
    return create_app()


if __name__ == "__main__":
    import uvicorn

    cfg = load_config()
    uvicorn.run(app_for_config(), host=cfg.get("api", {}).get("host", "127.0.0.1"),
                port=cfg.get("api", {}).get("port", 8000))
