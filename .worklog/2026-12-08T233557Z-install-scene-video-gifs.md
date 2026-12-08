**Their words:**

pushed, go ahead with scene 0

**What I did:**

- I checked that their push arrived, then gave the install scene the same read-only allowed commands as the other scenes.
- I recorded scene 0. It installs the plugin from their public GitHub repo with `--scope local` in the demo folder, shows the slash commands, and asks Claude how to use the plugin day to day. Right after recording, the script uninstalled the plugin and removed the marketplace. Their own marketplace list is unchanged.
- I built the video. The first builds ran 3:13, then 3:01, so I made these changes:
  - The footage plays 1.4×, then 1.6× faster; the voice doesn't speed up.
  - The job cards are silent and 2.2 seconds long.
  - The narration lines are tightened.
  - Where a line needs longer than its footage, the frame now holds until the line ends, because frame checks had shown subtitles drifting behind the picture.
- The final video is 2:53 at 1400×980, with voice peaks around −4 dB. I checked frames from every scene for subtitle sync.
- The GIFs were first sped up twice. I fixed that, so each job's GIF now plays at the video's pace, with subtitles.
- I updated the README with the install commands (including `--scope local`), how to use the plugin, the video link and the GIFs. The animated SVGs stay as "Step by step".
- Tests pass and `./check` passes.

**Files changed:** `demo/video/never-say-it-twice.mp4`, `demo/gifs/*.gif`, `demo/video/build.py`, `demo/video/record.py`, `demo/video/narration.json`, `README.md`, this entry.

**Where it stands:** Done on my side. Waiting for them to push and to submit the form with the video.
