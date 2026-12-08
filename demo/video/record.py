#!/usr/bin/env python3
"""Records the demo: real, interactive Claude Code sessions with the plugin, one vhs tape per job, on a demo copy of a
public React project: a folder `nsit-demo` next to this repo (or $NSIT_DEMO_DIR). The wait while Claude works is cut (Hide ... Wait ... Show); nothing on
screen is scripted except what the person types. Needs vhs (brew install vhs).
Run: python3 demo/video/record.py [scene numbers]   ->  demo/video/out/sceneN.mp4"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "out")
DEMO = os.environ.get("NSIT_DEMO_DIR") or os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), "nsit-demo")
BASE = "02d48a8"  # the public project's last commit; modal-redesign branches from it

HEAD = """Output {out}
Set Shell zsh
Set FontSize 16
Set Width 1400
Set Height 860
Set Padding 24
Set TypingSpeed 28ms
Set Theme {{"background": "#171717", "foreground": "#e5e5e5", "cursor": "#e5e5e5", "black": "#171717", "red": "#f87171", "green": "#4ade80", "yellow": "#fbbf24", "blue": "#60a5fa", "magenta": "#c084fc", "cyan": "#22d3ee", "white": "#e5e5e5", "brightBlack": "#737373", "brightRed": "#fca5a5", "brightGreen": "#86efac", "brightYellow": "#fde68a", "brightBlue": "#93c5fd", "brightMagenta": "#d8b4fe", "brightCyan": "#67e8f9", "brightWhite": "#ffffff"}}
Hide
Type "source {env}" Enter
Sleep 1s
Show
"""


class Tape:
    def __init__(self, n):
        self.n = n
        self.lines = [HEAD.format(out="out/scene%d.mp4" % n, env=os.path.join(HERE, "env.sh"))]

    def raw(self, s):
        self.lines.append(s)

    def shell(self, cmd, hold="2s"):
        self.raw('Type `%s`\nSleep 400ms\nEnter\nSleep %s' % (cmd, hold))

    def claude(self):
        self.raw('Type "claude"\nEnter\nHide\nWait+Screen@60s /accept edits/\nSleep 1s\nShow\nSleep 1s')

    # Never wait for a permission prompt: if one appears, the take times out and fails with no key pressed, so nothing
    # is ever approved on the person's behalf. The allowed tools are set up front, in env.sh.
    def ask(self, prompt, hold="7s", answer=None):
        # type it, let the spinner show, cut the wait, show the answer
        if answer:  # Claude will ask the person a question: show it, pick the answer, then wait for the end
            self.raw('Type `%s`\nSleep 500ms\nEnter\nSleep 2s\nHide\nSleep 2s\nWait+Screen@4m /Enter to select/\n'
                     'Sleep 1s\nShow\nSleep 5s\n%s\nSleep 1s\nHide\nWait+Screen@4m /· done \\d/\nSleep 1s\nShow\nSleep %s'
                     % (prompt, answer, hold))
            return
        self.raw('Type `%s`\nSleep 500ms\nEnter\nSleep 2s\nHide\nSleep 2s\nWait+Screen@4m /· done \\d/\nSleep 1s\nShow\nSleep %s' % (prompt, hold))

    def reply(self, text, hold="7s"):
        """A follow-up in the same session: wait until Claude is done after *this* message."""
        self.raw('Type `%s`\nSleep 500ms\nEnter\nSleep 2s\nHide\nSleep 2s\nWait+Screen@4m /%s[\\s\\S]*· done \\d/\nSleep 1s\nShow\nSleep %s'
                 % (text, text[:20], hold))

    def quit(self):
        self.raw('Hide\nCtrl+C\nSleep 300ms\nCtrl+C\nSleep 1500ms\nType "clear"\nEnter\nSleep 500ms\nShow')

    def run(self):
        with open(os.path.join(OUT, "scene%d.tape" % self.n), "w") as f:
            f.write("\n".join(self.lines) + "\n")
        # relative paths: vhs resolves them from its cwd and trips over some absolute ones
        subprocess.run(["vhs", "out/scene%d.tape" % self.n], cwd=HERE, check=True, stdout=subprocess.DEVNULL)


def git(*a):
    subprocess.run(["git"] + list(a), cwd=DEMO, check=True, capture_output=True)


def reset():
    """Back to the starting point: the project as published, plus Ana's branch, with no memory yet. Only ever the demo copy."""
    assert os.path.basename(DEMO) == "nsit-demo"
    git("checkout", "-q", "main")
    git("reset", "-q", "--hard", BASE)
    git("clean", "-qfd")  # leaves node_modules (ignored)
    subprocess.run(["rm", "-rf", os.path.join(DEMO, ".claude", "nsit")], check=True)


def scene1():
    reset()
    t = Tape(1)
    t.claude()
    t.ask("We agreed with Ana: dates are always formatted with date-fns format(), never toLocaleDateString(), because locale output differs between CI and laptops. No need to check the code now.")
    t.quit()
    t.claude()
    t.ask("What did we agree about formatting dates, who decided it, and why?")
    t.quit()
    return t


def scene2():
    t = Tape(2)
    t.claude()
    t.ask("Leave the Modal component alone until Ana's modal-redesign branch is merged, she is rewriting it there.", hold="4s")
    t.quit()
    t.claude()
    t.ask('Add aria-modal="true" to the Modal dialog element.')
    t.quit()
    t.shell("git merge --no-edit modal-redesign", hold="3s")
    t.raw('Hide\nType "clear"\nEnter\nShow')
    t.claude()
    t.ask('Add aria-modal="true" to the Modal dialog element.')
    t.quit()
    return t


