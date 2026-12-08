#!/usr/bin/env python3
"""never-say-it-twice: a project memory for Claude Code.

One file, Python 3.9+ standard library only. Two entry points:

  nsit.py hook <Event>     called by hooks/hooks.json, reads the hook JSON on stdin
  nsit.py <command> ...    the `nsit` CLI Claude uses to remember, retire and list rules

What it writes, and where (all inside the project, meant to be committed):
  .claude/nsit/rules/<id>.md     one active rule, decision or lesson per file
  .claude/nsit/retired/<id>.md   rules that ended, were replaced or retired, with the reason

Per-session scratch state (which rules were already shown, the last failed command) goes to
${CLAUDE_PLUGIN_DATA} (or ~/.cache/never-say-it-twice), never into the project.
No network calls, no model calls.
"""
import datetime as dt
import difflib
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys

PLUGIN = "never-say-it-twice"
TAG = "[never-say-it-twice]"
BREAKS_BEFORE_BLOCK = 2   # a remind-only rule is enforced (denied) from its 2nd break on
MAX_RULE_CHARS = 300
FIELDS = [  # frontmatter order
    "id", "kind", "status", "text", "why", "quote", "said_by", "said_at", "source",
    "paths", "when_command", "when_prompt", "until", "main_at", "block_command", "block_content",
    "block_edit", "enforce", "violations", "last_violation", "home", "replaces",
    "superseded_by", "retired_at", "retired_reason", "note",
]
LIST_FIELDS = {"paths", "when_prompt"}

# --------------------------------------------------------------------------- secrets

SECRET_PATTERNS = [
    r"sk-(?:ant-)?[A-Za-z0-9_-]{16,}",
    r"(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}",
    r"github_pat_[A-Za-z0-9_]{20,}",
    r"npm_[A-Za-z0-9]{20,}",
    r"xox[abprs]-[A-Za-z0-9-]{10,}",
    r"AKIA[0-9A-Z]{16}",
    r"AIza[0-9A-Za-z_-]{30,}",
    r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",  # JWT
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)",
    r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)",  # user:password@ in URLs
    r"(?i)(?<=bearer )[A-Za-z0-9._~+/-]{12,}",
]
# NAME=value / "name": "value" where the name says it is a secret
SECRET_ASSIGN = re.compile(
    r"(?i)\b([A-Z0-9_.-]*(?:secret|token|passw(?:or)?d|pwd|api[_-]?key|access[_-]?key|private[_-]?key|"
    r"client[_-]?secret|auth|credential|dsn|conn(?:ection)?[_-]?string)[A-Z0-9_.-]*)"
    r"(\s*[:=]\s*[\"']?)([^\s\"',;]{4,})")
LONG_BLOB = re.compile(r"\b(?=[A-Za-z0-9+/_-]*\d)(?=[A-Za-z0-9+/_-]*[A-Za-z])[A-Za-z0-9+/_-]{40,}={0,2}")


def redact(s):
    """Mask anything that looks like a secret. Applied to every string before it is stored."""
    if not s:
        return s
    s = str(s)
    for p in SECRET_PATTERNS:
        s = re.sub(p, "[secret removed]", s)
    s = SECRET_ASSIGN.sub(lambda m: m.group(1) + m.group(2) + "[secret removed]", s)
    s = LONG_BLOB.sub("[secret removed]", s)
    return s


def touches_secret_file(cmd):
    return bool(re.search(r"(^|[\s/'\"])\.env(\.[\w-]+)?\b(?!\.(example|sample|template))", cmd or ""))

# --------------------------------------------------------------------------- small helpers


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t=None):
    return (t or now()).strftime("%Y-%m-%dT%H:%MZ")


def run(args, cwd, timeout=5):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout.strip()
    except Exception:
        return 1, ""


def project_root(cwd=None):
    env = os.environ.get("CLAUDE_PROJECT_DIR")
    if env and os.path.isdir(env):
        return os.path.realpath(env)
    cwd = cwd or os.getcwd()
    code, out = run(["git", "rev-parse", "--show-toplevel"], cwd)
    return os.path.realpath(out if code == 0 and out else cwd)


def store(root, sub="rules"):
    return os.path.join(root, ".claude", "nsit", sub)


def fallback_dir(root):
    d = os.path.join(os.path.expanduser("~"), ".cache", PLUGIN, hashlib.sha1(root.encode()).hexdigest()[:12])
    os.makedirs(d, exist_ok=True)
    return d


def data_dir(root):
    base = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(os.path.expanduser("~"), ".cache", PLUGIN)
    d = os.path.join(base, hashlib.sha1(root.encode()).hexdigest()[:12])
    os.makedirs(d, exist_ok=True)
    return d


def slug(text, n=5):
    text = re.sub(r"\([^)]*\)|`[^`]*`|'[^']*'|\S*/\S*", " ", text)  # drop paths, code and asides
    words = re.findall(r"[a-z0-9]+", text.lower())
    stop = {"the", "a", "an", "to", "of", "in", "on", "for", "and", "or", "is", "are", "be", "it", "until",
            "this", "that", "with", "use", "do", "dont", "don", "t", "always", "run", "branch", "merged", "s"}
    words = ["no" if w in ("not", "never") else w for w in words]
    keep = [w for w in words if w not in stop] or words or ["rule"]
    return "-".join(keep[:n])[:48].strip("-") or "rule"


STOPWORDS = set("""a an the to of in on for and or is are be been it its this that these those with without
by at as from into not no do does dont don't never always use using run should must we you i our your
please can will just only all any when then than so if but also more most very here there""".split())


def tokens(text):
    return {w for w in re.findall(r"[a-z0-9_.:/-]{2,}", (text or "").lower()) if w not in STOPWORDS}


def similarity(a, b):
    ta, tb = tokens(a), tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / float(len(ta | tb))


def person(root):
    code, name = run(["git", "config", "user.name"], root)
    return (name if code == 0 and name else os.environ.get("USER", "the person")) + " (the person)"

# --------------------------------------------------------------------------- globs


def glob_re(g):
    g = g.strip()
    if g.startswith("./"):
        g = g[2:]
    anchored = g.startswith("/")
    g = g.lstrip("/")
    if g.endswith("/"):
        g += "**"
    out, i = "", 0
    while i < len(g):
        c = g[i]
        if g.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif g.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        elif c == "{":
            j = g.find("}", i)
            if j == -1:
                out += re.escape(c)
                i += 1
            else:
                out += "(?:" + "|".join(re.escape(x) for x in g[i + 1:j].split(",")) + ")"
                i = j + 1
        else:
            out += re.escape(c)
            i += 1
    if "/" not in g and not anchored:
        out = "(?:.*/)?" + out
    return re.compile("^" + out + "$")


def path_matches(rel, globs):
    rel = rel.replace(os.sep, "/")
    for g in globs or []:
        g = g.strip()
        if not g:
            continue
        plain = g.strip("/").lstrip("./") if g.startswith("./") else g.strip("/")
        if not any(ch in g for ch in "*?{") and (rel == plain or rel.startswith(plain + "/")):
            return True
        if glob_re(g).match(rel):
            return True
    return False


def project_files(root):
    code, out = run(["git", "ls-files", "-co", "--exclude-standard"], root, timeout=10)
    if code == 0 and out:
        return out.splitlines()
    files = []
    for d, dirs, names in os.walk(root):
        dirs[:] = [x for x in dirs if x not in (".git", "node_modules", "dist", "build", ".venv", "__pycache__")]
        files += [os.path.relpath(os.path.join(d, n), root) for n in names]
        if len(files) > 20000:
            break
    return files


def rel_path(root, p):
    if not p:
        return None
    ap = os.path.realpath(p if os.path.isabs(p) else os.path.join(root, p))
    r = os.path.relpath(ap, root)
    return None if r.startswith("..") else r.replace(os.sep, "/")

# --------------------------------------------------------------------------- rule files


def dump_rule(r):
    lines = ["---"]
    for k in FIELDS:
        v = r.get(k)
        if v in (None, "", [], False) and k not in ("violations",):
            continue
        if k in LIST_FIELDS:
            lines.append(k + ":")
            lines += ["  - " + json.dumps(x, ensure_ascii=False) for x in v]
        elif isinstance(v, bool) or isinstance(v, int):
            lines.append("%s: %s" % (k, json.dumps(v)))
        else:
            lines.append("%s: %s" % (k, json.dumps(str(v), ensure_ascii=False)))
    lines.append("---")
    lines.append("")
    lines.append("# " + r.get("text", ""))
    lines.append("")
    lines += render_details(r)
    return "\n".join(lines) + "\n"


