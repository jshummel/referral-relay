#!/usr/bin/env python3
"""Phase 6 retrieval eval (spec §9 Phase 6, §8.5, NFR-5).

Builds the real ChromaDB index (data/chroma, git-ignored) from data/kb/ with
the local embedding server, runs the 20 seed-42 gold queries, and measures
Recall@5 at the document level (target ≥ 0.85, actual reported). Every miss
is recorded (NFR-5).

Manual run (embedding server must be up):
    .venv/bin/python -u evals/eval_retrieval.py

Writes evals/retrieval_results.json.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from referralrelay import kb
from referralrelay.llm import load_config

GENERATED = ROOT / "data" / "generated"
OUT = ROOT / "evals" / "retrieval_results.json"
TARGET = 0.85


def main() -> None:
    config = load_config()
    chroma_dir = ROOT / config["paths"]["chroma"]
    kb_dir = ROOT / config["paths"]["kb"]
    top_k = config["pipeline"]["retrieval_top_k"]

    t0 = time.perf_counter()
    client = kb.make_client(chroma_dir)
    kb.build_index(kb_dir, client)
    index_seconds = time.perf_counter() - t0

    gold = json.loads((GENERATED / "retrieval" / "retrieval_queries.json").read_text())["queries"]
    per_query = []
    hits = 0
    for case in gold:
        t_start = time.perf_counter()
        results = kb.search_policy(case["query"], top_k=top_k)
        latency_ms = (time.perf_counter() - t_start) * 1000.0
        top_docs = [r.doc_id for r in results]
        hit = case["expected_doc"] in top_docs
        hits += int(hit)
        rank = top_docs.index(case["expected_doc"]) + 1 if hit else None
        per_query.append({
            "query": case["query"],
            "expected_doc": case["expected_doc"],
            "hit": hit,
            "rank": rank,
            "top_k": [
                {"doc_id": r.doc_id, "citation_key": r.citation_key, "score": round(r.score, 4)}
                for r in results
            ],
            "latency_ms": round(latency_ms, 1),
        })

    recall = hits / len(gold)
    report = {
        "SYNTHETIC": True,
        "eval": "retrieval",
        "phase": 6,
        "model": config["embeddings"]["model"],
        "embedding_dim": config["embeddings"]["dimensions"],
        "n_queries": len(gold),
        "recall_at_5": recall,
        "target": TARGET,
        "meets_target": recall >= TARGET,
        "index_build_seconds": round(index_seconds, 2),
        "per_query": per_query,
    }
    OUT.write_text(json.dumps(report, indent=2) + "\n")

    print(f"recall@5 = {recall:.3f} ({hits}/{len(gold)}, target {TARGET})")
    for entry in per_query:
        mark = "HIT " if entry["hit"] else "MISS"
        print(f"{mark} rank={entry['rank']}  {entry['query']} -> {entry['expected_doc']}"
              f" (top: {entry['top_k'][0]['doc_id']})")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
