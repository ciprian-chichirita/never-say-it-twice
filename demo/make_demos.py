#!/usr/bin/env python3
"""Replays one scenario per job against the real plugin (in a throwaway git project) and renders what happened
as an animated terminal SVG in demo/. Every plugin line shown is real output from the hooks and the CLI.
Run: python3 demo/make_demos.py"""
import json
import os
import sys
import textwrap
from html import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tests"))
from test_nsit import Project  # noqa: E402

WIDTH = 96          # characters per line
LINE_H = 19
STEP = 0.55         # seconds between lines


def wrap(text, indent=""):
    out = []
    for raw in text.splitlines() or [""]:
        out += textwrap.wrap(raw, WIDTH, subsequent_indent=indent + "  ") or [""]
    return out


class Reel:
    def __init__(self, title):
        self.title = title
        self.lines = []   # (kind, text)

    def say(self, text):
        self.lines += [("you", l) for l in wrap("you › " + text)]

    def act(self, text):
        self.lines += [("claude", l) for l in wrap("claude › " + text)]

    def plugin(self, text, keep=None):
        lines = [l for l in text.splitlines() if l.strip()]
        if keep:
            lines = [l for l in lines if any(k in l for k in keep)]
        for l in lines:
            self.lines += [("plugin", w) for w in wrap(l)]

    def note(self, text):
        self.lines += [("note", l) for l in wrap("— " + text)]

    def gap(self):
        self.lines.append(("gap", ""))

    def svg(self, path):
        colors = {"you": "#7dd3fc", "claude": "#e5e7eb", "plugin": "#fbbf24", "note": "#9ca3af", "gap": "#000"}
        h = 48 + LINE_H * (len(self.lines) + 1)
        w = int(WIDTH * 8.6) + 40
        total = STEP * len(self.lines) + 4
        rows = []
        for i, (kind, text) in enumerate(self.lines):
            start = i * STEP / total * 100
            rows.append(
                '<text x="20" y="%d" fill="%s" style="animation-delay:0s;animation-name:l%d">%s</text>'
                % (48 + LINE_H * i, colors[kind], i, escape(text).replace(" ", " ")))
            rows.append("<style>@keyframes l%d{0%%,%.2f%%{opacity:0}%.2f%%,100%%{opacity:1}}</style>" % (i, start, start + 0.01))
        body = "\n".join(rows)
        svg = """<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" font-family="ui-monospace,SFMono-Regular,Menlo,monospace" font-size="13">
<style>text{opacity:0;animation-duration:%.1fs;animation-iteration-count:infinite;animation-timing-function:step-end}</style>
<rect width="100%%" height="100%%" rx="8" fill="#111827"/>
<circle cx="18" cy="16" r="5" fill="#ef4444"/><circle cx="34" cy="16" r="5" fill="#f59e0b"/><circle cx="50" cy="16" r="5" fill="#22c55e"/>
<text x="70" y="20" fill="#9ca3af" style="opacity:1;animation:none">%s</text>
%s
</svg>
""" % (w, h, w, h, total, escape(self.title), body)
        with open(path, "w", encoding="utf-8") as f:
            f.write(svg)


def ctx(result):
    return result[0] or ""


def decision(result):
    return "%s: %s" % (result[1], result[2]) if result[1] else "(allowed)"


def job1(p):
    r = Reel("1 · remember what was agreed, and why")
    p.new_session("sess-mon-0001")
    prompt = "We agreed with Ana: dates are always formatted with date-fns format(), never toLocaleDateString, because locale output differs between CI and laptops."
    r.say(prompt)
    r.plugin(ctx(p.hook("UserPromptSubmit", prompt=prompt)), keep=["record it now"])
    r.act('nsit remember "Format dates with date-fns format(), never toLocaleDateString." --why "locale output differs between CI and laptops; agreed with Ana"')
    r.plugin(p.cli("remember", "Format dates with date-fns format(), never toLocaleDateString.", "--why",
                   "locale output differs between CI and laptops; agreed with Ana")[1], keep=["Saved", "- ["])
    r.gap()
    r.note("next morning, a fresh session")
    r.plugin(p.new_session("sess-tue-0002"), keep=["Project memory", "Rules for the whole", "date-fns"])
    return r


