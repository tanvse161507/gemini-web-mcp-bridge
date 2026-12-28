import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from gemini2anti import session_context, transcript_reader


def _write_jsonl(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for obj in entries:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestSessionContext(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root_tmp = Path(self._tmp.name).resolve()
        self.brain_dir = self.root_tmp / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)

        self._p1 = patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir)
        self._p2 = patch.object(session_context, "BRAIN_DIR", self.brain_dir)
        self._p1.start()
        self._p2.start()

        self.cid_a = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
        self.cid_b = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb"
        self.cid_sub = "cccccccc-3333-4333-8333-cccccccccccc"

    def tearDown(self) -> None:
        self._p2.stop()
        self._p1.stop()
        self._tmp.cleanup()

    def _create_user_session(
        self,
        cid: str,
        entries: list[dict] | None = None,
        full_entries: list[dict] | None = None,
    ) -> Path:
        brain = self.brain_dir / cid
        logs = brain / ".system_generated" / "logs"
        base = [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>Inspect session</USER_REQUEST>",
            }
        ]
        if entries:
            base.extend(entries)
        _write_jsonl(logs / "transcript.jsonl", base)
        if full_entries is not None:
            _write_jsonl(logs / "transcript_full.jsonl", full_entries)
        return brain

    def test_discover_session_workspaces_priority_and_isolation(self) -> None:
        ws_exp = self.root_tmp / "ws_explicit"
        ws_mcp = self.root_tmp / "ws_mcp"
        ws_inf_a = self.root_tmp / "ws_inferred_a"
        ws_inf_b = self.root_tmp / "ws_inferred_b"
        for d in (ws_exp, ws_mcp, ws_inf_a, ws_inf_b):
            d.mkdir(parents=True, exist_ok=True)

        (ws_inf_a / "pyproject.toml").write_text("[project]\nname='a'\n", encoding="utf-8")
        deep_file_a = ws_inf_a / "src" / "pkg" / "mod.py"
        deep_file_a.parent.mkdir(parents=True, exist_ok=True)
        deep_file_a.write_text("x = 1\n", encoding="utf-8")

        (ws_inf_b / ".git").mkdir(exist_ok=True)
        deep_file_b = ws_inf_b / "app.ts"
        deep_file_b.write_text("export const y = 2;\n", encoding="utf-8")

        self._create_user_session(
            self.cid_a,
            entries=[
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [{"name": "read_file", "args": {"Path": str(deep_file_a)}}],
                }
            ],
        )
        self._create_user_session(
            self.cid_b,
            entries=[
                {
                    "step_index": 1,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "content": (
                        "<USER_REQUEST>Open b</USER_REQUEST>\n"
                        f"<ADDITIONAL_METADATA>\nActive Document: {deep_file_b}\n</ADDITIONAL_METADATA>"
                    ),
                }
            ],
        )

        # Priority 1: explicit_dirs beats mcp_roots and inferred
        got_1 = session_context.discover_session_workspaces(
            self.cid_a, explicit_dirs=[str(ws_exp)], mcp_roots=[ws_mcp.as_uri()]
        )
        self.assertEqual(got_1, [str(ws_exp)])

        # Priority 2: mcp_roots beats inferred
        got_2 = session_context.discover_session_workspaces(
            self.cid_a, explicit_dirs=None, mcp_roots=[ws_mcp.as_uri()]
        )
        self.assertEqual(got_2, [str(ws_mcp)])

        # Priority 3: inferred strictly from THIS session only (zero cross-session leak)
        got_a = session_context.discover_session_workspaces(self.cid_a)
        got_b = session_context.discover_session_workspaces(self.cid_b)
        self.assertEqual(got_a, [str(ws_inf_a)])
        self.assertEqual(got_b, [str(ws_inf_b)])

    def test_safe_reader_artifacts_steps_tasks_and_multiroot(self) -> None:
        brain_a = self._create_user_session(
            self.cid_a,
            full_entries=[
                {
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "content": "<USER_REQUEST>Start</USER_REQUEST>",
                },
                {
                    "step_index": 5,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "exit_code": 0,
                    "content": "Z" * 380_000 + "_FULL_LINE_END",
                },
            ],
        )
        # Artifacts
        (brain_a / "implementation_plan.md").write_text(
            "# Plan\ntoken=sk-secretkey1234567890abcdef\n", encoding="utf-8"
        )
        scratch_dir = brain_a / "scratch"
        scratch_dir.mkdir(exist_ok=True)
        (scratch_dir / "notes.txt").write_text("scratch note\n", encoding="utf-8")

        # Step output.txt vs transcript_full.jsonl fallback
        step_dir = brain_a / ".system_generated" / "steps" / "3"
        step_dir.mkdir(parents=True, exist_ok=True)
        (step_dir / "output.txt").write_text(
            "step 3 out AIzaSyDummySecretKey1234567890", encoding="utf-8"
        )

        # Task log
        tasks_dir = brain_a / ".system_generated" / "tasks"
        tasks_dir.mkdir(parents=True, exist_ok=True)
        (tasks_dir / "task-1.log").write_text(
            "Bearer secret_bearer_token_12345\nline 2", encoding="utf-8"
        )

        # Two workspace roots
        repo_a = self.root_tmp / "repo_a"
        repo_b = self.root_tmp / "repo_b"
        repo_a.mkdir()
        repo_b.mkdir()
        (repo_a / "shared.txt").write_text("from A\nline2\n", encoding="utf-8")
        (repo_b / "shared.txt").write_text("from B\n", encoding="utf-8")
        (repo_a / "unique_a.py").write_text("def hello():\n    return 'hi'\n", encoding="utf-8")

        reader = session_context.SafeSessionReader(
            self.cid_a, workspace_roots=[str(repo_a), str(repo_b)]
        )
        self.assertTrue(reader.valid)

        # Artifacts
        art = reader.read_artifact("implementation_plan.md")
        self.assertTrue(art["ok"])
        self.assertIn("[REDACTED]", art["content"])
        self.assertNotIn("sk-secretkey1234567890abcdef", art["content"])
        self.assertTrue(reader.read_artifact("scratch/notes.txt")["ok"])

        # Step 3 from output.txt
        s3 = reader.read_step(3)
        self.assertTrue(s3["ok"])
        self.assertEqual(s3["source"], "steps_output")
        self.assertIn("[REDACTED]", s3["content"])

        # Step 5 fallback to streaming transcript_full.jsonl (>360 KB line)
        s5 = reader.read_step(5, max_chars=20000)
        self.assertTrue(s5["ok"])
        self.assertEqual(s5["source"], "transcript_full")
        self.assertTrue(s5["truncated"])
        self.assertIn("ZZZZ", s5["content"])

        # Task log
        t1 = reader.read_task("task-1.log")
        self.assertTrue(t1["ok"])
        self.assertIn("[REDACTED]", t1["content"])
        self.assertNotIn("secret_bearer_token_12345", t1["content"])

        # Multi-root disambiguation
        ambig = reader.read_file("shared.txt")
        self.assertFalse(ambig["ok"])
        self.assertIn("Ambiguous", ambig["error"])

        by_root = reader.read_file("shared.txt", root="repo_a")
        self.assertTrue(by_root["ok"])
        self.assertIn("from A", by_root["content"])

        by_prefix = reader.read_file("repo_b/shared.txt")
        self.assertTrue(by_prefix["ok"])
        self.assertIn("from B", by_prefix["content"])

        unique = reader.read_file("unique_a.py")
        self.assertTrue(unique["ok"])
        self.assertIn("1: def hello():", unique["content"])

        # list_dir(".") returns roots summary
        ld = reader.list_dir(".")
        self.assertTrue(ld["ok"])
        self.assertEqual({e["name"] for e in ld["entries"]}, {"repo_a", "repo_b"})

    def test_security_sandbox_rejections(self) -> None:
        brain_a = self._create_user_session(self.cid_a)
        ws = self.root_tmp / "safe_ws"
        ws.mkdir()
        outside_dir = self.root_tmp / "outside_secret"
        outside_dir.mkdir()
        outside_file = outside_dir / "secret.txt"
        outside_file.write_text("OUTSIDE_DATA", encoding="utf-8")

        # Create denylisted files inside workspace & brain
        (ws / ".env").write_text("SECRET=1", encoding="utf-8")
        (ws / ".Env").write_text("SECRET=2", encoding="utf-8") if os.name != "nt" else None
        (ws / ".env.local").write_text("SECRET=3", encoding="utf-8")
        (ws / ".env.example").write_text("EXAMPLE=ok", encoding="utf-8")
        (ws / "PANEL_CHATS.JSON").write_text("{}", encoding="utf-8")
        (ws / "panel_workspaces.json").write_text("{}", encoding="utf-8")
        (ws / "panel_state.json").write_text("{}", encoding="utf-8")
        (ws / "private.key").write_text("KEY", encoding="utf-8")
        (ws / "cert.pem").write_text("PEM", encoding="utf-8")
        (ws / "my_id_rsa").write_text("RSA", encoding="utf-8")
        (ws / "cookies_dump.txt").write_text("COOKIE", encoding="utf-8")
        (ws / ".git").mkdir(exist_ok=True)
        (ws / ".git" / "config").write_text("[core]\n", encoding="utf-8")
        (ws / "ok.txt").write_text("safe ok\n", encoding="utf-8")
        (brain_a / ".system_generated" / "messages").mkdir(parents=True, exist_ok=True)
        (brain_a / ".system_generated" / "messages" / "msg.txt").write_text("hidden", encoding="utf-8")

        reader = session_context.SafeSessionReader(self.cid_a, workspace_roots=[str(ws)])

        # .env.example must be allowed
        self.assertTrue(reader.read_file(".env.example")["ok"])

        bad_paths = [
            "../outside_secret/secret.txt",
            "sub/../../outside_secret/secret.txt",
            r"\\?\C:\Windows\win.ini",
            r"\\.\pipe\test",
            "//server/share/file.txt",
            "ok.txt:stream",
            "ok.txt.",
            "ok.txt ",
            ".env",
            ".Env",
            ".env.local",
            "PANEL_CHATS.JSON",
            "panel_chats.json",
            "panel_workspaces.json",
            "panel_state.json",
            "private.key",
            "cert.pem",
            "my_id_rsa",
            "cookies_dump.txt",
            ".git/config",
            str(outside_file),
            str(Path.home() / ".gemini" / "config" / "mcp_config.json"),
        ]
        for bp in bad_paths:
            with self.subTest(bad_path=bp):
                res = reader.read_file(bp)
                self.assertFalse(res["ok"], f"Expected rejection for {bp}, got {res}")

        # Brain denylist paths
        for bad_art in (
            ".system_generated/logs/transcript.jsonl",
            ".system_generated/messages/msg.txt",
            "../" + self.cid_b + "/task.md",
        ):
            with self.subTest(bad_artifact=bad_art):
                res = reader.read_artifact(bad_art)
                self.assertFalse(res["ok"], f"Expected artifact rejection for {bad_art}")

        # list_dir and search_text must not expose denylisted files
        ld = reader.list_dir(".")
        listed_names = {e["name"].lower() for e in ld["entries"]}
        self.assertIn("ok.txt", listed_names)
        self.assertIn(".env.example", listed_names)
        for forbidden in (".env", ".env.local", "panel_chats.json", "private.key", ".git"):
            self.assertNotIn(forbidden, listed_names)

        # Symlink / junction escape test
        escape_link = ws / "escape_dir"
        link_created = False
        try:
            os.symlink(outside_dir, escape_link, target_is_directory=True)
            link_created = True
        except OSError:
            if os.name == "nt":
                proc = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(escape_link), str(outside_dir)],
                    capture_output=True,
                    text=True,
                )
                link_created = proc.returncode == 0
        if link_created:
            esc_res = reader.read_file("escape_dir/secret.txt")
            self.assertFalse(esc_res["ok"])
            self.assertIn("escape", esc_res["error"].lower())

    @unittest.skipUnless(shutil.which("git"), "git CLI not installed")
    def test_git_status_and_diff_filtering_no_ext_diff_and_redaction(self) -> None:
        self._create_user_session(self.cid_a)
        repo = self.root_tmp / "git_repo"
        repo.mkdir()

        def _git(*args: str) -> None:
            subprocess.run(
                ["git", "-C", str(repo), *args],
                check=True,
                capture_output=True,
                text=True,
            )

        _git("init")
        _git("config", "user.email", "test@example.com")
        _git("config", "user.name", "Test User")

        (repo / "app.py").write_text("val = 'init'\n", encoding="utf-8")
        (repo / "secret.key").write_text("key_v1\n", encoding="utf-8")
        _git("add", "app.py", "secret.key")
        _git("commit", "-m", "init")

        # Configure poisoned external diff & textconv in .git/config to verify --no-ext-diff --no-textconv -c diff.external=false
        _git("config", "diff.external", "false_cmd_should_not_run_xxx")
        _git("config", "diff.myconv.textconv", "echo POISON_TEXTCONV_RAN")
        (repo / ".gitattributes").write_text("*.py diff=myconv\n", encoding="utf-8")

        # Modify tracked files & add untracked .env
        (repo / "app.py").write_text("val = 'AIzaSyFakeGitDiffSecret1234567890'\n", encoding="utf-8")
        (repo / "secret.key").write_text("key_v2_SECRET_VALUE\n", encoding="utf-8")
        (repo / ".env").write_text("API_KEY=hidden\n", encoding="utf-8")

        reader = session_context.SafeSessionReader(self.cid_a, workspace_roots=[str(repo)])

        st = reader.git_status()
        self.assertTrue(st["ok"], st)
        self.assertIn("app.py", st["content"])
        self.assertNotIn("secret.key", st["content"])
        self.assertNotIn(".env", st["content"])

        df = reader.git_diff()
        self.assertTrue(df["ok"], df)
        self.assertIn("app.py", df["content"])
        self.assertIn("[REDACTED]", df["content"])
        self.assertNotIn("AIzaSyFakeGitDiffSecret1234567890", df["content"])
        self.assertNotIn("secret.key", df["content"])
        self.assertNotIn("key_v2_SECRET_VALUE", df["content"])
        self.assertNotIn("POISON_TEXTCONV_RAN", df["content"])

    def test_parse_execute_and_run_readonly_tools(self) -> None:
        self._create_user_session(self.cid_a)
        ws = self.root_tmp / "tool_ws"
        ws.mkdir()
        (ws / "a.txt").write_text("alpha sk-secret1234567890abcdef\n", encoding="utf-8")
        (ws / "b.txt").write_text("beta\n", encoding="utf-8")
        (ws / "c.txt").write_text("gamma\n", encoding="utf-8")
        (ws / "d.txt").write_text("delta\n", encoding="utf-8")

        sample = (
            "Check regex `a|b` first.\n"
            "```markdown\n"
            '[[SESSION_TOOL: {"op": "read_file", "path": "inside_backtick_fence.txt"}]]\n'
            "```\n"
            "~~~\n"
            '[[SESSION_TOOL: {"op": "read_file", "path": "inside_tilde_fence.txt"}]]\n'
            "~~~\n"
            'Inline mention [[SESSION_TOOL: {"op": "read_file", "path": "inline.txt"}]] stay.\n'
            '[[SESSION_TOOL: {"op": "read_file", "path": "a.txt"}]]\n'
            '[[SESSION_TOOL: {"op": "list_dir", "path": "."}]]\n'
        )
        reqs, clean = session_context.parse_readonly_requests(sample)
        self.assertEqual(len(reqs), 2)
        self.assertEqual([r["op"] for r in reqs], ["read_file", "list_dir"])
        self.assertIn("`a|b`", clean)
        self.assertIn("inside_backtick_fence.txt", clean)
        self.assertIn("inside_tilde_fence.txt", clean)
        self.assertIn("inline.txt", clean)
        self.assertNotIn('{"op": "read_file", "path": "a.txt"}', clean)

        reader = session_context.SafeSessionReader(self.cid_a, workspace_roots=[str(ws)])

        # Cap max_per_round=2
        many_reqs = [
            {"op": "read_file", "path": "a.txt"},
            {"op": "read_file", "path": "b.txt"},
            {"op": "read_file", "path": "c.txt"},
        ]
        executed = session_context.execute_readonly_requests(reader, many_reqs, max_per_round=2)
        self.assertEqual(len(executed), 2)
        self.assertNotIn("sk-secret1234567890abcdef", executed[0]["result"]["content"])
        self.assertIn("[REDACTED]", executed[0]["result"]["content"])

        # run_with_readonly_tools enforces max_rounds=2 and strips leftover directives
        prompts_seen: list[str] = []
        round_counter = {"n": 0}

        async def fake_send(prompt: str) -> dict:
            prompts_seen.append(prompt)
            round_counter["n"] += 1
            n = round_counter["n"]
            if n == 1:
                return {
                    "text": '[[SESSION_TOOL: {"op": "read_file", "path": "a.txt"}]]',
                    "thoughts": "T1",
                }
            if n == 2:
                return {
                    "text": '[[SESSION_TOOL: {"op": "read_file", "path": "b.txt"}]]',
                    "thoughts": "T2",
                }
            return {
                "text": (
                    "Final answer.\n"
                    '[[SESSION_TOOL: {"op": "read_file", "path": "c.txt"}]]'
                ),
                "thoughts": "T3",
            }

        loop_res = asyncio.run(
            session_context.run_with_readonly_tools(
                fake_send, reader, "Initial prompt", max_rounds=2, max_per_round=3
            )
        )
        self.assertEqual(len(prompts_seen), 3)
        self.assertIn("[REDACTED]", prompts_seen[1])
        self.assertNotIn("sk-secret1234567890abcdef", prompts_seen[1])
        self.assertEqual(loop_res["text"], "Final answer.")
        self.assertEqual(len(loop_res["inspected_items"]), 2)
        self.assertEqual([i["target"] for i in loop_res["inspected_items"]], ["a.txt", "b.txt"])

    def test_build_session_snapshot_captures_fields_and_respects_budget(self) -> None:
        ws = self.root_tmp / "snap_ws"
        ws.mkdir()
        target_file = ws / "main.py"
        target_file.write_text("print('ok')\n", encoding="utf-8")

        brain_a = self._create_user_session(
            self.cid_a,
            entries=[
                {
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "content": (
                        "<USER_REQUEST>Debug main.py</USER_REQUEST>\n"
                        f"<ADDITIONAL_METADATA>\nActive Document: {target_file}\n"
                        "Cursor is on line: 12\n</ADDITIONAL_METADATA>"
                    ),
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [{"name": "read_file", "args": {"Path": str(target_file)}}],
                },
                {
                    "step_index": 2,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "exit_code": 1,
                    "error": "SyntaxError: invalid syntax",
                    "content": "line 12 error",
                },
            ],
        )
        # Overwrite transcript.jsonl cleanly so step 0 has metadata
        _write_jsonl(
            brain_a / ".system_generated" / "logs" / "transcript.jsonl",
            [
                {
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "content": (
                        "<USER_REQUEST>Debug main.py</USER_REQUEST>\n"
                        f"<ADDITIONAL_METADATA>\nActive Document: {target_file}\n"
                        "Cursor is on line: 12\n</ADDITIONAL_METADATA>"
                    ),
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [{"name": "read_file", "args": {"Path": str(target_file)}}],
                },
                {
                    "step_index": 2,
                    "source": "MODEL",
                    "type": "GENERIC",
                    "exit_code": 1,
                    "error": "SyntaxError: invalid syntax",
                    "content": "line 12 error",
                },
            ],
        )
        (brain_a / "task.md").write_text("# Task\n" + ("Detail line\n" * 600), encoding="utf-8")

        snap_init = session_context.build_session_snapshot(
            self.cid_a, workspace_roots=[str(ws)], min_step_index=0, is_initial=True
        )
        meta = snap_init["meta"]
        txt = snap_init["context_text"]
        self.assertIsNotNone(meta)
        self.assertEqual(meta["active_document"], str(target_file))
        self.assertEqual(meta["cursor_line"], 12)
        self.assertEqual(len(meta["artifacts"]), 1)
        self.assertLessEqual(len(txt), 14000)
        self.assertIn("read_file(main.py)", txt)
        self.assertIn("SyntaxError: invalid syntax", txt)
        self.assertIn("task.md", txt)

        snap_delta = session_context.build_session_snapshot(
            self.cid_a, workspace_roots=[str(ws)], min_step_index=0, is_initial=False
        )
        self.assertLessEqual(len(snap_delta["context_text"]), 8000)

    def test_scratch_project_subdirs_allowed_while_gemini_internals_blocked(self) -> None:
        fake_home = (self.root_tmp / "fake_home").resolve()
        gem_root = fake_home / ".gemini"
        cfg_dir = gem_root / "config"
        anti_dir = gem_root / "antigravity"
        brain_root = anti_dir / "brain"
        scratch_root = anti_dir / "scratch"
        proj_dir = scratch_root / "demo_project"
        for d in (cfg_dir, brain_root, proj_dir):
            d.mkdir(parents=True, exist_ok=True)
        (proj_dir / ".git").mkdir(exist_ok=True)
        proj_file = proj_dir / "main.py"
        proj_file.write_text("print('scratch ok')\n", encoding="utf-8")

        self._create_user_session(
            self.cid_a,
            entries=[
                {
                    "step_index": 1,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "content": (
                        "<USER_REQUEST>Check scratch project</USER_REQUEST>\n"
                        f"<ADDITIONAL_METADATA>\nActive Document: {proj_file}\n</ADDITIONAL_METADATA>"
                    ),
                }
            ],
        )

        with patch("pathlib.Path.home", return_value=fake_home):
            # Project subdir under ~/.gemini/antigravity/scratch/<project> is allowed (explicit & inferred)
            self.assertEqual(
                session_context.discover_session_workspaces(self.cid_a, explicit_dirs=[str(proj_dir)]),
                [str(proj_dir)],
            )
            self.assertEqual(
                session_context.discover_session_workspaces(self.cid_a),
                [str(proj_dir)],
            )
            reader = session_context.SafeSessionReader(self.cid_a, workspace_roots=[str(proj_dir)])
            read_res = reader.read_file("main.py")
            self.assertTrue(read_res["ok"], read_res)
            self.assertIn("scratch ok", read_res["content"])

            # ~/.gemini, ~/.gemini/antigravity, ~/.gemini/antigravity/scratch itself,
            # ~/.gemini/config*, and ~/.gemini/antigravity/brain* remain blocked
            self._create_user_session(self.cid_b)
            for blocked in (gem_root, anti_dir, scratch_root, cfg_dir, brain_root):
                with self.subTest(blocked=str(blocked)):
                    self.assertEqual(
                        session_context.discover_session_workspaces(
                            self.cid_b, explicit_dirs=[str(blocked)]
                        ),
                        [],
                    )
                    blocked_reader = session_context.SafeSessionReader(
                        self.cid_a, workspace_roots=[str(blocked)]
                    )
                    self.assertEqual(blocked_reader.workspace_roots, [])

    def test_root_matches_bound_full_path_and_snapshot_shows_git_tags(self) -> None:
        self._create_user_session(self.cid_a)
        ws_git = self.root_tmp / "ws_git_full"
        ws_nogit = self.root_tmp / "ws_nogit_full"
        outside = self.root_tmp / "outside_root"
        for d in (ws_git, ws_nogit, outside):
            d.mkdir(parents=True, exist_ok=True)
        (ws_git / ".git").mkdir(exist_ok=True)
        (ws_git / "app.py").write_text("print('git ok')\n", encoding="utf-8")
        (ws_nogit / "data.json").write_text('{"ok": true}\n', encoding="utf-8")
        (outside / "secret.txt").write_text("NO\n", encoding="utf-8")

        reader = session_context.SafeSessionReader(
            self.cid_a, workspace_roots=[str(ws_git), str(ws_nogit)]
        )

        # Full path, POSIX path, trailing slash, and file:// URI all resolve to the bound root
        for root_arg in (str(ws_git), ws_git.as_posix(), str(ws_git) + os.sep, ws_git.as_uri()):
            with self.subTest(root_arg=root_arg):
                r_file = reader.read_file("app.py", root=root_arg)
                self.assertTrue(r_file["ok"], r_file)
                self.assertEqual(r_file["root"], ws_git.name)
                r_dir = reader.list_dir(".", root=root_arg)
                self.assertTrue(r_dir["ok"], r_dir)
                r_srch = reader.search_text("git ok", root=root_arg)
                self.assertTrue(r_srch["ok"], r_srch)
                self.assertEqual(r_srch["count"], 1)

        if shutil.which("git"):
            subprocess.run(["git", "-C", str(ws_git), "init"], check=True, capture_output=True)
            gs = reader.git_status(root=str(ws_git))
            self.assertTrue(gs["ok"], gs)

        # Unbound full path and traversal in root MUST remain rejected
        for bad_root in (str(outside), str(ws_git) + "/../outside_root"):
            with self.subTest(bad_root=bad_root):
                self.assertFalse(reader.read_file("secret.txt", root=bad_root)["ok"])
                self.assertFalse(reader.list_dir(".", root=bad_root)["ok"])

        # Snapshot labels roots with short name + (path, git|no-git) while keeping meta plain strings
        snap = session_context.build_session_snapshot(
            self.cid_a, workspace_roots=[str(ws_git), str(ws_nogit)], is_initial=True
        )
        self.assertEqual(snap["meta"]["workspace_roots"], [str(ws_git), str(ws_nogit)])
        self.assertIn(f"{ws_git.name} ({ws_git}, git)", snap["context_text"])
        self.assertIn(f"{ws_nogit.name} ({ws_nogit}, no-git)", snap["context_text"])
        self.assertIn("(git)", session_context.READONLY_TOOL_PROMPT_APPENDIX)

        snap_delta_app = session_context.build_session_snapshot(
            self.cid_a,
            workspace_roots=[str(ws_git), str(ws_nogit)],
            is_initial=False,
            include_readonly_appendix=True,
        )
        self.assertIn(f"{ws_git.name} ({ws_git}, git)", snap_delta_app["context_text"])
        self.assertIn(f"{ws_nogit.name} ({ws_nogit}, no-git)", snap_delta_app["context_text"])


if __name__ == "__main__":
    unittest.main()