def render_details(r):
    out = ["- **Why:** " + (r.get("why") or "not stated")]
    who = r.get("said_by") or "unknown"
    out.append("- **Who / when:** %s, %s" % (who, r.get("said_at", "?")))
    if r.get("quote"):
        out.append("- **Their words:** “%s”" % r["quote"])
    if r.get("source"):
        out.append("- **Source:** " + r["source"])
    out.append("- **Applies to:** " + where(r))
    if r.get("until"):
        out.append("- **Ends when:** " + describe_until(r["until"]))
    if r.get("block_command") or r.get("block_content") or r.get("block_edit"):
        mode = "blocked" if r.get("enforce") == "block" else "reminded, then blocked from the %s break on" % ordinal(BREAKS_BEFORE_BLOCK)
        out.append("- **Enforced:** %s (broken %d time%s so far)" % (mode, r.get("violations", 0), "" if r.get("violations", 0) == 1 else "s"))
    if r.get("replaces"):
        out.append("- **Replaces:** " + r["replaces"])
    if r.get("status") != "active":
        out.append("- **Status:** %s %s: %s" % (r.get("status"), r.get("retired_at", ""), r.get("retired_reason") or ""))
    if r.get("note"):
        out.append("- **Note:** " + r["note"])
    return out


def ordinal(n):
    return {1: "1st", 2: "2nd", 3: "3rd"}.get(n, "%dth" % n)


def where(r):
    bits = []
    if r.get("paths"):
        bits.append("files " + ", ".join("`%s`" % p for p in r["paths"]))
    if r.get("when_command"):
        bits.append("commands matching `%s`" % r["when_command"])
    if r.get("when_prompt"):
        bits.append("tasks mentioning " + ", ".join("“%s”" % w for w in r["when_prompt"]))
    if r.get("home"):
        bits.append("kept in " + r["home"])
    return "; ".join(bits) if bits else "the whole project"


def parse_rule(text):
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return None
    r, cur = {}, None
    for line in m.group(1).splitlines():
        if line.startswith("  - ") and cur:
            r[cur].append(_val(line[4:]))
            continue
        km = re.match(r"^([a-z_]+):\s*(.*)$", line)
        if not km:
            continue
        k, v = km.group(1), km.group(2)
        if k in LIST_FIELDS:
            cur = k
            r[k] = [] if v == "" else [x.strip() for x in str(_val(v)).split(",") if x.strip()]
        else:
            cur = None
            r[k] = _val(v)
    r.setdefault("status", "active")
    r["violations"] = int(r.get("violations") or 0)
    r["block_edit"] = bool(r.get("block_edit"))
    return r


def _val(v):
    v = v.strip()
    try:
        return json.loads(v)
    except Exception:
        return v.strip("'\"")


def load_rules(root, sub="rules"):
    d = store(root, sub)
    rules = []
    if not os.path.isdir(d):
        return rules
    for n in sorted(os.listdir(d)):
        if n.endswith(".md"):
            try:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    r = parse_rule(f.read())
                if r and r.get("id"):
                    r["_file"] = os.path.join(d, n)
                    rules.append(r)
            except Exception:
                pass
    return rules


def save_rule(root, r, sub="rules"):
    for k in ("text", "why", "quote", "source", "note", "retired_reason"):
        if r.get(k):
            r[k] = redact(r[k])
    d = store(root, sub)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, r["id"] + ".md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(dump_rule({k: v for k, v in r.items() if not k.startswith("_")}))
    old = r.get("_file")
    if old and os.path.realpath(old) != os.path.realpath(path) and os.path.exists(old):
        os.remove(old)
    r["_file"] = path
    return path


def retire(root, r, status, reason, superseded_by=None):
    r["status"] = status
    r["retired_at"] = iso()
    r["retired_reason"] = reason
    if superseded_by:
        r["superseded_by"] = superseded_by
    rid, live = r["id"], r.pop("_file", None)
    retired_dir = store(root, "retired")
    if os.path.exists(os.path.join(retired_dir, rid + ".md")):
        r["id"] = "%s-%s" % (rid, now().strftime("%Y%m%d%H%M%S"))
    save_rule(root, r, "retired")
    r["id"] = rid
    if live and os.path.exists(live):  # the active copy goes; the retired copy keeps the history
        os.remove(live)

# --------------------------------------------------------------------------- "until" conditions


def describe_until(u):
    parts = []
    for c in split_until(u):
        k, _, v = c.partition(":")
        parts.append({
            "merged": "branch `%s` is merged" % v,
            "after": "the end of %s" % v,
            "tag": "a git tag `%s` exists" % v,
            "version": "version %s ships (package version or tag)" % v,
            "next-release": "the next release ships (a new tag or version after %s)" % v.replace("|", " / "),
            "exists": "`%s` exists" % v,
            "gone": "`%s` no longer exists" % v,
            "commit": "a commit mentioning “%s” lands" % v,
            "session": "this session ends",
        }.get(k, c))
    return " or ".join(parts)


def split_until(u):
    return [c.strip() for c in re.split(r"\s+or\s+|\s*\|\|\s*", u or "") if c.strip()]


def release_snapshot(root):
    code, tag = run(["git", "describe", "--tags", "--abbrev=0"], root)
    return "%s|%s" % (tag if code == 0 and tag else "none", project_version(root) or "none")


def normalize_until(u, root=None):
    out = []
    for c in split_until(u):
        k, _, v = c.partition(":")
        k = k.strip().lower()
        v = v.strip()
        if k in ("today",):
            k, v = "after", now().date().isoformat()
        elif k in ("tomorrow",):
            k, v = "after", (now().date() + dt.timedelta(days=1)).isoformat()
        elif k in ("date", "until", "end"):
            k = "after"
        elif k in ("branch", "merge"):
            k = "merged"
        elif k == "release":
            if v:
                k = "version"
            else:  # "until the (next) release ships": remember what the latest release is now
                k, v = "next-release", release_snapshot(root or os.getcwd())
        elif k == "merged" and not v:
            code, br = run(["git", "branch", "--show-current"], root or os.getcwd())
            if code != 0 or not br or br == default_branch(root or os.getcwd()).split("/")[-1]:
                raise ValueError("merged needs a branch name (you are on the main branch): merged:<branch>")
            v = br
        elif k == "session":
            v = ""
        if k not in ("merged", "after", "tag", "version", "next-release", "exists", "gone", "commit", "session"):
            raise ValueError("unknown --until condition %r (use merged:<branch>, after:YYYY-MM-DD, today, tag:<glob>, version:<x.y.z>, "
                             "release, exists:<path>, gone:<path>, commit:<text>, session)" % c)
        if k == "after":
            dt.date.fromisoformat(v)
        out.append(k + (":" + v if v else ""))
    return " or ".join(out)


def default_branch(root):
    code, out = run(["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], root)
    if code == 0 and out:
        return out
    for b in ("main", "master", "origin/main", "origin/master"):
        if run(["git", "rev-parse", "--verify", "--quiet", b], root)[0] == 0:
            return b
    return "HEAD"


def vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3]) + (0,) * max(0, 3 - len(re.findall(r"\d+", v)[:3]))


def project_version(root):
    for name, rx in (("package.json", r'"version"\s*:\s*"([^"]+)"'), ("pyproject.toml", r'(?m)^version\s*=\s*"([^"]+)"'),
                     ("Cargo.toml", r'(?m)^version\s*=\s*"([^"]+)"'), ("VERSION", r"(\S+)")):
        p = os.path.join(root, name)
        if os.path.exists(p):
            try:
                m = re.search(rx, open(p, encoding="utf-8").read())
                if m:
                    return m.group(1)
            except Exception:
                pass
    return None


def until_met(root, u, session_id=None, rule=None):
    """Return a reason string when any condition is met, else None."""
    for c in split_until(u):
        k, _, v = c.partition(":")
        if k == "after":
            try:
                if now().date() > dt.date.fromisoformat(v):
                    return "its end date %s has passed" % v
            except ValueError:
                pass
        elif k == "merged":
            base = default_branch(root)
            for ref in (v, "origin/" + v):
                if run(["git", "rev-parse", "--verify", "--quiet", ref], root)[0] == 0:
                    tip = run(["git", "rev-parse", ref], root)[1]
                    head = run(["git", "rev-parse", base], root)[1]
                    # a fast-forward merge leaves the tip equal to main: then it counts if the branch had work that main
                    # didn't have when the rule was made (a branch with no commits of its own is never "merged")
                    if rule and rule.get("main_at"):
                        landed = run(["git", "merge-base", "--is-ancestor", ref, rule["main_at"]], root)[0] != 0
                    else:  # older rules: best guess
                        landed = tip != head
                    if landed and run(["git", "merge-base", "--is-ancestor", ref, base], root)[0] == 0:
                        return "branch `%s` is merged into %s" % (v, base)
                    break
            else:
                code, out = run(["git", "log", base, "--merges", "--oneline", "-n", "200", "--fixed-strings", "--grep", v], root)
                if code == 0 and out:
                    return "branch `%s` was merged into %s (%s)" % (v, base, out.splitlines()[0][:60])
        elif k == "tag":
            code, out = run(["git", "tag", "-l", v], root)
            if code == 0 and out:
                return "tag `%s` exists" % out.splitlines()[0]
        elif k == "version":
            pv = project_version(root)
            if pv and vtuple(pv) >= vtuple(v):
                return "the project is at version %s (needed %s)" % (pv, v)
            code, out = run(["git", "tag", "-l", "v" + v, v], root)
            if code == 0 and out:
                return "release tag `%s` exists" % out.splitlines()[0]
        elif k == "next-release":
            tag0, _, ver0 = v.partition("|")
            tag1, _, ver1 = release_snapshot(root).partition("|")
            if tag1 != "none" and tag1 != tag0:
                return "a new release was tagged (`%s`)" % tag1
            if ver1 != "none" and ver0 != "none" and ver1 != ver0:
                return "the version moved from %s to %s" % (ver0, ver1)
        elif k == "exists":
            if os.path.exists(os.path.join(root, v)):
                return "`%s` now exists" % v
        elif k == "gone":
            if not os.path.exists(os.path.join(root, v)):
                return "`%s` no longer exists" % v
        elif k == "commit":
            code, out = run(["git", "log", "--oneline", "-n", "500", "-i", "--fixed-strings", "--grep", v], root)
            if code == 0 and out:
                return "commit “%s” landed" % out.splitlines()[0][:70]
        elif k == "session":
            sid = (rule or {}).get("source", "")
            if session_id and sid and session_id[:8] not in sid:
                return "the session it was meant for has ended"
    return None


