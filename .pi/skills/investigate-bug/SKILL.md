---
name: investigate-bug
description: Use when something is broken, failing, flaky, or behaving unexpectedly. Enforces reproduce-first debugging, root-cause identification, minimal fix, and a regression test.
---

# Investigate a bug

Do not guess-and-patch. Work the steps in order.

1. **Reproduce.** Get an exact failing command, test, or input. If you cannot reproduce, say so and gather more info (logs, versions, env) rather than fixing blindly.
2. **Capture it as a failing test** (or minimal script) whenever feasible. Confirm it fails for the *reported* reason.
3. **Isolate.** Form 2-3 hypotheses ranked by likelihood. Test each with the cheapest probe (print, debugger, `git bisect`, narrowing input). Record what each probe ruled in or out.
4. **Find the root cause**, not the symptom. State it in one sentence: "X happens because Y, which is triggered by Z."
5. **Fix minimally** at the cause. Check whether the same flaw exists elsewhere (`grep` for the pattern) and report, but do not fix unrelated sites without asking.
6. **Verify.** The new test passes, the full check passes, and the original repro is resolved.
7. **Report:** root cause, fix, test added, any related risks. Add a line to `docs/LESSONS.md` if the cause was non-obvious.

Red flags that mean stop and rethink: more than 3 failed hypotheses, fix requires touching unrelated modules, or the test only passes after weakening an assertion.
