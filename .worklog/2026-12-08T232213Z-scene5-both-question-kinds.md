**Their words:**

(none since my last entry)

**What I did:**

- Scene 5 failed again, this time because Claude used the question box where last time it asked in plain text. I changed the tape so one step works for both.
  - It waits for "done" or for the question box.
  - Then it types "npm, drop the yarn line." and presses Enter. As text, that's the reply. In the box, Enter picks the highlighted "npm (Recommended)".
  - The box's "Enter to select" footer never appears on a permission prompt, which ends in "Esc to cancel · Tab to amend", so this can't approve anything.
- Recording scenes 5, 6, then 4.

**Files changed:** `demo/video/record.py`, this entry.

**Where it stands:** Not finished. Recording.