def expire_rules(root, session_id=None):
    retired = []
    for r in load_rules(root):
        if r.get("until"):
            why = until_met(root, r["until"], session_id, r)
            if why:
                retire(root, r, "ended", why)
                retired.append((r, why))
    return retired

# --------------------------------------------------------------------------- staleness


INSTRUCTION_FILES = ("CLAUDE.md", ".claude/CLAUDE.md", "CLAUDE.local.md", "AGENTS.md")


def instruction_files(root, files=None):
    found = [f for f in INSTRUCTION_FILES if os.path.isfile(os.path.join(root, f))]
    for f in files or []:
        if (f.endswith("/CLAUDE.md") or (f.startswith(".claude/rules/") and f.endswith(".md"))) and f not in found:
            if os.path.isfile(os.path.join(root, f)):
                found.append(f)
    return found


def package_scripts(root):
    p = os.path.join(root, "package.json")
    try:
        return set(json.load(open(p, encoding="utf-8")).get("scripts", {}).keys())
    except Exception:
        return None


def make_targets(root):
    p = os.path.join(root, "Makefile")
    if not os.path.exists(p):
        return None
    try:
        return set(re.findall(r"(?m)^([A-Za-z0-9_.-]+)\s*:(?!=)", open(p, encoding="utf-8").read()))
    except Exception:
        return None


NPM_BUILTINS = {"install", "i", "ci", "init", "publish", "run", "exec", "audit", "update", "outdated", "ls",
                "link", "pack", "version", "view", "login", "uninstall", "add", "remove", "dlx", "why", "cache", "config"}
PATHLIKE = re.compile(r"^(?:\.{0,2}/)?[\w@.-]+(?:/[\w@.*-]+)+/?$|^[\w-]+\.(?:md|json|ts|tsx|js|jsx|py|go|rs|yml|yaml|toml|css|scss|html|sh|lock|cfg|ini|txt)$")


_RENAMES = {}


def git_renames(root):
    """old path -> where it lives now, from git's rename detection over recent history (chains followed)."""
    if root not in _RENAMES:
        code, out = run(["git", "log", "-M", "--diff-filter=R", "--name-status", "--format=", "-n", "300"], root)
        moves = {}
        for line in reversed(out.splitlines() if code == 0 else []):  # oldest first
            parts = line.split("\t")
            if len(parts) == 3 and parts[0].startswith("R"):
                old, new = parts[1], parts[2]
                for k, v in moves.items():
                    if v == old:
                        moves[k] = new
                moves[old] = new
        _RENAMES[root] = {k: v for k, v in moves.items() if os.path.exists(os.path.join(root, v))}
    return _RENAMES[root]


def renamed_to(root, rel):
    """Where git says a missing file or folder went, or None."""
    rel = rel.rstrip("/")
    moves = git_renames(root)
    if rel in moves:
        return moves[rel]
    dirs = {v[:len(v) - len(k) + len(rel)] for k, v in moves.items() if k.startswith(rel + "/") and v.endswith(k[len(rel):])}
    return dirs.pop() if len(dirs) == 1 else None


def check_line_refs(root, line, files_set, scripts, targets):
    """Return a list of problems with what a line refers to (missing paths, scripts, make targets)."""
    probs = []
    for tok in re.findall(r"`([^`]+)`", line):
        tok = tok.strip()
        m = re.match(r"^(npm|yarn|pnpm|bun)\s+(?:run\s+)?([\w:.-]+)", tok)
        if m and scripts is not None:
            name = m.group(2)
            if name not in NPM_BUILTINS and name not in scripts and not (m.group(1) == "npm" and name not in ("test", "start", "stop", "restart") and "run" not in tok):
                close = difflib.get_close_matches(name, sorted(scripts), 1, 0.5)
                probs.append("script `%s` is not in package.json%s" % (name, " (did it become `%s`?)" % close[0] if close else ""))
            continue
        m = re.match(r"^make\s+([\w.-]+)", tok)
        if m and targets is not None:
            if m.group(1) not in targets:
                probs.append("make target `%s` does not exist" % m.group(1))
            continue
        if " " in tok or tok.startswith(("http", "-", "$", "~")) or "://" in tok or not PATHLIKE.match(tok):
            continue
        rel = tok.lstrip("./").rstrip("/") if tok.startswith("./") else tok.rstrip("/")
        if any(ch in rel for ch in "*?{"):
            if not any(path_matches(f, [rel]) for f in files_set):
                probs.append("`%s` matches no file" % tok)
            continue
        if rel in files_set or os.path.exists(os.path.join(root, rel)) or any(f.startswith(rel + "/") for f in files_set):
            continue
        moved = renamed_to(root, rel)
        if moved:
            probs.append("`%s` does not exist; git shows it was renamed to `%s`" % (tok, moved))
            continue
        base = rel.split("/")[-1]
        cands = sorted({f if f.endswith("/" + base) or f == base else f[:f.index("/" + base + "/") + len(base) + 1]
                        for f in files_set if f.endswith("/" + base) or f == base or ("/" + base + "/") in "/" + f})
        hint = " (moved to `%s`?)" % cands[0].lstrip("/") if len(cands) == 1 else ""
        probs.append("`%s` does not exist%s" % (tok, hint))
    return probs


NEGATION = re.compile(r"(?i)\b(never|don'?t|do not|must not|mustn'?t|avoid|no longer|stop|not allowed|forbidden)\b")
EDIT_WORDS = re.compile(r"(?i)\b(edit|touch|modify|change|write to|commit to|hand-edit|update)\b")
CLI_WORDS = {"npm", "npx", "yarn", "pnpm", "bun", "git", "rm", "docker", "kubectl", "pip", "pip3", "python", "python3", "make",
             "curl", "wget", "terraform", "helm", "cargo", "go", "gradle", "mvn", "brew", "sudo", "vite", "vitest", "jest", "tsc",
             "eslint", "prettier", "node", "deno", "composer", "php", "rails", "bundle", "rake", "dotnet", "aws", "gcloud", "az"}


def written_rules(root, files=None):
    """Prohibitions already written in CLAUDE.md & co. that name a command or a path, as enforceable pseudo-rules."""
    out = []
    for f in instruction_files(root, files):
        try:
            lines = open(os.path.join(root, f), encoding="utf-8").read().splitlines()
        except Exception:
            continue
        in_code = False
        for i, line in enumerate(lines, 1):
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code or not NEGATION.search(line):
                continue
            for tok in re.findall(r"`([^`]+)`", line):
                tok = tok.strip()
                first = tok.split()[0] if tok.split() else ""
                base = {"id": "written-" + re.sub(r"[^a-z0-9]+", "-", tok.lower()).strip("-")[:40], "kind": "rule", "status": "active", "text": norm_bullet(line)[:MAX_RULE_CHARS],
                        "why": "written in %s:%d" % (f, i), "said_by": "written in %s" % f, "said_at": "", "home": "%s:%d" % (f, i),
                        "enforce": "remind", "violations": 0}
                if first in CLI_WORDS or (" " in tok and re.match(r"^[a-z][\w.-]*$", first) and not PATHLIKE.match(tok)):
                    out.append(dict(base, block_command=r"(^|[;&|(]\s*|&&\s*)" + re.escape(tok) + r"(?=\s|$|;|&|\|)"))
                elif PATHLIKE.match(tok) and EDIT_WORDS.search(line):
                    rel = tok[2:] if tok.startswith("./") else tok
                    is_dir = rel.endswith("/") or os.path.isdir(os.path.join(root, rel))
                    out.append(dict(base, paths=[rel.rstrip("/") + "/**" if is_dir else rel], block_edit=True))
    return out


def norm_bullet(s):
    return re.sub(r"^\s*(?:[-*+]|\d+\.)\s+", "", s).strip()


