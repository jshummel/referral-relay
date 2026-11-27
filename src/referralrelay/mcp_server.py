"""MCP server over stdio (FR-9).

Two read-only tools built on the official `mcp` SDK (FastMCP):
- `search_policy(query, top_k)` — same dense retrieval as FR-5 (kb.search_policy)
- `get_intake_record(doc_id)` — published or ready records only

Every tool call writes an audit row with stage="mcp", the tool name, and
sha256 hashes of the input and output (FR-9.5). Neither tool can change
status, approve, or publish (FR-9.4) — they only read.

The SQLite path defaults to config `paths.db` and can be overridden with the
`REFERRALRELAY_DB` environment variable (used by the client test).
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import uuid
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from referralrelay import audit, kb, pipeline
from referralrelay.llm import ROOT, load_config
from referralrelay.schemas import IntakeRecord

mcp = FastMCP("referralrelay")


def db_path() -> Path:
    return Path(os.environ.get("REFERRALRELAY_DB", str(ROOT / load_config()["paths"]["db"])))


def _log_tool_call(tool: str, input_payload: dict, output_payload) -> None:
    """FR-9.5: one audit row per tool call with input and output hashes."""
    conn = sqlite3.connect(db_path())
    try:
        audit.ensure_audit_schema(conn)
        audit.log_event(
            conn,
            f"mcp:{uuid.uuid4().hex}",
            "mcp",
            agent=tool,
            input_sha256=hashlib.sha256(json.dumps(input_payload, sort_keys=True).encode()).hexdigest(),
            output_sha256=hashlib.sha256(
                json.dumps(_plain(output_payload), sort_keys=True).encode()
            ).hexdigest(),
            decision={"tool": tool},
        )
    finally:
        conn.close()


def _plain(value):
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return value


def _require_readable(state: dict) -> dict:
    """FR-9.3: only published or ready records are readable."""
    if state.get("status") == pipeline.STATUS_PUBLISHED:
        return state
    letter, qa = state.get("letter"), state.get("qa_report")
    if letter is not None and (qa or {}).get("status") == "pass":
        return state
    raise ValueError(f"doc {state['doc_id']} is not published or ready (status={state['status']})")


@mcp.tool()
def search_policy(query: str, top_k: int = 5) -> list[dict]:
    """Search the synthetic policy KB (FR-9.2). Returns top-k chunks with
    doc_id, section, text, score, and citation_key."""
    chunks = kb.search_policy(query, top_k=top_k)
    out = [{**c.model_dump(), "citation_key": c.citation_key} for c in chunks]
    _log_tool_call("search_policy", {"query": query, "top_k": top_k}, out)
    return out


@mcp.tool()
def get_intake_record(doc_id: str) -> dict:
    """Return the intake record for a published or ready referral (FR-9.3).
    Read-only: raises if the referral is not in a readable status."""
    conn = sqlite3.connect(db_path())
    try:
        pipeline.init_pipeline_tables(conn)
        state = pipeline.load_state(conn, doc_id)
    finally:
        conn.close()
    if state is None:
        raise ValueError(f"unknown doc_id: {doc_id}")
    state = _require_readable(state)
    record = IntakeRecord.model_validate(state["record"])
    out = record.model_dump(mode="json")
    _log_tool_call("get_intake_record", {"doc_id": doc_id}, out)
    return out


def main() -> None:
    mcp.run()  # stdio transport


if __name__ == "__main__":
    main()