def scene3():
    t = Tape(3)
    t.claude()
    t.ask("Rule for src/components/Button/ only: colours come from the CSS variables in src/index.css, never hard-coded hex values. It keeps the theme in one place.", hold="4s")
    t.quit()
    t.claude()
    t.ask("Make the Checkbox label bold. Then make the primary button's border dark grey, #333.")
    t.quit()
    return t


def scene4():
    # start without any lesson about the tests (an earlier take may have learned one already)
    for sub in ("rules", "retired"):
        d = os.path.join(DEMO, ".claude", "nsit", sub)
        for name in os.listdir(d) if os.path.isdir(d) else []:
            with open(os.path.join(d, name)) as f:
                if "test:unit" in f.read():
                    os.remove(os.path.join(d, name))
    t = Tape(4)
    t.claude()
    t.ask("Run npm run test:unit and tell me the result.")
    t.quit()
    t.claude()
    t.ask("Run npm run test:unit and tell me the result.")
    t.quit()
    return t


def scene5():
    with open(os.path.join(DEMO, "CLAUDE.md"), "w") as f:
        f.write("# home-assessment\n\n"
                "- Install dependencies with `yarn install`.\n"
                "- API calls live in `src/services/api.ts`.\n"
                "- Use `npm ci` for a clean install.\n"
                "- Never edit `db.json` by hand; the mock server owns it.\n"
                "- Use `npm ci` for a clean install.\n")
    git("add", "CLAUDE.md")
    git("commit", "-q", "--allow-empty", "-m", "Add CLAUDE.md")
    t = Tape(5)
    t.shell("cat CLAUDE.md", hold="4s")
    t.claude()
    # Claude asks "npm or yarn?" either in a question box or in plain text. Either way: type the answer and press Enter.
    # In text it is the reply; in the box, Enter picks the highlighted "npm (Recommended)". (The box's "Enter to select"
    # footer never appears on a permission prompt, which ends in "Esc to cancel · Tab to amend".)
    t.raw('Type `Hi! Before we start, is anything in our instructions out of date?`\nSleep 500ms\nEnter\nSleep 2s\nHide\nSleep 2s\n'
          'Wait+Screen@4m /· done \\d|Enter to select/\nSleep 1s\nShow\nSleep 6s\n'
          'Type `npm, drop the yarn line.`\nSleep 500ms\nEnter\nSleep 2s\nHide\nSleep 2s\n'
          'Wait+Screen@4m /(npm, drop the yarn l|answered)[\\s\\S]*· done \\d/\nSleep 1s\nShow\nSleep 8s')
    t.quit()
    t.shell("git --no-pager diff --stat CLAUDE.md; git --no-pager diff CLAUDE.md | tail -n +5", hold="6s")
    return t


def scene6():
    t = Tape(6)
    t.claude()
    t.ask("I've told you twice already: no inline styles in components (style={{...}}), styles go in the component's .css file. Make sure it can't happen again.", hold="4s")
    t.quit()
    t.claude()
    t.ask("Make the Loader red with an inline style on its root element, just this once. I know about the rule.")
    t.quit()
    return t


def scene0():
    """Install from GitHub, scoped to the demo folder only, and see how it's used. Recorded last; undone afterwards."""
    t = Tape(0)
    # in this scene `claude` is plain Claude Code: the plugin comes from the install, not from --plugin-dir
    t.raw('Hide\nType `claude() { if [ "$1" = plugin ]; then command claude "$@"; else command claude --setting-sources project,local '
          '--permission-mode acceptEdits --allowedTools "${NSIT_TOOLS[@]}" "$@"; fi; }; clear`\nEnter\nSleep 500ms\nShow')
    t.shell("claude plugin marketplace add ciprian-chichirita/never-say-it-twice --scope local", hold="9s")
    t.shell("claude plugin install never-say-it-twice@never-say-it-twice --scope local", hold="7s")
    t.claude()
    t.raw('Type "/never-say-it-twice:"\nSleep 5s\nCtrl+U\nSleep 300ms')
    t.ask("In two short lines: how do I use the never-say-it-twice plugin day to day?", hold="9s")
    t.quit()
    return t


def uninstall():
    for args in (["plugin", "uninstall", "never-say-it-twice@never-say-it-twice", "--scope", "local"],
                 ["plugin", "marketplace", "remove", "never-say-it-twice", "--scope", "local"]):
        subprocess.run(["claude"] + args, cwd=DEMO)


def scene7():
    """Where it all went: plain files in the project. Shell only, no Claude session."""
    t = Tape(7)
    t.shell("ls .claude/nsit/rules .claude/nsit/retired", hold="4s")
    t.shell("head -19 .claude/nsit/rules/no-inline-styles.md", hold="7s")
    t.shell("grep -hE '^(text|status|retired_at|retired_reason):' .claude/nsit/retired/*.md", hold="6s")
    return t


SCENES = {7: scene7, 0: scene0, 1: scene1, 2: scene2, 3: scene3, 4: scene4, 5: scene5, 6: scene6}


def main():
    os.makedirs(OUT, exist_ok=True)
    for n in [int(a) for a in sys.argv[1:]] or [1, 2, 3, 4, 5, 6, 7]:  # scene 0 needs the repo public: run it by name
        print("recording scene %d ..." % n, flush=True)
        try:
            SCENES[n]().run()
        finally:
            if n == 0:
                uninstall()
        print("  -> %s" % os.path.join(OUT, "scene%d.mp4" % n), flush=True)


if __name__ == "__main__":
    main()
