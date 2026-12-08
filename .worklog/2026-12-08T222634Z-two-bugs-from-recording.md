**Their words:**

(none since my last entry)

**What I did:**

- The first full recording stopped at scene 3. Claude ran a `grep` that wasn't on the allowed list, and Claude Code asked for approval. I left the prompt alone and the recording timed out. I added read-only commands to the recording's allowed list, and a prompt now ends the wait at once instead of after 6 minutes.
- Checking scenes 1 and 2 turned up two real bugs, which I fixed, with tests (34 pass):
  - A rule set to end when a branch is merged didn't end after a fast-forward merge. The rule now notes where main was when it was made. It ends once the branch's own commits are in main, and never for a branch with no commits of its own.
  - The `nsit` command that Claude runs in Bash doesn't get the plugin's data-folder variable, so rules lost the session id and the person's words. The hooks now also keep a copy where the command can always find it.
- I added scene 0, "Install and use": install from GitHub scoped to the demo folder, show the slash commands, ask Claude how to use the plugin. The install is undone after recording.
- I checked that they pushed and made the repo public. `origin/main` is there and the marketplace file is on GitHub.
- All six scenes are being re-recorded from a clean start.

**Files changed:** `solution/lib/nsit.py`, `tests/test_nsit.py`, `demo/job*.svg`, `demo/video/record.py`, `demo/video/build.py`, `demo/video/narration.json`, `demo/video/env.sh`, this entry.

**Where it stands:** Not finished. The six scenes are recording. Scene 0 and the video build come after, and they'll need to push again at the end.