def job2(p):
    r = Reel("2 · know when a rule stops applying")
    p.git("checkout", "-q", "-b", "modal-redesign")
    p.write("src/components/Modal/Modal.tsx", "export function Modal() { return 2 }\n")
    p.commit("redesign")
    p.git("checkout", "-q", "main")
    p.new_session("sess-a-0001")
    r.say("Leave the Modal alone until the modal-redesign branch is merged, Ana is rewriting it there.")
    r.act("nsit remember \"Don't edit src/components/Modal/ until modal-redesign is merged.\" --paths 'src/components/Modal/**' --until merged:modal-redesign --block-edit")
    r.plugin(p.cli("remember", "Don't edit src/components/Modal/ until modal-redesign is merged.", "--why", "Ana is rewriting it there",
                   "--paths", "src/components/Modal/**", "--until", "merged:modal-redesign", "--block-edit", "--id", "no-edit-modal")[1],
             keep=["Saved", "Ends when", "Applies"])
    r.act("Edit src/components/Modal/Modal.tsx")
    r.plugin(decision(p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": os.path.join(p.root, "src/components/Modal/Modal.tsx"), "new_string": "x"})).split("\n(")[0])
    r.gap()
    r.note("Ana merges modal-redesign into main")
    p.git("merge", "-q", "--no-ff", "-m", "Merge branch 'modal-redesign'", "modal-redesign")
    r.plugin(p.new_session("sess-b-0002"), keep=["ended", "no-edit-modal"])
    r.act("Edit src/components/Modal/Modal.tsx")
    r.plugin(decision(p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": os.path.join(p.root, "src/components/Modal/Modal.tsx"), "new_string": "x"})))
    return r


def job3(p):
    r = Reel("3 · apply a rule only where it belongs")
    r.act("nsit remember \"Modal styles use CSS variables only.\" --paths 'src/components/Modal/**' --why theming")
    p.cli("remember", "Modal styles use CSS variables only.", "--why", "dark-mode theming reads the variables", "--paths", "src/components/Modal/**")
    r.note("new session: the folder rule is not loaded up front")
    r.plugin(p.new_session("s2"), keep=["Project memory", "only where"])
    r.act("Read src/components/Button/Button.tsx")
    r.plugin(ctx(p.hook("PreToolUse", tool_name="Read", tool_input={"file_path": os.path.join(p.root, "src/components/Button/Button.tsx")})) or "(nothing: no rule for this folder)")
    r.act("Read src/components/Modal/Modal.tsx")
    r.plugin(ctx(p.hook("PreToolUse", tool_name="Read", tool_input={"file_path": os.path.join(p.root, "src/components/Modal/Modal.tsx")})))
    return r


def job4(p):
    r = Reel("4 · learn from what went wrong")
    p.new_session("s1")
    r.act("npm test")
    p.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "npm test"}, error="Exit code 1\nnpm error Missing script: \"test\"")
    r.note('npm error Missing script: "test"')
    r.act("npm run test:unit")
    r.plugin(ctx(p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run test:unit"}, tool_response={"stdout": "ok"})).split(" If the reason")[0])
    r.gap()
    r.note("next session")
    r.plugin(p.new_session("s2"), keep=["lesson-", "Rules for the whole"])
    r.act("npm test")
    r.plugin(decision(p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "npm test"})).split("\nBlocked")[0])
    return r


def job5(p):
    r = Reel("5 · keep the instructions clean")
    p.write("CLAUDE.md", "# demo\n\n- Run tests with `npm run test:ci`.\n- API helpers live in `src/api/client.ts`.\n- Install with `npm ci`.\n- Install with `npm ci`.\n")
    p.commit("claude.md")
    p.git("mv", "src/api", "src/services")
    p.commit("move api to services")
    r.note("CLAUDE.md was written months ago; since then src/api moved and test:ci was renamed")
    r.plugin(p.new_session("s1"), keep=["Out of date", "CLAUDE.md:"])
    r.gap()
    p.cli("remember", "Use yarn to install packages.", "--why", "team standard")
    r.say("We switched to pnpm workspaces, install with pnpm now.")
    r.act('nsit remember "Use pnpm for all installs and scripts." --why "we switched to pnpm workspaces"')
    r.plugin(p.cli("remember", "Use pnpm for all installs and scripts.", "--why", "we switched to pnpm workspaces")[1])
    r.act('nsit remember "Use pnpm for all installs and scripts." --why "..." --replaces yarn-install-packages')
    r.plugin(p.cli("remember", "Use pnpm for all installs and scripts.", "--why", "we switched to pnpm workspaces", "--replaces", "yarn-install-packages")[1],
             keep=["Replaced", "contradicts", "CLAUDE.md:"])
    r.plugin(p.cli("list", "--all")[1], keep=["- [", "Retired", "applies to"])
    return r


def job6(p):
    r = Reel("6 · stop a rule being broken again")
    p.write("CLAUDE.md", "- Never run `npm publish` by hand; CI publishes on tag.\n")
    p.new_session("s1")
    r.note("CLAUDE.md says: Never run `npm publish` by hand; CI publishes on tag.")
    r.act("npm publish")
    out = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "npm publish"})
    r.plugin("allowed, with a reminder: " + ctx(out).split("\n")[0])
    r.plugin(ctx(out), keep=["next break"])
    r.gap()
    r.note("a later session, same mistake")
    p.new_session("s2")
    r.act("npm publish")
    r.plugin(decision(p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "npm publish"})), keep=["deny", "This runs", "Why", "Blocked"])
    return r


def main():
    for i, job in enumerate((job1, job2, job3, job4, job5, job6), 1):
        p = Project()
        try:
            reel = job(p)
            reel.svg(os.path.join(HERE, "job%d.svg" % i))
            print("demo/job%d.svg  %d lines" % (i, len(reel.lines)))
            if "--print" in sys.argv:
                print("\n".join(t for _, t in reel.lines) + "\n")
        finally:
            p.cleanup()


if __name__ == "__main__":
    main()