# tools that do the same job: a project uses one of each, so "use pnpm" and "install with yarn" contradict each other
TOOL_FAMILIES = {
    "package manager": {"npm", "yarn", "pnpm", "bun"},
    "test runner": {"jest", "vitest", "mocha", "ava", "jasmine"},
    "bundler": {"webpack", "vite", "parcel", "esbuild", "rollup", "turbopack", "rspack"},
    "formatter": {"prettier", "biome", "dprint"},
    "date library": {"moment", "date-fns", "dayjs", "luxon"},
    "state library": {"redux", "zustand", "mobx", "jotai", "recoil"},
    "python packaging": {"pip", "pip3", "poetry", "uv", "pipenv", "conda"},
    "HTTP client": {"axios", "ky", "got", "superagent"},
}
TOOL_OF = {t: f for f, ts in TOOL_FAMILIES.items() for t in ts}
NEG_WORD = re.compile(r"(?i)^(never|not|no|don'?t|dont|avoid|stop|instead|without|forbidden|mustn'?t|nor)$")


def tool_stance(text):
    """({tools it says to use}, {tools it says not to use}), by clause: a negation word turns the rest of its clause negative."""
    pos, neg = set(), set()
    for clause in re.split(r"[,;:!?()]|\.(?:\s|$)|\bbut\b", text or ""):
        negative = False
        for w in re.findall(r"[A-Za-z][\w'-]*", clause):
            if NEG_WORD.match(w):
                negative = True
            elif w.lower() in TOOL_OF:
                (neg if negative else pos).add(w.lower())
    return pos, neg - pos


def clash(a, b):
    """Why two instructions contradict each other on which tool to use, or None."""
    pa, na = tool_stance(a)
    pb, nb = tool_stance(b)
    for t in sorted(pa):
        if t in nb:
            return "one says use %s, the other says not to" % t
        other = sorted(u for u in pb if u != t and TOOL_OF[u] == TOOL_OF[t] and u not in pa)
        if other and t not in pb:
            return "%s vs %s (%s)" % (t, other[0], TOOL_OF[t])
    for t in sorted(na):
        if t in pb:
            return "one says not to use %s, the other uses it" % t
    return None


SCOPED_LINE = re.compile(r"(?i)\b(in|inside|under|within|files in|for)\s+`([\w./-]+/?)`")


def norm_line(s):
    return re.sub(r"[^a-z0-9 ]+", "", re.sub(r"^\s*([-*+]|\d+\.)\s+", "", s.lower())).strip()


def stale_report(root, fix_rules=True):
    files = project_files(root)
    files_set = set(files)
    scripts, targets = package_scripts(root), make_targets(root)
    notes = []
    # 1. our own rules: scoped paths that match nothing any more (the code moved)
    for r in load_rules(root):
        changed = False
        new_paths = []
        for g in r.get("paths") or []:
            if any(path_matches(f, [g]) for f in files):
                new_paths.append(g)
                continue
            head = re.split(r"[*?{]", g)[0].rstrip("/")
            moved = renamed_to(root, head) if head and fix_rules else None
            if moved:
                ng = moved + g[len(head):]
                new_paths.append(ng)
                notes.append("rule `%s`: `%s` matched nothing; git shows `%s` moved to `%s`, so I updated the rule to `%s`." % (r["id"], g, head, moved, ng))
                changed = True
                continue
            lit = [s for s in re.split(r"[*?{}]", g.strip("/")) if s.strip("/")]
            seg = lit[-1].strip("/").split("/")[-1] if lit else ""
            cands = sorted({f[:f.index("/" + seg + "/") + len(seg) + 1].lstrip("/") for f in files if ("/" + seg + "/") in "/" + f}) if seg else []
            if fix_rules and len(cands) == 1:
                ng = g.replace(g[:g.find(seg) + len(seg)], cands[0], 1) if seg in g else cands[0] + "/**"
                new_paths.append(ng)
                notes.append("rule `%s`: `%s` matched nothing, the folder moved to `%s`; I updated the rule to `%s`." % (r["id"], g, cands[0], ng))
                changed = True
            else:
                new_paths.append(g)
                notes.append("rule `%s`: `%s` matches no file any more%s. Update it (`nsit remember ... --replaces %s`) or retire it (`nsit retire %s`)."
                             % (r["id"], g, " (maybe %s)" % ", ".join("`%s`" % c for c in cands[:3]) if cands else "", r["id"], r["id"]))
        if changed:
            r["paths"] = new_paths
            r["note"] = "paths updated %s because the code moved" % iso()
            save_rule(root, r)
        if r.get("kind") == "lesson":  # a lesson names the command that fails on purpose
            continue
        for p in check_line_refs(root, r.get("text", ""), files_set, scripts, targets):
            notes.append("rule `%s`: %s." % (r["id"], p))
    # 2. CLAUDE.md and friends: stale references and duplicate lines
    seen = {}
    said = [("rule `%s`" % r["id"], r.get("text", "")) for r in load_rules(root) if r.get("kind") != "lesson"]
    for f in instruction_files(root, files):
        try:
            lines = open(os.path.join(root, f), encoding="utf-8").read().splitlines()
        except Exception:
            continue
        if len(lines) > 200:
            notes.append("%s is %d lines long; move scoped detail out of it (rules for one folder or command belong in `nsit remember --paths/--when-command`)." % (f, len(lines)))
        in_code = False
        for i, line in enumerate(lines, 1):
            if line.strip().startswith("```"):
                in_code = not in_code
                continue
            if in_code or line.strip().startswith("<!--"):
                continue
            for p in check_line_refs(root, line, files_set, scripts, targets):
                notes.append("%s:%d %s — “%s”. Fix that line in place (or delete it if it no longer applies)." % (f, i, p, line.strip()[:120]))
            m = SCOPED_LINE.search(line)
            if m and f in ("CLAUDE.md", ".claude/CLAUDE.md", "AGENTS.md"):
                d = m.group(2).strip("/")
                d = d[2:] if d.startswith("./") else d
                if d and os.path.isdir(os.path.join(root, d)):
                    notes.append("scope: %s:%d is only about `%s/` but loads in every session — “%s”. Move it: "
                                 "`nsit remember \"...\" --paths '%s/**' --why \"...\"`, then delete the line here."
                                 % (f, i, d, line.strip()[:100], d))
            if any(TOOL_OF.get(w.lower()) for w in re.findall(r"[A-Za-z][\w'-]*", line)):
                said.append(("%s:%d" % (f, i), line.strip()))
            n = norm_line(line)
            if len(n) >= 20:
                if n in seen:
                    notes.append("%s:%d repeats %s — “%s”. Delete the duplicate." % (f, i, seen[n], line.strip()[:100]))
                else:
                    seen[n] = "%s:%d" % (f, i)
    # 3. instructions that contradict each other on which tool to use
    clashes = 0
    for i, (la, ta) in enumerate(said):
        for lb, tb in said[i + 1:]:
            why = clash(ta, tb) if clashes < 5 else None
            if why:
                clashes += 1
                notes.append("clash: %s and %s contradict each other (%s) — “%s” / “%s”. Ask which one holds, then keep only that one "
                             "(edit the line in place, or `nsit remember ... --replaces <id>` / `nsit retire <id>`)." % (la, lb, why, ta[:90], tb[:90]))
    return notes

# --------------------------------------------------------------------------- session state


def state_path(root, session_id):
    return os.path.join(data_dir(root), "session-%s.json" % re.sub(r"[^\w-]", "", session_id or "none")[:64])


def load_state(root, session_id):
    try:
        with open(state_path(root, session_id), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"shown": [], "checkpoints": [], "pending_failure": None, "bash_since_failure": 0, "last_expiry": 0}


def save_state(root, session_id, st):
    with open(state_path(root, session_id), "w", encoding="utf-8") as f:
        json.dump(st, f)
    # what the CLI uses as provenance for `nsit remember`
    cur = {"session_id": session_id, "last_prompt": st.get("last_prompt", ""), "at": iso()}
    # the `nsit` CLI, run from Claude's Bash tool, doesn't get CLAUDE_PLUGIN_DATA, so it reads the copy in the fallback folder
    for d in {data_dir(root), fallback_dir(root)}:
        with open(os.path.join(d, "current.json"), "w", encoding="utf-8") as f:
            json.dump(cur, f)


