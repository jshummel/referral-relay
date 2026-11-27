---
name: bootstrap-project
description: Use when AGENTS.md says "Kit status: UNCONFIGURED" or the user asks to set up, initialize, or tune this kit for the current repo. Inspects the project, discovers the stack and commands, verifies them, and fills in AGENTS.md and docs/.
---

# Bootstrap the kit for this repo

Goal: turn the generic kit into one specific to this project, using only evidence from the repo. Never invent commands or conventions.

## 1. Discover (read-only)
- List the top-level tree (2 levels, skip vendored/build dirs). Read README, CONTRIBUTING, and any existing AGENTS.md/CLAUDE.md/Makefile/justfile/Taskfile.
- Identify language(s) and tooling from manifests and lockfiles (e.g. package.json, pyproject.toml, requirements.txt, Cargo.toml, go.mod, pom.xml, build.gradle, Gemfile, composer.json, *.csproj, mix.exs, CMakeLists.txt). Do not assume the stack; infer it.
- Find CI config (.github/workflows, .gitlab-ci.yml, etc.). CI is the best source of the true check commands.
- Find test layout and config, linter/formatter/typechecker config, pre-commit hooks, env/example files.
- Skim `git log --oneline -20` for commit style and `git status` for state.
- Sample 2-3 representative source files and 1-2 tests to infer naming, error handling, and structure.

## 2. Verify commands
For each candidate command (install, run, test all, test one, lint, typecheck): run it if it is safe and quick, and record the result. Mark failures or skipped ones as `(unverified)` rather than guessing. Do not run anything destructive, networked-with-side-effects, or long-running without asking.

## 3. Fill the kit
- `AGENTS.md`: replace every `<detect...>` placeholder; set `Kit status: CONFIGURED`. Keep under ~100 lines. Delete rules and sections that do not apply; add rules specific to the repo only if evidenced.
- `docs/ARCHITECTURE.md`: components, paths, data flow, integrations. A map, not a manual.
- `docs/CONVENTIONS.md`: only conventions a linter cannot enforce, each grounded in observed code.
- `docs/TESTING.md`: framework, layout, how to run one test, fixtures, required services.
- `docs/SECURITY.md`: secret locations, files never to read/modify.
- Remove any kit file or skill that clearly does not apply (e.g. no tests exist and none are wanted).

## 4. Tailor skills (propose, do not silently rewrite)
List up to 5 concrete adjustments to the generic skills for this stack (e.g. a project-specific migration step in `refactor-safely`, the real test command in `write-tests`) and 0-3 candidate new skills for recurring workflows you saw (migrations, adding an endpoint, release). Apply only what the user approves.

## 5. Report
Summarize: detected stack, verified vs unverified commands, files written, open questions for the user, suggested next skills. Add one entry to `docs/PROGRESS.md`.
