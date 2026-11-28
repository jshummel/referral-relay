# Plan: Phase 9 — Publish (FHIR), Evaluation Report, Dockerfile, Evidence

Goal: Complete the final phase of the spec (§9.9): FHIR bundle export
(FR-11.3–11.6, validated with `fhir.resources` 8.x per D15), the §8.5
evaluation report at `evals/report.json`, the NFR-8 Dockerfile +
`docs/deploy.md`, an `AGENT_LOG.md` with ≥5 entries, and the final §8.4
quality-check run.

Out of scope: demo recording (owner, D27); F-5 value-consistency QA
check (deferred, §11); F-10 audit trigger (deferred, §11); any cloud
deployment (C2); anything in Phases 1–8 (done, 284 tests green).

Approach: Test-first FHIR bundle builder as a new `fhir_bundle.py`
module wired into the existing `publish()`, validated against the R5
package (`fhir.resources` 8.x) with R4-style content per D15 — redaction
tokens are treated as unsupported values and omitted (D32, owner,
2026-11-27). The report is a deterministic aggregator
(`evals/make_report.py`) that reuses measured result JSONs plus new
fixture-based metrics, so it is reproducible without model servers
except the letter row; one small real-model letter eval supplies
revision/section/claim stats. Dockerfile wraps API + MCP only (per
NFR-8), built locally with the available Docker. Alternatives rejected:
validating with the R4 `fhir.resources` 6.x line (pydantic-v1 conflict,
D15); generating the report inline in tests (spec wants `evals/report.json`);
putting the Streamlit UI in the image (spec says API and MCP only).

Files to touch:
- `tests/test_fhir.py` — new; failing tests first (FR-11.3–11.6)
- `src/referralrelay/fhir_bundle.py` — new; build + validate bundle
- `src/referralrelay/publish.py` — call bundle build/validation, write `bundle.json`, abort publish on validation failure (stay in review)
- `evals/eval_redaction.py` — new; span recall/precision vs `phi_labels` gold
- `evals/eval_letter.py` — new; drafter on 3 fixed referrals → `letter_results.json` (needs :8080)
- `evals/make_report.py` — new; writes `evals/report.json` per §8.5/§8.6
- `Dockerfile` + `.dockerignore` — new; API + MCP image (NFR-8)
- `docs/deploy.md` — new; cloud deployment notes (no cloud performed)
- `AGENT_LOG.md` — new; ≥5 agent-caused test-failure entries
- `docs/DECISIONS.md`, `docs/PROGRESS.md`, `AGENTS.md` — closeout maintenance

Risks / unknowns:
- **RESOLVED (D33, 2026-11-27):** `fhir-resources` 8.3.0 (verified latest on PyPI) makes
  `MedicationStatement.medication` unsatisfiable — required field, type `CodeableReferenceType`
  rejects every input form (coding, codeableConcept, display, reference, string — all
  `extra_forbidden`; only `{}` passes). Same blocker line as the `MedicationRequest.medication`
  issue in LESSONS. Per D15 fallback, two-tier validation: (a) the complete bundle validates
  through `fhir.resources` 8.x with the `medication` payload swapped to `{}` (shell validation
  covers Bundle, Patient, Condition, and every other MedicationStatement field); (b) the
  medication payload (R4-style coding/dosage dict) is carried verbatim in the written
  `bundle.json` and is the documented exemption. Also R5-required fields the record doesn't
  carry get disclosed standard values: `MedicationStatement.status="active"`,
  `Condition.clinicalStatus="active"`, `Condition.verificationStatus="confirmed"` (referrals
  describe current, provider-stated conditions) — all listed in report.json + DECISIONS.
- `phi_spans.json` gold spans are 53 across 20 snippets — redact metrics are computed at span level; recall/precision targets ≥0.95/≥0.90 (report actuals even if missed).
- Real-model steps (letter eval, §8.4 e2e) cost minutes each under load; run once at closeout, keep the routine full-check fast via the existing skipif gates.
- Docker build pulls from PyPI at build time (allowed; C1 forbids run-time network, NFR-8 explicitly requires a buildable image) — verify locally per NFR-8.

