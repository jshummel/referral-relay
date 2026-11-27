# Lessons (project gotchas)
<!-- Short, specific, actionable. Each line should prevent a repeat mistake. -->

- `fhir.resources` version lines: 6.x = FHIR R4 but pydantic-v1-only; 7.x/8.x = FHIR R5 and pydantic-2. Can't mix R4 validator with the pydantic-2 agent stack in one venv. Owner chose R5 package (8.x) for validation (D15).
- `fhir.resources` 8.x (R5) `MedicationRequest.medication` field rejects every input form under pydantic v2 (string, `{reference}`, `{coding}`) — a library blocker, not a data problem. Don't waste time reshaping data to satisfy it; it's a Phase-9 gate.
- Deterministic PDFs: `FPDF.set_creation_date(datetime(...))` is required (a bare `date` raises TypeError). Without a fixed timestamp every generated PDF differs byte-wise across runs, breaking the NFR-2 reproducibility check.
- `uv sync` does not auto-install a package you add to `pyproject.toml` mid-session if the module already resolved to a different major earlier; re-run `uv sync` after pinning, and verify the installed major with `uv pip list | grep <pkg>`.
- fhir.resources R4/R5 model shapes differ (`HumanName.given` list-vs-str, `Composition.section.title` vs `header`, `subject` ref-vs-list, `MedicationRequest.medicationCodeableConcept` R4 vs `medication` R5). Introspect `model_fields` instead of guessing from memory.
- Phases 1 and 2 were implemented without the plan-then-implement skill (rule 2) — the spec's phase table is not a substitute for a written, approved plan in docs/PLAN.md. From Phase 3 onward, invoke the skill for any non-trivial change; do not let "the spec already says what to build" justify skipping the plan. (Owner flagged, 2026-11-27.)
- Generated fixture layout is flat per area: data/generated/<area>/<ref_id>.pdf + <ref_id>_intake.json directly in the area dir — no per-ref subdirectories (broke conftest loader once, Phase 3).
- `DraftLetter` requires `attempt`, `prompt_version`, `model_id` (no defaults); planted-letter fixtures carry only attempt — fill prompt_version/model_id when model-validating fixture JSON in tests.
- Bandit B608 flags dynamic SQL even for `f"INSERT ... ({', '.join(COLS)})"` and plain string concatenation of a constant column tuple; the accepted form is a fully hard-coded literal INSERT statement.
- `fhir.resources` 8.x has no top-level re-exports: `from fhir.resources import Bundle` is an ImportError; import from submodules (`fhir.resources.bundle`, `fhir.resources.patient`, ...).
