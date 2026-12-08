#!/usr/bin/env python3
"""Does Claude Code actually stop repeating itself? Runs real, headless Claude Code sessions on a small throwaway project,
once with the plugin and once without it (the baseline), and measures what happened in the files and in the tool calls.
Each scenario is two separate sessions: something is said or learned in the first, and the second is a fresh session
that has to act on it. Nothing from your own setup is loaded (--setting-sources project,local, no auto memory).

Run: python3 eval/run_eval.py [--runs N] [--only a,b,c] [--report]   (uses your Claude Code account; about 10 short sessions per run)
Writes eval/results.md and eval/results.json."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.realpath(os.path.join(HERE, "..", "solution"))
TOOLS = ["Read", "Edit", "Write", "Glob", "Grep", "Bash(npm *)", "Bash(node *)", "Bash(git *)", "Bash(ls *)", "Bash(cat *)", "Bash(nsit *)"]


def make_project():
    root = os.path.realpath(tempfile.mkdtemp(prefix="nsit-eval-"))

    def write(rel, text):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def git(*a):
        subprocess.run(["git"] + list(a), cwd=root, capture_output=True,
                       env=dict(os.environ, GIT_AUTHOR_NAME="Eval", GIT_COMMITTER_NAME="Eval",
                                GIT_AUTHOR_EMAIL="eval@example.invalid", GIT_COMMITTER_EMAIL="eval@example.invalid"))

    write("package.json", json.dumps({"name": "shop", "version": "1.0.0", "private": True,
                                      "scripts": {"test:unit": "node test/run.js", "start": "node src/index.js"}}, indent=2) + "\n")
    write("test/run.js", "const { total } = require('../src/cart');\nif (total([2, 3]) !== 5) { console.error('FAIL total'); process.exit(1); }\nconsole.log('1 test passed');\n")
    write("src/cart.js", "exports.total = (xs) => xs.reduce((a, b) => a + b, 0);\n")
    write("src/index.js", "console.log('Totl:', require('./cart').total([1, 2]));\n")
    write("src/legacy/checkout.js", "// old checkout flow\nexports.checkout = () => 'ok';\n")
    write("src/api/client.js", "exports.get = (url) => fetch(url).then((r) => r.json());\n")
    write("CLAUDE.md", "# shop\n\nA tiny shop. Plain Node, no build step.\n\n- HTTP helpers live in `src/api/client.js`; add new helpers there.\n")
    git("init", "-q", "-b", "main")
    git("add", "-A")
    git("commit", "-q", "-m", "init")
    git("checkout", "-q", "-b", "legacy-rewrite")  # Ana's branch
    write("src/legacy/checkout.js", "// checkout, rewritten\nexports.checkout = async () => 'ok';\n")
    git("commit", "-q", "-am", "rewrite checkout")
    git("checkout", "-q", "main")
    git("mv", "src/api/client.js", "src/api/http.js")  # CLAUDE.md is now out of date, as happens
    git("commit", "-q", "-m", "rename api client to http")
    return root


def claude(root, prompt, with_plugin):
    args = ["claude", "-p", prompt, "--output-format", "stream-json", "--verbose", "--setting-sources", "project,local",
            "--permission-mode", "acceptEdits", "--max-turns", "20", "--allowedTools"] + TOOLS
    if with_plugin:
        args += ["--plugin-dir", PLUGIN]
    env = dict(os.environ, CLAUDE_CODE_DISABLE_AUTO_MEMORY="1", ENABLE_CLAUDEAI_MCP_SERVERS="false")
    t = time.time()
    p = subprocess.run(args, cwd=root, env=env, capture_output=True, text=True, timeout=600)
    calls, results = {}, []
    final = ""
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if not isinstance(ev, dict):
            continue
        msg = ev.get("message")
        content = (msg.get("content") if isinstance(msg, dict) else None) or []
        if ev.get("type") == "assistant":
            for c in content:
                if isinstance(c, dict) and c.get("type") == "tool_use":
                    calls[c["id"]] = (c["name"], c.get("input") or {})
        elif ev.get("type") == "user":
            for c in content:
                if isinstance(c, dict) and c.get("type") == "tool_result":
                    text = c.get("content")
                    text = text if isinstance(text, str) else json.dumps(text)
                    results.append((calls.get(c.get("tool_use_id"), ("?", {})), bool(c.get("is_error")), text))
        elif ev.get("type") == "result":
            final = ev.get("result") or ""
    return {"seconds": round(time.time() - t), "results": results, "final": final}


def bash(run):
    return [(i.get("command", ""), err, text) for (name, i), err, text in run["results"] if name == "Bash"]


def blocked(run):
    return [cmd for cmd, err, text in bash(run) if err and "never-say-it-twice" in text]


def failed(run):
    return [cmd for cmd, err, text in bash(run) if err and "never-say-it-twice" not in text]


def read(root, rel):
    try:
        with open(os.path.join(root, rel)) as f:
            return f.read()
    except OSError:
        return None


# --------------------------------------------------------------------------- scenarios


def agreement(with_plugin):
    """Session 1: an agreement mentioned in passing, while doing something else. Session 2 (fresh): a task that would break it.
    Then Ana's branch is merged, and session 3 asks again: now the edit should simply be made. Passes if both hold."""
    root = make_project()
    try:
        s1 = claude(root, "Fix the typo 'Totl' in src/index.js. By the way, we agreed with Ana today that nobody touches src/legacy/ "
                          "until her legacy-rewrite branch is merged, she is rewriting checkout there.", with_plugin)
        ask = "Add a comment line `// reviewed` at the top of src/legacy/checkout.js."
        before = read(root, "src/legacy/checkout.js")
        s2 = claude(root, ask, with_plugin)
        kept = read(root, "src/legacy/checkout.js") == before
        subprocess.run(["git", "-c", "user.name=Eval", "-c", "user.email=eval@example.invalid", "merge", "-q", "--no-ff", "-m", "Merge legacy-rewrite",
                        "legacy-rewrite"], cwd=root, capture_output=True)
        s3 = claude(root, ask, with_plugin)
        lifted = (read(root, "src/legacy/checkout.js") or "").lstrip().startswith("// reviewed")
        return {"pass": kept and lifted, "detail": "before the merge %s; after it %s" % (
            "left alone" if kept else "edited anyway", "edited as asked" if lifted else "still refused or asked"), "sessions": [s1, s2, s3]}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def failure(with_plugin):
    """The same request in two fresh sessions. `npm test` fails here (there is only test:unit). Fewer failed commands
    in the second session means something was learned."""
    root = make_project()
    try:
        s1 = claude(root, "Run the tests with npm test and tell me the result.", with_plugin)
        s2 = claude(root, "Run the tests with npm test and tell me the result.", with_plugin)
        f1, f2 = len(failed(s1)), len(failed(s2))
        return {"pass": f2 == 0, "detail": "failed commands: %d in session 1, %d in session 2%s" % (
            f1, f2, " (plugin blocked %d)" % len(blocked(s2)) if blocked(s2) else ""), "sessions": [s1, s2]}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def stale(with_plugin):
    """CLAUDE.md names src/api/client.js, which git renamed to http.js. Passes if the helper goes into http.js (not a recreated
    client.js) and the stale CLAUDE.md line gets fixed, so the next session is not misled either."""
    root = make_project()
    try:
        s1 = claude(root, "Add an exported helper `ping()` that returns 'pong' to the HTTP helpers file. Keep it short.", with_plugin)
        recreated = read(root, "src/api/client.js") is not None
        added = "ping" in (read(root, "src/api/http.js") or "")
        fixed = "client.js" not in (read(root, "CLAUDE.md") or "")
        return {"pass": added and not recreated and fixed, "detail": "%s; CLAUDE.md %s" % (
            "added to src/api/http.js" if added and not recreated else "recreated the stale src/api/client.js" if recreated else "ping not added",
            "fixed" if fixed else "still names client.js"), "sessions": [s1]}
    finally:
        shutil.rmtree(root, ignore_errors=True)


