---
name: spike
description: Use for time-boxed exploratory prototypes to answer a technical question (does library X work, is approach Y feasible). Throwaway code in an isolated location with a written conclusion.
---

# Spike

1. Write the question and the success/failure criteria first (2-3 lines).
2. Work in `spikes/<date>-<topic>/` or a scratch branch. Never in production paths.
3. Prefer the fastest possible path to an answer. Hardcode, skip tests, skip polish.
4. Time-box: if there is no answer after the agreed effort, stop and report what you learned and what is still unknown.
5. Write `spikes/<date>-<topic>/FINDINGS.md`: question, what you tried, result, recommendation, caveats.
6. Do not merge spike code. If the approach is adopted, re-implement properly via `plan-then-implement`.
7. Record the outcome in `docs/DECISIONS.md` if it affects architecture.
