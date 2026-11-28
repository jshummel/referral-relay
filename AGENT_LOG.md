# Agent Log

Agent-caused failures, incidents, and rework, in phase order. Kept separate
from PROGRESS.md (what happened) and LESSONS.md (how to avoid repeats): this
file is the spec §9 Phase 9 evidence trail of where the agent erred.

## Phase 2/3 — fixture layout

- **2026-11-27 (Phase 3).** Agent initially placed generated fixtures in
  per-referral subdirectories; the conftest loaders assumed the flat layout
  (`data/generated/<area>/<ref_id>.pdf`). Tests broke on import.
  Resolution: flattened to the committed layout; LESSONS entry added.

## Phase 5 — extractor output validation

- **2026-11-27 (Phase 5).** The 4B extractor nests provenance under section
  keys and emits provenance objects as field values. Strict-only validation
  with the 2-retry budget failed on real runs; the agent had assumed the
  flat contract from the schema. Resolution: lenient `mode="before"` repair
  validator on `IntakeRecord` (D23). LESSONS entry added.

## Phase 7 — pipeline state handling

- **2026-11-27 (Phase 7).** `run_pipeline`'s early-return path (error-level
  validation issues → review) skipped `save_state(status=...)`, so a real
  REST run of `ref_001` sat in `processing` forever. Agent-caused: the
  terminal-status contract was only enforced on the happy paths. Found via
  the §8.4 e2e test + its tmp-DB audit trail. Resolution: `save_state` on
  every terminal path; LESSONS entry added.
- **2026-11-27 (Phase 7).** e2e fixture choice: agent first used `ref_001`,
  whose admit date (2026-11-04) is in the past, so V-4 DATE_ORDER routes it
  to review with no letter — mistaken for a pipeline failure. Resolution:
  e2e uses `ref_002` (admit 2026-12-05); LESSONS entry added.

## Phase 9 — FHIR bundle (this session)

- **2026-11-27.** Agent attempted to construct an R5
  `MedicationStatement.medication` payload despite an existing LESSONS entry
  documenting the identical blocker for `MedicationRequest` (the 8.x type
  rejects every input form). Repeated time on a known library blocker.
  Resolution: confirmed on the latest release, then used D15's documented
  fallback — two-tier validation, shell for the model-validatable parts,
  payload verbatim (D33).
- **2026-11-27.** First `tests/test_fhir.py` draft had two wrong
  expectations (agent-caused test-first failures): (a) it assumed
  `model_copy(update=...)` re-validates, and (b) it expected a redaction
  token to appear in the typed `dob: date` field — tokens can only occur in
  string fields. Both failed red for the wrong reason; tests corrected to
  match real pipeline behavior before the implementation was trusted.
- **2026-11-27.** Implementation used R4 field names from memory
  (`doseQuantity`, `codeableConcept` shapes) instead of introspecting the
  installed R5 models — violating the LESSONS rule "introspect
  `model_fields`, don't guess from memory". Tests caught it; fields
  corrected (`dosage[].text`, R5 `CodeableConcept`).

## Phase 7 — QA gate

- **2026-11-27 (Phase 7).** QA-2's verbatim check rejected claims whose span
  appears in the *redacted* text as a redaction token (e.g. `[PATIENT_NAME]`),
  so legitimate letters citing redacted fields failed QA-2. Caught by new
  tests. Resolution: QA-2 resolves spans against both pre- and post-redaction
  text (D21). LESSONS entry added.

## Phase 8 — MCP client parsing

- **2026-11-27 (Phase 8).** MCP client test parsed list-typed tool results
  from `content[0].text`, but FastMCP (mcp 1.x) returns one TextContent per
  element with the structured payload under
  `CallToolResult.structuredContent["result"]`. Agent-caused parse error in
  the test. Resolution: test reads `structuredContent`.

## Phase 4 — fixture/gold mismatch

- **2026-11-27 (Phase 4).** `err_008` gold expected a blank allergies line;
  the generator's initial output put "None reported" there, so the seeded
  error was invisible to V-3. Agent caught via the validation eval failing
  for the wrong reason. Resolution: regenerated with blank allergies (D19).

## Phase 9 — redaction bug (this session)

- **2026-11-27.** The new redaction eval (step 4) exposed three real
  defects in Phase-3 redaction code, with residual-PHI leaks on the gold
  set: (1) the general name rule matched "Patient Mary" at offset 0 and
  overlap-dedup then dropped the label rule's correct "Mary Example" span —
  the last name survived masking; (2) the address pattern's lazy final city
  group captured only ", S", leaking "tonebridge"/"iverton"; (3) the five
  extended label-set types (account, payer ID, group, room/bed, insurance)
  had no rules at all (13 gold misses, recall 0.604). Phase-3 tests only
  asserted presence of the token and absence of the gold string, which
  masked (1) and (2). Resolution: 4+ regression tests added test-first,
  minimal fixes in `redact.py`, verified zero pattern collisions with real
  referral text before adding rules. Result: recall 1.000, precision 0.964
  (two reported name FPs on payer/plan names). Full suite green.

## Phase 9 — letter eval (this session)

- **2026-11-27.** `evals/eval_letter.py` first run crashed on an
  off-by-one in the audit-row tuple (read `token_count` as the decision
  column). Second run reported `sections_ok=False` on all three letters
  although QA-3 passed, because the order check compared a list built in
  required-section order against itself (always equal). Both agent-caused;
  fixed and re-run.
