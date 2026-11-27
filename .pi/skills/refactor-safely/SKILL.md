---
name: refactor-safely
description: Use for behavior-preserving restructuring such as renames, extraction, moving code, or simplifying. Ensures a safety net exists first and changes are small and reversible.
---

# Refactor safely

1. State the goal and the invariant: "behavior must not change."
2. **Safety net first.** Run existing tests; if coverage of the affected code is weak, add characterization tests that pin current behavior *before* changing anything. Commit/checkpoint that.
3. Change in small steps, each leaving the build green. Run the relevant tests after every step.
4. Never mix refactoring with behavior changes or bug fixes in the same step. If you spot a bug, note it and handle separately.
5. Use tooling for mechanical changes (language-server rename, codemod, `sed` with review) instead of hand-editing many sites. Review the full diff afterward.
6. Search for all usages including strings, config, docs, and dynamic references before deleting or renaming.
7. Finish with the full check command and a summary: what moved, what was removed, anything risky to review.
