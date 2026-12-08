#!/usr/bin/env python3
"""Turns the recorded scenes (out/sceneN.mp4, from record.py) into the demo video: a title card per job, a spoken
narration (macOS `say`) and burned-in subtitles in a strip under the terminal, then everything joined into
demo/video/never-say-it-twice.mp4 and one GIF per job in demo/gifs/. Needs ffmpeg and Google Chrome (for the text).
Run: python3 demo/video/build.py"""
import json
import os
import shutil
import subprocess
import tempfile
from html import escape

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
GIFS = os.path.join(HERE, "..", "gifs")
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
VOICE, RATE = "Daniel", "195"
W, H, STRIP = 1400, 860, 120     # terminal size from record.py, plus the subtitle strip under it
FPS = 30
SPEED = float(os.environ.get("NSIT_SPEED", "1.6"))  # the terminal footage plays this much faster; the voice does not
CARD = 2.2                                          # seconds for each job's title card

# (seconds into the scene, what is said and shown). Times are placed by hand after watching each recording.
TITLE = ("Never say it twice", "A Claude Code plugin that gives Claude a project memory",
         "Never say it twice: a project memory for Claude Code. Every scene is a real session. Only the waiting is cut.")
SCENES = json.load(open(os.path.join(HERE, "narration.json")))
OUTRO = ("Rules live in the repo, as plain Markdown",
         "who · when · why · where · until · how often broken — no secrets, no model or network calls",
         "Rules live in the repo as plain Markdown. No secrets kept, no model or network calls. Never say it twice.")


