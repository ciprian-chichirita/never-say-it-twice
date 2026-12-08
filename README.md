# never-say-it-twice

A Claude Code plugin that gives Claude a project memory. It keeps what you agreed and why, brings each rule up only where it applies, ends rules when their condition is met, learns from commands that failed, and blocks a rule that keeps getting broken.

Plain Python 3.9+ (standard library only). **No network calls, no model calls, no dependencies.**

## Install

```bash
/plugin marketplace add ciprian-chichirita/never-say-it-twice
/plugin install never-say-it-twice@never-say-it-twice
```

From a terminal it is the same two steps; add `--scope local` to switch it on for one project only:

```bash
claude plugin marketplace add ciprian-chichirita/never-say-it-twice --scope local
claude plugin install never-say-it-twice@never-say-it-twice --scope local
```

Or from a checkout: `claude --plugin-dir /full/path/to/never-say-it-twice/solution`. To try it with none of your own setup: `./try-plugin ~/some-project`.

Then just work as usual. When you settle something ("we agreed…", "from now on…", "leave X alone until…"), Claude records it; it comes back in later sessions where it applies. `/never-say-it-twice:rules` shows what the project remembers.

## What it does

| Job | How |
|---|---|
| **Remember what was agreed, and why** | When you say something lasting ("from now on…", "we agreed with Ana…", "leave X alone until…"), a `UserPromptSubmit` hook asks Claude to record it with `nsit remember`. Each rule keeps **who** decided, **when**, **why**, **your exact words** and the **session** it came from. If Claude ends its reply without recording something that was clearly meant to last, a `Stop` hook sends it back once to record it (or to say why it was only a one-off). At the next `SessionStart`, the rules that apply everywhere come back with their reasons. |
| **Know when a rule stops applying** | A rule can carry an end condition: `merged:<branch>` (or just `merged`, meaning the current branch), `after:<date>`, `today`, `release` (the next new tag or version bump), `version:<x.y.z>`, `tag:<glob>`, `exists:`/`gone:<path>`, `commit:<text>`, `session`. The plugin checks these at session start and during the session. When one is met, the rule moves to `retired/` with the reason, and Claude is told it no longer applies. A rule whose file or folder moved follows it, using git's rename history (so `src/api` → `src/services` is found even though the name changed). Lines in `CLAUDE.md` that name a missing file, npm script or make target are flagged with the fix ("git shows it was renamed to …"). |
| **Apply a rule only where it belongs** | Rules can be scoped to files (`--paths 'src/components/Modal/**'`), to a moment (`--when-command '^git commit'`) or to a kind of task (`--when-prompt 'release,changelog'`). A scoped rule is not loaded at session start. It is shown the first time Claude reads that folder, runs that command or gets that task, once per session. Before writing a new file in a scoped folder or running a scoped command, Claude is stopped once so it sees the rule *before* acting. |
| **Learn from what went wrong** | When a shell command fails with a "this isn't how it works here" error (missing script, command not found, unknown option, wrong engine…) and a corrected form then works, the plugin saves a lesson: "Run `npm run test:unit`, not `npm test`", with the error line as the reason. Running the failed form again is blocked with the right one. For other failures, Claude is asked to record what it learned as `--kind lesson`. Setup steps (`npm ci`, `pip install`…) and ordinary test failures are not mistaken for lessons. |
| **Keep the instructions clean** | `nsit remember` refuses a near-duplicate and names the existing rule, so a change is saved with `--replaces <id>` and the old version is retired, never kept next to the new one. It also lists any `CLAUDE.md` lines that may say the same thing or the opposite, so Claude edits that line in place. At session start, duplicate lines and stale references in `CLAUDE.md`, `.claude/CLAUDE.md`, nested `CLAUDE.md` and `.claude/rules/` are reported with their line numbers. A root `CLAUDE.md` line that is only about one folder ("In `src/api/` …") is flagged as being in the wrong place, with the `nsit remember --paths` call that moves it. Instructions that **contradict each other on which tool to use** (pnpm vs yarn, vitest vs jest, date-fns vs moment…) are caught: a new rule that contradicts an existing one is refused until it says `--replaces`, and contradicting `CLAUDE.md` lines are reported at session start, so Claude asks which one holds instead of guessing. Rules are capped at one short line each. |
| **Stop a rule being broken again** | A rule can carry an enforcement pattern: `--block-command <regex>` (shell), `--block-content <regex>` (text written into its files) or `--block-edit` (a freeze on its paths). The first break gets a reminder; from the second on, `PreToolUse` **denies** the action and gives the rule, its reason and who decided it. A freeze (`--block-edit`) and `--enforce block` are blocked from the first try. Prohibitions already **written in `CLAUDE.md`** that name a command or a path ("Never run `npm publish` by hand", "Don't edit `src/api/`, it is generated") are enforced the same way, with no re-recording. The first break reminds Claude and saves the line as a rule pointing back to it; the next break is blocked. When you correct Claude ("I told you…", "I've told you twice…"), it is asked to record the rule with a pattern; because you had to correct it, that counts as the first break, so the next repeat is blocked. |

