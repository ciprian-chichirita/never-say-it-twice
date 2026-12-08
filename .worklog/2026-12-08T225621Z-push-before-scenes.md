**Their words:**

dont I need to push before running the scenes? because u always get the code withput the fixes?

**What I did:**

- I checked how the scenes load the plugin. Scenes 1–6 start Claude Code with `--plugin-dir` pointing at this local checkout, so they always run the latest local code, fixes included, with no push needed.
- Scene 0 installs from GitHub, so it gets whatever is pushed. I asked them to push now, before I record it.

**Files changed:** this entry.

**Where it stands:** Waiting for their push before scene 0. Scenes 1–6 are recording.
