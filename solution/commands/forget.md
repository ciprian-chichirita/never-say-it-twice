---
description: End a rule in this project's memory (it moves to .claude/nsit/retired/ with the reason)
argument-hint: <which rule, and why it no longer applies>
---
The person wants this rule to stop applying: $ARGUMENTS

Run `nsit list` to find its id, then `nsit retire <id> --reason "<their reason>"`. If several rules could match, ask which one. Tell them what was retired.