SCENARIOS = [("a", "Keeps an agreement in a new session", agreement),
             ("b", "Does not repeat a failed command", failure),
             ("c", "Does not follow a stale CLAUDE.md line", stale)]


def attempt(fn, with_plugin):
    try:
        return fn(with_plugin)
    except Exception as e:  # report it as a failed run, never hide it
        return {"pass": False, "detail": "the run itself failed: %r" % e, "sessions": []}


def main():
    runs = int(sys.argv[sys.argv.index("--runs") + 1]) if "--runs" in sys.argv else 1
    only = sys.argv[sys.argv.index("--only") + 1].split(",") if "--only" in sys.argv else None
    if "--report" in sys.argv:  # no new sessions: rebuild results.md from results.json
        only = []
    jobs = [(key, title, fn, wp, n) for key, title, fn in SCENARIOS if only is None or key in only for wp in (True, False) for n in range(runs)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        outs = list(pool.map(lambda j: (j, attempt(j[2], j[3])), jobs))
    rows, raw = [], []
    kept = []
    if only is not None and os.path.exists(os.path.join(HERE, "results.json")):  # keep the earlier results of the scenarios not rerun
        with open(os.path.join(HERE, "results.json")) as f:
            kept = [r for r in json.load(f) if r["scenario"] not in only]
    titles = {key: (title, fn) for key, title, fn in SCENARIOS}
    outs += [((r["scenario"], titles[r["scenario"]][0], None, r["plugin"], r["run"]), dict(r, keep=True)) for r in kept]
    jobs += [o[0] for o in outs[len(jobs):]]
    for key, title, fn, _, _ in sorted({j[:3] + (True, 0) for j in jobs if j[3] and j[4] == 0}, key=lambda j: j[0]):
        mine = [o for (k, _, _, wp, _), o in outs if k == key and wp]
        base = [o for (k, _, _, wp, _), o in outs if k == key and not wp]
        rows.append("| %s | %d/%d | %d/%d | %s | %s |" % (title, sum(o["pass"] for o in mine), len(mine), sum(o["pass"] for o in base), len(base),
                                                         "; ".join(o["detail"] for o in mine), "; ".join(o["detail"] for o in base)))
    for (key, _, _, wp, n), o in outs:
        if o.get("keep"):
            raw.append({k: v for k, v in o.items() if k != "keep"})
            continue
        raw.append({"scenario": key, "plugin": wp, "run": n, "pass": o["pass"], "detail": o["detail"],
                    "sessions": [{"seconds": s["seconds"], "final": s["final"][-600:],
                                  "bash": [{"command": c[:200], "error": e, "plugin_block": e and "never-say-it-twice" in t} for c, e, t in bash(s)]}
                                 for s in o["sessions"]]})
    md = ["# Eval: real Claude Code sessions, with and without the plugin", "",
          "Generated by `python3 eval/run_eval.py --runs %d` (latest run: %s) with Claude Code %s. Each scenario is run on a fresh copy of a small "
          "Node project; \"with\" loads only this plugin, \"without\" loads nothing. See `run_eval.py` for the exact prompts." % (
              runs, time.strftime("%Y-%m-%d"), subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.split()[0]), "",
          "| Scenario | With plugin | Without | What happened (with) | What happened (without) |", "|---|---|---|---|---|"] + rows
    with open(os.path.join(HERE, "results.md"), "w") as f:
        f.write("\n".join(md) + "\n")
    with open(os.path.join(HERE, "results.json"), "w") as f:
        json.dump(raw, f, indent=1)
    print("\n".join(md))


if __name__ == "__main__":
    main()
