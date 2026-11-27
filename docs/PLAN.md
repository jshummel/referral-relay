# Plan: Phase 6 — FR-5 KB dense retrieval + Recall@5 evaluation

Goal: Implement FR-5 (section chunking, 768-dim cosine embedding, ChromaDB index,
`search_policy`, FR-5.5 record→query, FR-5.6 citation keys) and measure Recall@5
on the 20 gold queries (spec §8.5 target ≥ 0.85, honest reporting per NFR-5).

Out of scope: FR-6 drafter integration (Phase 7/8), hybrid BM25 (F-2 deferred),
Matryoshka truncation (F-15 deferred), any generator changes.

Approach: One new module `src/referralrelay/kb.py` plus one eval script. Chunk by
`## <section>` headings (matches the generator's document shape and
`section_index.json`); front matter parsed into a per-doc dict and stored as
chunk metadata. Embeddings via the OpenAI-compatible `openai` sync client
already used for chat — rejected a bespoke `httpx` client since `openai` is
already a dependency and `llm.py` sets the pattern. ChromaDB
`PersistentClient(data/chroma)` (git-ignored) with cosine space; Chroma reports
cosine *distance*, so `RetrievedChunk.score = 1 - distance`. Index rebuild is
delete-and-recreate (KB is tiny: 16 chunks, rebuild is a few embedding calls).
Alternatives rejected: BM25/hybrid (F-2 explicitly deferred), storing embeddings
in a JSON file (spec requires ChromaDB, FR-5.4).

Files to touch:
- `src/referralrelay/kb.py` — new: front-matter/section parsing, `embed_texts`,
  `build_index`, `search_policy` (FR-9.2), `build_query` (FR-5.5)
- `tests/test_kb.py` — new: chunking + citation keys + top_k/ordering with
  monkeypatched embeddings (server-free), one skipif integration test on real
  server
- `evals/eval_retrieval.py` — new: build index, run 20 gold queries, write
  `evals/retrieval_results.json` (Recall@5, per-query hits/misses)
- `docs/PROGRESS.md` / `docs/LESSONS.md` — closeout entries

Risks / unknowns:
- EmbeddingGemma is trained for a single short input per call; query construction
  (diagnoses + mobility + setting) should be a compact one-line string, not a
  multi-paragraph prompt.
- Chroma cosine distance vs similarity inversion must be verified in a test
  (nearest chunk must score highest).
- Recall@5 on 16 chunks / 4 docs could still miss if two docs share section
  names (e.g. `criteria-1` appears in 3 docs) — expected_doc is the gold, so
  doc-level recall is the metric.

Steps:
- [x] 1. Write `tests/test_kb.py` first: chunk parsing (16 chunks, front-matter
      fields, `chunk_id == doc_id#section`), citation keys in results, top_k
      respected + descending scores with a deterministic fake embedding.
      (verify: `pytest tests/test_kb.py -q` — parsing fails on ImportError/missing
      module, fake tests fail on missing functions)
- [x] 2. Implement `kb.py` chunk parsing + `embed_texts` (openai sync client on
      config embeddings base_url, verify 768-dim) until parsing tests pass.
      (verify: `pytest tests/test_kb.py -q -k "not integration"`)
- [x] 3. Implement `build_index` (PersistentClient, cosine space, delete+recreate)
      and `search_policy(query, top_k=5)` returning `RetrievedChunk` with
      `score = 1 - distance`; add skipif integration test (real index, server
      health-checked). (verify: `pytest tests/test_kb.py -q` all pass; full check)
- [x] 4. Implement `build_query(record)` (FR-5.5: diagnoses, functional_mobility,
      requested_setting) + small test on a loaded fixture record.
      (verify: `pytest tests/test_kb.py -q`)
- [x] 5. Write `evals/eval_retrieval.py`, build the real index, run it.
      (verify: `evals/retrieval_results.json` exists with recall@5 and per-query
      results; report actual value vs 0.85 target)
- [x] 6. Full check + closeout: commit, PROGRESS.md, LESSONS.md.
      (verify: `ruff check src tests && bandit -r src -q && pytest -q tests`
      clean, only the 9 Phase-7 qa stubs failing as before)

Done when: `search_policy` returns top-5 `RetrievedChunk`s with citation keys on
real embeddings; `evals/retrieval_results.json` reports measured Recall@5 with
every miss listed; full check passes with no new failures.
