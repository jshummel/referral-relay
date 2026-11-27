---
name: write-tests
description: Use when adding or improving tests for existing or new code. Focuses on behavior-level tests that fail when the code is wrong, following the project's existing test conventions.
---

# Write tests

1. Find the project's test framework, layout, naming, fixtures, and one or two representative existing tests. Match them exactly. Check `docs/TESTING.md`.
2. List behaviors to cover before writing: happy path, boundaries (empty, zero, max, unicode), error paths, and any previously-reported bugs.
3. Test behavior and public interfaces, not implementation details. Avoid asserting on private state or call counts unless the call *is* the behavior.
4. One reason to fail per test. Descriptive names: `test_<unit>_<condition>_<expected>`.
5. Mock only at system boundaries (network, clock, filesystem, third parties). Prefer real objects and in-memory fakes otherwise.
6. Make tests deterministic: no sleeps, no reliance on ordering, no real network, seed randomness.
7. **Prove the tests can fail.** Temporarily break the code (or revert the fix) and confirm the new test goes red, then restore it.
8. Run the targeted tests, then the full suite. Report results and any gaps you deliberately left uncovered.
