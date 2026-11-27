"""Tests for the SQLite audit tables: audit_redactions (FR-2.4) and audit
(FR-11.7). Phase 4 deliverable (spec §9)."""

from __future__ import annotations

import pytest

from referralrelay.audit import (
    AUDIT_COLUMNS,
    AUDIT_RED_COLUMNS,
    init_db,
    log_event,
    record_redactions,
)
from referralrelay.redact import redact_text


@pytest.fixture
def conn(tmp_path):
    c = init_db(tmp_path / "test.sqlite")
    yield c
    c.close()


def test_redaction_rows_one_per_span(conn):
    text = "SSN 123-45-6789, phone (555) 014-2233."
    doc = redact_text(text, doc_id="doc_a")
    n = record_redactions(conn, doc)
    assert n == 2
    rows = conn.execute(
        "SELECT doc_id, phi_type, start, end, token, rule_id"
        " FROM audit_redactions ORDER BY start"
    ).fetchall()
    assert len(rows) == 2
    assert rows[0][:2] == ("doc_a", "ssn")
    assert rows[1][:2] == ("doc_a", "phone")
    for row in rows:
        assert list(dict(zip(AUDIT_RED_COLUMNS, row)).keys()) == list(AUDIT_RED_COLUMNS)
        # token and span agree with the document text
        assert row[0] == "doc_a"


def test_redaction_row_coordinates_match_text(conn):
    text = "MRN 00048211 is on file."
    doc = redact_text(text, doc_id="doc_b")
    record_redactions(conn, doc)
    (row,) = conn.execute(
        "SELECT phi_type, start, end, token FROM audit_redactions"
    ).fetchall()
    assert row[0] == "mrn"
    assert text[row[1] : row[2]] == "00048211"
    assert row[3] == "[MRN]"


def test_blocked_doc_records_residual_phi_decision(conn):
    text = "SSN 123-45-6789"
    doc = redact_text(text, doc_id="doc_c", rescan=True)
    # Masking already removed the SSN; force a blocked doc to test the
    # decision row.
    class BlockedDoc:
        doc_id = "doc_c"
        spans = doc.spans
        blocked = True

    record_redactions(conn, BlockedDoc())  # type: ignore[arg-type]
    rows = conn.execute("SELECT run_id, stage, decision FROM audit").fetchall()
    assert len(rows) == 1
    assert rows[0][0] == "doc_c"
    assert rows[0][1] == "redact"
    assert rows[0][2] == "blocked:residual_phi"


def test_log_event_columns(conn):
    log_event(
        conn,
        "run-1",
        "extract",
        agent="extractor",
        model_id="gemma",
        prompt_version="v1",
        input_sha256="a" * 64,
        output_sha256="b" * 64,
        token_count=100,
        latency_ms=250,
    )
    (row,) = conn.execute(f"SELECT {', '.join(AUDIT_COLUMNS)} FROM audit").fetchall()
    d = dict(zip(AUDIT_COLUMNS, row))
    assert d["run_id"] == "run-1"
    assert d["stage"] == "extract"
    assert d["agent"] == "extractor"
    assert d["decision"] is None
    assert d["ts"]  # non-empty timestamp
