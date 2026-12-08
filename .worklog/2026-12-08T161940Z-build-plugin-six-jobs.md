**Their words:**

yes, go ahead I need to go swimming, can you handle this?

and dont use anything from my priovate repo or projects, ok?

dont forget to test after each step, then commit, I will do the push when I come back

maybe add a gif for each? wdyt

**What I did:**

- I created the private GitHub repo `ciprian-chichirita/never-say-it-twice`, pointed `origin` at it and kept the starter kit as a second remote named `starter`. I have not pushed anything; they will push.
- I cloned their public `home-assessment` repo next to this one to use as the test project. I used nothing from their private repos or other projects; all the code here is new.
- A helper agent read the public Claude Code docs on hooks, plugins and memory for me. It reported the hook event names, input and output fields, and the plugin layout.
- I built the plugin in `solution/`:
  - `lib/nsit.py`, Python standard library only, holds the rule store, the hook handlers, end conditions, staleness checks, the secret redactor and the `nsit` CLI.
  - `hooks/hooks.json` wires up SessionStart, UserPromptSubmit, PreToolUse, PostToolUse, PostToolUseFailure and SessionEnd.
  - `bin/nsit` is the wrapper Claude calls.
  - `commands/` holds three slash commands.
- I wrote `tests/test_nsit.py` (23 scenario tests driving the hooks with Claude Code's JSON) and ran them after every change. I ran `claude plugin validate` and `./check`.
- I ran five live headless Claude Code sessions on `home-assessment` with only the plugin loaded. They showed:
  - a decision with its reason was recorded;
  - the Modal freeze held in a later session;
  - Claude recorded a typecheck lesson;
  - stale `CLAUDE.md` lines were found and fixed in place;
  - the `/never-say-it-twice:rules` command worked;
  - there were no hook errors.
  Those runs also showed problems I then fixed: chained `nsit` calls hit a permission prompt, rule ids dropped "not", and the failure pairing was too loose.
- I set a git identity for this repo only, using their GitHub no-reply address, and committed after each step.
- For the GIF idea: no terminal recorder is installed, and I didn't install one. Instead I wrote `demo/make_demos.py`, which replays one scenario per job against the real plugin and renders animated SVGs, now shown in the README. Replaying them found four more issues, which I fixed.
- I replaced the README with the plugin's own: what it does, how to install it, and what it writes where.

**Files changed:** `.claude-plugin/marketplace.json`, `solution/.claude-plugin/plugin.json`, `solution/lib/nsit.py`, `solution/bin/nsit`, `solution/hooks/hooks.json`, `solution/commands/remember.md`, `solution/commands/rules.md`, `solution/commands/forget.md`, `tests/test_nsit.py`, `demo/make_demos.py`, `demo/job1.svg` to `demo/job6.svg`, `README.md`, this entry. In the test project `home-assessment` (not committed there): `CLAUDE.md`, `.claude/nsit/`, `node_modules/`.

**Where it stands:** The plugin is built, tested and committed locally, and `./check` passes. Waiting for them to:

- push;
- make the repo public before 9 Dec 09:00 CET;
- record the demo video;
- fill in the submission form.