def current_session(root):
    for d in (data_dir(root), fallback_dir(root)):
        try:
            with open(os.path.join(d, "current.json"), encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {}

# --------------------------------------------------------------------------- formatting for Claude


def short(r, with_meta=True):
    s = "- [%s] %s" % (r["id"], r.get("text", ""))
    if with_meta:
        meta = []
        if r.get("why"):
            meta.append("why: " + r["why"])
        meta.append("%s, %s" % ((r.get("said_by") or "?").replace(" (the person)", ""), (r.get("said_at") or "")[:10]))
        if r.get("until"):
            meta.append("until " + describe_until(r["until"]))
        if r.get("enforce") == "block" or r.get("violations", 0) >= BREAKS_BEFORE_BLOCK:
            meta.append("enforced: breaking it is blocked")
        s += " (" + "; ".join(meta) + ")"
    return s


PROTOCOL = """How to keep this memory (the `nsit` command is on your PATH):
- When the person states something lasting (a decision, convention, preference, a correction, or "leave X alone until Y"), record it before you go on:
  nsit remember "<the rule, one imperative line>" --why "<their reason>" [--paths 'src/x/**'] [--until 'merged:<branch>' | 'after:YYYY-MM-DD' | 'version:1.4.0' | 'tag:v2*' | 'gone:<path>' | 'exists:<path>' | 'session'] [--when-command '<regex>'] [--when-prompt 'word,word'] [--block-command '<regex>'] [--block-content '<regex>'] [--block-edit] [--enforce block] [--replaces <id>] [--id <short-kebab-name>] [--who "<who decided>"] [--kind decision|rule|lesson]
- --who is who made or agreed the decision (default: the person you're talking to); mention others in --why.
- Scope it as narrowly as they meant it: --paths for a folder, --when-command / --when-prompt for a task or moment. A remark for today or for one branch gets --until; nothing temporary is permanent.
- If it changes an existing rule, pass --replaces <id> (never keep both). If it contradicts a line in CLAUDE.md, edit that line in place and pass --home CLAUDE.md.
- When a failure teaches you how the project really works (the right command, a required setup step), record it with --kind lesson.
- If you broke a rule and the person corrects you, run `nsit violated <id>`; repeat breaks get blocked. `nsit retire <id> --reason ...` ends a rule. `nsit list` shows them.
- Run each `nsit` command on its own, not chained with other commands: on its own it needs no approval.
- Never put a secret (a key, token, password, .env value) in a rule."""


def emit(event, context=None, decision=None, reason=None):
    out = {}
    hso = {"hookEventName": event}
    if context:
        hso["additionalContext"] = context[:9500]
    if event == "PreToolUse" and decision:
        hso["permissionDecision"] = decision
        if reason:
            hso["permissionDecisionReason"] = reason[:4000]
    if len(hso) > 1:
        out["hookSpecificOutput"] = hso
    if out:
        sys.stdout.write(json.dumps(out))

# --------------------------------------------------------------------------- hooks


def maybe_expire(root, sid, st, force=False):
    t = now().timestamp()
    if not force and t - st.get("last_expiry", 0) < 30:
        return []
    st["last_expiry"] = t
    return expire_rules(root, sid)


def ended_lines(ended):
    return ["- [%s] %s — ended: %s. It no longer applies; don't follow it." % (r["id"], r.get("text", ""), why) for r, why in ended]


def hook_session_start(inp, root):
    sid = inp.get("session_id", "")
    st = load_state(root, sid)
    st["shown"], st["checkpoints"] = [], []
    ended = maybe_expire(root, sid, st, force=True)
    stale = stale_report(root)
    rules = load_rules(root)
    glob = [r for r in rules if not (r.get("paths") or r.get("when_command") or r.get("when_prompt")) and not r.get("home")]
    scoped = [r for r in rules if r not in glob and not r.get("home")]
    out = ["%s Project memory: %d active rule%s in .claude/nsit/rules/." % (TAG, len(rules), "" if len(rules) == 1 else "s")]
    if glob:
        out.append("Rules for the whole project:")
        out += [short(r) for r in glob]
    if scoped:
        places = sorted({p for r in scoped for p in (r.get("paths") or [])})
        cmds = sorted({r["when_command"] for r in scoped if r.get("when_command")})
        tasks = sorted({w for r in scoped for w in (r.get("when_prompt") or [])})
        bits = []
        if places:
            bits.append("folders/files " + ", ".join("`%s`" % p for p in places[:12]))
        if cmds:
            bits.append("commands " + ", ".join("`%s`" % c for c in cmds[:8]))
        if tasks:
            bits.append("tasks about " + ", ".join(tasks[:12]))
        out.append("%d more rule%s only where %s (%s); they are shown when you get there." % (
            len(scoped), " applies" if len(scoped) == 1 else "s apply", "it belongs" if len(scoped) == 1 else "they belong", "; ".join(bits)))
    if ended:
        out.append("Rules that ended since last time (moved to .claude/nsit/retired/):")
        out += ended_lines(ended)
    misplaced = [n[len("scope: "):] for n in stale if n.startswith("scope: ")]
    clashing = [n[len("clash: "):] for n in stale if n.startswith("clash: ")]
    stale = [n for n in stale if not n.startswith(("scope: ", "clash: "))]
    if stale:
        out.append("Out of date — fix these first, in place (the person has agreed to housekeeping like this):")
        out += ["- " + s for s in stale[:15]]
    if clashing:
        out.append("Contradicting each other — don't guess which one holds:")
        out += ["- " + s for s in clashing]
    if misplaced:
        out.append("In the wrong place — these lines apply to one folder only:")
        out += ["- " + s for s in misplaced[:8]]
    out.append(PROTOCOL)
    save_state(root, sid, st)
    emit("SessionStart", "\n".join(out))


DECISION_MARKERS = re.compile(
    r"(?i)\b(always|never|from now on|going forward|in future|next time|don'?t|do not|stop\b|avoid|make sure|remember|"
    r"we (?:agreed|decided|use|prefer)|let'?s (?:use|go with|keep|stick)|instead of|prefer|until|for now|for today|"
    r"no longer|anymore|is now|are now|we now|has moved|moved to|renamed|switch(?:ed)? to|leave .{1,40} alone|"
    r"don'?t touch|freeze|the rule|convention|because|policy|must|should)\b")
CORRECTION_MARKERS = re.compile(
    r"(?i)(\bi(?:'?ve| have)? (?:already )?(?:told|said|asked) you\b|\bagain\b|\bhow many times\b|\bstop doing\b|\bwhy did you\b|\byou (?:keep|always|still)\b|"
    r"\bthat'?s (?:wrong|not how)\b|\bwe already (?:agreed|decided)\b|\bi already\b)")
FORGET_MARKERS = re.compile(r"(?i)\b(forget (?:about )?(?:that|the|it)|no longer (?:applies|needed|true)|doesn'?t apply|drop the rule|ignore the rule|not anymore)\b")
# the clearest signs of something lasting: for these, Claude may not finish its reply until it has recorded it (or said why not)
STRONG_DECISION = re.compile(
    r"(?i)\b(from now on|going forward|in future|always|never(?! mind)|we (?:agreed|decided)|agreed with|let'?s (?:use|go with|stick)|"
    r"leave .{1,40} alone|don'?t touch|freeze|until the|until it|no longer|switch(?:ed)? to|we now|instead of|convention|policy)\b")
ONE_OFF = re.compile(r"(?i)\b(just this once|this time only|only this time|one-off|one off|just for now|for this task)\b")
RECORDING = re.compile(r"\bnsit\s+(remember|add|retire|forget|violated)\b")


def hook_user_prompt(inp, root):
    sid = inp.get("session_id", "")
    prompt = inp.get("prompt", "") or ""
    st = load_state(root, sid)
    st["last_prompt"] = redact(prompt.strip())[:400]
    ended = maybe_expire(root, sid, st)
    rules = load_rules(root)
    out = []
    if ended:
        out.append(TAG + " These rules just ended and no longer apply:")
        out += ended_lines(ended)
    # task-scoped rules: bring them up when the task is about them
    pl = prompt.lower()
    hits = [r for r in rules if r.get("when_prompt") and any(re.search(r"\b%s" % re.escape(w.lower()), pl) for w in r["when_prompt"])]
    hits = [r for r in hits if r["id"] not in st["shown"]]
    if hits:
        out.append(TAG + " Rules for this kind of task:")
        out += [short(r) for r in hits]
        st["shown"] += [r["id"] for r in hits]
    st["must_record"] = None
    if len(prompt) < 4000 and (CORRECTION_MARKERS.search(prompt) or FORGET_MARKERS.search(prompt)
                                or (STRONG_DECISION.search(prompt) and not prompt.rstrip().endswith("?") and not ONE_OFF.search(prompt))):
        st["must_record"] = st["last_prompt"][:200]
    if CORRECTION_MARKERS.search(prompt):
        rel = sorted(rules, key=lambda r: -similarity(prompt, r.get("text", "") + " " + (r.get("why") or "")))[:3]
        out.append(TAG + " This sounds like a correction. If you broke a recorded rule, say so, fix it, and run `nsit violated <id>` "
                   "(repeat breaks get blocked). If the rule was never recorded, record it now with `nsit remember` and a --block-command / "
                   "--block-content / --block-edit pattern so it can be enforced." + ("\nClosest rules:\n" + "\n".join(short(r, False) for r in rel) if rel else ""))
    elif FORGET_MARKERS.search(prompt):
        rel = sorted(rules, key=lambda r: -similarity(prompt, r.get("text", "")))[:3]
        out.append(TAG + " If this ends a recorded rule, run `nsit retire <id> --reason \"...\"`." + ("\nClosest rules:\n" + "\n".join(short(r, False) for r in rel) if rel else ""))
    elif DECISION_MARKERS.search(prompt) and len(prompt) < 4000:
        rel = [r for r in rules if similarity(prompt, r.get("text", "")) >= 0.15][:3]
        out.append(TAG + " If this message sets something lasting (a decision, convention, preference, scope or a temporary freeze) "
                   "rather than a one-off step, record it now with `nsit remember \"...\" --why \"...\"`, scoped as narrowly as they meant it "
                   "(--paths / --when-command / --when-prompt) and with --until if it is temporary. Use their reason; if they gave none, write \"not stated\". "
                   "If it changes an existing rule, pass --replaces <id>; if it contradicts CLAUDE.md, edit that line instead of adding a second one."
                   + ("\nRelated rules already recorded:\n" + "\n".join(short(r, False) for r in rel) if rel else ""))
    save_state(root, sid, st)
    emit("UserPromptSubmit", "\n".join(out) if out else None)


EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
SHELL_OPS = {";", "&&", "||", "|", "&", ">", ">>", "<", "<<", "|&"}


def is_plain_nsit(cmd, root=None):
    """Only `nsit ...` calls, joined by && or ; at most, optionally after a `cd` into the project: safe to auto-approve."""
    cmd = re.sub(r"\\\n", " ", cmd or "")  # line continuations
    m = re.match(r"^\s*cd\s+(\"[^\"$`]+\"|'[^']+'|[\w./@~-]+)\s*&&\s*", cmd)
    if m and root:
        target = os.path.realpath(os.path.expanduser(m.group(1).strip("'\"")))
        if target != os.path.realpath(root) and not target.startswith(os.path.realpath(root) + os.sep):
            return False
        cmd = cmd[m.end():]
    if not re.match(r"^\s*nsit(\s|$)", cmd) or "`" in cmd or "$(" in cmd or "\n" in cmd.strip():
        return False
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return False
    expect_cmd = True
    for t in toks:
        if t in ("&&", ";"):
            expect_cmd = True
        elif t in SHELL_OPS:
            return False
        elif expect_cmd:
            if t != "nsit":
                return False
            expect_cmd = False
    return True


def new_content(tool, ti):
    if tool == "Write":
        return ti.get("content", "") or ""
    if tool == "Edit":
        return ti.get("new_string", "") or ""
    if tool == "MultiEdit":
        return "\n".join(e.get("new_string", "") or "" for e in ti.get("edits", []) or [])
    if tool == "NotebookEdit":
        return ti.get("new_source", "") or ""
    return ""


WRITE_VERBS = re.compile(r"(\bsed\s+-i|\brm\b|\bmv\b|\bcp\b|\btee\b|>|\bgit\s+(?:checkout|restore)\s+--?)")
HARMLESS_REDIRECT = re.compile(r"\d?>&\d|&?\d?>>?\s*/dev/null")  # 2>&1, 2>/dev/null: these write nothing


def violation_check(root, r, tool, ti, rel):
    """Return a description of how this tool call breaks rule r, or None."""
    if tool == "Bash":
        cmd = ti.get("command", "") or ""
        if r.get("block_command"):
            try:
                if re.search(r["block_command"], cmd):
                    return "runs `%s`" % cmd[:120]
            except re.error:
                pass
        if r.get("block_edit") and r.get("paths") and WRITE_VERBS.search(HARMLESS_REDIRECT.sub(" ", cmd)):
            for g in r["paths"]:
                lit = re.split(r"[*?{]", g)[0].rstrip("/")
                if lit and lit in cmd:
                    return "changes files under `%s` from the shell" % lit
        return None
    if tool in EDIT_TOOLS and rel is not None:
        if r.get("paths") and not path_matches(rel, r["paths"]):
            return None
        if r.get("block_edit") and r.get("paths"):
            return "edits `%s`" % rel
        if r.get("block_content"):
            try:
                m = re.search(r["block_content"], new_content(tool, ti), re.M)
                if m:
                    return "writes `%s` into `%s`" % (m.group(0)[:60], rel)
            except re.error:
                pass
    return None


def hook_pre_tool(inp, root):
    sid = inp.get("session_id", "")
    tool = inp.get("tool_name", "")
    ti = inp.get("tool_input", {}) or {}
    st = load_state(root, sid)
    ended = maybe_expire(root, sid, st)
    rules = load_rules(root)
    cmd = ti.get("command", "") if tool == "Bash" else ""
    rel = rel_path(root, ti.get("file_path") or ti.get("notebook_path") or ti.get("path")) if tool != "Bash" else None
    ctx = ended_lines(ended)
    if ctx:
        ctx.insert(0, TAG + " These rules just ended and no longer apply:")

    # 1. enforcement: a rule with a block pattern that this call breaks. Prohibitions written in CLAUDE.md count too:
    #    the first break saves them as a rule (home: that line), so the next break is blocked like any other.
    known = {r.get("block_command") for r in rules} | {r.get("home") for r in rules}
    written = [w for w in written_rules(root) if w.get("block_command") not in known and w["home"] not in known]
    deny, warn = [], []
    for r in rules + written:
        how = violation_check(root, r, tool, ti, rel)
        if not how:
            continue
        r["violations"] = r.get("violations", 0) + 1
        r["last_violation"] = iso()
        if r in written:
            r["id"] = unique_id(root, r["id"])
            r["said_at"] = iso()
            r["source"] = "session %s: first break of the line in %s" % (sid[:8], r["home"])
            rules.append(r)
        save_rule(root, r)
        blocked = r.get("enforce") == "block" or r["violations"] >= BREAKS_BEFORE_BLOCK
        msg = "This %s, which breaks project rule [%s]: %s\nWhy: %s\n(Said by %s on %s%s.)" % (
            how, r["id"], r.get("text", ""), r.get("why") or "not stated",
            (r.get("said_by") or "?").replace(" (the person)", ""), (r.get("said_at") or "")[:10],
            "; ends when " + describe_until(r["until"]) if r.get("until") else "")
        if blocked:
            deny.append(msg + "\nBlocked: this rule has been broken %d time%s, so it is enforced now. Do it the way the rule says. "
                        "If the person explicitly wants an exception, ask them to make it themselves; if the rule is wrong, change it with "
                        "`nsit remember ... --replaces %s` or end it with `nsit retire %s`." % (r["violations"], "" if r["violations"] == 1 else "s", r["id"], r["id"]))
        else:
            warn.append(msg + "\nUndo this unless the person asked for it. The next break will be blocked.")
        st["shown"].append(r["id"])
    if deny:
        save_state(root, sid, st)
        emit("PreToolUse", None, "deny", TAG + "\n" + "\n\n".join(deny))
        return

    # 2. auto-approve the plugin's own CLI
    if tool == "Bash" and is_plain_nsit(cmd, root):
        save_state(root, sid, st)
        emit("PreToolUse", "\n".join(ctx) or None, "allow", "never-say-it-twice: its own memory command")
        return

    # 3. scoped rules: bring them up at the folder / command they belong to
    due = []
    for r in rules:
        if r["id"] in st["shown"]:
            continue
        if rel is not None and r.get("paths") and path_matches(rel, r["paths"]):
            due.append(r)
        elif tool == "Bash" and r.get("when_command"):
            try:
                if re.search(r["when_command"], cmd):
                    due.append(r)
            except re.error:
                pass
    st["shown"] += [r["id"] for r in due]
    if due and (tool in ("Write", "NotebookEdit") or (tool == "Bash" and any(r.get("when_command") for r in due))):
        # first time at this place/moment: stop once so the rule is read *before* acting
        save_state(root, sid, st)
        what = "editing `%s`" % rel if rel else "running `%s`" % cmd[:80]
        emit("PreToolUse", None, "deny", "%s Before %s, the project has rules for this:\n%s\nIf what you're doing follows them, run the same call again; otherwise adjust it first."
             % (TAG, what, "\n".join(short(r) for r in due)))
        return
    if due:
        ctx.append("%s Rules for %s:" % (TAG, "`%s`" % rel if rel else "this command"))
        ctx += [short(r) for r in due]
    ctx += warn
    save_state(root, sid, st)
    emit("PreToolUse", "\n".join(ctx) if ctx else None)


ENV_ERRORS = re.compile(
    r"(?i)(command not found|not found: |missing script|unknown (?:command|option|script|flag)|no such file|cannot find module|"
    r"module not found|modulenotfounderror|enoent|unsupported engine|requires? node|engine \"node\" is incompatible|"
    r"is not recognized|invalid option|unrecognized (?:option|argument)|no rule to make target|could not resolve|"
    r"is not installed|did you mean|not a git repository|no such option|unknown subcommand|usage:|permission denied|"
    r"address already in use|eaddrinuse|connection refused|econnrefused|wrong node|nvm use|bad engine)")


def first_error_line(text):
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    for l in lines:
        if ENV_ERRORS.search(l):
            return l[:200]
    for l in lines:
        if re.search(r"(?i)error|fail|not found|denied", l):
            return l[:200]
    return lines[-1][:200] if lines else ""


def command_core(cmd):
    """Drop `cd x &&`, env assignments and surrounding whitespace so commands compare by what they run."""
    c = cmd.strip()
    c = re.sub(r"^(?:cd\s+\S+\s*&&\s*)+", "", c)
    c = re.sub(r"^(?:[A-Z_][A-Z0-9_]*=\S*\s+)+", "", c)
    c = re.sub(r"\s*\|\s*(?:tail|head)(?:\s+-n)?(?:\s+[-+]?\d+)?\s*$", "", c)  # `| tail -50` only trims the output
    c = HARMLESS_REDIRECT.sub(" ", c)
    return re.sub(r"\s+", " ", c).strip()


def family(cmd):
    c = command_core(cmd)
    try:
        parts = shlex.split(c)
    except ValueError:
        parts = c.split()
    if not parts:
        return ""
    head = os.path.basename(parts[0])
    if head in ("npm", "npx", "yarn", "pnpm", "bun", "node", "nvm", "vite", "vitest", "jest", "tsc", "eslint"):
        return "js"
    if head.startswith("python") or head in ("pip", "pip3", "pytest", "poetry", "uv"):
        return "py"
    return head


SETUP_STEP = re.compile(r"^(?:npm (?:ci|i|install)|yarn(?: install)?|pnpm (?:i|install)|bun install|pip3? install|poetry install|uv sync|"
                        r"bundle install|go mod download|nvm (?:use|install)|ls|cat|grep|git (?:status|log|diff))\b")


def replaces_command(bad, good):
    """Does `good` look like the corrected form of `bad` (not a setup step or an unrelated command)?"""
    if family(bad) != family(good) or not family(good) or SETUP_STEP.match(good):
        return False
    tb, tg = bad.split(), good.split()
    if len(tg) < len(tb) and tb[:len(tg)] == tg:  # `npm run` after `npm run test:unit` lists scripts; it doesn't replace it
        return False
    if tb[:2] == tg[:2]:
        return True
    return difflib.SequenceMatcher(None, bad, good).ratio() >= 0.5


def hook_post_tool(inp, root, failed=False):
    sid = inp.get("session_id", "")
    if inp.get("tool_name") != "Bash":
        return
    cmd = (inp.get("tool_input", {}) or {}).get("command", "") or ""
    resp = inp.get("tool_response")
    err_text = ""
    if failed:
        err_text = inp.get("error") or ""
        if not err_text and resp is not None:
            err_text = resp if isinstance(resp, str) else json.dumps(resp)
    elif isinstance(resp, dict):
        code = resp.get("exit_code", resp.get("exitCode", resp.get("returnCode")))
        out_text = (resp.get("stderr") or "") + "\n" + (resp.get("stdout") or "")
        if (isinstance(code, int) and code != 0) or resp.get("interrupted"):
            failed = True
            err_text = out_text
        elif "|" in cmd and ENV_ERRORS.search(out_text):  # `npm run x 2>&1 | tail` exits 0 even when x failed
            failed = True
            err_text = out_text
    st = load_state(root, sid)
    if os.environ.get("NSIT_DEBUG"):
        with open(os.path.join(data_dir(root), "debug.log"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"event": inp.get("hook_event_name"), "keys": sorted(inp.keys()), "resp_type": type(resp).__name__,
                                "err": redact(str(err_text))[:300]}) + "\n")
    if RECORDING.search(cmd):
        st["must_record"] = None
    if is_plain_nsit(cmd, root) or touches_secret_file(cmd):
        save_state(root, sid, st)
        return
    out = None
    if failed:
        line = redact(first_error_line(err_text))
        st["pending_failure"] = {"cmd": redact(command_core(cmd))[:300], "err": line, "env": bool(ENV_ERRORS.search(err_text or "")), "at": iso()}
        st["bash_since_failure"] = 0
    else:
        pf = st.get("pending_failure")
        if pf:
            st["bash_since_failure"] = st.get("bash_since_failure", 0) + 1
            good = redact(command_core(cmd))[:300]
            if good != pf["cmd"] and replaces_command(pf["cmd"], good):
                st["pending_failure"] = None
                if pf["env"]:
                    out = record_lesson(root, sid, pf, good)
                else:
                    out = ("%s Earlier `%s` failed (%s), then `%s` worked. If that taught you something about how this project really works "
                           "(not just a bug you fixed), record it: `nsit remember \"...\" --kind lesson --why \"...\"`." % (TAG, pf["cmd"], pf["err"], good))
            elif st["bash_since_failure"] > 6:
                st["pending_failure"] = None
    save_state(root, sid, st)
    emit("PostToolUseFailure" if inp.get("hook_event_name") == "PostToolUseFailure" else "PostToolUse", out)


