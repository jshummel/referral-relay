---
name: new-skill
description: Use when a workflow has repeated, the user asks to capture a process as a skill, or evolve-kit identifies one. Creates a well-formed Agent Skills SKILL.md in .pi/skills/.
---

# Create a skill

1. Confirm it is worth a skill: a repeatable multi-step procedure with a clear trigger. One-off facts belong in docs/; always-on rules belong in AGENTS.md.
2. Check existing skills for overlap; extend one instead of duplicating.
3. Create `.pi/skills/<name>/SKILL.md`. The folder name equals `name`: lowercase letters, digits, hyphens only.
4. Frontmatter:
   ```
   ---
   name: <folder-name>
   description: Use when <trigger>. <What it does, one sentence.>
   ---
   ```
   The description decides when the skill loads, so make it specific about the trigger and keep it under ~300 characters.
5. Body: numbered steps in imperative voice, with a verification step and a defined output. Include stop conditions ("if X, stop and ask"). Target 20-60 lines. Put long reference material in a sibling file (e.g. `references/foo.md`) and link to it, and put scripts for deterministic work in `scripts/`.
6. Derive steps from what actually worked in this repo (commands, paths, gotchas) rather than generic advice.
7. Add the skill name to the skills line in AGENTS.md, and tell the user how to invoke it (`/skill:<name>`).
8. Dry-run it mentally against one recent real task and fix gaps.
