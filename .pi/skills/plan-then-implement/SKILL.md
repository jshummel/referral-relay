---
name: plan-then-implement
description: Use for any feature or change touching more than two files or altering behavior. Produces a written plan in docs/PLAN.md, gets approval, then implements in small verified steps.
---

# Plan, then implement

## 1. Understand
- Restate the goal in 1-2 sentences, including what is explicitly out of scope.
- Read the relevant code, tests, and `docs/LESSONS.md`. Find the closest existing example of this kind of change and follow it.
- List unknowns. If any block the design, ask the user before planning.

## 2. Write `docs/PLAN.md`
Overwrite it with:
```
# Plan: <title>
Goal: ...
Out of scope: ...
Approach: 3-6 sentences, including alternatives rejected and why.
Files to touch: path - reason
Risks / unknowns: ...
Steps:
- [ ] 1. <small, independently verifiable step> (verify: <command or observation>)
- [ ] 2. ...
Done when: <observable acceptance criteria, including the full check command passing>
```
Steps should each take minutes, not hours, and each has a verification.

## 3. Stop and get approval
Show the plan summary and wait. Do not write code until the user approves or edits it (skip only if the user said to proceed autonomously).

## 4. Implement
- One step at a time. After each: run its verification, tick the checkbox in `docs/PLAN.md`.
- Tests first or alongside for new behavior.
- If reality contradicts the plan, stop, update the plan, and tell the user why. Do not silently diverge.

## 5. Close out
- Run the full check command; paste the result summary.
- Append to `docs/PROGRESS.md`: what changed, what's left, follow-ups.
- Add anything surprising to `docs/LESSONS.md`.
