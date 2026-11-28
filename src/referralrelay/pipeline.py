"""Per-referral pipeline orchestration and state storage (FR-8 backend).

Runs one referral through ingest -> redact -> extract -> validate ->
retrieval -> draft(+QA) and persists the result in the SQLite `referrals`
table. Each stage logs an audit row (FR-11.7); a failure halts only the
affected referral (NFR-4) and is recorded with status `failed`.

Status lifecycle (referral):
    processing -> review | qa_failed | failed
    review/qa_failed -> published | rejected   (via the decision endpoint)

Letter status: `ready` (QA pass) | `qa_failed`. FR-8.4: approve is allowed
only when the letter is `ready` and no error-severity issues remain.
"""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from referralrelay import audit, kb
from referralrelay import ingest as ingest_mod
from referralrelay import letter as letter_mod
from referralrelay.extract import extract
from referralrelay.llm import load_config
from referralrelay.redact import redact_text
from referralrelay.schemas import IngestedDoc, IngestRoute, IntakeRecord, QAReport
from referralrelay.validate import validate

# D16: the letter's own "Date: YYYY-MM-DD" line is the validation reference date.
# Mirrors LETTER_DATE_RE in tests/conftest.py.
LETTER_DATE_RE = re.compile(r"Date:\s*(\d{4}-\d{2}-\d{2})")


def resolve_referral_date(text: str, explicit: date | None) -> date:
    """Explicit caller date wins; else the letter's "Date:" line; else today."""
    if explicit is not None:
        return explicit
    match = LETTER_DATE_RE.search(text)
    if match:
        try:
            return date.fromisoformat(match.group(1))
        except ValueError:
            pass
    return date.today()

# Referral statuses
STATUS_PROCESSING = "processing"
STATUS_REVIEW = "review"
STATUS_QA_FAILED = "qa_failed"
STATUS_FAILED = "failed"
STATUS_PUBLISHED = "published"
STATUS_REJECTED = "rejected"

# Letter statuses (FR-6.6 / FR-8.4)
LETTER_READY = "ready"
LETTER_QA_FAILED = "qa_failed"

QUEUE_STATUSES = (STATUS_REVIEW, STATUS_QA_FAILED)

_REFERRALS_DDL = """
CREATE TABLE IF NOT EXISTS referrals (
    doc_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source_type TEXT,
    sha256 TEXT,
    ingested_json TEXT,
    record_json TEXT,
    issues_json TEXT,
    letter_json TEXT,
    qa_json TEXT,
    error TEXT
);
"""


def init_pipeline_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(_REFERRALS_DDL)
    conn.commit()


# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------

def _dump(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_dump(item) for item in value]
    if isinstance(value, dict):
        return {k: _dump(v) for k, v in value.items()}
    return value


def _json(value: Any) -> str | None:
    if value is None:
        return None
    return json.dumps(_dump(value))


def save_state(
    conn: sqlite3.Connection,
    doc_id: str,
    *,
    status: str | None = None,
    created_at: str | None = None,
    source_type: str | None = None,
    sha256: str | None = None,
    ingested: IngestedDoc | None = None,
    record: IntakeRecord | dict | None = None,
    issues: list | None = None,
    letter: Any | None = None,
    qa_report: QAReport | dict | None = None,
    error: str | None = None,
) -> None:
    """Upsert the stored state for one referral (partial updates allowed)."""
    now = datetime.now(UTC).isoformat()
    cur = conn.execute("SELECT status, created_at FROM referrals WHERE doc_id = ?", (doc_id,))
    row = cur.fetchone()
    if row is None:
        created_at = created_at or now
        conn.execute(
            "INSERT INTO referrals (doc_id, status, created_at, updated_at, source_type, "
            "sha256, ingested_json, record_json, issues_json, letter_json, qa_json, error) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                doc_id,
                status or STATUS_PROCESSING,
                created_at,
                now,
                source_type,
                sha256,
                _json(ingested),
                _json(record),
                _json(issues),
                _json(letter),
                _json(qa_report),
                error,
            ),
        )
    else:
        old_status, _ = row
        conn.execute(
            "UPDATE referrals SET status = ?, updated_at = ?, "
            "source_type = COALESCE(?, source_type), sha256 = COALESCE(?, sha256), "
            "ingested_json = COALESCE(?, ingested_json), record_json = COALESCE(?, record_json), "
            "issues_json = COALESCE(?, issues_json), letter_json = COALESCE(?, letter_json), "
            "qa_json = COALESCE(?, qa_json), error = COALESCE(?, error) "
            "WHERE doc_id = ?",
            (
                status or old_status,
                now,
                source_type,
                sha256,
                _json(ingested),
                _json(record),
                _json(issues),
                _json(letter),
                _json(qa_report),
                error,
                doc_id,
            ),
        )
    conn.commit()


