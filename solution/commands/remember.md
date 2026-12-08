---
description: Remember a decision, convention or lesson for this project, with who, when, why and where it applies
argument-hint: <what to remember, and why>
---
Record this in the project memory with the `nsit` command (it is on your PATH):

$ARGUMENTS

- Write the rule as one short imperative line; put the reason in `--why` (use "not stated" if there is none).
- Scope it as narrowly as it was meant: `--paths` for files or folders, `--when-command` for a shell command, `--when-prompt` for a kind of task. Leave them out only if it applies to the whole project.
- If it is temporary, add `--until` (`merged:<branch>`, `after:YYYY-MM-DD`, `today`, `version:<x.y.z>`, `tag:<glob>`, `gone:<path>`, `exists:<path>`, `session`).
- If it forbids an action, add `--block-command`, `--block-content` or `--block-edit` so a repeat break can be blocked.
- If `nsit` says a similar rule exists, decide: `--replaces <id>` if this changes it, otherwise `--force`.
- If it contradicts a line in CLAUDE.md, edit that line in place instead of keeping two versions.

Then show the person what was saved and where.