def record_lesson(root, sid, pf, good):
    bad = pf["cmd"]
    block = r"(^|[;&|]\s*|&&\s*)" + re.escape(bad) + r"(\s|$)"
    for r in load_rules(root):
        if r.get("block_command") == block:
            return None
    text = "Run `%s`, not `%s`." % (good, bad)
    r = {
        "id": unique_id(root, "lesson-" + slug(bad, 4)), "kind": "lesson", "status": "active", "text": text,
        "why": "`%s` fails in this project: %s" % (bad, pf["err"] or "error"),
        "said_by": "never-say-it-twice (learned from a failed command)", "said_at": iso(),
        "source": "session %s: `%s` failed, then `%s` worked" % (sid[:8], bad, good),
        "when_command": None, "block_command": block, "enforce": "remind", "violations": 1,
    }
    save_rule(root, r)
    return ("%s Learned: %s (saved as rule [%s]; next session will know, and running `%s` again will be blocked). "
            "If the reason is more specific than the error line, improve it with `nsit remember \"...\" --kind lesson --why \"...\" --replaces %s`."
            % (TAG, text, r["id"], bad, r["id"]))


def hook_stop(inp, root):
    """Claude is about to finish its reply. If the person said something lasting and nothing was recorded, send Claude back once."""
    sid = inp.get("session_id", "")
    st = load_state(root, sid)
    said = st.get("must_record")
    if not said or inp.get("stop_hook_active"):
        return
    st["must_record"] = None  # ask once per message, never loop
    save_state(root, sid, st)
    sys.stdout.write(json.dumps({"decision": "block", "reason": (
        "%s Before you finish: the person said “%s”, which sounds lasting (a decision, correction or freeze), and nothing was "
        "recorded. If it is, record it now: `nsit remember \"...\" --why \"...\"` (scoped and with --until as they meant it), "
        "`nsit violated <id>` if they corrected a broken rule, or `nsit retire <id> --reason \"...\"` if it ended one. "
        "If it was only a one-off instruction for this task, say so in one short line and stop." % (TAG, said))}))