def load_state(conn: sqlite3.Connection, doc_id: str) -> dict | None:
    """Return the stored state for one referral, JSON fields decoded."""
    cur = conn.execute(
        "SELECT doc_id, status, created_at, updated_at, source_type, sha256, "
        "ingested_json, record_json, issues_json, letter_json, qa_json, error "
        "FROM referrals WHERE doc_id = ?",
        (doc_id,),
    )
    row = cur.fetchone()
    if row is None:
        return None
    keys = ("doc_id", "status", "created_at", "updated_at", "source_type", "sha256",
            "ingested", "record", "issues", "letter", "qa_report", "error")
    out = dict(zip(keys, row))
    for key in ("ingested", "record", "issues", "letter", "qa_report"):
        if out[key] is not None:
            out[key] = json.loads(out[key])
    return out


def list_queue(conn: sqlite3.Connection) -> list[dict]:
    """FR-8.3: referrals in status review or qa_failed, oldest first."""
    rows = conn.execute(
        "SELECT doc_id FROM referrals WHERE status IN (?, ?) ORDER BY created_at ASC",
        QUEUE_STATUSES,
    ).fetchall()
    return [load_state(conn, r[0]) for r in rows]


def error_issues(issues: list[dict]) -> list[dict]:
    return [i for i in issues if i.get("severity") == "error"]


# ---------------------------------------------------------------------------
# Pipeline
# ---------------------------------------------------------------------------

def run_pipeline(
    source_path: Path | str,
    *,
    doc_id: str | None = None,
    conn: sqlite3.Connection,
    run_id: str | None = None,
    referral_date: date | None = None,
    extract_fn: Callable[..., Any] | None = None,
    draft_fn: Callable[..., Any] | None = None,
    search_fn: Callable[..., Any] | None = None,
) -> str:
    """Run the full pipeline for one referral and persist its state.

    Returns the final referral status. `extract_fn` / `draft_fn` / `search_fn`
    are injectable (tests pass fakes; defaults are the real model-backed
    functions with matching call shapes).
    """
    source_path = Path(source_path)
    doc_id = doc_id or source_path.stem
    run_id = run_id or doc_id
    extract_fn = extract_fn or extract
    draft_fn = draft_fn or letter_mod.draft_letter
    search_fn = search_fn or kb.search_policy
    config = load_config()

    def fail(reason: str, status: str = STATUS_FAILED) -> str:
        save_state(conn, doc_id, status=status, error=reason)
        audit.log_event(conn, run_id, "pipeline_error", decision=f"failed:{reason}")
        return status

    save_state(conn, doc_id, status=STATUS_PROCESSING)

    try:
        return _run_stages(
            source_path, doc_id=doc_id, run_id=run_id,
            referral_date=referral_date, extract_fn=extract_fn, draft_fn=draft_fn,
            search_fn=search_fn, config=config, conn=conn, fail=fail,
        )
    except Exception as exc:  # noqa: BLE001 - NFR-4: any stage failure halts only this referral
        return fail(str(exc))


