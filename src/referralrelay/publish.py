"""Publish on approval (FR-11.1/FR-11.2, Phase-8 scope).

Phase 8 implements the status + letter PDF half of publish. The FHIR R4
bundle (FR-11.3-11.6) is Phase 9; until then published refs carry the
record and letter.pdf only.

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
from referralrelay.letter import render_letter_pdf
from referralrelay.llm import ROOT, load_config
from referralrelay.schemas import DraftLetter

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
    published_at = datetime.now(UTC).isoformat()
    published_dir = Path(published_dir) if published_dir else ROOT / load_config()["paths"]["published"]
    out_dir = published_dir / doc_id
    out_dir.mkdir(parents=True, exist_ok=True)
    letter_pdf = render_letter_pdf(letter, out_dir / "letter.pdf")

    conn.execute(
        "INSERT INTO records (doc_id, status, published_at, record_json) VALUES (?, ?, ?, ?)",
        (doc_id, "published", published_at, json.dumps(state["record"])),
    )
    pipeline.save_state(conn, doc_id, status=pipeline.STATUS_PUBLISHED)
    audit.log_event(conn, doc_id, "publish", decision={"letter_pdf": str(letter_pdf)})
    return letter_pdf
