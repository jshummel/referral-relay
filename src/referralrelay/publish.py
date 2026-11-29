"""Publish on approval (FR-11).

On approve: `records` row + status `published` (FR-11.1), `letter.pdf`
(FR-11.2), and a FHIR bundle at `bundle.json` (FR-11.3-11.6, built and
validated per D15/D33 before anything is written).

Preconditions (mirrors FR-8.4): the letter must be ready (QA pass) and no
error-severity issues may remain. Publish failures raise PublishError and
leave the referral in its current status.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from referralrelay import audit, pipeline
from referralrelay.fhir_bundle import build_bundle, validate_bundle
from referralrelay.letter import clean_letter_body, render_letter_pdf
from referralrelay.llm import ROOT, load_config
from referralrelay.schemas import DraftLetter, IntakeRecord, RedactionSpan

_RECORDS_DDL = """
CREATE TABLE IF NOT EXISTS records (
    doc_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    published_at TEXT NOT NULL,
    record_json TEXT NOT NULL
);
"""


class PublishError(Exception):
    """Raised when a referral does not meet the publish preconditions."""


def init_publish_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(_RECORDS_DDL)
    conn.commit()


def load_redaction_spans(conn: sqlite3.Connection, doc_id: str) -> list[RedactionSpan]:
    """Stored PHI spans for one doc (FR-2.4), in offset order."""
    rows = conn.execute(
        "SELECT phi_type, start, end, token, rule_id FROM audit_redactions "
        "WHERE doc_id = ? ORDER BY start ASC, end ASC",
        (doc_id,),
    ).fetchall()
    return [
        RedactionSpan(start=start, end=end, phi_type=phi_type,
                      token=token, rule_id=rule_id)
        for phi_type, start, end, token, rule_id in rows
    ]


def can_publish(state: dict) -> tuple[bool, str]:
    """FR-8.4 precondition: letter ready (QA pass) and no error issues."""
    letter = state.get("letter")
    qa = state.get("qa_report")
    if letter is None or qa is None:
        return False, "letter not ready (no draft)"
    if qa.get("status") != "pass":
        return False, "letter not ready (QA failed)"
    issues = pipeline.error_issues(state.get("issues") or [])
    if issues:
        return False, f"error issues remain: {[i['code'] for i in issues]}"
    return True, "ok"


def publish(
    conn: sqlite3.Connection,
    doc_id: str,
    *,
    published_dir: Path | str | None = None,
) -> Path:
    """Publish an approved referral: `records` row + letter.pdf (FR-11.1/11.2).

    Returns the letter PDF path. Raises PublishError when preconditions
    fail; the referral status is left unchanged.
    """
    init_publish_tables(conn)
    state = pipeline.load_state(conn, doc_id)
    if state is None:
        raise PublishError(f"unknown doc_id: {doc_id}")
    ok, reason = can_publish(state)
    if not ok:
        raise PublishError(f"{doc_id} not publishable: {reason}")

    letter = DraftLetter.model_validate(state["letter"])
    record = IntakeRecord.model_validate(state["record"])
    # FR-6.8: render the clean body (PHI restored from the stored original,
    # citation brackets stripped). The stored body_markdown is untouched.
    ingested_text = (state.get("ingested") or {}).get("text") or ""
    spans = load_redaction_spans(conn, doc_id)
    body_clean = clean_letter_body(letter.body_markdown, ingested_text, spans)

    # FR-11.3-11.4: build + validate the FHIR bundle before writing anything.
    # A validation failure aborts publish and leaves the record in review.
    bundle = build_bundle(record)
    bundle_errors = validate_bundle(bundle)
    if bundle_errors:
        raise PublishError(f"FHIR bundle failed validation: {bundle_errors[:3]}")

    published_at = datetime.now(UTC).isoformat()
    published_dir = Path(published_dir) if published_dir else ROOT / load_config()["paths"]["published"]
    out_dir = published_dir / doc_id
    out_dir.mkdir(parents=True, exist_ok=True)
    # Spec v1.6: professional PA-letter layout, framed from the intake record
    # (tokens restored from the stored spans; nothing invented).
    letter_pdf = render_letter_pdf(
        letter, out_dir / "letter.pdf", body=body_clean,
        record=record, ingested_text=ingested_text, spans=spans)
    (out_dir / "bundle.json").write_text(
        json.dumps(bundle, indent=2) + "\n", encoding="utf-8")  # FR-11.6

    conn.execute(
        "INSERT INTO records (doc_id, status, published_at, record_json) VALUES (?, ?, ?, ?)",
        (doc_id, "published", published_at, json.dumps(state["record"])),
    )
    pipeline.save_state(conn, doc_id, status=pipeline.STATUS_PUBLISHED)
    audit.log_event(conn, doc_id, "publish",
                    decision={"letter_pdf": str(letter_pdf), "bundle": "bundle.json",
                              "clean_render": {"spans_restored": len(spans),
                                                "body_cleaned": body_clean != letter.body_markdown}})
    return letter_pdf
