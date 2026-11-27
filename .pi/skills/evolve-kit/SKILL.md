---
name: evolve-kit
description: Use periodically, or when the user asks to improve, tune, prune, or retrospect on the kit and agent workflow. Mines LESSONS, PROGRESS, and git history to turn repeated mistakes into rules, anti-patterns, and skill updates.
---

# Evolve the kit

The kit should get better with use and stay small. Context tokens are the budget.

## 1. Gather evidence
Read `docs/LESSONS.md`, `docs/PROGRESS.md`, `docs/ANTI_PATTERNS.md`, `docs/DECISIONS.md`, `AGENTS.md`, and recent `git log` / diffs. Note: repeated corrections from the user, repeated failures, commands that turned out wrong, steps skills made you skip or that wasted time.

## 2. Classify each finding and route it
- Always-relevant rule (every task) -> `AGENTS.md` (only if it earns its tokens).
- A thing not to do here -> `docs/ANTI_PATTERNS.md`.
- A project fact or gotcha -> `docs/LESSONS.md` (one line) or ARCHITECTURE/CONVENTIONS/TESTING.
- A repeatable multi-step workflow -> a new skill (use `new-skill`) or an edit to an existing one.
- A choice with tradeoffs -> `docs/DECISIONS.md`.
- Stale, duplicated, or obvious-to-the-model -> delete.

## 3. Prune
- Remove or merge lessons that are obsolete, duplicated, or already encoded in a rule/skill.
- Cut AGENTS.md back toward 100 lines. Move detail into docs/ or skills and link to it.
- Tighten skill descriptions so they trigger precisely ("Use when..."); split skills that do two jobs.

## 4. Propose, then apply
Present a short change list: file, change, evidence for it. Apply only after approval, as small edits, never wholesale rewrites. Do not weaken safety boundaries without explicit user instruction.

## 5. Record
Append to `docs/PROGRESS.md`: what changed in the kit and why.
