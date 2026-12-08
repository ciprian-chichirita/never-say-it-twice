#!/usr/bin/env python3
"""Scenario tests for never-say-it-twice. Each test builds a throwaway git project and drives the hooks with
the same JSON Claude Code sends them. Run: python3 tests/test_nsit.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

NSIT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "solution", "lib", "nsit.py")


class Project:
    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="nsit-proj-"))
        self.data = tempfile.mkdtemp(prefix="nsit-data-")
        self.env = dict(os.environ, CLAUDE_PROJECT_DIR=self.root, CLAUDE_PLUGIN_DATA=self.data,
                        GIT_AUTHOR_NAME="Dana", GIT_COMMITTER_NAME="Dana",
                        GIT_AUTHOR_EMAIL="dana@example.invalid", GIT_COMMITTER_EMAIL="dana@example.invalid")
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Dana")
        self.write("package.json", json.dumps({"name": "demo", "version": "1.2.0", "scripts": {"test:unit": "vitest", "dev": "vite"}}))
        self.write("src/components/Modal/Modal.tsx", "export function Modal() {}\n")
        self.write("src/components/Button/Button.tsx", "export function Button() {}\n")
        self.write("src/api/client.ts", "export const get = () => 1\n")
        self.commit("init")
        self.sid = "sess-one-0001"

    def git(self, *a):
        return subprocess.run(["git"] + list(a), cwd=self.root, env=self.env, capture_output=True, text=True).stdout

    def write(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f:
            f.write(text)

    def commit(self, msg):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", msg)

    def cli(self, *args):
        p = subprocess.run([sys.executable, NSIT] + list(args), cwd=self.root, env=self.env, capture_output=True, text=True)
        return p.returncode, p.stdout + p.stderr

    def hook(self, event, **inp):
        inp.setdefault("session_id", self.sid)
        inp.setdefault("cwd", self.root)
        inp["hook_event_name"] = event
        p = subprocess.run([sys.executable, NSIT, "hook", event], input=json.dumps(inp), cwd=self.root, env=self.env,
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stderr
        out = json.loads(p.stdout) if p.stdout.strip() else {}
        hso = out.get("hookSpecificOutput", {})
        return hso.get("additionalContext", ""), hso.get("permissionDecision"), hso.get("permissionDecisionReason", "")

    def stop(self, active=False):
        p = subprocess.run([sys.executable, NSIT, "hook", "Stop"], cwd=self.root, env=self.env, capture_output=True, text=True,
                           input=json.dumps({"session_id": self.sid, "cwd": self.root, "hook_event_name": "Stop", "stop_hook_active": active}))
        return json.loads(p.stdout) if p.stdout.strip() else {}

    def new_session(self, sid):
        self.sid = sid
        return self.hook("SessionStart", source="startup")[0]

    def stored(self, sub="rules"):
        d = os.path.join(self.root, ".claude", "nsit", sub)
        out = ""
        for n in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            with open(os.path.join(d, n)) as f:
                out += f.read()
        return out

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)
        shutil.rmtree(self.data, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.p = Project()

    def tearDown(self):
        self.p.cleanup()


class RememberWhatWasAgreed(Base):
    def test_decision_comes_back_next_session_with_who_when_why(self):
        p = self.p
        p.new_session("sess-one-0001")
        ctx, _, _ = p.hook("UserPromptSubmit", prompt="From now on we use date-fns for dates, not moment, because moment is in maintenance mode")
        self.assertIn("nsit remember", ctx)
        code, out = p.cli("remember", "Use date-fns for dates, never moment.", "--why", "moment is in maintenance mode")
        self.assertEqual(code, 0, out)
        ctx = p.new_session("sess-two-0002")
        self.assertIn("Use date-fns for dates", ctx)
        self.assertIn("moment is in maintenance mode", ctx)
        self.assertIn("Dana", ctx)
        kept = p.stored()
        self.assertIn("said_at:", kept)
        self.assertIn("From now on we use date-fns", kept)  # their words, taken from the prompt
        self.assertIn("sess-one", kept)


class KnowWhenARuleStops(Base):
    def test_rule_ends_when_branch_merges(self):
        p = self.p
        p.git("checkout", "-q", "-b", "redesign")
        p.write("src/components/Modal/Modal.tsx", "export function Modal() { return 2 }\n")
        p.commit("redesign modal")
        p.git("checkout", "-q", "main")
        code, out = p.cli("remember", "Leave the Modal component alone.", "--why", "the redesign branch rewrites it",
                          "--paths", "src/components/Modal/**", "--until", "merged:redesign", "--block-edit")
        self.assertEqual(code, 0, out)
        _, dec, why = p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": os.path.join(p.root, "src/components/Modal/Modal.tsx"), "new_string": "x"})
        self.assertIsNotNone(dec)
        p.git("merge", "-q", "--no-ff", "-m", "Merge branch 'redesign'", "redesign")
        ctx = p.new_session("sess-two-0002")
        self.assertIn("ended", ctx)
        self.assertIn("redesign", ctx)
        self.assertNotIn("leave-modal", os.listdir(os.path.join(p.root, ".claude/nsit/rules")) if os.path.isdir(os.path.join(p.root, ".claude/nsit/rules")) else [])
        _, dec, _ = p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": os.path.join(p.root, "src/components/Modal/Modal.tsx"), "new_string": "x"})
        self.assertIsNone(dec)
        self.assertIn("branch `redesign` is merged", p.stored("retired"))

    def test_rule_ends_when_release_ships(self):
        p = self.p
        p.cli("remember", "Keep the old export format.", "--why", "clients still on 1.x", "--until", "version:2.0.0")
        self.assertIn("Keep the old export format", p.new_session("s2"))
        p.write("package.json", json.dumps({"name": "demo", "version": "2.0.0", "scripts": {"test:unit": "vitest"}}))
        ctx = p.new_session("s3")
        self.assertIn("ended", ctx)
        self.assertIn("version 2.0.0", ctx)

    def test_stale_line_in_claude_md_when_code_moved(self):
        p = self.p
        p.write("CLAUDE.md", "# Demo\n\n- API helpers live in `src/api/client.ts`.\n- Run tests with `npm run test`.\n")
        p.commit("docs")
        p.git("mv", "src/api", "src/services")
        p.commit("move api")
        ctx = p.new_session("s2")
        self.assertIn("CLAUDE.md:3", ctx)
        self.assertIn("src/api/client.ts", ctx)
        self.assertIn("CLAUDE.md:4", ctx)
        self.assertIn("test:unit", ctx)

    def test_scoped_rule_follows_moved_folder(self):
        p = self.p
        p.cli("remember", "Every API call goes through get().", "--why", "it adds auth headers", "--paths", "src/api/**")
        os.makedirs(os.path.join(p.root, "src/services"))
        p.git("mv", "src/api", "src/services/api")
        p.commit("move")
        ctx = p.new_session("s2")
        self.assertIn("moved", ctx)
        self.assertIn("src/services/api", p.stored())


    def test_until_next_release_without_a_version(self):
        p = self.p
        p.git("tag", "v1.2.0")
        code, out = p.cli("remember", "Keep the legacy CSV export button.", "--why", "support asked", "--until", "release")
        self.assertEqual(code, 0, out)
        self.assertIn("Keep the legacy CSV", p.new_session("s2"))
        p.write("CHANGELOG.md", "x")
        p.commit("more work")
        p.git("tag", "v1.3.0")
        ctx = p.new_session("s3")
        self.assertIn("v1.3.0", ctx)
        self.assertIn("ended", ctx)

    def test_until_merged_defaults_to_current_branch(self):
        p = self.p
        p.git("checkout", "-q", "-b", "feature/login")
        code, out = p.cli("remember", "Keep the login mock on.", "--until", "merged")
        self.assertIn("feature/login", out)
        p.git("checkout", "-q", "main")
        code, out = p.cli("remember", "Something for main.", "--until", "merged")
        self.assertEqual(code, 2)


class ApplyOnlyWhereItBelongs(Base):
    def test_folder_rule_only_in_its_folder(self):
        p = self.p
        p.cli("remember", "Modal styles use CSS variables only.", "--why", "theming", "--paths", "src/components/Modal/**")
        ctx = p.new_session("s2")
        self.assertNotIn("CSS variables only", ctx)
        ctx, dec, _ = p.hook("PreToolUse", tool_name="Read", tool_input={"file_path": os.path.join(p.root, "src/components/Button/Button.tsx")})
        self.assertNotIn("CSS variables", ctx)
        ctx, dec, _ = p.hook("PreToolUse", tool_name="Read", tool_input={"file_path": os.path.join(p.root, "src/components/Modal/Modal.tsx")})
        self.assertIn("CSS variables only", ctx)
        ctx, dec, _ = p.hook("PreToolUse", tool_name="Read", tool_input={"file_path": os.path.join(p.root, "src/components/Modal/Modal.tsx")})
        self.assertNotIn("CSS variables only", ctx)  # once per session, not every call

    def test_new_file_in_scoped_folder_stops_once(self):
        p = self.p
        p.cli("remember", "Name files in Modal/ with the Modal prefix.", "--paths", "src/components/Modal/**")
        p.new_session("s2")
        f = os.path.join(p.root, "src/components/Modal/Footer.tsx")
        _, dec, why = p.hook("PreToolUse", tool_name="Write", tool_input={"file_path": f, "content": "x"})
        self.assertEqual(dec, "deny")
        self.assertIn("Modal prefix", why)
        _, dec, _ = p.hook("PreToolUse", tool_name="Write", tool_input={"file_path": f, "content": "x"})
        self.assertIsNone(dec)

    def test_command_moment_rule(self):
        p = self.p
        p.cli("remember", "Run npm run lint before committing.", "--why", "CI rejects lint errors", "--when-command", "^git commit")
        ctx = p.new_session("s2")
        self.assertNotIn("CI rejects", ctx)
        ctx, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "git status"})
        self.assertIsNone(dec)
        _, dec, why = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "git commit -m x"})
        self.assertEqual(dec, "deny")
        self.assertIn("lint", why)

    def test_task_rule(self):
        p = self.p
        p.cli("remember", "Release notes go in CHANGELOG.md under Unreleased.", "--when-prompt", "release,changelog")
        ctx = p.new_session("s2")
        self.assertNotIn("Unreleased", ctx)
        ctx, _, _ = p.hook("UserPromptSubmit", prompt="fix the button color")
        self.assertNotIn("Unreleased", ctx)
        ctx, _, _ = p.hook("UserPromptSubmit", prompt="prepare the release please")
        self.assertIn("Unreleased", ctx)


    def test_root_claude_md_line_about_one_folder_is_flagged(self):
        p = self.p
        p.write("CLAUDE.md", "- In `src/api/` every call goes through get().\n- Keep commits small.\n")
        ctx = p.new_session("s2")
        self.assertIn("In the wrong place", ctx)
        self.assertIn("--paths 'src/api/**'", ctx)


class LearnFromFailure(Base):
    def test_failed_then_fixed_command_becomes_lesson_and_blocks_repeat(self):
        p = self.p
        p.new_session("s1")
        p.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "npm test"},
               error="Exit code 1\nnpm error Missing script: \"test\"")
        ctx, _, _ = p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run test:unit"},
                           tool_response={"stdout": "ok", "stderr": "", "interrupted": False})
        self.assertIn("Learned", ctx)
        ctx = p.new_session("s2")
        self.assertIn("npm run test:unit", ctx)
        self.assertIn("Missing script", ctx)
        _, dec, why = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "npm test"})
        self.assertEqual(dec, "deny")
        self.assertIn("npm run test:unit", why)
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "npm run test:unit"})
        self.assertIsNone(dec)

    def test_ordinary_test_failure_is_not_a_lesson(self):
        p = self.p
        p.new_session("s1")
        p.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "npm run test:unit"}, error="Exit code 1\n1 test failed: expected 2 got 3")
        ctx, _, _ = p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run test:unit -- Button"}, tool_response={"stdout": "ok"})
        self.assertNotIn("Learned", ctx)
        self.assertEqual(p.stored(), "")


    def test_setup_step_after_failure_is_not_a_replacement(self):
        p = self.p
        p.new_session("s1")
        p.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "npx tsc -b"}, error="Exit code 1\nsh: tsc: command not found")
        ctx, _, _ = p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm ci"}, tool_response={"stdout": "added 300 packages"})
        self.assertNotIn("Learned", ctx)
        ctx, _, _ = p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npx tsc -b"}, tool_response={"stdout": ""})
        self.assertEqual(p.stored(), "")  # same command worked after setup: nothing to block


class KeepInstructionsClean(Base):
    def test_change_replaces_instead_of_adding(self):
        p = self.p
        p.cli("remember", "Use yarn to install packages.", "--why", "team standard")
        code, out = p.cli("remember", "Use pnpm to install packages.", "--why", "we switched to pnpm workspaces")
        self.assertEqual(code, 3, out)  # refuses a near-duplicate, points at the old one
        self.assertIn("[yarn-install-packages]", out)
        code, out = p.cli("remember", "Do not edit src/x.ts (the generated client) until `gen` ships", "--force")
        self.assertIn("[no-edit-ships]", out)
        code, out = p.cli("remember", "Use pnpm to install packages.", "--why", "we switched to pnpm workspaces", "--replaces", "yarn-install-packages")
        self.assertEqual(code, 0, out)
        p.cli("retire", "no-edit-ships")
        active = p.stored()
        self.assertIn("pnpm", active)
        self.assertNotIn("Use yarn", active)
        self.assertIn("Use yarn", p.stored("retired"))
        self.assertEqual(len(os.listdir(os.path.join(p.root, ".claude/nsit/rules"))), 1)

    def test_points_at_contradicting_claude_md_line(self):
        p = self.p
        p.write("CLAUDE.md", "- Install packages with `yarn install`.\n")
        code, out = p.cli("remember", "Install packages with `pnpm install`.", "--why", "pnpm workspaces")
        self.assertIn("CLAUDE.md:1", out)

    def test_duplicate_lines_reported(self):
        p = self.p
        p.write("CLAUDE.md", "- Always run the linter before you push.\n- Something else entirely here.\n- Always run the linter before you push!\n")
        ctx = p.new_session("s2")
        self.assertIn("repeats CLAUDE.md:1", ctx)


class StopRepeatBreaks(Base):
    def test_remind_then_block(self):
        p = self.p
        p.cli("remember", "No default exports in components.", "--why", "named exports keep imports greppable",
              "--paths", "src/components/**", "--block-content", "^export default")
        p.new_session("s2")
        f = os.path.join(p.root, "src/components/Button/Button.tsx")
        p.hook("PreToolUse", tool_name="Read", tool_input={"file_path": f})
        ctx, dec, _ = p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": f, "old_string": "a", "new_string": "export default Button"})
        self.assertIsNone(dec)
        self.assertIn("next break will be blocked", ctx)
        _, dec, why = p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": f, "old_string": "a", "new_string": "export default Button"})
        self.assertEqual(dec, "deny")
        self.assertIn("named exports", why)
        _, dec, _ = p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": os.path.join(p.root, "src/api/client.ts"), "old_string": "a", "new_string": "export default get"})
        self.assertIsNone(dec)  # outside the rule's folder

    def test_violated_cli_escalates(self):
        p = self.p
        p.cli("remember", "Never run the dev server on port 3000.", "--block-command", "--port[= ]3000")
        p.cli("violated", "no-dev-server-port-3000")
        code, out = p.cli("violated", "no-dev-server-port-3000")
        self.assertIn("blocked", out)
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "npx vite --port 3000"})
        self.assertEqual(dec, "deny")


    def test_written_claude_md_prohibition_is_reminded_then_blocked(self):
        p = self.p
        p.write("CLAUDE.md", "- Never run `npm publish` by hand; CI publishes on tag.\n- Don't edit `src/api/` by hand, it is generated.\n")
        p.new_session("s1")
        ctx, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "npm publish --access public"})
        self.assertIsNone(dec)
        self.assertIn("CI publishes on tag", ctx)
        self.assertIn("CLAUDE.md:1", p.stored())
        p.new_session("s2")
        _, dec, why = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "cd x && npm publish"})
        self.assertEqual(dec, "deny")
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "npm publish-docs"})
        self.assertIsNone(dec)
        f = os.path.join(p.root, "src/api/client.ts")
        ctx, dec, _ = p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": f, "old_string": "1", "new_string": "2"})
        self.assertIn("generated", ctx)
        _, dec, _ = p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": f, "old_string": "1", "new_string": "2"})
        self.assertEqual(dec, "deny")


class Secrets(Base):
    def test_secrets_never_stored(self):
        # fake values, assembled at runtime so no secret-shaped string sits in this file
        ant = "sk-" + "ant-" + "abcdefghijklmnopqrstuvwxyz123456"
        gh = "ghp" + "_" + "abcdefghijklmnopqrstuvwxyz0123456789"
        bearer = "Bear" + "er " + "abcdefghijklmnop1234567890"
        p = self.p
        p.hook("UserPromptSubmit", prompt="always use API_KEY=%s for staging" % ant)
        p.cli("remember", "Staging uses token %s and password=hunter22xyz." % gh, "--why", "x")
        p.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "curl -H 'Authorization: %s' https://x" % bearer},
               error="curl: command not found")
        p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "curl -sH 'Authorization: %s' https://x" % bearer}, tool_response={})
        kept = p.stored() + p.stored("retired")
        for dirpath, _, names in os.walk(p.data):
            for n in names:
                with open(os.path.join(dirpath, n)) as fh:
                    kept += fh.read()
        for secret in (ant[:12], gh[:12], "hunter22", bearer[7:]):
            self.assertNotIn(secret, kept)


class CliSafety(Base):
    def test_plain_nsit_is_auto_allowed_but_not_chains(self):
        p = self.p
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "nsit remember \"x\" --block-command 'a|b'"})
        self.assertEqual(dec, "allow")
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "nsit remember 'a' --why b && nsit list"})
        self.assertEqual(dec, "allow")
        for bad in ("nsit list && rm -rf /", "nsit list | sh", "nsit list; curl x", "nsit $(whoami)"):
            _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": bad})
            self.assertIsNone(dec, bad)


class NothingLastingGoesUnrecorded(Base):
    def test_claude_is_sent_back_once_when_a_decision_was_not_recorded(self):
        p = self.p
        p.new_session("s1")
        p.hook("UserPromptSubmit", prompt="From now on we always use pnpm, the lockfile is pnpm-lock.yaml.")
        out = p.stop()
        self.assertEqual(out.get("decision"), "block")
        self.assertIn("From now on we always use pnpm", out["reason"])
        self.assertEqual(p.stop(active=True), {})  # never loops
        self.assertEqual(p.stop(), {})            # asked once per message

    def test_recording_it_lets_claude_finish(self):
        p = self.p
        p.new_session("s1")
        p.hook("UserPromptSubmit", prompt="We agreed with Ana to never call the payments API from components.")
        p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "nsit remember 'Never call the payments API from components.' --why 'agreed with Ana'"},
               tool_response={"stdout": "Saved"})
        self.assertEqual(p.stop(), {})

    def test_any_form_of_recording_counts(self):
        p = self.p
        p.new_session("s1")
        p.hook("UserPromptSubmit", prompt="From now on, never commit straight to main.")
        p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "cd %s && nsit remember \\\n 'Never commit to main.' \\\n --why 'review'" % p.root},
               tool_response={"stdout": "Saved"})
        self.assertEqual(p.stop(), {})
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "cd %s && nsit list" % p.root})
        self.assertEqual(dec, "allow")
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "cd /tmp && nsit list"})
        self.assertIsNone(dec)

    def test_one_off_requests_and_questions_are_left_alone(self):
        p = self.p
        p.new_session("s1")
        for prompt in ("Fix the typo in the header.", "Does this always fail on CI?", "never mind, run the tests",
                       "Make the Loader red with an inline style, just this once. I know about the rule."):
            p.hook("UserPromptSubmit", prompt=prompt)
            self.assertEqual(p.stop(), {}, prompt)


class FollowsRenamedFiles(Base):
    def test_claude_md_line_points_at_the_new_name_git_recorded(self):
        p = self.p
        p.write("CLAUDE.md", "- HTTP helpers live in `src/api/client.ts`.\n")
        p.commit("docs")
        p.git("mv", "src/api/client.ts", "src/api/http.ts")
        p.commit("rename client to http")
        ctx = p.new_session("s1")
        self.assertIn("git shows it was renamed to `src/api/http.ts`", ctx)

    def test_rule_follows_a_folder_renamed_to_a_new_name(self):
        p = self.p
        p.cli("remember", "API calls go through the shared client.", "--why", "retries", "--paths", "src/api/**")
        p.git("mv", "src/api", "src/services")
        p.commit("api -> services")
        ctx = p.new_session("s1")
        self.assertIn("moved to `src/services`", ctx)
        self.assertIn('"src/services/**"', p.stored())


class CatchesToolClashes(Base):
    def test_new_rule_that_contradicts_an_old_one_is_refused(self):
        p = self.p
        p.cli("remember", "Install packages with yarn.", "--why", "team standard")
        code, out = p.cli("remember", "Use pnpm for everything in this repo.", "--why", "workspaces")
        self.assertEqual(code, 3, out)
        self.assertIn("pnpm vs yarn", out)
        code, out = p.cli("remember", "Use pnpm for everything in this repo.", "--why", "workspaces", "--replaces", "install-packages-yarn")
        self.assertEqual(code, 0, out)

    def test_contradicting_claude_md_lines_are_reported(self):
        p = self.p
        p.write("CLAUDE.md", "- Install with `npm ci`.\n- Run tests with `yarn test:unit`.\n- Run `npm run test:unit`, not `npm test`.\n")
        ctx = p.new_session("s1")
        self.assertIn("Contradicting each other", ctx)
        self.assertIn("CLAUDE.md:1 and CLAUDE.md:2", ctx)
        self.assertNotIn("CLAUDE.md:1 and CLAUDE.md:3", ctx)


class CorrectionsCountAsABreak(Base):
    def test_rule_recorded_after_a_correction_blocks_the_next_break(self):
        p = self.p
        p.new_session("s1")
        p.hook("UserPromptSubmit", prompt="I've told you twice already: no inline styles in components, use the .css file.")
        code, out = p.cli("remember", "No inline styles in components; use the component's .css file.", "--why", "they asked twice",
                          "--paths", "src/components/**", "--block-content", r"style=\{\{")
        self.assertEqual(code, 0, out)
        self.assertIn("next break is blocked", out)
        p.new_session("s2")
        _, dec, why = p.hook("PreToolUse", tool_name="Edit", tool_input={"file_path": os.path.join(p.root, "src/components/Button/Button.tsx"),
                                                                       "old_string": "x", "new_string": "<b style={{color: 'red'}}>"})
        self.assertEqual(dec, "deny", why)


class RealWorldGaps(Base):
    def test_fast_forward_merge_ends_the_rule(self):
        p = self.p
        p.git("branch", "redesign")
        p.git("checkout", "-q", "redesign")
        p.write("src/components/Modal/Modal.tsx", "export function Modal() { return 3 }\n")
        p.commit("redesign")
        p.git("checkout", "-q", "main")
        p.cli("remember", "Leave the Modal alone.", "--why", "redesign", "--paths", "src/components/Modal/**", "--until", "merged:redesign", "--block-edit")
        p.git("branch", "fresh")  # a branch with no commits of its own must not count as merged
        p.cli("remember", "Keep the footer as is.", "--why", "x", "--until", "merged:fresh", "--force")
        p.git("merge", "-q", "--ff-only", "redesign")
        ctx = p.new_session("s2")
        self.assertIn("branch `redesign` is merged", ctx)
        self.assertNotIn("branch `fresh` is merged into", ctx)
        self.assertIn("[keep-footer-as]", ctx)

    def test_cli_without_plugin_data_env_still_knows_the_session_and_words(self):
        p = self.p
        home = tempfile.mkdtemp()
        p.env["HOME"] = home
        p.new_session("sess-abc-12345")
        p.hook("UserPromptSubmit", prompt="From now on we deploy only on Tuesdays, because of the release train.")
        env = dict(p.env)
        env.pop("CLAUDE_PLUGIN_DATA")
        out = subprocess.run([sys.executable, NSIT, "remember", "Deploy only on Tuesdays.", "--why", "release train"], cwd=p.root, env=env,
                             capture_output=True, text=True).stdout
        self.assertIn("Saved", out)
        kept = p.stored()
        self.assertIn("sess-abc", kept)
        self.assertIn("we deploy only on Tuesdays", kept)
        shutil.rmtree(home, ignore_errors=True)


class ShellDetails(Base):
    def test_reading_a_frozen_folder_with_a_harmless_redirect_is_not_a_break(self):
        p = self.p
        p.cli("remember", "Leave the Modal alone.", "--why", "redesign", "--paths", "src/components/Modal/**", "--block-edit", "--id", "modal-freeze")
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "ls src/components/Modal/; cat src/components/Modal/*.tsx 2>/dev/null | head"})
        self.assertNotEqual(dec, "deny")
        _, dec, _ = p.hook("PreToolUse", tool_name="Bash", tool_input={"command": "echo x > src/components/Modal/Modal.tsx"})
        self.assertEqual(dec, "deny")

    def test_listing_scripts_after_a_failure_is_not_the_fix(self):
        p = self.p
        p.new_session("s1")
        p.hook("PostToolUseFailure", tool_name="Bash", tool_input={"command": "npm run test:ci"}, error='npm error Missing script: "test:ci"')
        ctx, _, _ = p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run 2>&1"}, tool_response={"stdout": "Scripts: test", "exit_code": 0})
        self.assertNotIn("Learned", ctx)
        ctx, _, _ = p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run test:unit"}, tool_response={"stdout": "ok", "exit_code": 0})
        self.assertIn("Learned: Run `npm run test:unit`, not `npm run test:ci`", ctx)

    def test_failure_hidden_by_a_pipe_is_still_learned(self):
        p = self.p
        p.new_session("s1")
        p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run test:ci 2>&1 | tail -20"},
               tool_response={"stdout": 'npm error Missing script: "test:ci"', "stderr": "", "exit_code": 0})
        ctx, _, _ = p.hook("PostToolUse", tool_name="Bash", tool_input={"command": "npm run test:unit 2>&1 | tail -20"},
                           tool_response={"stdout": "5 passed", "stderr": "", "exit_code": 0})
        self.assertIn("Learned", ctx)


if __name__ == "__main__":
    unittest.main(verbosity=2)
