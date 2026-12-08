**Their words:**

yeah, just make it more generic, aka just nsit-demo? wdyt?

**What I did:**

- I agreed. The recording scripts now look for the demo copy in a folder called `nsit-demo` next to this repo, worked out from where the repo sits, or wherever `NSIT_DEMO_DIR` points.
- A recording was running and reloads `env.sh` at every scene, so I first tested the change on a temporary copy in the same folder. It resolved to the same demo folder. Only then did I apply it.
- No file outside the work log mentions the personal folder layout any more. Earlier commits still have the old path in their history.

**Files changed:** `demo/video/env.sh`, `demo/video/record.py`, this entry.

**Where it stands:** Done. The scenes are still recording.
