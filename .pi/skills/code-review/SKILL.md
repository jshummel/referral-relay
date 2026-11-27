---
name: code-review
description: Use to review a diff, branch, or set of files before merging. Produces prioritized, evidence-based findings on correctness, security, tests, and maintainability.
---

# Code review

1. Determine scope: `git diff <base>...HEAD` (or the files named). Read the PR/commit intent first.
2. Read changed code in context, not just the diff hunks. Open callers and callees where behavior depends on them.
3. Check, in priority order:
   - **Correctness:** logic errors, off-by-one, null/empty, concurrency, error handling, resource leaks.
   - **Security:** input validation, injection, authz/authn, secrets, unsafe deserialization, path traversal.
   - **Tests:** do they cover the change and fail when the code is wrong? Missing edge cases?
   - **Compatibility:** public API, migrations, config, backward compatibility.
   - **Maintainability:** naming, duplication, complexity, consistency with `docs/CONVENTIONS.md`.
4. Run the check command and relevant tests; do not assume.
5. Output format:
   ```
   Verdict: approve | approve with nits | changes requested
   Blocking: file:line - issue - why - suggested fix
   Non-blocking: ...
   Questions: ...
   Nice: (one or two things done well)
   ```
Only report issues you can point to with evidence. Do not pad with style nits the linter already covers. Do not modify code during review unless asked.
