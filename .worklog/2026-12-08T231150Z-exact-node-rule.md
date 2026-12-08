**Their words:**

(none since my last entry)

**What I did:**

- Scene 4 stopped a third time on the same approval prompt. Claude checks `package.json`'s scripts with `node -e …` before running the tests, whatever the wording. Each time the tape pressed nothing.
- I allowed exactly that one command, character for character. It only prints the scripts, and `node` in general is still not allowed.
- I turned the recording's `claude` alias into a shell function so the quoting works. It also lets scene 0 replace it with a plain `claude`.
- I started scenes 4–6 again.

**Files changed:** `demo/video/env.sh`, this entry.

**Where it stands:** Not finished. Scenes 4–6 are recording.