def _run_stages(
    source_path: Path, *, doc_id: str, run_id: str, referral_date: date | None,
    extract_fn, draft_fn, search_fn, config: dict, conn: sqlite3.Connection, fail,
) -> str:
    # FR-1: ingest
    try:
        ingested = ingest_mod.ingest_file(source_path, doc_id=doc_id)
    except ingest_mod.IngestionError as exc:
        return fail(f"ingestion:{exc.reason}")
    audit.log_event(
        conn, run_id, "ingest", input_sha256=ingested.sha256,
        decision={"route": str(ingested.route), "source_type": ingested.source_type},
    )
    save_state(conn, doc_id, source_type=ingested.source_type, sha256=ingested.sha256,
               ingested=ingested)

    if ingested.route == IngestRoute.IMAGE_ONLY_UNSUPPORTED:
        # FR-1.3: route to review, no recognition attempted
        return fail("image_only_unsupported", status=STATUS_REVIEW)

    # D16: validate against the letter's own date, not "today" — synthetic
    # letters are dated in the past and date.today() would make every V-4
    # check fail once the clock passes the admit date.
    referral_date = resolve_referral_date(ingested.text, referral_date)

    # FR-2: redact (only redacted_text may reach a model)
    rescan = config.get("pipeline", {}).get("redaction_rescan", True)
    redacted = redact_text(ingested.text, doc_id=ingested.doc_id, rescan=rescan)
    audit.record_redactions(conn, redacted)
    if redacted.blocked:
        # FR-2.5: blocked, routed to review with reason residual_phi
        return fail("residual_phi", status=STATUS_REVIEW)

    # FR-3: extract
    result = extract_fn(ingested, redacted)
    record: IntakeRecord = result.record
    audit.log_event(
        conn, run_id, "extract", agent="extractor",
        model_id=result.model_id, prompt_version=result.prompt_version,
        token_count=result.input_tokens + result.output_tokens,
        latency_ms=int(result.latency_ms),
    )
    if result.injection_patterns:
        # Injection handling: flag raised, no effect on the record
        audit.log_event(conn, run_id, "extract",
                        decision={"injection_pattern_detected": result.injection_patterns})

    # FR-4: validate
    validated = validate(record, referral_date=referral_date)
    audit.log_event(conn, run_id, "validate",
                    decision={"route": str(validated.route),
                              "issues": [i.model_dump() for i in validated.issues]})
    save_state(
        conn, doc_id, record=record,
        issues=[i.model_dump() for i in validated.issues],
    )

    if any(i.severity == "error" for i in validated.issues):
        # FR-4: error severity blocks automatic advancement (no drafting)
        save_state(conn, doc_id, status=STATUS_REVIEW)
        return STATUS_REVIEW

    # FR-5: retrieval
    chunks = search_fn(kb.build_query(record), top_k=config.get("pipeline", {}).get("retrieval_top_k", 5))
    audit.log_event(conn, run_id, "retrieval",
                    decision={"chunks": [c.citation_key for c in chunks]})

    # FR-6: draft + QA (draft_letter logs its own per-attempt audit rows)
    result = draft_fn(
        record, chunks, ingested.text, validated.template_id or "generic",
        conn=conn, run_id=run_id, redacted_text=redacted.redacted_text,
    )
    letter = result.letter
    letter_status = LETTER_READY if result.status == "pass" else LETTER_QA_FAILED
    save_state(conn, doc_id, letter=letter, qa_report=result.final_report,
               status=STATUS_REVIEW if letter_status == LETTER_READY else STATUS_QA_FAILED)
    audit.log_event(conn, run_id, "draft_done",
                    decision={"letter_status": letter_status,
                              "attempts": len(result.attempts)})
    return STATUS_REVIEW if letter_status == LETTER_READY else STATUS_QA_FAILED
