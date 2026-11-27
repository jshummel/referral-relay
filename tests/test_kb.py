"""FR-5 KB retrieval tests (Phase 6).

Deterministic tests cover section chunking (FR-5.3), front matter (FR-5.2),
citation keys (FR-5.6), and search ordering/top_k against a monkeypatched
deterministic embedder (server-free, ephemeral Chroma). One integration test
builds a real index with the local embedding server (skipped when down).
Ground truth: data/kb/ (seed 42, committed).
"""

from __future__ import annotations

import hashlib
import json
import socket
from pathlib import Path

import pytest
from conftest import GENERATED, KB_DIR, load_intake

from referralrelay import kb
from referralrelay.schemas import IntakeRecord

EMBED_PORT = 8081
CHUNKS_PER_DOC = 4
N_DOCS = 4


# ---------------------------------------------------------------------------
# Chunking (FR-5.2/FR-5.3)
# ---------------------------------------------------------------------------


def test_parse_all_four_docs_with_front_matter():
    docs = kb.parse_kb_docs(KB_DIR)
    assert len(docs) == N_DOCS
    for doc in docs:
        assert doc.doc_id
        assert doc.payer
        assert doc.version
        assert doc.front_matter.get("SYNTHETIC") == "true"


def test_chunk_count_and_ids_match_section_index():
    docs = kb.parse_kb_docs(KB_DIR)
    chunks = kb.chunk_docs(docs)
    assert len(chunks) == N_DOCS * CHUNKS_PER_DOC
    index = json.loads((KB_DIR / "section_index.json").read_text())["index"]
    for chunk in chunks:
        assert chunk.chunk_id == f"{chunk.doc_id}#{chunk.section}"
        assert chunk.section in index[chunk.doc_id]
        assert chunk.text.strip()


# ---------------------------------------------------------------------------
# Search with a deterministic fake embedder (server-free)
# ---------------------------------------------------------------------------


def _fake_embed(texts: list[str], dimensions: int = 768) -> list[list[float]]:
    """md5-derived unit vectors: identical text -> identical vector."""
    vecs = []
    for text in texts:
        digest = hashlib.md5(text.encode("utf-8")).digest()
        vec = [b / 255.0 for b in (digest * (dimensions // len(digest) + 1))[:dimensions]]
        norm = sum(v * v for v in vec) ** 0.5
        vecs.append([v / norm for v in vec])
    return vecs


@pytest.fixture
def fake_index(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(kb, "embed_texts", _fake_embed)
    client = kb.make_client(tmp_path / "chroma", persistent=False)
    return kb.build_index(KB_DIR, client, dimensions=768)


def test_search_returns_top_k_with_descending_scores(fake_index):
    results = kb.search_policy("skilled nursing facility admission", top_k=5,
                               collection=fake_index)
    assert len(results) == 5
    scores = [r.score for r in results]
    assert scores == sorted(scores, reverse=True)
    assert all(0.0 <= s <= 1.0 for s in scores)


def test_exact_chunk_text_is_nearest_neighbor(fake_index):
    docs = kb.parse_kb_docs(KB_DIR)
    target = next(c for c in kb.chunk_docs(docs) if c.doc_id == "hh_policy_v1")
    results = kb.search_policy(target.text, top_k=1, collection=fake_index)
    assert len(results) == 1
    assert results[0].doc_id == "hh_policy_v1"
    assert results[0].section == target.section
    assert results[0].score > 0.99  # distance 0 -> similarity 1


def test_top_k_one_smaller_than_collection(fake_index):
    results = kb.search_policy("mobility scale", top_k=1, collection=fake_index)
    assert len(results) == 1


# ---------------------------------------------------------------------------
# Citation keys (FR-5.6)
# ---------------------------------------------------------------------------


def test_retrieved_chunk_citation_key():
    from referralrelay.schemas import RetrievedChunk

    chunk = RetrievedChunk(chunk_id="x", doc_id="snf_policy_v1", section="coverage",
                           text="t", score=0.5)
    assert chunk.citation_key == "kb:snf_policy_v1#coverage"


# ---------------------------------------------------------------------------
# FR-5.5 query construction
# ---------------------------------------------------------------------------


def test_build_query_includes_diagnoses_mobility_setting():
    record: IntakeRecord = load_intake(GENERATED / "referrals" / "ref_001_intake.json")
    query = kb.build_query(record)
    assert record.clinical.diagnoses[0].icd10 in query
    assert str(record.clinical.functional_mobility) in query
    assert record.referral.requested_setting in query
    assert "\n" not in query  # one compact line for the embedding model


# ---------------------------------------------------------------------------
# Integration: real embedding server
# ---------------------------------------------------------------------------


def _embed_server_up() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", EMBED_PORT), timeout=2):
            return True
    except OSError:
        return False


@pytest.mark.skipif(not _embed_server_up(), reason="local embedding server not running")
def test_real_index_builds_and_searches_768_dim(tmp_path: Path):
    client = kb.make_client(tmp_path / "chroma")
    collection = kb.build_index(KB_DIR, client)
    results = kb.search_policy("qualifying inpatient stay requirement", top_k=5,
                               collection=collection)
    assert len(results) == 5
    assert all(0.0 <= r.score <= 1.0 for r in results)
