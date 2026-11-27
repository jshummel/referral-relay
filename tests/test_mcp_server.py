"""MCP server client test (FR-9.6): start the server over stdio, call both
tools, check responses. `get_intake_record` runs server-free; the
`search_policy` call needs the embedding server on :8081 (skipif down).
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
from pathlib import Path

import pytest

from referralrelay import pipeline, publish
from referralrelay.schemas import DraftLetter, QAReport

ROOT = Path(__file__).resolve().parents[1]
GENERATED = ROOT / "data" / "generated"


def _embedding_server_up(port: int = 8081) -> bool:
    with socket.socket() as s:
        s.settimeout(1)
        try:
            s.connect(("127.0.0.1", port))
            return True
        except OSError:
            return False


@pytest.fixture
def seeded_db(tmp_path):
    """Temp DB with one ready (review) doc and one published doc."""
    from referralrelay import audit

    db = tmp_path / "mcp.sqlite"
    conn = audit.init_db(db)
    pipeline.init_pipeline_tables(conn)
    record = json.loads((GENERATED / "referrals" / "ref_001_intake.json").read_text(encoding="utf-8"))
    letter = DraftLetter(
        body_markdown="## Request\nBody.", claims=[], template_id="snf",
        attempt=1, prompt_version="draft_v1", model_id="fake",
    )
    pipeline.save_state(
        conn, "ready_doc", status=pipeline.STATUS_REVIEW,
        source_type="pdf", sha256="x" * 64, record=record,
        issues=[], letter=letter, qa_report=QAReport(status="pass", failures=[]),
    )
    pipeline.save_state(conn, "processing_doc", status=pipeline.STATUS_PROCESSING,
                        source_type="pdf", sha256="y" * 64, record=record)
    publish.publish(conn, "ready_doc", published_dir=tmp_path / "published")
    conn.close()
    return db


def _client_env(db: Path) -> dict:
    env = {**os.environ, "REFERRALRELAY_DB": str(db)}
    env.pop("PYTHONPATH", None)
    return env


def _call(seed_db: Path, calls: list[tuple[str, dict]]):
    """Start the server, run `calls`, return (tools, results)."""
    from mcp import ClientSession
    from mcp.client.stdio import StdioServerParameters, stdio_client

    async def run():
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "referralrelay.mcp_server"],
            env=_client_env(seed_db), cwd=str(ROOT),
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            results = [await session.call_tool(name, args) for name, args in calls]
            return tools, results

    return asyncio.run(run())


def test_tools_listed_and_read_only(seeded_db):
    tools, _ = _call(seeded_db, [])
    names = {t.name for t in tools.tools}
    assert names == {"search_policy", "get_intake_record"}  # FR-9.4: nothing else


def test_get_intake_record_published_and_ready(seeded_db):
    _, (pub, processing, unknown) = _call(
        seeded_db,
        [
            ("get_intake_record", {"doc_id": "ready_doc"}),
            ("get_intake_record", {"doc_id": "processing_doc"}),
            ("get_intake_record", {"doc_id": "ghost"}),
        ],
    )
    assert not pub.isError
    record = json.loads(pub.content[0].text)
    assert record["patient"]["name"]
    assert processing.isError or "ready" in processing.content[0].text.lower()
    assert unknown.isError


def test_get_intake_record_writes_mcp_audit_row(seeded_db):
    from referralrelay import audit

    _call(seeded_db, [("get_intake_record", {"doc_id": "ready_doc"})])
    conn = audit.init_db(seeded_db)
    rows = conn.execute(
        "SELECT agent, input_sha256, output_sha256 FROM audit "
        "WHERE stage = 'mcp' AND agent = 'get_intake_record'"
    ).fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0][1] and rows[0][2]  # FR-9.5: both hashes recorded


@pytest.mark.skipif(not _embedding_server_up(), reason="embedding server :8081 down")
def test_search_policy_returns_chunks(seeded_db):
    _, (result,) = _call(seeded_db, [("search_policy", {"query": "SNF prior authorization", "top_k": 3})])
    assert not result.isError
    chunks = result.structuredContent["result"]
    assert 1 <= len(chunks) <= 3
    assert all("citation_key" in c and c["citation_key"].startswith("kb:") for c in chunks)