def run(*a):
    subprocess.run(list(a), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout
    return float(out.strip())


def speak(text, path):
    aiff = path + ".aiff"
    run("say", "-v", VOICE, "-r", RATE, "-o", aiff, text)
    run("ffmpeg", "-y", "-i", aiff, "-ar", "48000", "-ac", "2", path)
    os.remove(aiff)
    return duration(path)


def render(html, size, path, tmp):
    page = os.path.join(tmp, "page.html")
    with open(page, "w") as f:
        f.write(html)
    run(CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--user-data-dir=" + os.path.join(tmp, "chrome"),
        "--default-background-color=00000000", "--window-size=%d,%d" % size, "--screenshot=" + path, "file://" + page)


FONT = "font-family:-apple-system,BlinkMacSystemFont,Helvetica Neue,sans-serif;"


def subtitle_png(text, path, tmp):
    render("<html><body style='margin:0;background:#0b0b0b;width:%dpx;height:%dpx;display:flex;align-items:center;justify-content:center'>"
           "<div style='%scolor:#fff;font-size:30px;line-height:1.3;text-align:center;max-width:1260px'>%s</div></body></html>"
           % (W, STRIP, FONT, escape(text)), (W, STRIP), path, tmp)


def card_png(title, sub, path, tmp, kicker=""):
    render("<html><body style='margin:0;background:#171717;width:%dpx;height:%dpx;display:flex;flex-direction:column;align-items:center;"
           "justify-content:center;%s'><div style='color:#d97757;font-size:28px;letter-spacing:2px;margin-bottom:18px'>%s</div>"
           "<div style='color:#fff;font-size:64px;font-weight:700'>%s</div><div style='color:#a3a3a3;font-size:30px;margin-top:22px;"
           "max-width:1200px;text-align:center'>%s</div></body></html>" % (W, H + STRIP, FONT, escape(kicker), escape(title), escape(sub)),
           (W, H + STRIP), path, tmp)


def card_clip(title, sub, speech, path, tmp, kicker=""):
    png, wav = path + ".png", path + ".wav"
    card_png(title, sub, png, tmp, kicker)
    if speech:
        d = speak(speech, wav) + 0.8
    else:  # a silent card: the scene's first line introduces it
        d = CARD
        run("ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "%.2f" % d, wav)
    run("ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", png, "-i", wav, "-filter_complex", "[1:a]apad[a]",
        "-map", "0:v", "-map", "[a]", "-t", "%.2f" % d, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-ar", "48000", path)


def scene_clip(n, scene, path, tmp):
    """The recording, with each narration line spoken at its moment and shown as a subtitle in the strip below. When a
    line needs longer than the footage gives it, that frame is held until the line ends, so voice and picture stay in step."""
    src = os.path.join(OUT, "scene%d.mp4" % n)
    vd = duration(src) / SPEED
    lines = []
    for i, (t, text) in enumerate(scene["lines"]):
        wav = os.path.join(tmp, "s%d_%d.wav" % (n, i))
        png = os.path.join(tmp, "s%d_%d.png" % (n, i))
        lines.append((min(float(t) / SPEED, vd), speak(text, wav) + 0.4, wav, png))
        subtitle_png(text, png, tmp)
    # segments of footage: [0, first line), then one per line, each held long enough for its line
    cuts = [0.0] + [l[0] for l in lines] + [vd]
    segs = []  # (footage start, footage end, hold, line index or None)
    if cuts[1] > 0.05:
        segs.append((0.0, cuts[1], 0.0, None))
    for i, (start, need, _, _) in enumerate(lines):
        a, b = start, cuts[i + 2]
        segs.append((a, b, max(0.0, need - (b - a)), i))
    segs[-1] = segs[-1][:2] + (segs[-1][2] + 1.0,) + segs[-1][3:]  # a last moment to read
    inputs = ["-i", src]
    for _, _, wav, png in lines:
        inputs += ["-i", wav, "-loop", "1", "-framerate", str(FPS), "-i", png]
    f = ["[0:v]setpts=PTS/%s,split=%d%s" % (SPEED, len(segs), "".join("[c%d]" % k for k in range(len(segs))))]
    for k, (a, b, hold, _) in enumerate(segs):
        f.append("[c%d]trim=start=%.3f:end=%.3f,setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=%.3f[g%d]" % (k, a, b, hold, k))
    f.append("%sconcat=n=%d:v=1:a=0,pad=%d:%d:0:0:color=0x0b0b0b[v0]" % ("".join("[g%d]" % k for k in range(len(segs))), len(segs), W, H + STRIP))
    t, at = 0.0, {}
    for a, b, hold, li in segs:
        if li is not None:
            at[li] = (t, t + (b - a) + hold)
        t += (b - a) + hold
    total = t
    audio = []
    for i in range(len(lines)):
        st, en = at[i]
        f.append("[v%d][%d:v]overlay=0:%d:enable='between(t,%.2f,%.2f)'[v%d]" % (i, 2 + 2 * i, H, st, en, i + 1))
        f.append("[%d:a]adelay=%d|%d[a%d]" % (1 + 2 * i, st * 1000, st * 1000, i))
        audio.append("[a%d]" % i)
    f.append("%samix=inputs=%d:normalize=0,apad[aout]" % ("".join(audio), len(audio)))
    run("ffmpeg", "-y", *inputs, "-filter_complex", ";".join(f), "-map", "[v%d]" % len(lines), "-map", "[aout]",
        "-t", "%.2f" % total, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", str(FPS), "-c:a", "aac", "-ar", "48000", path)


def gif(src, path, speed):
    pal = path + ".palette.png"
    vf = "setpts=PTS/%s,fps=10,scale=980:-1:flags=lanczos" % speed
    run("ffmpeg", "-y", "-i", src, "-vf", vf + ",palettegen=max_colors=64", pal)
    run("ffmpeg", "-y", "-i", src, "-i", pal, "-lavfi", vf + "[x];[x][1:v]paletteuse=dither=none", path)
    os.remove(pal)


def main():
    tmp = tempfile.mkdtemp(prefix="nsit-video-")
    os.makedirs(GIFS, exist_ok=True)
    try:
        parts = [os.path.join(tmp, "00_title.mp4")]
        card_clip(TITLE[0], TITLE[1], TITLE[2], parts[0], tmp)
        for scene in SCENES:
            n = scene["scene"]
            if not os.path.exists(os.path.join(OUT, "scene%d.mp4" % n)):
                print("scene %d: not recorded, skipped" % n)
                continue
            card = os.path.join(tmp, "%02d_card.mp4" % n)
            card_clip(scene["title"], scene["sub"], None, card, tmp, kicker=scene["kicker"])
            clip = os.path.join(tmp, "%02d_scene.mp4" % n)
            scene_clip(n, scene, clip, tmp)
            parts += [card, clip]
            gif(clip, os.path.join(GIFS, "job%d.gif" % n if n else "install.gif"), scene.get("gif_speed", "1"))
            print("scene %d: %.1fs" % (n, duration(card) + duration(clip)), flush=True)
        parts.append(os.path.join(tmp, "99_outro.mp4"))
        card_clip(OUTRO[0], OUTRO[1], OUTRO[2], parts[-1], tmp)
        lst = os.path.join(tmp, "list.txt")
        with open(lst, "w") as f:
            f.write("".join("file '%s'\n" % p for p in parts))
        final = os.path.join(HERE, "never-say-it-twice.mp4")
        run("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", final)
        print("%s  %.1fs" % (final, duration(final)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
