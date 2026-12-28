import asyncio
import json
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gemini2anti import client as client_mod
from gemini2anti import mcp_server, session_context, transcript_reader


def _write_jsonl(path: Path, entries: list[dict], mtime: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for obj in entries:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    if mtime is not None:
        os.utime(path, (mtime, mtime))


class _FakeChatSession:
    def __init__(self, client: "_FakeGeminiClient", metadata=None, model=None):
        self._client = client
        self.metadata = list(metadata) if metadata else ["cid-meta-1", "rid-meta-1"]
        self.model = model
        self.calls: list[dict] = []

    async def send_message(self, prompt: str, extended_thinking: bool = True):
        self.calls.append({"prompt": prompt, "extended_thinking": extended_thinking, "model": self.model})
        return await self._client._on_chat_send(self, prompt, extended_thinking)


class _FakeGeminiClient:
    def __init__(self, *args, **kwargs):
        self._running = False
        self.account_status = SimpleNamespace(name="AUTHENTICATED")
        self.usage_info = {
            "tier": {"label": "PRO"},
            "current_5h": {"usage_percentage": 10},
            "weekly": {"usage_percentage": 20},
            "ai_credits_remaining": 100,
        }
        self.quotas = {}
        self.init_count = 0
        self.closed = False
        self.generate_calls: list[dict] = []
        self.start_chat_calls: list[dict] = []
        self.active_in_flight = 0
        self.max_concurrent_in_flight = 0
        self.chat_handler = None
        self.generate_handler = None

    async def init(self, timeout: int = 180):
        self.init_count += 1
        self._running = True

    async def close(self):
        self.closed = True
        self._running = False

    def list_models(self):
        return [SimpleNamespace(model_name="gemini-argon"), SimpleNamespace(model_name="gemini-neon")]

    def resolve_model(self, name: str):
        return f"resolved:{name}"

    def start_chat(self, metadata=None, model=None):
        self.start_chat_calls.append({"metadata": metadata, "model": model})
        return _FakeChatSession(self, metadata=metadata, model=model)

    async def _on_chat_send(self, sess: _FakeChatSession, prompt: str, extended_thinking: bool):
        self.active_in_flight += 1
        if self.active_in_flight > self.max_concurrent_in_flight:
            self.max_concurrent_in_flight = self.active_in_flight
        try:
            if self.chat_handler is not None:
                return await self.chat_handler(sess, prompt, extended_thinking)
            return SimpleNamespace(
                text=f"Echo: {prompt[:40]}",
                thoughts="Fake thought",
                citations=[SimpleNamespace(id=1, title="Ref", url="https://example.com")],
                images=[],
            )
        finally:
            self.active_in_flight -= 1

    async def generate_content(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
        self.generate_calls.append({"prompt": prompt, "model": model, "extended_thinking": extended_thinking})
        if self.generate_handler is not None:
            return await self.generate_handler(prompt, model, extended_thinking)
        return SimpleNamespace(
            text=f"Gen: {prompt[:40]}",
            thoughts=None,
            citations=[],
            images=[],
        )


class TestMcpIntegration(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root_tmp = Path(self._tmp.name).resolve()
        self.brain_dir = self.root_tmp / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.root_tmp / "panel_state.json"
        self.chats_file = self.root_tmp / "panel_chats.json"
        self.workspaces_file = self.root_tmp / "panel_workspaces.json"

        self.bridge = client_mod.GeminiWebBridge()
        self.fake_clients: list[_FakeGeminiClient] = []

        def _client_factory(*args, **kwargs):
            c = _FakeGeminiClient(*args, **kwargs)
            if self.fake_clients:
                c.chat_handler = self.fake_clients[-1].chat_handler
                c.generate_handler = self.fake_clients[-1].generate_handler
            self.fake_clients.append(c)
            return c

        self._patches = [
            patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir),
            patch.object(session_context, "BRAIN_DIR", self.brain_dir),
            patch.object(client_mod, "_PANEL_STATE_FILE", self.state_file),
            patch.object(client_mod, "_PANEL_CHATS_FILE", self.chats_file),
            patch.object(client_mod, "_PANEL_WORKSPACES_FILE", self.workspaces_file),
            patch.object(client_mod, "bridge", self.bridge),
            patch.object(mcp_server, "bridge", self.bridge),
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid", "psidts", "psidcc", "test")),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
            patch.object(client_mod, "GeminiClient", side_effect=_client_factory),
        ]
        for p in self._patches:
            p.start()

        self.cid_a = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
        self.cid_b = "bbbbbbbb-2222-4222-8222-bbbbbbbbbbbb"
        self.cid_prefix_1 = "12345678-aaaa-4aaa-8aaa-111111111111"
        self.cid_prefix_2 = "12345678-bbbb-4bbb-8bbb-222222222222"
        self.cid_sub = "99999999-9999-4999-8999-999999999999"

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _create_user_session(self, cid: str, title: str, mtime: float | None = None) -> Path:
        brain = self.brain_dir / cid
        _write_jsonl(
            brain / ".system_generated" / "logs" / "transcript.jsonl",
            [
                {
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "content": f"<USER_REQUEST>{title}</USER_REQUEST>",
                },
                {
                    "step_index": 1,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": f"Working on {title}",
                },
            ],
            mtime=mtime,
        )
        return brain

    def _create_subagent_session(self, cid: str) -> None:
        _write_jsonl(
            self.brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl",
            [
                {
                    "step_index": 0,
                    "source": "SYSTEM",
                    "type": "SYSTEM_MESSAGE",
                    "content": "<Identity>Subagent</Identity>",
                }
            ],
        )

    async def test_app_direct_chat_rejects_unpinned_and_ambiguous(self) -> None:
        now = time.time()
        self._create_user_session(self.cid_prefix_1, "Session One", mtime=now - 5)
        self._create_user_session(self.cid_prefix_2, "Session Two", mtime=now - 2)

        for bad_cid in ("", "unpinned", "auto", "12345678"):
            with self.subTest(conversation_id=bad_cid):
                res = await mcp_server.app_direct_chat(
                    message="Hi",
                    sync_transcript=True,
                    conversation_id=bad_cid,
                )
                self.assertTrue(res.is_error)
                self.assertFalse(res.structured_content["ok"])

        self.assertFalse(self.chats_file.exists())

    async def test_app_direct_chat_tool_loop_persists_thoughts_citations_and_inspected(self) -> None:
        ws = self.root_tmp / "ws_a"
        ws.mkdir()
        (ws / "hello.py").write_text("SECRET='sk-1234567890abcdef1234'\nprint('ok')\n", encoding="utf-8")
        self._create_user_session(self.cid_a, "Alpha Session")
        await mcp_server.app_bind_workspace(self.cid_a, str(ws))

        await self.bridge.init_client()
        calls = {"n": 0}

        async def _handler(sess, prompt, ext):
            calls["n"] += 1
            if calls["n"] == 1:
                return SimpleNamespace(
                    text='[[SESSION_TOOL: {"op": "read_file", "path": "hello.py"}]]',
                    thoughts="Checking hello.py",
                    citations=[],
                    images=[],
                )
            return SimpleNamespace(
                text="Found print('ok') in hello.py.",
                thoughts="Verified hello.py contents.",
                citations=[SimpleNamespace(id="c1", title="hello.py", url="https://example.com/hello")],
                images=[],
            )

        self.fake_clients[-1].chat_handler = _handler

        res = await mcp_server.app_direct_chat(
            message="What does hello.py do?",
            model="gemini-neon",
            thinking_level="high",
            sync_transcript=True,
            conversation_id=self.cid_a,
        )
        self.assertFalse(res.is_error)
        sc = res.structured_content
        self.assertTrue(sc["ok"])
        self.assertEqual(sc["reply"], "Found print('ok') in hello.py.")
        self.assertEqual(sc["thoughts"], "Checking hello.py\n\nVerified hello.py contents.")
        self.assertEqual(
            sc["citations"],
            [{"id": "c1", "title": "hello.py", "url": "https://example.com/hello"}],
        )
        self.assertEqual(len(sc["inspected_items"]), 1)
        self.assertEqual(sc["inspected_items"][0]["target"], "hello.py")
        self.assertTrue(sc["inspected_items"][0]["ok"])

        # Persisted strictly under cid_a
        chats_data = json.loads(self.chats_file.read_text(encoding="utf-8"))
        self.assertEqual(list(chats_data.keys()), [self.cid_a])
        assistant_entry = chats_data[self.cid_a][-1]
        self.assertEqual(assistant_entry["thoughts"], "Checking hello.py\n\nVerified hello.py contents.")
        self.assertEqual(assistant_entry["citations"][0]["id"], "c1")
        self.assertEqual(assistant_entry["inspected_items"][0]["target"], "hello.py")

    async def test_strict_session_isolation_between_a_and_b(self) -> None:
        ws_a = self.root_tmp / "ws_iso_a"
        ws_b = self.root_tmp / "ws_iso_b"
        ws_a.mkdir()
        ws_b.mkdir()
        (ws_a / "a_only.txt").write_text("ALPHA_ONLY", encoding="utf-8")
        (ws_b / "b_only.txt").write_text("BETA_ONLY", encoding="utf-8")

        self._create_user_session(self.cid_a, "Session Alpha")
        self._create_user_session(self.cid_b, "Session Beta")

        await mcp_server.app_bind_workspace(self.cid_a, str(ws_a))
        await mcp_server.app_bind_workspace(self.cid_b, str(ws_b))

        await mcp_server.app_direct_chat("Msg for A", conversation_id=self.cid_a)
        await mcp_server.app_direct_chat("Msg for B", conversation_id=self.cid_b)

        sel_a = await mcp_server.app_select_conversation(self.cid_a)
        sel_b = await mcp_server.app_select_conversation(self.cid_b)

        self.assertEqual(sel_a.structured_content["session_context"]["workspace_roots"], [str(ws_a)])
        self.assertEqual(sel_b.structured_content["session_context"]["workspace_roots"], [str(ws_b)])
        self.assertEqual(sel_a.structured_content["chat_history"][0]["text"], "Msg for A")
        self.assertEqual(sel_b.structured_content["chat_history"][0]["text"], "Msg for B")

        self.assertIn(f"panel_{self.cid_a}", self.bridge._sessions)
        self.assertIn(f"panel_{self.cid_b}", self.bridge._sessions)
        self.assertIsNotNone(self.bridge.get_synced_step(f"panel_{self.cid_a}"))
        self.assertIsNotNone(self.bridge.get_synced_step(f"panel_{self.cid_b}"))

        ws_json = json.loads(self.workspaces_file.read_text(encoding="utf-8"))
        self.assertEqual(ws_json[self.cid_a]["roots"], [str(ws_a)])
        self.assertEqual(ws_json[self.cid_b]["roots"], [str(ws_b)])

    async def test_init_client_force_refresh_preserves_sessions_and_model_switch(self) -> None:
        await self.bridge.chat("First turn", session_id="panel_s1", model="gemini-neon")
        self.bridge.set_synced_step("panel_s1", 7)

        old_sess = self.bridge._sessions["panel_s1"]
        old_sess.metadata = ["conv-123", "resp-456"]
        old_client = self.fake_clients[-1]

        await self.bridge.init_client(force_refresh=True)
        self.assertTrue(old_client.closed)
        self.assertEqual(self.bridge.get_synced_step("panel_s1"), 7)
        rebound_sess = self.bridge._sessions["panel_s1"]
        self.assertEqual(rebound_sess.metadata, ["conv-123", "resp-456"])
        self.assertEqual(rebound_sess.model, "resolved:gemini-neon")

        # Mid-session model change updates chat_session.model
        await self.bridge.chat("Second turn", session_id="panel_s1", model="gemini-helium")
        self.assertEqual(rebound_sess.model, "resolved:gemini-helium")

    async def test_concurrency_serialization_and_reset_generation_guard(self) -> None:
        await self.bridge.init_client()

        async def _slow_chat(sess, prompt, ext):
            await asyncio.sleep(0.05)
            return SimpleNamespace(text="ok", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].chat_handler = _slow_chat
        await asyncio.gather(
            self.bridge.chat("one", session_id="same_sid"),
            self.bridge.chat("two", session_id="same_sid"),
        )
        self.assertEqual(self.fake_clients[-1].max_concurrent_in_flight, 1)

        # Reset generation guard during app_direct_chat
        self._create_user_session(self.cid_a, "Reset Race")
        started = asyncio.Event()
        proceed = asyncio.Event()

        async def _blocking_handler(sess, prompt, ext):
            started.set()
            await proceed.wait()
            return SimpleNamespace(text="stale reply", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].chat_handler = _blocking_handler

        task = asyncio.create_task(
            mcp_server.app_direct_chat("In-flight question", conversation_id=self.cid_a)
        )
        await started.wait()
        await mcp_server.app_reset_chat(conversation_id=self.cid_a, sync_transcript=True)
        proceed.set()
        res = await task

        self.assertTrue(res.is_error)
        self.assertTrue(res.structured_content.get("aborted_by_reset"))
        self.assertEqual(
            json.loads(self.chats_file.read_text(encoding="utf-8")) if self.chats_file.exists() else {},
            {},
        )
        self.assertIsNone(self.bridge.get_synced_step(f"panel_{self.cid_a}"))
        self.assertFalse(self.bridge.has_session(f"panel_{self.cid_a}"))

    async def test_gemini_web_ask_isolation_ephemeral_ctx_and_errors(self) -> None:
        self._create_user_session(self.cid_a, "Session Alpha Ask")
        self._create_subagent_session(self.cid_sub)
        await self.bridge.init_client()

        seen_prompts: list[str] = []

        async def _capture_chat(sess, prompt, ext):
            seen_prompts.append(prompt)
            return SimpleNamespace(text="ephemeral answer", thoughts="T", citations=[], images=[])

        self.fake_clients[-1].chat_handler = _capture_chat

        # 1. Bound explicit conversation_id -> ephemeral ChatSession, injects Session A context, not saved
        ans = await mcp_server.gemini_web_ask(
            prompt="Summarize session",
            conversation_id=self.cid_a,
        )
        self.assertEqual(ans, "ephemeral answer")
        self.assertTrue(any("Session Alpha Ask" in p for p in seen_prompts))
        self.assertEqual(self.bridge._sessions, {})
        self.assertFalse(self.chats_file.exists())

        # 2. Invalid / missing / subagent explicit conversation_id -> error immediately (never falls back)
        for bad_cid in ("not-valid!", "dddddddd-4444-4444-8444-dddddddddddd", self.cid_sub):
            with self.subTest(bad_cid=bad_cid):
                err_txt = await mcp_server.gemini_web_ask(prompt="hi", conversation_id=bad_cid)
                self.assertIn("Lỗi phiên Antigravity", err_txt)

        # 3. include_session_context=False skips disk reads completely
        with patch.object(mcp_server, "build_session_snapshot", side_effect=AssertionError("must not read disk")):
            ans_raw = await mcp_server.gemini_web_ask(
                prompt="Raw prompt",
                conversation_id="",
                include_session_context=False,
            )
            self.assertIn("Gen: Raw prompt", ans_raw)

        # 4. Omitting conversation_id without ctx -> NO auto disk scan
        self.fake_clients[-1].generate_calls.clear()
        ans_no_ctx = await mcp_server.gemini_web_ask(prompt="No ctx prompt", conversation_id="")
        self.assertIn("Gen: No ctx prompt", ans_no_ctx)
        self.assertEqual(len(self.fake_clients[-1].generate_calls), 1)
        self.assertNotIn("Session Alpha Ask", self.fake_clients[-1].generate_calls[0]["prompt"])

        # 5. Omitting conversation_id WITH ctx.request_context.meta -> binds to ctx conversationId
        seen_prompts.clear()
        fake_ctx = SimpleNamespace(
            request_context=SimpleNamespace(meta={"conversationId": self.cid_a})
        )
        ans_ctx = await mcp_server.gemini_web_ask(
            prompt="Via ctx",
            conversation_id="",
            ctx=fake_ctx,
        )
        self.assertEqual(ans_ctx, "ephemeral answer")
        self.assertTrue(any("Session Alpha Ask" in p for p in seen_prompts))

    async def test_gemini_web_chat_and_reset_session_scoping(self) -> None:
        self._create_user_session(self.cid_a, "Chat Scope A")
        self._create_user_session(self.cid_b, "Chat Scope B")
        self._create_subagent_session(self.cid_sub)

        # Invalid explicit conversation_id errors immediately
        err_chat = await mcp_server.gemini_web_chat("hi", conversation_id=self.cid_sub)
        self.assertIn("Lỗi phiên Antigravity", err_chat)

        # include_session_context=False skips disk reads
        with patch.object(mcp_server, "build_session_snapshot", side_effect=AssertionError("must not read disk")):
            raw_chat = await mcp_server.gemini_web_chat(
                "raw msg",
                session_id="raw_no_ctx",
                conversation_id="",
                include_session_context=False,
            )
            self.assertIn("Echo: raw msg", raw_chat)

        await mcp_server.gemini_web_chat("hello A", session_id="s1", conversation_id=self.cid_a)
        await mcp_server.gemini_web_chat("hello B", session_id="s1", conversation_id=self.cid_b)
        await mcp_server.gemini_web_chat("hello raw", session_id="s1", conversation_id="")

        self.assertIn(f"mcp_{self.cid_a}:s1", self.bridge._sessions)
        self.assertIn(f"mcp_{self.cid_b}:s1", self.bridge._sessions)
        self.assertIn("mcp_raw:s1", self.bridge._sessions)

        # Resetting scoped session A must leave B and raw intact
        reset_msg = await mcp_server.gemini_web_reset_session(session_id="s1", conversation_id=self.cid_a)
        self.assertIn(f"mcp_{self.cid_a}:s1", reset_msg)
        self.assertNotIn(f"mcp_{self.cid_a}:s1", self.bridge._sessions)
        self.assertIn(f"mcp_{self.cid_b}:s1", self.bridge._sessions)
        self.assertIn("mcp_raw:s1", self.bridge._sessions)

    async def test_app_bind_workspace_and_inspect_session_context_sandbox(self) -> None:
        ws = self.root_tmp / "inspect_ws"
        ws.mkdir()
        (ws / "readme.txt").write_text("Line 1\ntoken=ghp_1234567890abcdefghijklmnop\n", encoding="utf-8")
        (ws / ".env").write_text("SECRET=123\n", encoding="utf-8")
        brain_a = self._create_user_session(self.cid_a, "Inspect Session")
        (brain_a / "task.md").write_text("# Task\n- [x] Done\n", encoding="utf-8")

        # Reject invalid conversation_id or invalid workspace_dir
        bad_bind_cid = await mcp_server.app_bind_workspace("auto", str(ws))
        self.assertTrue(bad_bind_cid.is_error)

        bad_bind_cfg = await mcp_server.app_bind_workspace(
            self.cid_a, str(Path.home() / ".gemini" / "config")
        )
        self.assertTrue(bad_bind_cfg.is_error)

        good_bind = await mcp_server.app_bind_workspace(self.cid_a, str(ws))
        self.assertFalse(good_bind.is_error)
        self.assertEqual(good_bind.structured_content["workspace_roots"], [str(ws)])

        # Inspect file (with secret redaction) & artifact
        f_res = await mcp_server.app_inspect_session_context(
            self.cid_a, kind="file", target="readme.txt"
        )
        self.assertFalse(f_res.is_error)
        self.assertIn("[REDACTED]", f_res.structured_content["content"])
        self.assertNotIn("ghp_1234567890abcdefghijklmnop", f_res.structured_content["content"])

        a_res = await mcp_server.app_inspect_session_context(
            self.cid_a, kind="artifact", target="task.md"
        )
        self.assertFalse(a_res.is_error)
        self.assertIn("# Task", a_res.structured_content["content"])

        # Sandbox rejections via app_inspect_session_context
        for bad_kind, bad_target in (
            ("file", ".env"),
            ("file", "../outside.txt"),
            ("artifact", ".system_generated/logs/transcript.jsonl"),
        ):
            with self.subTest(kind=bad_kind, target=bad_target):
                bad_res = await mcp_server.app_inspect_session_context(
                    self.cid_a, kind=bad_kind, target=bad_target
                )
                self.assertTrue(bad_res.is_error)
                self.assertFalse(bad_res.structured_content["ok"])

        # Ambiguous panel open when 2 recent sessions exist and no explicit cid
        now = time.time()
        self._create_user_session(self.cid_prefix_1, "Session One", mtime=now - 5)
        self._create_user_session(self.cid_prefix_2, "Session Two", mtime=now - 2)
        panel_res = await mcp_server.gemini_web_panel()
        self.assertEqual(panel_res.structured_content["pin_status"], "ambiguous")
        self.assertIsNone(panel_res.structured_content["active_conversation"])
        self.assertEqual(
            {c["id"] for c in panel_res.structured_content["ambiguous_candidates"]},
            {self.cid_a, self.cid_prefix_1, self.cid_prefix_2},
        )

        # Clear manual workspace override
        cleared = await mcp_server.app_bind_workspace(self.cid_a, "")
        self.assertFalse(cleared.is_error)
        self.assertTrue(cleared.structured_content["cleared"])

    async def test_gemini_web_reset_session_short_prefix_and_errors(self) -> None:
        cid_unique = "abcdef12-3456-4567-8567-abcdef123456"
        self._create_user_session(cid_unique, "Unique Prefix Session")
        self._create_user_session(self.cid_prefix_1, "Ambig One")
        self._create_user_session(self.cid_prefix_2, "Ambig Two")
        self._create_subagent_session(self.cid_sub)

        await mcp_server.gemini_web_chat("hello", session_id="s1", conversation_id=cid_unique)
        self.assertIn(f"mcp_{cid_unique}:s1", self.bridge._sessions)

        ok_msg = await mcp_server.gemini_web_reset_session(session_id="s1", conversation_id="abcdef12")
        self.assertIn("Đã xóa thành công", ok_msg)
        self.assertIn(f"mcp_{cid_unique}:s1", ok_msg)
        self.assertNotIn(f"mcp_{cid_unique}:s1", self.bridge._sessions)

        for bad_cid in (
            "auto",
            "bad!",
            "eeeeeeee-4444-4444-8444-eeeeeeeeeeee",
            self.cid_sub,
            "12345678",
        ):
            with self.subTest(bad_cid=bad_cid):
                err_msg = await mcp_server.gemini_web_reset_session(
                    session_id="s1", conversation_id=bad_cid
                )
                self.assertIn("Lỗi phiên Antigravity", err_msg)

    async def test_async_direct_chat_start_poll_and_cancel(self) -> None:
        now = time.time()
        self._create_user_session(self.cid_prefix_1, "Amb One", mtime=now - 5)
        self._create_user_session(self.cid_prefix_2, "Amb Two", mtime=now - 2)
        bad = await mcp_server.app_start_direct_chat(
            message="Hi", sync_transcript=True, conversation_id="12345678"
        )
        self.assertTrue(bad.is_error)
        self.assertFalse(bad.structured_content["ok"])

        # Async start -> running -> done
        self._create_user_session(self.cid_a, "Async Session")
        await self.bridge.init_client()
        gate = asyncio.Event()

        async def _gated_chat(sess, prompt, ext):
            await gate.wait()
            return SimpleNamespace(
                text="Async reply OK",
                thoughts="Async thought",
                citations=[SimpleNamespace(id="c1", title="Doc", url="https://example.com/doc")],
                images=[],
            )

        self.fake_clients[-1].chat_handler = _gated_chat
        start_res = await mcp_server.app_start_direct_chat(
            message="Async Q",
            model="auto",
            thinking_level="high",
            sync_transcript=True,
            conversation_id=self.cid_a,
        )
        self.assertFalse(start_res.is_error)
        job_id = start_res.structured_content["job_id"]
        self.assertEqual(start_res.structured_content["status"], "running")

        await asyncio.sleep(0.03)
        poll_running = await mcp_server.app_poll_direct_chat(job_id)
        self.assertFalse(poll_running.is_error)
        self.assertEqual(poll_running.structured_content["status"], "running")
        self.assertTrue(poll_running.structured_content.get("stage"))

        gate.set()
        final_poll = None
        for _ in range(30):
            await asyncio.sleep(0.02)
            p = await mcp_server.app_poll_direct_chat(job_id)
            if p.structured_content.get("status") != "running":
                final_poll = p
                break
        self.assertIsNotNone(final_poll)
        self.assertFalse(final_poll.is_error)
        sc = final_poll.structured_content
        self.assertEqual(sc["status"], "done")
        self.assertEqual(sc["reply"], "Async reply OK")
        self.assertEqual(sc["thoughts"], "Async thought")
        self.assertEqual(sc["citations"][0]["id"], "c1")

        chats_data = json.loads(self.chats_file.read_text(encoding="utf-8"))
        self.assertEqual(len(chats_data[self.cid_a]), 2)

        # Cancel in-flight slow job cleanly
        never_done = asyncio.Event()

        async def _hang_chat(sess, prompt, ext):
            await never_done.wait()

        self.fake_clients[-1].chat_handler = _hang_chat
        start_cancel = await mcp_server.app_start_direct_chat(
            message="Hang Q",
            model="auto",
            sync_transcript=True,
            conversation_id=self.cid_a,
        )
        jid_cancel = start_cancel.structured_content["job_id"]
        await asyncio.sleep(0.03)
        t0 = time.monotonic()
        cancel_res = await mcp_server.app_cancel_direct_chat(jid_cancel)
        dt = time.monotonic() - t0
        self.assertLess(dt, 1.0)
        self.assertEqual(cancel_res.structured_content["status"], "cancelled")
        # Cancelled job must not append extra entries to chats_file
        chats_after = json.loads(self.chats_file.read_text(encoding="utf-8"))
        self.assertEqual(len(chats_after[self.cid_a]), 2)

    async def test_stalled_specific_model_auto_falls_back_and_caches_degraded(self) -> None:
        self._create_user_session(self.cid_a, "Fallback Session")
        await self.bridge.init_client()
        neon_calls = {"n": 0}
        auto_calls = {"n": 0}

        async def _stall_neon_handler(sess, prompt, ext):
            if sess.model == "resolved:gemini-neon":
                neon_calls["n"] += 1
                await asyncio.sleep(5.0)
            auto_calls["n"] += 1
            return SimpleNamespace(
                text="Auto fallback worked",
                thoughts=None,
                citations=[],
                images=[],
            )

        self.fake_clients[-1].chat_handler = _stall_neon_handler
        with patch.object(client_mod, "MODEL_SPECIFIC_TIMEOUT_SEC", 0.08):
            t0 = time.monotonic()
            res1 = await mcp_server.app_direct_chat(
                message="Try neon",
                model="gemini-neon",
                thinking_level="high",
                sync_transcript=True,
                conversation_id=self.cid_a,
            )
            dt1 = time.monotonic() - t0
            self.assertFalse(res1.is_error, res1.structured_content)
            self.assertLess(dt1, 0.5)
            self.assertEqual(res1.structured_content["reply"], "Auto fallback worked")
            self.assertEqual(res1.structured_content["model"], "auto")
            self.assertEqual(res1.structured_content["fallback_from"], "gemini-neon")
            self.assertTrue(self.fake_clients[0].closed)
            self.assertTrue(self.bridge.is_model_degraded("gemini-neon"))
            self.assertEqual(neon_calls["n"], 1)
            self.assertEqual(auto_calls["n"], 1)

            # Second call skips degraded gemini-neon immediately without waiting
            res2 = await mcp_server.app_direct_chat(
                message="Try neon again",
                model="gemini-neon",
                thinking_level="high",
                sync_transcript=True,
                conversation_id=self.cid_a,
            )
            self.assertFalse(res2.is_error)
            self.assertEqual(res2.structured_content["model"], "auto")
            self.assertEqual(res2.structured_content["fallback_from"], "gemini-neon")
            self.assertEqual(neon_calls["n"], 1)
            self.assertEqual(auto_calls["n"], 2)

    async def test_app_copy_clipboard_delegates_without_touching_real_clipboard(self) -> None:
        with patch.object(mcp_server, "_copy_text_to_os_clipboard", return_value=(True, "")) as mock_cp:
            res = await mcp_server.app_copy_clipboard("Hello Việt Nam\nLine 2")
            self.assertFalse(res.is_error)
            self.assertTrue(res.structured_content["ok"])
            self.assertEqual(res.structured_content["length"], len("Hello Việt Nam\nLine 2"))
            mock_cp.assert_called_once_with("Hello Việt Nam\nLine 2")

        with patch.object(mcp_server, "_copy_text_to_os_clipboard", return_value=(False, "Locked")):
            res_err = await mcp_server.app_copy_clipboard("fail")
            self.assertTrue(res_err.is_error)
            self.assertFalse(res_err.structured_content["ok"])
            self.assertEqual(res_err.structured_content["error"], "Locked")

    async def test_circuit_breaker_account_scoped_half_open_probe_and_recovery(self) -> None:
        self.bridge._account_hash = "acct_alpha"
        allowed, is_probe = self.bridge.acquire_model_slot("gemini-neon")
        self.assertTrue(allowed)
        self.assertFalse(is_probe)

        with patch.object(client_mod, "MODEL_DEGRADED_COOLDOWN_SEC", 0.05):
            self.bridge.mark_model_degraded("gemini-neon", reason="ttft_timeout")
            self.assertTrue(self.bridge.is_model_degraded("gemini-neon"))
            self.assertEqual(self.bridge.list_degraded_models(), ["gemini-neon"])
            # Different account must NOT share the open breaker
            self.bridge._account_hash = "acct_beta"
            self.assertFalse(self.bridge.is_model_degraded("gemini-neon"))
            self.bridge._account_hash = "acct_alpha"

            # Open state rejects immediately
            a_open, _ = self.bridge.acquire_model_slot("gemini-neon")
            self.assertFalse(a_open)

            # After cooldown -> exactly 1 half-open probe allowed; concurrent call rejected
            await asyncio.sleep(0.07)
            a1, p1 = self.bridge.acquire_model_slot("gemini-neon")
            a2, p2 = self.bridge.acquire_model_slot("gemini-neon")
            self.assertTrue(a1 and p1)
            self.assertFalse(a2 or p2)

            # Probe success closes circuit breaker
            self.bridge.record_model_success("gemini-neon")
            self.assertFalse(self.bridge.is_model_degraded("gemini-neon"))
            self.assertEqual(self.bridge.list_degraded_models(), [])
            a3, p3 = self.bridge.acquire_model_slot("gemini-neon")
            self.assertTrue(a3 and not p3)

    async def test_streaming_ttft_fail_fast_vs_long_stream_and_metadata_isolation(self) -> None:
        self._create_user_session(self.cid_a, "Stream Session")
        mode_box = {"mode": "good_init"}

        class _StreamingSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                raise AssertionError("Should use send_message_stream")

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                m = mode_box["mode"]
                if m == "good_init":
                    self.metadata = ["c_good_1", "r_good_1"]
                    yield SimpleNamespace(text="Init OK", thoughts=None, citations=[], images=[])
                elif m == "stall_neon" and self.model == "resolved:gemini-neon":
                    # Mutate isolated attempt metadata then stall before first valid chunk
                    self.metadata = ["c_poisoned", "r_poisoned"]
                    await asyncio.sleep(5.0)
                    yield SimpleNamespace(text="Never", thoughts=None, citations=[], images=[])
                elif m == "stall_neon":
                    self.metadata = ["c_fb_auto", "r_fb_auto"]
                    yield SimpleNamespace(text="Fallback stream OK", thoughts=None, citations=[], images=[])
                elif m == "healthy_long":
                    self.metadata = ["c_long_2", "r_long_2"]
                    yield SimpleNamespace(text="Part1 ", thoughts="T", citations=[], images=[])
                    await asyncio.sleep(0.14)
                    yield SimpleNamespace(text="Part1 Part2", thoughts="T", citations=[], images=[])

        class _StreamingClient(_FakeGeminiClient):
            def start_chat(self, metadata=None, model=None):
                return _StreamingSess(metadata=metadata, model=model)

        with (
            patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _StreamingClient()),
            patch.object(client_mod, "MODEL_SPECIFIC_TIMEOUT_SEC", 0.08),
            patch.object(client_mod, "HELIUM_TTFT_TIMEOUT_SEC", 0.08),
        ):
            r0 = await self.bridge.chat("init", session_id="s_stream", model="auto")
            self.assertEqual(r0["text"], "Init OK")
            self.assertEqual(self.bridge._sessions["s_stream"].metadata, ["c_good_1", "r_good_1"])

            mode_box["mode"] = "stall_neon"
            t0 = time.monotonic()
            r1 = await self.bridge.chat("try neon", session_id="s_stream", model="gemini-neon")
            dt1 = time.monotonic() - t0
            self.assertLess(dt1, 0.5)
            self.assertEqual(r1["text"], "Fallback stream OK")
            self.assertEqual(r1["fallback_from"], "gemini-neon")
            # Poisoned cid must never be committed
            self.assertNotIn("c_poisoned", self.bridge._sessions["s_stream"].metadata)
            self.assertEqual(self.bridge._sessions["s_stream"].metadata, ["c_fb_auto", "r_fb_auto"])

            # Healthy long stream emits first chunk < ttft (0.08s) and completes past ttft (0.14s)
            mode_box["mode"] = "healthy_long"
            r2 = await self.bridge.chat("long helium", session_id="s_stream", model="gemini-helium")
            self.assertEqual(r2["text"], "Part1 Part2")
            self.assertEqual(self.bridge._sessions["s_stream"].metadata, ["c_long_2", "r_long_2"])

    async def test_idempotency_key_deduplication_and_host_sync_degraded_hint(self) -> None:
        self._create_user_session(self.cid_a, "Idem Session")
        await self.bridge.init_client()
        gate = asyncio.Event()
        calls = {"n": 0}

        async def _slow(sess, prompt, ext):
            calls["n"] += 1
            await gate.wait()
            return SimpleNamespace(text="Dedup OK", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].chat_handler = _slow
        s1 = await mcp_server.app_start_direct_chat(
            message="Once",
            model="auto",
            sync_transcript=True,
            conversation_id=self.cid_a,
            request_id="req_unique_1",
        )
        s2 = await mcp_server.app_start_direct_chat(
            message="Once",
            model="auto",
            sync_transcript=True,
            conversation_id=self.cid_a,
            request_id="req_unique_1",
        )
        self.assertEqual(s1.structured_content["job_id"], s2.structured_content["job_id"])
        self.assertTrue(s2.structured_content.get("deduplicated"))

        # Status payload reports active_job while running
        st = await mcp_server.app_select_conversation(self.cid_a, sync_transcript=True)
        self.assertEqual(st.structured_content["active_job"]["job_id"], s1.structured_content["job_id"])

        gate.set()
        for _ in range(30):
            await asyncio.sleep(0.02)
            p = await mcp_server.app_poll_direct_chat(s1.structured_content["job_id"])
            if p.structured_content.get("status") != "running":
                break
        self.assertEqual(calls["n"], 1)

        # app_sync_host marks upstream_degraded and effective_panel_model="auto"
        self.bridge.mark_model_degraded("gemini-neon", reason="ttft_timeout")
        fake_hm = {
            "raw_model": "gemini-4-neon-high",
            "family": "neon",
            "label": "Gemini Neon",
            "effort": "high",
            "effort_label": "Cao",
            "panel_model": "gemini-neon",
            "panel_thinking": "high",
            "mapped": True,
            "step_index": 5,
        }
        with (
            patch.object(mcp_server.host_sync, "read_host_mode", return_value=fake_hm),
            patch.object(mcp_server.host_sync, "build_sidebar", return_value={"projects": [], "conversations": []}),
        ):
            sync_res = await mcp_server.app_sync_host(self.cid_a)
            sc = sync_res.structured_content
            self.assertIn("gemini-neon", sc["degraded_models"])
            self.assertTrue(sc["host_mode"]["upstream_degraded"])
            self.assertEqual(sc["host_mode"]["effective_panel_model"], "auto")

    async def test_status_ttl_cache_avoids_redundant_init_and_refreshes_on_force(self) -> None:
        fake_cookie_rows = [
            {"name": "__Secure-1PSID", "value": "psid_val", "domain": ".google.com", "path": "/", "secure": True},
            {"name": "__Secure-1PSIDTS", "value": "psidts_val", "domain": ".google.com", "path": "/", "secure": True},
        ]
        with patch.object(client_mod, "get_browser_cookie_list", return_value=(fake_cookie_rows, "TEST")) as mock_cookies:
            await self.bridge.init_client()
            self.assertEqual(len(self.fake_clients), 1)
            self.assertEqual(mock_cookies.call_count, 1)

            # Warm status reads immediately after init_client hit the pre-warmed 45s cache
            s1 = await self.bridge.get_status(force_refresh=False)
            s2 = await self.bridge.get_status(force_refresh=False)
            self.assertEqual(s1["status"], "connected")
            self.assertEqual(s2["status"], "connected")
            self.assertEqual(len(self.fake_clients), 1)
            self.assertEqual(mock_cookies.call_count, 1)

            # Internal reconnect (refresh_cookies=False) reuses in-memory cookie jar
            await self.bridge.init_client(force_refresh=True, refresh_cookies=False)
            self.assertEqual(len(self.fake_clients), 2)
            self.assertEqual(mock_cookies.call_count, 1)

            # User-triggered force_refresh=True reloads cookies from disk and re-inits client
            await self.bridge.get_status(force_refresh=True)
            self.assertEqual(len(self.fake_clients), 3)
            self.assertEqual(mock_cookies.call_count, 2)

    async def test_unbounded_defaults_and_init_client_timeout_watchdog(self) -> None:
        self.assertIsNone(client_mod.HELIUM_TTFT_TIMEOUT_SEC)
        self.assertIsNone(client_mod.AUTO_TTFT_TIMEOUT_SEC)
        self.assertIsNone(client_mod.STREAM_CHUNK_IDLE_TIMEOUT_SEC)
        self.assertIsNone(client_mod.TOTAL_TURN_TIMEOUT_SEC)
        self.assertGreaterEqual(client_mod.CLIENT_GENERATION_TIMEOUT_SEC, 1800.0)
        self.assertEqual(client_mod.WEB_STREAM_WATCHDOG_SEC, 300.0)
        self.assertEqual(client_mod.WEB_STREAM_FAST_WATCHDOG_SEC, 120.0)

        captured_init: list[dict] = []

        class _CaptureInitClient(_FakeGeminiClient):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self.watchdog_timeout = 35.0

            async def init(self, timeout: int = 180):
                captured_init.append({"timeout": timeout})
                self._running = True

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _CaptureInitClient()):
            cl = await self.bridge.init_client(force_refresh=True)
            self.assertEqual(len(captured_init), 1)
            self.assertGreaterEqual(captured_init[0]["timeout"], 1800)
            self.assertEqual(cl.watchdog_timeout, 300.0)

    async def test_empty_skeleton_candidates_frame_does_not_arm_idle_timeout(self) -> None:
        self.assertFalse(
            client_mod._has_valid_output(
                SimpleNamespace(text="", thoughts=None, images=[], candidates=[{"rcid": "r1"}])
            )
        )
        self.assertTrue(
            client_mod._has_valid_output(
                SimpleNamespace(text="", thoughts="Thinking deeply...", images=[], candidates=[{"rcid": "r1"}])
            )
        )

        class _SkeletonSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                raise AssertionError("Should stream")

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                # Emit empty skeleton frame with non-empty candidates first
                yield SimpleNamespace(text="", thoughts=None, images=[], citations=[], candidates=[{"rcid": "r1"}])
                await asyncio.sleep(0.16)
                yield SimpleNamespace(text="Final after pause", thoughts="Deep thought", images=[], citations=[], candidates=[{"rcid": "r1"}])

        class _SkeletonClient(_FakeGeminiClient):
            def start_chat(self, metadata=None, model=None):
                return _SkeletonSess(metadata=metadata, model=model)

        with (
            patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _SkeletonClient()),
            patch.object(client_mod, "STREAM_CHUNK_IDLE_TIMEOUT_SEC", 0.08),
        ):
            res = await self.bridge.chat("deep q", session_id="s_skel", model="auto")
            self.assertEqual(res["text"], "Final after pause")
            self.assertEqual(res["thoughts"], "Deep thought")

    async def test_poll_streams_live_thoughts_tools_and_sanitized_partial_text(self) -> None:
        ws = self.root_tmp / "live_ws"
        ws.mkdir()
        (ws / "note.txt").write_text("LIVE_FILE_CONTENT\n", encoding="utf-8")
        self._create_user_session(self.cid_a, "Live Stream Session")
        await mcp_server.app_bind_workspace(self.cid_a, str(ws))

        release_r1 = asyncio.Event()
        release_r2 = asyncio.Event()
        r1_emitted = asyncio.Event()
        r2_emitted = asyncio.Event()
        round_no = {"n": 0}

        class _LiveSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                raise AssertionError("Should stream")

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                round_no["n"] += 1
                if round_no["n"] == 1:
                    yield SimpleNamespace(
                        text='[[SESSION_TOOL: {"op": "read_file", "path": "note.txt"}]]',
                        thoughts="Step 1 thought",
                        images=[],
                        citations=[],
                    )
                    r1_emitted.set()
                    await release_r1.wait()
                else:
                    yield SimpleNamespace(
                        text='Hello live!\n[[SESSION_TOOL: {"op": "read_fi',
                        thoughts="Step 2 thought",
                        images=[],
                        citations=[],
                    )
                    r2_emitted.set()
                    await release_r2.wait()
                    yield SimpleNamespace(
                        text="Hello live! Done.",
                        thoughts="Step 2 thought",
                        images=[],
                        citations=[],
                    )

        class _LiveClient(_FakeGeminiClient):
            def start_chat(self, metadata=None, model=None):
                return _LiveSess(metadata=metadata, model=model)

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _LiveClient()):
            start = await mcp_server.app_start_direct_chat(
                message="Stream live",
                model="auto",
                thinking_level="high",
                sync_transcript=True,
                conversation_id=self.cid_a,
            )
            jid = start.structured_content["job_id"]
            await asyncio.wait_for(r1_emitted.wait(), timeout=2.0)
            await asyncio.sleep(0.01)

            p1 = await mcp_server.app_poll_direct_chat(jid)
            sc1 = p1.structured_content
            self.assertEqual(sc1["status"], "running")
            self.assertEqual(sc1["partial_thoughts"], "Step 1 thought")
            self.assertNotIn("SESSION_TOOL", sc1["partial_text"])

            release_r1.set()
            await asyncio.wait_for(r2_emitted.wait(), timeout=2.0)
            await asyncio.sleep(0.01)

            p2 = await mcp_server.app_poll_direct_chat(jid)
            sc2 = p2.structured_content
            self.assertEqual(sc2["status"], "running")
            self.assertIn("Step 1 thought", sc2["partial_thoughts"])
            self.assertIn("Step 2 thought", sc2["partial_thoughts"])
            self.assertIn("Hello live!", sc2["partial_text"])
            self.assertNotIn("SESSION_TOOL", sc2["partial_text"])
            self.assertEqual(len(sc2["inspected_items"]), 1)
            self.assertEqual(sc2["inspected_items"][0]["target"], "note.txt")

            release_r2.set()
            final = None
            for _ in range(30):
                await asyncio.sleep(0.02)
                pf = await mcp_server.app_poll_direct_chat(jid)
                if pf.structured_content.get("status") != "running":
                    final = pf
                    break
            self.assertIsNotNone(final)
            scf = final.structured_content
            self.assertEqual(scf["status"], "done")
            self.assertEqual(scf["reply"], "Hello live! Done.")
            self.assertIn("Step 1 thought", scf["thoughts"])
            self.assertIn("Step 2 thought", scf["thoughts"])
            self.assertIn("thinking_sec", scf)
            self.assertEqual(len(scf["inspected_items"]), 1)

    async def test_app_revert_chat_checkpoint_rollback_and_session_isolation(self) -> None:
        ws = self.root_tmp / "revert_ws"
        ws.mkdir()
        (ws / "spec.txt").write_text("SPEC_CONTENT\n", encoding="utf-8")
        self._create_user_session(self.cid_a, "Revert Session A")
        self._create_user_session(self.cid_b, "Revert Session B")
        await mcp_server.app_bind_workspace(self.cid_a, str(ws))

        turn_counter = {"n": 0}

        class _CpSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                turn_counter["n"] += 1
                n = turn_counter["n"]
                self.metadata = [f"cid_{n}", f"rid_{n}", f"rcid_{n}"]
                return SimpleNamespace(
                    text=f"Reply {n}", thoughts=f"Thought {n}", citations=[], images=[]
                )

        class _CpClient(_FakeGeminiClient):
            def start_chat(self, metadata=None, model=None):
                return _CpSess(metadata=metadata, model=model)

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _CpClient()):
            # Seed Session B (must stay untouched)
            await mcp_server.app_direct_chat("B Turn 1", conversation_id=self.cid_b, client_ts=2001)

            # Session A: Turn 1 -> Turn 2 (with @attachment) -> Turn 3
            await mcp_server.app_direct_chat("A Turn 1", conversation_id=self.cid_a, client_ts=1001)
            cp_after_t1 = self.bridge.get_session_checkpoint(f"panel_{self.cid_a}")
            self.assertTrue(cp_after_t1["session_metadata"])
            step_after_t1 = cp_after_t1["synced_step"]

            await mcp_server.app_direct_chat(
                "A Turn 2 misunderstood",
                conversation_id=self.cid_a,
                attachments=[{"kind": "file", "target": "spec.txt", "root": ""}],
                client_ts=1002,
            )
            await mcp_server.app_direct_chat("A Turn 3 follow-up", conversation_id=self.cid_a, client_ts=1003)

            # UI history must never expose internal _cp_* keys
            sel_before = await mcp_server.app_select_conversation(self.cid_a)
            for m in sel_before.structured_content["chat_history"]:
                self.assertFalse(any(k.startswith("_") for k in m.keys()))

            # Revert from Turn 2 -> removes Turn 2 & Turn 3, restores Turn 1 checkpoint + Turn 2 text/attachments
            rev = await mcp_server.app_revert_chat(
                conversation_id=self.cid_a,
                sync_transcript=True,
                message_index=2,
                message_ts=1002,
                message_text="A Turn 2 misunderstood",
            )
            self.assertFalse(rev.is_error)
            sc = rev.structured_content
            self.assertTrue(sc["found"])
            self.assertEqual(sc["removed_count"], 4)
            self.assertEqual(sc["restored_text"], "A Turn 2 misunderstood")
            self.assertEqual(sc["restored_attachments"][0]["target"], "spec.txt")
            self.assertEqual(len(sc["chat_history"]), 2)
            self.assertEqual(sc["chat_history"][0]["text"], "A Turn 1")

            cp_restored = self.bridge.get_session_checkpoint(f"panel_{self.cid_a}")
            self.assertEqual(cp_restored["session_metadata"], cp_after_t1["session_metadata"])
            self.assertEqual(cp_restored["synced_step"], step_after_t1)

            # Reverting Session A back to Turn 1 clears Session A ONLY, leaving Session B intact
            rev0 = await mcp_server.app_revert_chat(
                conversation_id=self.cid_a,
                sync_transcript=True,
                message_index=0,
                message_ts=1001,
                message_text="A Turn 1",
            )
            self.assertTrue(rev0.structured_content["found"])
            self.assertEqual(rev0.structured_content["chat_history"], [])
            self.assertFalse(self.bridge.has_session(f"panel_{self.cid_a}"))
            self.assertTrue(self.bridge.has_session(f"panel_{self.cid_b}"))
            b_hist = client_mod.load_panel_chat_history(self.cid_b)
            self.assertEqual(len(b_hist), 2)

    async def test_app_revert_chat_legacy_history_purges_session_and_rehydrates_cleanly(self) -> None:
        self._create_user_session(self.cid_a, "Legacy Revert Session")
        # Write legacy panel_chats.json entries WITHOUT _cp_before / _cp_after
        self.chats_file.write_text(
            json.dumps(
                {
                    self.cid_a: [
                        {"role": "user", "text": "Keep this earlier question", "ts": 5001},
                        {"role": "assistant", "text": "Keep this earlier answer", "ts": 5002},
                        {"role": "user", "text": "Undo misunderstood msg", "ts": 5003},
                        {"role": "assistant", "text": "Wrong refusal reply", "ts": 5004},
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        await self.bridge.init_client()
        self.bridge._sessions[f"panel_{self.cid_a}"] = self.fake_clients[-1].start_chat(
            metadata=["poisoned_cid", "poisoned_rid", "poisoned_rcid"], model="resolved:auto"
        )

        rev = await mcp_server.app_revert_chat(
            conversation_id=self.cid_a,
            sync_transcript=True,
            message_index=2,
            message_ts=5003,
            message_text="Undo misunderstood msg",
        )
        self.assertTrue(rev.structured_content["found"])
        self.assertEqual(len(rev.structured_content["chat_history"]), 2)
        # Legacy turn has no metadata checkpoint -> live session purged so poisoned turn is forgotten
        self.assertFalse(self.bridge.has_session(f"panel_{self.cid_a}"))

        seen_prompts: list[str] = []

        async def _capture(sess, prompt, ext):
            seen_prompts.append(prompt)
            return SimpleNamespace(text="Fresh clean answer", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].chat_handler = _capture
        next_res = await mcp_server.app_direct_chat(
            "Rewritten clear question",
            conversation_id=self.cid_a,
            client_ts=5005,
        )
        self.assertFalse(next_res.is_error)
        self.assertEqual(len(seen_prompts), 1)
        self.assertIn("Keep this earlier question", seen_prompts[0])
        self.assertIn("Keep this earlier answer", seen_prompts[0])
        self.assertNotIn("Undo misunderstood msg", seen_prompts[0])
        self.assertNotIn("Wrong refusal reply", seen_prompts[0])
        self.assertIn("Rewritten clear question", seen_prompts[0])

    async def test_multi_thread_history_new_switch_delete_and_clear_isolation(self) -> None:
        self._create_user_session(self.cid_a, "History Session A")
        self._create_user_session(self.cid_b, "History Session B")
        deleted_remote: list[str] = []
        turn_no = {"n": 0}

        class _HistSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                turn_no["n"] += 1
                k = turn_no["n"]
                self.metadata = [f"c_remote_{k}", f"r_{k}", f"rc_{k}"]
                return SimpleNamespace(text=f"Hist reply {k}", thoughts=None, citations=[], images=[])

        class _HistClient(_FakeGeminiClient):
            def start_chat(self, metadata=None, model=None):
                return _HistSess(metadata=metadata, model=model)

            async def delete_chat(self, cid: str):
                deleted_remote.append(cid)

        # Seed legacy single-array panel_chats.json for A (must auto-import as Thread 1)
        self.chats_file.write_text(
            json.dumps(
                {
                    self.cid_a: [
                        {
                            "role": "user",
                            "text": "Legacy Thread 1 Q",
                            "ts": 1001,
                            "_cp_before": {"session_metadata": [], "session_model_tag": "", "synced_step": None},
                        },
                        {
                            "role": "assistant",
                            "text": "Legacy Thread 1 A",
                            "ts": 1002,
                            "model": "auto",
                            "_cp_after": {
                                "session_metadata": ["c_legacy_1", "r_leg_1", "rc_leg_1"],
                                "session_model_tag": "auto",
                                "synced_step": 1,
                            },
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _HistClient()):
            # Seed Session B (must stay isolated across all A deletes/clears)
            await mcp_server.app_direct_chat("B Only Q", conversation_id=self.cid_b, client_ts=2001)
            sel_a0 = await mcp_server.app_select_conversation(self.cid_a)
            self.assertEqual(len(sel_a0.structured_content["chat_threads"]), 1)
            t1_id = sel_a0.structured_content["chat_threads"][0]["id"]
            self.assertEqual(sel_a0.structured_content["chat_threads"][0]["title"], "Legacy Thread 1 Q")

            # "+ Mới" archives Thread 1 and opens empty Thread 2
            new_res = await mcp_server.app_new_chat_thread(conversation_id=self.cid_a, sync_transcript=True)
            self.assertFalse(new_res.is_error)
            self.assertEqual(new_res.structured_content["chat_history"], [])
            self.assertTrue(new_res.structured_content["is_new_empty"])
            self.assertEqual(len(new_res.structured_content["chat_threads"]), 1)
            self.assertFalse(self.bridge.has_session(f"panel_{self.cid_a}"))

            # Chat in Thread 2
            r2 = await mcp_server.app_direct_chat("Thread 2 Q", conversation_id=self.cid_a, client_ts=3001)
            t2_id = r2.structured_content["active_thread_id"]
            t2_remote = self.bridge.get_session_checkpoint(f"panel_{self.cid_a}")["session_metadata"][0]
            self.assertEqual(len(r2.structured_content["chat_threads"]), 2)
            self.assertNotEqual(t1_id, t2_id)

            # Switch back to Thread 1 -> restores messages & Thread 1 checkpoint metadata
            sw1 = await mcp_server.app_select_chat_thread(t1_id, conversation_id=self.cid_a, sync_transcript=True)
            self.assertFalse(sw1.is_error)
            self.assertEqual(sw1.structured_content["chat_history"][0]["text"], "Legacy Thread 1 Q")
            cp1 = self.bridge.get_session_checkpoint(f"panel_{self.cid_a}")
            self.assertEqual(cp1["session_metadata"], ["c_legacy_1", "r_leg_1", "rc_leg_1"])

            # Delete Thread 2 -> syncs delete_chat(t2_remote), keeps Thread 1 active
            del2 = await mcp_server.app_delete_chat_thread(
                t2_id, conversation_id=self.cid_a, sync_transcript=True, delete_remote=True
            )
            self.assertFalse(del2.is_error)
            self.assertIn(t2_remote, deleted_remote)
            self.assertEqual(len(del2.structured_content["chat_threads"]), 1)
            self.assertEqual(del2.structured_content["chat_threads"][0]["id"], t1_id)

            # Clear all history for Session A -> deletes c_legacy_1, leaves Session B untouched
            clr_a = await mcp_server.app_clear_chat_history(
                conversation_id=self.cid_a, sync_transcript=True, scope="session", delete_remote=True
            )
            self.assertFalse(clr_a.is_error)
            self.assertIn("c_legacy_1", deleted_remote)
            self.assertEqual(clr_a.structured_content["chat_threads"], [])
            self.assertFalse(self.bridge.has_session(f"panel_{self.cid_a}"))
            self.assertTrue(self.bridge.has_session(f"panel_{self.cid_b}"))
            self.assertEqual(len(client_mod.load_panel_chat_history(self.cid_b)), 1 + 1)

    async def test_app_remote_history_list_read_redact_and_delete(self) -> None:
        rem_items = [
            SimpleNamespace(cid="c_alpha", title="Alpha Chat", is_pinned=False, timestamp=1700000000.0),
            SimpleNamespace(cid="c_beta", title="Beta Pinned", is_pinned=True, timestamp=1699999000.0),
        ]
        deleted_cids: list[str] = []

        class _RemoteClient(_FakeGeminiClient):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self._recent_chats = list(rem_items)

            async def _fetch_recent_chats(self, recent: int = 13):
                return None

            def list_chats(self):
                return list(self._recent_chats)

            async def read_chat(self, cid: str, limit: int = 10):
                return SimpleNamespace(
                    cid=cid,
                    turns=[
                        SimpleNamespace(
                            role="model",
                            text="Answer with key ghp_1234567890abcdefghijklmnop",
                            model_output=SimpleNamespace(thoughts="Secret thought sk-1234567890abcdef1234"),
                        ),
                        SimpleNamespace(role="user", text="User question", model_output=None),
                    ],
                )

            async def delete_chat(self, cid: str):
                deleted_cids.append(cid)

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _RemoteClient()):
            lst = await mcp_server.app_remote_history(action="list")
            self.assertFalse(lst.is_error)
            self.assertEqual([c["cid"] for c in lst.structured_content["remote_chats"]], ["c_beta", "c_alpha"])

            rd = await mcp_server.app_remote_history(action="read", cid="c_alpha")
            self.assertFalse(rd.is_error)
            turns = rd.structured_content["turns"]
            # Chronological order: user first, assistant second
            self.assertEqual(turns[0]["role"], "user")
            self.assertIn("[REDACTED]", turns[1]["text"])
            self.assertNotIn("ghp_1234567890abcdefghijklmnop", turns[1]["text"])
            self.assertIn("[REDACTED]", turns[1]["thoughts"])

            dl = await mcp_server.app_remote_history(action="delete_batch", cids=["c_alpha", "c_beta"])
            self.assertFalse(dl.is_error)
            self.assertEqual(deleted_cids, ["c_alpha", "c_beta"])
            self.assertEqual(dl.structured_content["deleted"], ["c_alpha", "c_beta"])

    async def test_reentrant_lock_and_unauthenticated_rejection(self) -> None:
        # 1. _ReentrantAsyncLock allows same-task re-entry without deadlocking
        rlock = client_mod._ReentrantAsyncLock()
        async with rlock:
            self.assertTrue(rlock.locked())
            async with rlock:
                self.assertTrue(rlock.locked())
        self.assertFalse(rlock.locked())

        # 2. Client with asyncio.Lock whose init() re-enters self._lock succeeds (wrapped in _ReentrantAsyncLock)
        class _ReentrantInitClient(_FakeGeminiClient):
            def __init__(self, *a, **kw):
                super().__init__(*a, **kw)
                self._lock = asyncio.Lock()

            async def init(self, *a, **kw):
                async with self._lock:
                    async with self._lock:
                        self._running = True
                        self.account_status = SimpleNamespace(name="AVAILABLE")

        re_bridge = client_mod.GeminiWebBridge()
        with (
            patch.object(client_mod, "GeminiClient", side_effect=_ReentrantInitClient),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid", "ts", "cc", "TEST")),
        ):
            cl = await asyncio.wait_for(re_bridge.init_client(force_refresh=True), timeout=2.0)
            self.assertIsInstance(cl._lock, client_mod._ReentrantAsyncLock)
            await cl.close()

        # 3. UNAUTHENTICATED / Guest session MUST raise instead of reporting connected
        class _UnauthClient(_FakeGeminiClient):
            async def init(self, *a, **kw):
                self._running = True
                self.account_status = SimpleNamespace(name="UNAUTHENTICATED")
                self._cookie_source = "Guest"
                self.usage_info = {}

        unauth_bridge = client_mod.GeminiWebBridge()
        with (
            patch.object(client_mod, "GeminiClient", side_effect=_UnauthClient),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid", "ts", "cc", "TEST")),
            patch.object(asyncio, "sleep", return_value=None),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                await unauth_bridge.get_status(force_refresh=True)
            self.assertIn("hết hạn hoặc chưa xác thực", str(ctx.exception))
            self.assertIsNone(unauth_bridge._client)

    async def test_canned_refusal_triggers_degradation_and_auto_fallback(self) -> None:
        # False-positive guards: long answer or code block mentioning "mô hình ngôn ngữ" must NOT trigger refusal
        long_ok = SimpleNamespace(
            text="Tôi là một mô hình ngôn ngữ lớn được thiết kế để giải thích chi tiết. " + ("Nội dung kỹ thuật hữu ích. " * 15),
            thoughts=None,
            images=[],
            citations=[],
        )
        code_ok = SimpleNamespace(
            text="Tôi là một mô hình ngôn ngữ không thể chạy trực tiếp lệnh:\n```bash\necho hi\n```",
            thoughts=None,
            images=[],
            citations=[],
        )
        self.assertFalse(client_mod._is_upstream_canned_refusal(long_ok))
        self.assertFalse(client_mod._is_upstream_canned_refusal(code_ok))
        for canned in (
            "Tôi không được lập trình để làm điều đó.",
            "Tôi không thể trợ giúp về điều đó, vì tôi chỉ là một mô hình ngôn ngữ.",
            "Yêu cầu của bạn nằm ngoài khả năng tôi được lập trình. Tôi chỉ có thể tạo văn bản.",
            "Tôi là một mô hình ngôn ngữ nên điều đó nằm ngoài mục đích mà tôi được tạo ra.",
            "I'm not programmed to assist with that.",
        ):
            self.assertTrue(
                client_mod._is_upstream_canned_refusal(
                    SimpleNamespace(text=canned, thoughts=None, images=[], citations=[])
                ),
                msg=f"Expected refusal match for: {canned}",
            )

        # 1. chat() fallback on canned refusal
        def _refusal_handler_chat(sess, prompt, ext):
            if sess.model == "resolved:gemini-neon":
                return SimpleNamespace(
                    text="Tôi không được lập trình để làm điều đó.",
                    thoughts=None,
                    citations=[],
                    images=[],
                )
            return SimpleNamespace(
                text="Trả lời thật từ Auto",
                thoughts="OK",
                citations=[],
                images=[],
            )

        b_chat = client_mod.GeminiWebBridge()
        await b_chat.init_client()
        self.fake_clients[-1].chat_handler = lambda s, p, e: asyncio.sleep(0, result=_refusal_handler_chat(s, p, e))
        res_chat = await b_chat.chat("Câu hỏi", session_id="s_refusal", model="gemini-neon")
        self.assertEqual(res_chat["text"], "Trả lời thật từ Auto")
        self.assertEqual(res_chat["model"], "auto")
        self.assertEqual(res_chat["fallback_from"], "gemini-neon")
        self.assertIn("gemini-neon", b_chat.list_degraded_models())
        self.assertEqual(b_chat.get_circuit_breaker_summary()["gemini-neon"]["last_error"], "upstream_refusal")

        # 2. generate() fallback on canned refusal
        def _refusal_handler_gen(prompt, model, ext):
            if model == "resolved:gemini-neon":
                return SimpleNamespace(
                    text="Tôi không thể giúp bạn việc đó, vì tôi chỉ là một mô hình ngôn ngữ nên không có khả năng hiểu.",
                    thoughts=None,
                    citations=[],
                    images=[],
                )
            return SimpleNamespace(
                text="Gen thật từ Auto",
                thoughts=None,
                citations=[],
                images=[],
            )

        b_gen = client_mod.GeminiWebBridge()
        await b_gen.init_client()
        self.fake_clients[-1].generate_handler = lambda p, m, e: asyncio.sleep(0, result=_refusal_handler_gen(p, m, e))
        res_gen = await b_gen.generate("Câu hỏi gen", model="gemini-neon")
        self.assertEqual(res_gen["text"], "Gen thật từ Auto")
        self.assertEqual(res_gen["model"], "auto")
        self.assertEqual(res_gen["fallback_from"], "gemini-neon")
        self.assertIn("gemini-neon", b_gen.list_degraded_models())
        self.assertEqual(b_gen.get_circuit_breaker_summary()["gemini-neon"]["last_error"], "upstream_refusal")

        # 3. EphemeralChatHandle fallback on canned refusal
        b_eph = client_mod.GeminiWebBridge()
        await b_eph.init_client()
        self.fake_clients[-1].chat_handler = lambda s, p, e: asyncio.sleep(0, result=_refusal_handler_chat(s, p, e))
        ephem = await b_eph.create_ephemeral_chat(model="gemini-neon")
        res_eph = await ephem.send_message("Câu hỏi ephem")
        self.assertEqual(res_eph["text"], "Trả lời thật từ Auto")
        self.assertEqual(res_eph["model"], "auto")
        self.assertEqual(res_eph["fallback_from"], "gemini-neon")
        self.assertIn("gemini-neon", b_eph.list_degraded_models())
        self.assertEqual(b_eph.get_circuit_breaker_summary()["gemini-neon"]["last_error"], "upstream_refusal")

    def test_resolve_model_auto_prefers_tu_dong_when_argon_missing(self) -> None:
        m_auto = SimpleNamespace(model_name="gemini-tự-động", description="Thích ứng với nhu cầu của bạn")
        m_hel = SimpleNamespace(model_name="gemini-helium", description="Helium")
        m_neo = SimpleNamespace(model_name="gemini-neon", description="Neon")

        class _NoArgonClient:
            def list_models(self):
                return [m_auto, m_hel, m_neo]

            def resolve_model(self, name: str):
                if name == "gemini-argon":
                    raise ValueError("gemini-argon not found")
                for m in (m_auto, m_hel, m_neo):
                    if m.model_name == name:
                        return m
                raise ValueError(f"unknown {name}")

        picked = self.bridge._resolve_model(_NoArgonClient(), "auto")
        self.assertIs(picked, m_auto)

        # Fallback via description/name scan when exact candidate names don't match
        m_custom = SimpleNamespace(model_name="gemini-x", description="Chế độ Tự động thích ứng")

        class _DescOnlyClient:
            def list_models(self):
                return [m_hel, m_custom]

            def resolve_model(self, name: str):
                raise ValueError("not found")

        self.assertIs(self.bridge._resolve_model(_DescOnlyClient(), "auto"), m_custom)

    async def test_transient_network_error_auto_retries_without_duplicating_turn(self) -> None:
        self._create_user_session(self.cid_a, "Net Retry Session")
        await self.bridge.init_client()
        calls = {"n": 0}

        async def _flaky(sess, prompt, ext):
            calls["n"] += 1
            if calls["n"] == 1:
                raise ConnectionResetError("stream dropped")
            return SimpleNamespace(text="Phục hồi OK", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].chat_handler = _flaky
        with patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0):
            res = await mcp_server.app_direct_chat(
                message="Câu hỏi sẽ bị đứt mạng 1 lần",
                model="auto",
                sync_transcript=True,
                conversation_id=self.cid_a,
                client_ts=7001,
            )
        self.assertFalse(res.is_error)
        self.assertEqual(res.structured_content["reply"], "Phục hồi OK")
        self.assertEqual(calls["n"], 2)
        hist = client_mod.load_panel_chat_history(self.cid_a)
        self.assertEqual([m["role"] for m in hist], ["user", "assistant"])

        # Lỗi không tạm thời KHÔNG được retry
        calls["n"] = 0

        async def _fatal(sess, prompt, ext):
            calls["n"] += 1
            raise ValueError("lỗi logic")

        self.fake_clients[-1].chat_handler = _fatal
        with patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0):
            res2 = await mcp_server.app_direct_chat(
                message="Lỗi logic",
                model="auto",
                sync_transcript=True,
                conversation_id=self.cid_a,
                client_ts=7002,
            )
        self.assertTrue(res2.is_error)
        self.assertEqual(calls["n"], 1)

        self.assertTrue(client_mod.is_transient_network_error(ConnectionResetError("x")))
        self.assertTrue(client_mod.is_transient_network_error(client_mod.APIError("Failed to generate contents. Status: 503")))
        self.assertFalse(client_mod.is_transient_network_error(TimeoutError("ttft")))
        self.assertFalse(client_mod.is_transient_network_error(ValueError("x")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod._UpstreamRefusalError("refusal")))

    def test_clean_elicitations_group_xml(self) -> None:
        raw = (
            "1 + 1 = 2.\n\n"
            '<ElicitationsGroup message="Nếu bạn muốn xét ngoài hệ thập phân:">\n'
            '  <Elicitation label="Hệ nhị phân" query="1+1 nhị phân"/>\n'
            "</ElicitationsGroup>\n"
        )
        self.assertEqual(client_mod._clean_model_response_text(raw), "1 + 1 = 2.")
        partial = "Nội dung chính.\n<ElicitationsGroup message=\"đang stream"
        self.assertEqual(client_mod._clean_model_response_text(partial), "Nội dung chính.")

    async def test_model_switch_rehydrates_full_context(self) -> None:
        self._create_user_session(self.cid_a, "Switch Rehydrate Session")
        captured: list[tuple[str, str]] = []

        class _SwitchStreamSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                raise AssertionError("Should use send_message_stream")

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                captured.append((str(self.model), prompt))
                if not self.metadata:
                    self.metadata = [f"c_{len(captured)}", f"r_{len(captured)}"]
                # When neon is tested in fallback phase, refuse so auto retry fires with fallback_message
                if self.model == "resolved:gemini-neon" and "FORCE_REFUSE" in prompt:
                    yield SimpleNamespace(
                        text="Tôi không được lập trình để làm điều đó.",
                        thoughts=None,
                        images=[],
                        citations=[],
                    )
                    return
                yield SimpleNamespace(
                    text="Phản hồi hoàn chỉnh",
                    thoughts="T",
                    images=[],
                    citations=[],
                )

        class _SwitchStreamClient(_FakeGeminiClient):
            def start_chat(self, metadata=None, model=None):
                return _SwitchStreamSess(metadata=metadata, model=model)

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _SwitchStreamClient()):
            # Turn 1 on auto
            r1 = await mcp_server.app_direct_chat(
                message="TURN_ONE_CONTEXT_MARKER",
                model="auto",
                thinking_level="high",
                sync_transcript=True,
                conversation_id=self.cid_a,
                client_ts=1001,
            )
            self.assertFalse(r1.is_error)
            self.assertTrue(
                self.bridge.will_start_fresh_remote_session(f"panel_{self.cid_a}", "gemini-neon")
            )

            # Turn 2 switches auto -> gemini-neon (starts fresh remote session -> must rehydrate!)
            r2 = await mcp_server.app_direct_chat(
                message="TURN_TWO_SWITCH_TO_NEON",
                model="gemini-neon",
                thinking_level="high",
                sync_transcript=True,
                conversation_id=self.cid_a,
                client_ts=1002,
            )
            self.assertFalse(r2.is_error)
            neon_prompt = captured[-1][1]
            self.assertIn("Switch Rehydrate Session", neon_prompt)
            self.assertIn("TURN_ONE_CONTEXT_MARKER", neon_prompt)
            self.assertIn("TURN_TWO_SWITCH_TO_NEON", neon_prompt)

            # Turn 3 stays on gemini-neon (is_initial=False) but hits mid-turn refusal fallback to auto -> must carry fallback_message history!
            r3 = await mcp_server.app_direct_chat(
                message="TURN_THREE_FORCE_REFUSE",
                model="gemini-neon",
                thinking_level="high",
                sync_transcript=True,
                conversation_id=self.cid_a,
                client_ts=1003,
            )
            self.assertFalse(r3.is_error)
            self.assertEqual(r3.structured_content.get("fallback_from"), "gemini-neon")
            auto_fb_prompt = captured[-1][1]
            self.assertEqual(captured[-1][0], "resolved:gemini-argon")
            self.assertIn("TURN_ONE_CONTEXT_MARKER", auto_fb_prompt)
            self.assertIn("TURN_TWO_SWITCH_TO_NEON", auto_fb_prompt)
            self.assertIn("TURN_THREE_FORCE_REFUSE", auto_fb_prompt)


if __name__ == "__main__":
    unittest.main()
