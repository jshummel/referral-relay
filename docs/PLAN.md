# Plan: Phase 10 — Letter Output Cleanup, PHI Restoration, UI Upload

Goal: The published letter (and its UI display) becomes a formal, sendable
PA letter: bracketed citation tags removed from the rendered body, redacted
PHI values restored from the stored originals, claims/sources kept only in
the sidecar + UI. The Streamlit UI gains a drag-and-drop upload (no curl
needed). Spec is updated to v1.5 (FR-6.4 rewritten, FR-10.5 added, Phase 10
row, Appendix B removed per owner).

Out of scope: B1 (Closing-claim QA failure / draft_v2 prompt fix) and all
other on-hold PLAN items from yesterday — remain backlog. No schema
migration (redaction spans + ingested text are already stored). No change to
the QA gate, extractor, or retrieval behavior. No real PHI exists anywhere
(C4) — restoration operates on synthetic originals.

Approach: Cleaning happens at the **output boundary only**. The stored
`body_markdown` keeps its inline citation tags (audit/QA source of truth,
FR-6.3/FR-7 unchanged); a new deterministic function
`clean_letter_body(body, ingested_text, redaction_spans)` (a) restores PHI
tokens by slicing each stored span's `[start:end]` from the stored original
`ingested.text` and substituting for the token in the body, then (b) strips
citation-bracket tags matching the citation forms (`kb:doc#section`, dotted
field paths with `[n]` indices). It is applied in `publish.py` for
`letter.pdf` and in the API `GET /referrals/{id}` response (new
`letter.body_clean` field) which the UI renders in the letter area; the
"Claims and sources" panel stays as the traceability view. Alternatives
rejected: restore-then-redo-QA (mutates the gate input — rejected, D5);
prompt-level tag removal (model-controlled, non-deterministic, breaks FR-6.3
inline-citation traceability in the stored body); storing a second
`body_clean` column (denormalized; compute-on-read is trivial). The UI
upload is `st.file_uploader` (native browser drag-and-drop), POSTing
multipart to the existing `/referrals` endpoint — the UI remains a pure REST
client (FR-10.4).

Files to touch:
- `ReferralRelay_SPEC.md` — v1.5: rewrite FR-6.4 (clean published output),
  add FR-6.8 (PHI restoration at output), add FR-10.5 (UI upload), §9 Phase
  10 row, Appendix C new decisions, remove Appendix B + its one reference,
  header bump
- `tests/test_letter.py` — failing tests first: tag stripping (kb + field
  paths, incl. indexed), PHI restore from spans (name, DOB, address),
  non-citation brackets untouched, idempotence, no-ops (no spans / no tags)
- `src/referralrelay/letter.py` — `clean_letter_body()`; `render_letter_pdf`
  gains a `body` param (default: stored body, so callers opt in)
- `src/referralrelay/publish.py` — fetch `audit_redactions` rows + stored
  ingested text for the doc, write `letter.pdf` from the cleaned body;
  audit row notes the clean render
- `src/referralrelay/api.py` — `GET /referrals/{id}` letter dict gains
  `body_clean` (computed from same data); `ReferralDetail` schema field
- `src/referralrelay/schemas.py` — response model field for `body_clean`
- `ui/app.py` — `st.file_uploader` (drag-and-drop, pdf/json) above the queue
  table; posts multipart to `/referrals`, handles 202/409; letter area
  renders `body_clean` when present
- `docs/DECISIONS.md`, `docs/PROGRESS.md`, `AGENTS.md` — closeout
- `evals/make_report.py` — only if the report asserts on letter.pdf text
  (check first; likely no change)

Risks / unknowns:
- Span offsets are into the **original** text (redact.py contract) — verify
  against `audit_redactions` + a fixture before trusting the slice.
- Restored values may re-introduce brackets/citations-shaped text from the
  original (unlikely in synthetic data); strip order (restore first, strip
  second) + tests cover it.
- `st.file_uploader` drag-and-drop works in the browser but is hard to unit
  test — verify manually against the running API (covered by the existing
  multipart e2e for the endpoint itself).
- Spec v1.5 must stay internally consistent (FR-6.4 rewrite touches
  FR-7's "inline citations" wording if present — check while editing).

Steps:
- [x] 1. Spec edit to v1.5 (all items above). (verify:
  `grep -n "Appendix B" ReferralRelay_SPEC.md` empty; `grep -c "v1.5" ...`
  1; FR-6.4/FR-10.5/Phase 10 present)
- [x] 2. Failing tests in `tests/test_letter.py` for `clean_letter_body`
  (no function yet). (verify: `pytest tests/test_letter.py -q` fails on
  ImportError/AttributeError)
- [x] 3. Implement `clean_letter_body` in `letter.py`; wire into
  `publish.py` (clean `letter.pdf`) — spans from `audit_redactions`,
  original text from stored `ingested`. (verify:
  `pytest tests/test_letter.py tests/test_publish.py -q` green)
- [x] 4. API detail response + schema: `body_clean` on the letter dict.
  (verify: `pytest tests/test_api.py -q --deselect tests/test_api.py::test_real_end_to_end_via_rest`
  green; manual curl on ref_001 shows `body_clean` without tags/tokens)
- [x] 5. UI: `st.file_uploader` drag-and-drop → POST `/referrals` (202/409
  handling); letter area renders `body_clean`. (verify: run streamlit + API,
  drag a PDF in, see it in the queue; letter area clean, claims panel intact)
- [x] 6. Closeout: full check, PROGRESS/DECISIONS/AGENTS updates,
  Conventional Commits (one per logical change, tests first), push.
  (verify: `ruff check src tests && bandit -r src -q && pytest -q tests`
  green; `git push` ok)

Done when: a published `letter.pdf` contains no `[kb:...]`/`[field.path]`
tags and no `[PATIENT_NAME]`-type tokens (restored names visible); the UI
letter area shows the same clean body with claims/sources sectioned
separately; a referral can be uploaded by drag-and-drop in the browser with
no curl; spec v1.5 is committed with Appendix B gone; full check green.

Execution notes (2026-11-28):
- Step 4 deviation: `body_clean` is added in `api.py` (`ReferralDetail.letter` is a plain dict), so `schemas.py` needed no change.
- Real model output forced three cleaner hardenings beyond the plan's tag forms: repeated tokens (model reuses a placeholder more often than the source has spans → repeat the token's last original), multi-source tags `[patient.age, patient.sex]`, and spacing tidying after tag removal (double spaces, space before punctuation).
- Live verification: ref_001 `body_clean` via GET (clean, names restored); ref_002 uploaded via multipart (same call as the UI uploader) → review → QA pass (2 attempts) → approve → `data/published/ref_002/letter.pdf` clean (no tags/tokens, "Opal Larkspur" restored), stored body keeps tags, publish audit row carries `clean_render`.
- UI drag-and-drop itself verified by boot only (headless); the multipart endpoint it posts to is covered by the e2e above.
- `evals/make_report.py` asserts no letter.pdf text — no eval change needed.
