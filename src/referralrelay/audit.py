"""SQLite audit storage (FR-2.4, FR-11.7).

Two tables:
- ``audit_redactions``: one row per redacted PHI span (FR-2.4).
- ``audit``: one row per model call, tool call, and human decision
  (FR-11.7).

Append-only is enforced by application discipline only (spec F-10);
no triggers.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from referralrelay.schemas import RedactedDoc, RedactionSpan

AUDIT_RED_COLUMNS = ("doc_id", "phi_type", "start", "end", "token", "rule_id")
AUDIT_COLUMNS = (
    "ts",
    "run_id",
    "stage",
    "agent",
    "model_id",
    "prompt_version",
    "input_sha256",
    "output_sha256",
    "token_count",
    "latency_ms",
    "decision",
)

_AUDIT_INSERT = (
    "INSERT INTO audit (ts, run_id, stage, agent, model_id, prompt_version, "
    "input_sha256, output_sha256, token_count, latency_ms, decision) "
    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_redactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    doc_id TEXT NOT NULL,
    phi_type TEXT NOT NULL,
    start INTEGER NOT NULL,
    end INTEGER NOT NULL,
    token TEXT NOT NULL,
    rule_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    run_id TEXT NOT NULL,
    stage TEXT NOT NULL,
    agent TEXT,
    model_id TEXT,
    prompt_version TEXT,
    input_sha256 TEXT,
    output_sha256 TEXT,
    token_count INTEGER,
    latency_ms INTEGER,
    decision TEXT
);
"""


def ensure_audit_schema(conn: sqlite3.Connection) -> None:
    """Create the audit tables on an already-open connection if missing."""
    conn.executescript(_SCHEMA)
    conn.commit()


def init_db(db_path: Path | str) -> sqlite3.Connection:
    """Open (and initialize) the SQLite database at `db_path`."""
    conn = sqlite3.connect(db_path)
    ensure_audit_schema(conn)
    return conn


def record_redactions(conn: sqlite3.Connection, doc: RedactedDoc) -> int:
    """Write one audit_redactions row per span (FR-2.4).

    If the doc was blocked by the residual rescan (FR-2.5), also records a
    ``decision`` note with reason ``residual_phi``.
    """
    conn.executemany(
        "INSERT INTO audit_redactions (doc_id, phi_type, start, end, token, rule_id)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [
            (doc.doc_id, span.phi_type, span.start, span.end, span.token, span.rule_id)
            for span in doc.spans
        ],
    )
    if doc.blocked:
        log_event(conn, doc.doc_id, "redact", decision="blocked:residual_phi")
    conn.commit()
    return len(doc.spans)


def record_span(conn: sqlite3.Connection, span: RedactionSpan, doc_id: str) -> None:
    """Write a single audit_redactions row (used when spans are produced
    outside of a RedactedDoc)."""
    conn.execute(
        "INSERT INTO audit_redactions (doc_id, phi_type, start, end, token, rule_id)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (doc_id, span.phi_type, span.start, span.end, span.token, span.rule_id),
    )
    conn.commit()


def log_event(
    conn: sqlite3.Connection,
    run_id: str,
    stage: str,
    *,
    agent: str | None = None,
    model_id: str | None = None,
    prompt_version: str | None = None,
    input_sha256: str | None = None,
    output_sha256: str | None = None,
    token_count: int | None = None,
    latency_ms: int | None = None,
    decision: str | None = None,
) -> None:
    """Write one audit row (FR-11.7). `decision` may carry structured notes,
    JSON-encoded when it is not a plain string."""
    if decision is not None and not isinstance(decision, str):
        decision = json.dumps(decision)
    conn.execute(
        _AUDIT_INSERT,
        (
            datetime.now(UTC).isoformat(),
            run_id,
            stage,
            agent,
            model_id,
            prompt_version,
            input_sha256,
            output_sha256,
            token_count,
            latency_ms,
            decision,
        ),
    )
    conn.commit()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