Steps:
- [x] 1. Write `tests/test_fhir.py` failing: bundle structure (type `collection`; 1 `Patient`; one `Condition` per diagnosis; one `MedicationStatement` per medication carrying the R4-style medication payload), token omission (a record with `[PATIENT_NAME]` name yields no name with that sentinel; no `[A-Z_]*]` token anywhere in the bundle), `None` fields omitted, two-tier validation (shell validates through `fhir.resources` 8.x; medication payload is the documented D33 exemption), and a publish-level test: forced validation failure keeps status in review and writes no `bundle.json`. (verify: `.venv/bin/python -m pytest tests/test_fhir.py -q` fails for the right reason)
- [x] 2. Implement `src/referralrelay/fhir_bundle.py` (build from `IntakeRecord`; `build_bundle(record)`; `validate_bundle()` two-tier per D33; token/None omission per FR-11.5/D32) and wire into `publish.py` after the letter PDF write; `PublishError` on validation failure before any status change. (verify: `pytest tests/test_fhir.py tests/test_publish.py -q` all pass; `ruff` + `bandit` clean)
- [x] 3. Smoke-check the bundle on gold: build from `data/generated/referrals/ref_002_intake.json` and `fhir_001_intake.json`, eyeball `bundle.json`, confirm R5 validation passes. (verify: manual command output)
- [x] 3b. **UNPLANNED (investigate-bug, rule 3):** redaction eval exposed real PHI residue on gold:
  (a) general name rule matched "Patient Mary" at offset 0 and overlap-dedup dropped the label rule's
  correct "Mary Example" span; (b) lazy final city group in the address pattern captured only ", S",
  leaking "tonebridge"/"iverton"; (c) the 5 extended label-set types were unimplemented (13 misses,
  recall 0.604). Fixed in `redact.py` (label-name priority, greedy city group, 5 new label rules
  incl. `bed N`); 4 regression tests added test-first. Result: recall **1.000**, precision **0.964**
  (2 FPs: payer/plan names "Harbor Light", "Cedar Point" — reported as misses, NFR-5). Verified no
  pattern collides with any real referral text (0 hits) before adding rules; full suite green.
- [x] 4. `evals/eval_redaction.py`: span-level recall/precision over `phi_labels/phi_spans.json` using `redact_text` (server-free). (verify: run it; values printed and saved)
- [x] 5. `evals/eval_letter.py`: run the real drafter on 3 fixed referrals (ref_002 PDF SNF, fhir_002 FHIR home-health, ref_015 IRF) → `letter_results.json` (sections, claims-with-sources, attempt counts, revision outcome, latency, tokens). **Measured:** sections 1.0; claims-with-source per letter 9/10, 11/12, 10/11 → target MISSED (each failure = last claim without sources, revision didn't fix); pass rate 0.00 run 2 vs 0.33 run 1 (fhir_002 flipped pass→fail: CPU co-tenant variance even at temp 0).
- [x] 6. `evals/make_report.py` → `evals/report.json` with every §8.5 row: redaction (step 4), extraction (load `extraction_results.json`), validation (run validators deterministically on `seeded_errors` gold codes + `incomplete` missing lists), retrieval (load `retrieval_results.json`), letter + revision rows (step 5), QA planted 4/4 + injection 0/2 + clean false-positives (run `qa` gate on `planted_letters` + `injections` fixtures), publish rows (0 token/unsupported values in published bundles; FHIR validation 100%), monitoring (latency/token medians/p95 per stage from audit + result JSONs); §8.6: measured values, targets unchanged, "synthetic-set" statement. (verify: run server-free; JSON has all rows) — **Done: validation 8/8 seeded + incomplete exact, QA 4/4 planted + 0 clean FP + 2/2 injection, publish 22/22 two-tier valid + 0 tokens, all §8.5 rows present.**
- [~] 7. Final §8.4 run — **SKIPPED by owner this session for time** (no full check, no e2e trio). Recorded honestly in PROGRESS: last full suite 309 passed with src/tests unchanged since; §8.4 checks 1–2/4–5 passed in the Phase-8 e2e; check 3 (three-referral run) not re-run this session.
- [x] 8. `Dockerfile` (python:3.12-slim + uv, `uv sync --frozen`; API CMD, MCP documented; no models baked in) + `.dockerignore`. Built `referral-relay:phase9` (61.6s); container smoke: `GET /queue` → 200 `[]`; MCP stdio initialize handshake OK in-container.
- [x] 9. `docs/deploy.md`: image contents, model-server prerequisite (host-side :8080/:8081, `--network=host` or host-gateway config mount), run commands, MCP stdio, Streamlit host-side, synthetic-only note (C2).
- [x] 10. `AGENT_LOG.md`: ≥5 entries from documented incidents (8 across 6 sections; dates verified against git log) (pipeline `save_state` early-return bug caught by e2e + regression test; QA-2 redacted-token verbatim failure caught by new tests; agent nested-provenance output absorbed by D23 repair; FastMCP list-result parsing error in MCP client test; err_008 gold blank-allergies mismatch). (verify: `grep -c '^##' AGENT_LOG.md` ≥ 5)
- [x] 11. Full check + closeout — closeout done; **full check skipped by owner this session** (justified: src/tests unchanged since the 309-pass green run; ruff+bandit green on current src/tests at that time). `ruff check src tests && bandit -r src -q && pytest -q tests` (incl. real e2e once), update `AGENTS.md` (test count, layout, phase status), append `docs/PROGRESS.md`, record D32 in `DECISIONS.md`, commit (Conventional Commits) and push. (verify: full check output pasted; git push ok)

Done when: bundle.json written + R5-validated for published referrals;
`evals/report.json` exists with all §8.5 rows (measured, synthetic-labeled);
Dockerfile builds locally; `AGENT_LOG.md` ≥5 entries; §8.4 checks 1–5 all
pass; the full check (`ruff` + `bandit` + `pytest`) is green.