def hook_session_end(inp, root):
    sid = inp.get("session_id", "")
    for r in load_rules(root):
        if r.get("until") and "session" in split_until(r["until"]) and sid[:8] in (r.get("source") or ""):
            retire(root, r, "ended", "the session it was meant for ended")
    try:
        os.remove(state_path(root, sid))
    except OSError:
        pass


def hook(event):
    try:
        raw = sys.stdin.read()
        inp = json.loads(raw) if raw.strip() else {}
    except Exception:
        inp = {}
    root = project_root(inp.get("cwd"))
    try:
        if event == "SessionStart":
            hook_session_start(inp, root)
        elif event == "UserPromptSubmit":
            hook_user_prompt(inp, root)
        elif event == "PreToolUse":
            hook_pre_tool(inp, root)
        elif event == "PostToolUse":
            hook_post_tool(inp, root)
        elif event == "PostToolUseFailure":
            hook_post_tool(inp, root, failed=True)
        elif event == "Stop":
            hook_stop(inp, root)
        elif event == "SessionEnd":
            hook_session_end(inp, root)
    except Exception as e:  # a memory plugin must never break the session
        try:
            with open(os.path.join(data_dir(root), "errors.log"), "a", encoding="utf-8") as f:
                f.write("%s %s %r\n" % (iso(), event, e))
        except Exception:
            pass
    return 0

# --------------------------------------------------------------------------- CLI


def unique_id(root, base):
    rid, n = base, 2
    while os.path.exists(os.path.join(store(root), rid + ".md")):
        rid = "%s-%d" % (base, n)
        n += 1
    return rid


def find_rule(root, rid):
    for r in load_rules(root):
        if r["id"] == rid:
            return r
    return None


def instruction_conflicts(root, text):
    hits = []
    ticks = set(re.findall(r"`([^`]+)`", text))
    for f in instruction_files(root, project_files(root)):
        try:
            lines = open(os.path.join(root, f), encoding="utf-8").read().splitlines()
        except Exception:
            continue
        for i, line in enumerate(lines, 1):
            if len(line.strip()) < 8:
                continue
            lt = set(re.findall(r"`([^`]+)`", line))
            why = clash(text, line)
            if why or similarity(text, line) >= 0.3 or (ticks & lt):
                hits.append("%s:%d “%s”%s" % (f, i, line.strip()[:140], "  ← contradicts it: %s" % why if why else ""))
    return hits[:5]


