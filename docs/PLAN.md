# Plan: Improve PA letter content + clean rendering (draft_v2)

Goal: Raise payer-facing letter quality — (a) include payer, patient DOB, ICD-10 codes,
referring provider, urgency/deadline, and patient-specific criterion mapping in the drafted
letter; (b) stop the recurring QA-1 failure on the Closing courtesy sentence; (c) remove
markdown `## ` headings from the clean body so the PDF/UI letter reads as a letter.

Out of scope: schema changes (member ID, NPI, CPT codes, letterhead — need spec change);
QA-gate semantics (QA-1 still requires every *claim* to have sources — the fix is that the
courtesy Closing is not a claim, per FR-6.3 which only defines claim shape, not coverage of
every body sentence); capitalizing model prose ("a Skilled nursing facility" — flaky, low value).

Approach: Prompt-version bump (draft_v1 → draft_v2) carrying the content requirements and the
claims rule (Closing never listed in claims — spec-consistent, no gate change; QA-1 semantics
untouched). Deterministic heading demotion added as a third step of the existing
output-boundary cleaner `clean_letter_body` (same D34 pattern: stored `body_markdown`
unchanged, QA-3 still matches `## Name`). Alternatives rejected: exempting `section ==
"Closing"` claims inside `qa.py` (weakens FR-7 semantics without owner sign-off); rendering
headings away in `render_letter_pdf` instead of the cleaner (UI would keep `## ` — spec
FR-6.4/FR-6.8 want the same clean body in both).

Files to touch:
- `src/referralrelay/prompts/draft_v2.md` — new system prompt (content + claims rule)
- `src/referralrelay/llm.py` — PROMPT_VERSIONS["draft"] → "draft_v2"
- `src/referralrelay/letter.py` — clean_letter_body step (c): demote `## ` headings
- `evals/eval_letter.py` — report prompt_version from registry, not hardcoded
- `tests/test_letter.py` — heading-demotion tests; fix noop test (was asserting `## ` survives)
- `docs/DECISIONS.md` — D36: Closing is not a claim; D37: heading demotion extends the clean
  body beyond the two FR-6.8 steps (owner-requested letter-quality fix)

Risks / unknowns:
- 4B drafter compliance with the new content requirements is unproven; the letter eval
  measures it (LESSONS: drafter is run-to-run non-deterministic under CPU load — report as
  measured, NFR-5). If compliance is poor the fix is prompt iteration, not gate changes.
- Chat server :8080 was not responding at plan time; if still down the eval cannot run and
  that is reported honestly (Rule 6).

Steps:
- [x] 1. Write `src/referralrelay/prompts/draft_v2.md` (verify: file exists, five headings
      rule preserved, claims rule + content requirements present)
- [x] 2. Point PROMPT_VERSIONS["draft"] at draft_v2 (verify: `.venv/bin/python -c
      "from referralrelay.llm import prompt_text; assert 'Closing' in prompt_text('draft')"`
      plus a ruff run)
- [x] 3. Add heading demotion to `clean_letter_body` + update/add tests in
      `tests/test_letter.py` (verify: `.venv/bin/python -m pytest tests/test_letter.py
      tests/test_qa.py tests/test_api.py -q`)
- [x] 4. `evals/eval_letter.py`: prompt_version from `PROMPT_VERSIONS` (verify: ruff)
- [x] 5. Full check §8.3 (verify: ruff + bandit + pytest all green)
- [x] 6. If servers up: run `evals/eval_letter.py`, inspect one clean letter body — run 1 (draft_v2): 2/3 pass (fhir_002 failed on list paths without index → draft_v3 adds indexed-path examples); run 2 (draft_v3): **3/3 pass, all first-attempt**
      (verify: letter_results.json updated; no `## ` in clean body; report measured pass rate)
- [x] 7. Close out: DECISIONS D36/D37, PROGRESS entry (verify: docs updated)

Done when: full check passes; clean body has no `## ` lines; letter eval re-run (or honestly
reported as not runnable); plan steps all ticked.