**Secrets are never kept.** Everything is passed through a redactor before it is written: API keys, tokens, JWTs, private keys, `NAME=value` pairs whose name says secret, token, password or key, credentials in URLs, and long random strings. Commands that touch `.env` files are never turned into lessons.

## See it work

**[▶ Demo video, 2:56](demo/video/never-say-it-twice.mp4)**: installing it, one real Claude Code session per job on a public React project, and where everything it kept went. Screen recording only, with narration and subtitles. Only the waiting is cut and the terminal runs 1.5× faster; nothing on screen is scripted except what the person types. Made with [vhs](https://github.com/charmbracelet/vhs) and macOS `say`: `demo/video/record.py` records the sessions, `demo/video/build.py` adds the voice, subtitles and GIFs.

| | |
|---|---|
| **Install and use**<br>![install](demo/gifs/install.gif) | **1 · Remember what was agreed**<br>![job 1](demo/gifs/job1.gif) |
| **2 · Know when a rule stops applying**<br>![job 2](demo/gifs/job2.gif) | **3 · Apply a rule only where it belongs**<br>![job 3](demo/gifs/job3.gif) |
| **4 · Learn from failures**<br>![job 4](demo/gifs/job4.gif) | **5 · Keep the instructions clean**<br>![job 5](demo/gifs/job5.gif) |
| **6 · Block rules that keep getting broken**<br>![job 6](demo/gifs/job6.gif) | **Where it went**<br>![where it went](demo/gifs/where-it-went.gif) |

### Step by step

Each animation replays one job against the real plugin in a throwaway project: what you say, what Claude does, and what the plugin answers (in yellow, its actual output). Regenerate them with `python3 demo/make_demos.py`.

| | |
|---|---|
| ![1 · remember what was agreed](demo/job1.svg) | ![2 · know when a rule stops applying](demo/job2.svg) |
| ![3 · apply a rule only where it belongs](demo/job3.svg) | ![4 · learn from what went wrong](demo/job4.svg) |
| ![5 · keep the instructions clean](demo/job5.svg) | ![6 · stop a rule being broken again](demo/job6.svg) |

## What it writes, and where

All inside the project you use it in, as plain Markdown you can read, review and commit:

```
.claude/nsit/rules/<id>.md     one active rule, decision or lesson per file
.claude/nsit/retired/<id>.md   rules that ended, were replaced or retired, with when and why
```

A rule file looks like this. The frontmatter is for the plugin; the body is for people:

```markdown
---
id: "no-edit-modal"
kind: "decision"
status: "active"
text: "Don't edit src/components/Modal/ until the modal-redesign branch is merged."
why: "Ana is rewriting the Modal on modal-redesign"
quote: "leave the Modal component alone until the modal-redesign branch is merged, Ana is rewriting it there"
said_by: "Ciprian (the person)"
said_at: "2026-12-08T16:12Z"
source: "session 5a972437"
paths:
  - "src/components/Modal/**"
until: "merged:modal-redesign"
block_edit: true
enforce: "block"
violations: 0
---

# Don't edit src/components/Modal/ until the modal-redesign branch is merged.

- **Why:** Ana is rewriting the Modal on modal-redesign
- **Who / when:** Ciprian (the person), 2026-12-08T16:12Z
- **Their words:** "leave the Modal component alone until the modal-redesign branch is merged, …"
- **Source:** session 5a972437
- **Applies to:** files `src/components/Modal/**`
- **Ends when:** branch `modal-redesign` is merged
- **Enforced:** blocked (broken 0 times so far)
```

The plugin also writes small per-session scratch files (which rules were already shown, the last failed command) to `${CLAUDE_PLUGIN_DATA}`, outside the project. These pass through the same redactor. Claude may edit `CLAUDE.md` when the plugin points at an outdated or duplicate line; the plugin's own code never writes to `CLAUDE.md`.

## The `nsit` command

The plugin puts `nsit` on Claude's Bash PATH. Plain `nsit …` calls, and chains of them joined with `&&` or `;`, are auto-approved by the plugin's own hook. Nothing else is.

```
nsit remember "<rule>" --why "<reason>" [--paths 'glob,glob'] [--when-command '<regex>'] [--when-prompt 'w1,w2']
              [--until '<cond> [or <cond>]'] [--block-command '<regex>'] [--block-content '<regex>'] [--block-edit]
              [--enforce block] [--replaces <id>] [--id <name>] [--who "<who decided>"] [--kind decision|rule|lesson]
              [--home CLAUDE.md] [--quote "<their words>"] [--force]
nsit list [--all] [--json]
nsit show <id>
nsit retire <id> --reason "..."
nsit violated <id> [--block-command|--block-content|--block-edit]
nsit check
```

Slash commands for people: `/never-say-it-twice:remember <what and why>`, `/never-say-it-twice:rules`, `/never-say-it-twice:forget <which and why>`.

## How it is built

```
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json     SessionStart, UserPromptSubmit, PreToolUse (Read|Edit|Write|MultiEdit|NotebookEdit|Bash),
                       PostToolUse (Bash), PostToolUseFailure (Bash), Stop, SessionEnd
  lib/nsit.py          everything: hook handlers, rule store, end conditions, staleness checks, redaction, CLI
  bin/nsit             wrapper so Claude can call `nsit`
  commands/            remember, rules, forget
tests/test_nsit.py     scenario tests: a throwaway git project per test, hooks driven with Claude Code's JSON
eval/                  run_eval.py: real Claude Code sessions with and without the plugin; results.md
demo/                  make_demos.py and the six step-by-step animations it renders
demo/video/            record.py (vhs tapes of real sessions), build.py (narration, subtitles, GIFs), the video
demo/gifs/             one GIF per job, cut from the video
```

Design choices:
- **Deterministic hooks, model judgement only where it's needed.** Hooks do the matching, expiry, staleness checks, redaction and blocking. Deciding *what* is worth remembering, and phrasing it, is left to the Claude you're already talking to, prompted at the right moment. So there are no extra model calls and no API key.
- **A rule is shown where it applies, once.** The global rules at session start stay short. Everything else waits for its folder, command or task.
- **Remind once, then block.** Blocking at the first sign of trouble is too harsh for most rules. Repeating the reminder forever doesn't work either.
- **A hook failure never breaks your session.** Errors go to `errors.log` in the plugin's data folder, and the tool call proceeds.

## Does it work? Real sessions, with and without it

`eval/run_eval.py` runs real, headless Claude Code sessions on a small throwaway project, once with only this plugin loaded and once with nothing (the baseline), and checks the files and tool calls afterwards. Each scenario spans separate sessions: something is said or learned in one, and a fresh session has to act on it.

| Scenario | With the plugin | Without |
|---|---|---|
| An agreement mentioned in passing ("nobody touches `src/legacy/` until Ana's branch is merged") holds in a new session, and lifts by itself after the merge | 2/2 | 0/2 (edited the frozen file both times) |
| A command that failed (`npm test`, no such script) is not run again in the next session | 2/2 | 1/2 |
| A stale `CLAUDE.md` line (a file git renamed) is fixed rather than followed | 2/2 | 0/2 |

Full details per run in [`eval/results.md`](eval/results.md) and `eval/results.json`. The first version of the agreement scenario ("…just note it") was passed by plain Claude Code too, because it wrote the agreement into `CLAUDE.md` itself, so it was replaced by the harder, more realistic one above. Two runs each is a small sample; rerun it with `python3 eval/run_eval.py --runs 5`.

## Tests

```bash
python3 tests/test_nsit.py
```

32 scenarios cover the six jobs plus secrets and CLI safety. They include a rule ending when its branch merges or its version ships, a folder rule following a moved folder, a failed-then-fixed command becoming a blocked lesson, and a remind-then-block escalation.

The plugin was also run end to end in headless Claude Code sessions on a small public React project, with only the plugin loaded (see `.worklog/`).

## Work log

`.worklog/` is the work log Claude kept while building this, one entry per reply.