def parse_args(argv):
    pos, opts, i = [], {}, 0
    flags = {"--block-edit", "--force", "--json", "--all"}
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a
            v = True
            if "=" in a:
                k, v = a.split("=", 1)
            elif k not in flags and i + 1 < len(argv):
                i += 1
                v = argv[i]
            opts[k[2:].replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    return pos, opts


def cmd_remember(root, pos, o):
    text = " ".join(pos).strip()
    if not text:
        print("usage: nsit remember \"<rule>\" --why \"<reason>\" [options]  (see `nsit help`)")
        return 2
    clean = redact(text)
    secret = clean != text
    text = clean[:MAX_RULE_CHARS]
    try:
        until = normalize_until(o.get("until", ""), root) if o.get("until") else None
    except ValueError as e:
        print("error: %s" % e)
        return 2
    for k in ("block_command", "block_content", "when_command"):
        if o.get(k):
            try:
                re.compile(o[k])
            except re.error as e:
                print("error: --%s is not a valid regex: %s" % (k.replace("_", "-"), e))
                return 2
    rules = load_rules(root)
    replaces = o.get("replaces")
    old = find_rule(root, replaces) if replaces else None
    if replaces and not old:
        print("error: no active rule with id %r (see `nsit list`)" % replaces)
        return 2
    if not old and not o.get("force"):
        near = sorted(((similarity(text, r.get("text", "")), r) for r in rules), key=lambda x: -x[0])
        near = [r for s, r in near if s >= 0.45]
        if near:
            print("Not saved: this looks like an existing rule:\n" + "\n".join(short(r, False) for r in near[:3]) +
                  "\nIf it changes that rule, run again with --replaces <id>. If it really is a different rule, run again with --force.")
            return 3
    clashing = [(r, clash(text, r.get("text", ""))) for r in rules if r is not old and (not old or r["id"] != old["id"])]
    clashing = [(r, why) for r, why in clashing if why and r.get("kind") != "lesson"]
    if clashing and not o.get("force"):
        print("Not saved: this contradicts an existing rule:\n" + "\n".join("%s  (%s)" % (short(r, False), why) for r, why in clashing[:3]) +
              "\nIf the new one is what holds now, run again with --replaces <id>. If both really hold, run again with --force.")
        return 3
    cur = current_session(root)
    sid = cur.get("session_id", "")
    paths = [p.strip() for p in re.split(r"[,\n]", o.get("paths", "") or "") if p.strip()] if o.get("paths") else (old or {}).get("paths", [])
    kind = o.get("kind") or ("lesson" if (old or {}).get("kind") == "lesson" else "decision")
    base = (re.sub(r"[^a-z0-9]+", "-", o["id"].lower()).strip("-")[:48] or "rule") if o.get("id") else slug(text)
    rid = base if old and base == old["id"] else unique_id(root, base)  # a replacement gets an id that matches what it now says
    r = {
        "id": rid, "kind": kind, "status": "active", "text": text,
        "why": o.get("why") or "not stated",
        "quote": o.get("quote") or cur.get("last_prompt", "")[:300],
        "said_by": o.get("who") or person(root),
        "said_at": iso(),
        "source": "session %s%s" % (sid[:8] or "?", " (replaces an earlier version from %s)" % (old.get("said_at", "?")[:10]) if old else ""),
        "paths": paths,
        "when_command": o.get("when_command") or (old or {}).get("when_command"),
        "when_prompt": [w.strip() for w in o["when_prompt"].split(",") if w.strip()] if o.get("when_prompt") else (old or {}).get("when_prompt", []),
        "until": until if "until" in o else (old or {}).get("until"),
        "block_command": o.get("block_command") or (old or {}).get("block_command"),
        "block_content": o.get("block_content") or (old or {}).get("block_content"),
        "block_edit": bool(o.get("block_edit")) or bool((old or {}).get("block_edit")),
        # a freeze ("leave X alone") is blocked from the first break; other rules remind once, then block
        "enforce": o.get("enforce") or (old or {}).get("enforce") or ("block" if o.get("block_edit") else "remind"),
        # recorded because the person corrected Claude: it was broken once already, so the next break is blocked
        "violations": int((old or {}).get("violations", 0)) or (1 if CORRECTION_MARKERS.search(cur.get("last_prompt", "")) else 0),
        "home": o.get("home"),
        "replaces": replaces,
    }
    if r["until"] and "merged" in [c.partition(":")[0] for c in split_until(r["until"])]:
        r["main_at"] = run(["git", "rev-parse", default_branch(root)], root)[1] or None
    if old:
        retire(root, dict(old), "replaced", "replaced by a newer version on %s: %s" % (iso()[:10], text[:120]), superseded_by=rid)
    path = save_rule(root, r)
    print("%s rule [%s] in %s" % ("Replaced" if old else "Saved", rid, os.path.relpath(path, root)))
    print(short(r))
    print("Applies to: " + where(r) + (". Ends when " + describe_until(r["until"]) if r.get("until") else ""))
    if r["violations"] and not old and r.get("enforce") != "block" and (r.get("block_command") or r.get("block_content") or r.get("block_edit")):
        print("Counted as broken once already (they had to correct you), so the next break is blocked.")
    if secret:
        print("Note: something that looked like a secret was removed before saving.")
    conflicts = [c for c in instruction_conflicts(root, text) if not o.get("home")]
    if conflicts:
        print("These lines in the instruction files may say the same thing or the opposite. If one is now outdated, edit it in place "
              "(don't leave two versions); if it already says this, delete the rule with `nsit retire %s --reason duplicate`:\n  " % rid + "\n  ".join(conflicts))
    return 0


def cmd_list(root, pos, o):
    rules = load_rules(root)
    if o.get("json"):
        print(json.dumps([{k: v for k, v in r.items() if not k.startswith("_")} for r in rules], indent=2))
        return 0
    if not rules:
        print("No active rules yet.")
    for r in rules:
        print(short(r))
        print("    applies to: " + where(r))
    if o.get("all"):
        old = load_rules(root, "retired")
        if old:
            print("\nRetired:")
            for r in old:
                print("- [%s] %s (%s: %s)" % (r["id"], r.get("text", ""), r.get("status"), r.get("retired_reason", "")))
    return 0


def cmd_show(root, pos, o):
    r = find_rule(root, pos[0]) if pos else None
    if not r:
        print("no such rule")
        return 2
    print(open(r["_file"], encoding="utf-8").read())
    return 0


def cmd_retire(root, pos, o):
    r = find_rule(root, pos[0]) if pos else None
    if not r:
        print("usage: nsit retire <id> --reason \"...\"  (no active rule with that id)")
        return 2
    retire(root, r, "retired", o.get("reason") or "retired by request")
    print("Retired [%s]; moved to .claude/nsit/retired/." % r["id"])
    return 0


def cmd_violated(root, pos, o):
    r = find_rule(root, pos[0]) if pos else None
    if not r:
        print("usage: nsit violated <id> [--block-command REGEX | --block-content REGEX | --block-edit]")
        return 2
    r["violations"] = r.get("violations", 0) + 1
    r["last_violation"] = iso()
    for k in ("block_command", "block_content"):
        if o.get(k):
            r[k] = o[k]
    if o.get("block_edit"):
        r["block_edit"] = True
    save_rule(root, r)
    has_block = r.get("block_command") or r.get("block_content") or r.get("block_edit")
    print("Rule [%s] has now been broken %d time(s)." % (r["id"], r["violations"]))
    if r["violations"] >= BREAKS_BEFORE_BLOCK and has_block:
        print("From now on the action it forbids is blocked.")
    elif not has_block:
        print("It has no pattern to enforce it yet. Add one so the plugin can block it: "
              "`nsit violated %s --block-command '<regex>'` (or --block-content / --block-edit)." % r["id"])
    return 0


def cmd_check(root, pos, o):
    ended = expire_rules(root)
    for r, why in ended:
        print("ended [%s]: %s" % (r["id"], why))
    notes = stale_report(root)
    for n in notes:
        print(n if n.startswith(("scope: ", "clash: ")) else "stale: " + n)
    if not ended and not notes:
        print("Everything is current.")
    return 0


HELP = """nsit: never-say-it-twice project memory

  nsit remember "<rule>" --why "<reason>" [options]   record a decision, convention or lesson
      --paths 'glob,glob'        only in these files/folders (e.g. 'src/components/Modal/**')
      --when-command '<regex>'   only when running a matching shell command (e.g. '^git (commit|push)')
      --when-prompt 'w1,w2'      only when the task mentions these words
      --until '<cond> [or ...]'  ends by itself: merged:<branch> | after:YYYY-MM-DD | today | tag:<glob> |
                                 version:<x.y.z> | exists:<path> | gone:<path> | commit:<text> | session
      --block-command '<regex>'  shell commands that break it
      --block-content '<regex>'  text that must not be written (in --paths files, or anywhere)
      --block-edit               any edit to --paths breaks it (a freeze)
      --enforce block            block from the first break (default: remind once, then block)
      --replaces <id>            this changes an existing rule (the old one is retired, not kept)
      --id <short-kebab-name>, --kind decision|rule|lesson, --who "<who decided>", --quote "<their words>", --home CLAUDE.md, --force
  nsit list [--all] [--json]    active rules (and retired ones)
  nsit show <id>                one rule file
  nsit retire <id> --reason ""  end a rule
  nsit violated <id> [--block-command|--block-content|--block-edit]   a rule was broken again
  nsit check                    end rules whose condition is met; report stale lines and duplicates
"""


def main(argv):
    if len(argv) >= 2 and argv[0] == "hook":
        return hook(argv[1])
    if not argv or argv[0] in ("help", "-h", "--help"):
        print(HELP)
        return 0
    root = project_root()
    pos, opts = parse_args(argv[1:])
    fn = {"remember": cmd_remember, "add": cmd_remember, "list": cmd_list, "ls": cmd_list, "show": cmd_show,
          "retire": cmd_retire, "forget": cmd_retire, "violated": cmd_violated, "check": cmd_check}.get(argv[0])
    if not fn:
        print(HELP)
        return 2
    return fn(root, pos, opts)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
