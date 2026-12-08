**Their words:**

and maybe change the speed? wdyt?

(Answers to my questions: "Cut cards + add 'where it's kept' (Recommended)"; "1.5×, voice 205, trim install (Recommended)".)

**What I did:**

- As they chose, I removed every title, job and closing card, so the video is screen recording only, as the brief asks. Each scene's first spoken line now names its job.
- I recorded a new final scene, using shell commands only. It lists `.claude/nsit/rules` and `retired/`, shows one rule file (who, when, why, their words, where, enforcement, breaks) and the retired Modal freeze with its reason. A last line points to the with/without eval in the README.
- On speed: I measured footage at 1.6× (2:55), 1.5× (2:59.8) and 1.4× (3:08). As they chose, it now plays at 1.5× with the voice at 205 words a minute. I cut the slash-command menu moment from the install scene, using a new option that cuts a time range and shifts the narration to match. The final length is 2:56. I checked frames around the cut and across the video.
- I updated the README (length, speed, the "where it went" GIF) and remade all the GIFs. Tests pass.

**Files changed:** `demo/video/never-say-it-twice.mp4`, `demo/gifs/*.gif` (new: `where-it-went.gif`), `demo/video/build.py`, `demo/video/record.py`, `demo/video/narration.json`, `README.md`, this entry.

**Where it stands:** Done on my side. Waiting for them to push, upload the video and submit the form.
