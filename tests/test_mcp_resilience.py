import asyncio
import json
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from gemini2anti import client as client_mod
from gemini2anti import delegation_policy as dp
from gemini2anti import mcp_server, session_context, transcript_reader


class _FakeChatSession:
    def __init__(self, client: "_FakeResilienceClient", metadata=None, model=None):
        self._client = client
        self.metadata = list(metadata) if metadata else ["c_1", "r_1", "rc_1"]
        self.model = model

    async def send_message(self, prompt: str, extended_thinking: bool = True):
        return await self._client._on_chat_send(self, prompt, extended_thinking)


class _FakeResilienceClient:
    def __init__(self, *args, **kwargs):
        self._running = False
        self.account_status = SimpleNamespace(name="AUTHENTICATED")
        self.usage_info = {
            "tier": {"label": "PRO"},
            "current_5h": {"usage_percentage": 15},
            "weekly": {"usage_percentage": 25},
            "ai_credits_remaining": 100,
        }
        self.quotas = {}
        self.watchdog_timeout = 35.0
        self.closed = False
        self.chat_handler = None
        self.generate_handler = None

    async def init(self, timeout: int = 180):
        self._running = True

    async def close(self):
        self.closed = True
        self._running = False

    def list_models(self):
        return [
            SimpleNamespace(model_name="gemini-argon"),
            SimpleNamespace(model_name="gemini-neon"),
            SimpleNamespace(model_name="gemini-helium"),
        ]

    def resolve_model(self, name: str):
        return f"resolved:{name}"

    def start_chat(self, metadata=None, model=None):
        return _FakeChatSession(self, metadata=metadata, model=model)

    async def _on_chat_send(self, sess: _FakeChatSession, prompt: str, extended_thinking: bool):
        if self.chat_handler is not None:
            return await self.chat_handler(sess, prompt, extended_thinking)
        return SimpleNamespace(text=f"Chat: {prompt[:30]}", thoughts=None, citations=[], images=[])

    async def generate_content(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
        if self.generate_handler is not None:
            return await self.generate_handler(prompt, model, extended_thinking)
        return SimpleNamespace(text=f"Gen: {prompt[:30]}", thoughts=None, citations=[], images=[])


class TestMcpResilience(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root_tmp = Path(self._tmp.name).resolve()
        self.brain_dir = self.root_tmp / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.root_tmp / "panel_state.json"
        self.chats_file = self.root_tmp / "panel_chats.json"
        self.workspaces_file = self.root_tmp / "panel_workspaces.json"

        self.bridge = client_mod.GeminiWebBridge()
        self.fake_clients: list[_FakeResilienceClient] = []

        def _client_factory(*args, **kwargs):
            c = _FakeResilienceClient(*args, **kwargs)
            if self.fake_clients:
                c.chat_handler = self.fake_clients[-1].chat_handler
                c.generate_handler = self.fake_clients[-1].generate_handler
            self.fake_clients.append(c)
            return c

        mcp_server._MCP_EXEC_CACHE.clear()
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

    def tearDown(self) -> None:
        mcp_server._MCP_EXEC_CACHE.clear()
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _create_user_session(self, cid: str, title: str = "Session") -> Path:
        brain = self.brain_dir / cid
        tp = brain / ".system_generated" / "logs" / "transcript.jsonl"
        tp.parent.mkdir(parents=True, exist_ok=True)
        entries = [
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
                "model": "gemini-4-neon-high",
                "content": "Working",
            },
        ]
        with tp.open("w", encoding="utf-8", newline="\n") as f:
            for e in entries:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
        return brain

    async def test_app_preflight_check_healthy_and_risky_with_attachments(self) -> None:
        ws = self.root_tmp / "ws_preflight"
        ws.mkdir()
        (ws / "big.txt").write_text("x" * 28_000, encoding="utf-8")
        self._create_user_session(self.cid_a, "Preflight Session")
        await mcp_server.app_bind_workspace(self.cid_a, str(ws))

        # 1. Healthy standalone state -> ok, should_confirm=False
        healthy = await mcp_server.app_preflight_check(
            action="direct_chat",
            message="Hello",
            model="auto",
            thinking_level="high",
            sync_transcript=False,
        )
        self.assertFalse(healthy.is_error)
        hsc = healthy.structured_content
        self.assertTrue(hsc["ok"])
        self.assertEqual(hsc["advisory"]["overall_level"], "ok")
        self.assertFalse(hsc["advisory"]["should_confirm"])
        self.assertIn("client_health", hsc)

        # 2. Risky pinned state: degraded neon + high context + heavy file attachment
        self.bridge.mark_model_degraded("gemini-neon", reason="upstream_refusal")
        fake_ctx_health = {
            "level": "critical",
            "usage_pct": 88.0,
            "estimated_tokens": 352_000,
            "ceiling_tokens": 400_000,
            "active_steps": 95,
            "checkpoint_count": 1,
            "threshold_pct": 75,
            "near_limit": True,
        }
        with patch.object(mcp_server.host_sync, "read_context_health", return_value=fake_ctx_health):
            risky = await mcp_server.app_preflight_check(
                action="direct_chat",
                message="Phân tích file lớn",
                model="gemini-neon",
                thinking_level="high",
                sync_transcript=True,
                conversation_id=self.cid_a,
                attachments=[{"kind": "file", "target": "big.txt", "root": ""}],
                panel_turn_count=12,
            )
        self.assertFalse(risky.is_error)
        rsc = risky.structured_content
        adv = rsc["advisory"]
        self.assertTrue(adv["should_confirm"])
        self.assertEqual(adv["overall_level"], "critical")
        codes = {r["code"] for r in adv["risks"]}
        self.assertIn("model_degraded", codes)
        self.assertIn("host_model_degraded", codes)
        self.assertIn("context_near_limit", codes)
        self.assertIn("heavy_payload", codes)
        self.assertIn("panel_thread_long", codes)
        self.assertTrue(rsc["host_mode"]["upstream_degraded"])
        self.assertEqual(rsc["host_mode"]["effective_panel_model"], "auto")

    async def test_status_tools_include_client_health_and_routing_advisory(self) -> None:
        self._create_user_session(self.cid_a, "Status Session")
        await self.bridge.init_client()
        self.bridge.mark_model_degraded("gemini-neon", reason="ttft_timeout")
        await mcp_server.app_save_prefs(selected_model="gemini-neon", thinking_level="high", sync_transcript=True)

        fake_ctx_health = {
            "level": "warn",
            "usage_pct": 78.0,
            "estimated_tokens": 312_000,
            "ceiling_tokens": 400_000,
            "active_steps": 50,
            "checkpoint_count": 0,
            "threshold_pct": 75,
            "near_limit": True,
        }
        with (
            patch.object(mcp_server.host_sync, "read_context_health", return_value=fake_ctx_health),
            patch.object(mcp_server.host_sync, "build_sidebar", return_value={"projects": [], "conversations": []}),
        ):
            st = await mcp_server.app_get_status(conversation_id=self.cid_a, sync_transcript=True)
            st_sc = st.structured_content
            self.assertIn("client_health", st_sc)
            self.assertIn("routing_advisory", st_sc)
            self.assertEqual(st_sc["routing_advisory"]["overall_level"], "critical")
            self.assertIn("Preflight:", st_sc["delegation_matrix"]["pill_preview"]["text"])
            self.assertTrue(st_sc["delegation_matrix"].get("risk_key"))

            sel = await mcp_server.app_select_conversation(conversation_id=self.cid_a, sync_transcript=True)
            self.assertIn("client_health", sel.structured_content)
            self.assertEqual(sel.structured_content["routing_advisory"]["overall_level"], "critical")

            sync_res = await mcp_server.app_sync_host(conversation_id=self.cid_a)
            self.assertIn("client_health", sync_res.structured_content)
            self.assertEqual(sync_res.structured_content["routing_advisory"]["overall_level"], "critical")

            save_res = await mcp_server.app_save_prefs(selected_model="gemini-neon", thinking_level="high")
            self.assertIn("Preflight:", save_res.structured_content["delegation_matrix"]["pill_preview"]["text"])
            self.assertIn("routing_advisory", save_res.structured_content)
            self.assertEqual(save_res.structured_content["routing_advisory"]["overall_level"], "critical")

        # Healthy state preserves exact baseline delegation_matrix parity
        self.bridge.record_model_success("gemini-neon")
        ok_save = await mcp_server.app_save_prefs(selected_model="gemini-helium", thinking_level="medium")
        ok_prefs = ok_save.structured_content["prefs"]
        self.assertEqual(ok_save.structured_content["delegation_matrix"], dp.get_delegation_matrix_payload(ok_prefs))

        # Error fallback path in _build_panel_payload also includes client_health & routing_advisory
        with patch.object(self.bridge, "get_status", new=AsyncMock(side_effect=RuntimeError("boom"))):
            _, err_payload = await mcp_server._build_panel_payload(sync_transcript=False)
        self.assertIn("client_health", err_payload)
        self.assertIn("routing_advisory", err_payload)

    async def test_ctx_has_progress_token_and_heartbeat_lifecycle(self) -> None:
        self.assertFalse(mcp_server._ctx_has_progress_token(None))
        self.assertFalse(mcp_server._ctx_has_progress_token(SimpleNamespace()))

        # Raising request_context (like FastMCP outside request) returns False cleanly
        class _RaisingCtx:
            @property
            def request_context(self):
                raise ValueError("not in request")

        self.assertFalse(mcp_server._ctx_has_progress_token(_RaisingCtx()))

        # Snake_case progress_token (including 0) and camelCase progressToken
        ctx_snake = SimpleNamespace(request_context=SimpleNamespace(meta=SimpleNamespace(progress_token=0)))
        ctx_camel = SimpleNamespace(request_context=SimpleNamespace(meta={"progressToken": "tok-1"}))
        ctx_pmeta = SimpleNamespace(
            request_context=SimpleNamespace(request=SimpleNamespace(params={"_meta": {"progressToken": "tok-2"}}))
        )
        ctx_direct = SimpleNamespace(progress_token="tok-3")
        for c in (ctx_snake, ctx_camel, ctx_pmeta, ctx_direct):
            self.assertTrue(mcp_server._ctx_has_progress_token(c))

        # Heartbeat emits periodic updates, updates stage, and swallows report_progress errors
        calls: list[tuple] = []

        async def _report(progress, total=None, message=None):
            calls.append((progress, total, message))
            if len(calls) == 2:
                raise RuntimeError("transport hiccup")

        ctx_live = SimpleNamespace(
            request_context=SimpleNamespace(meta={"progress_token": "tok-live"}),
            report_progress=_report,
        )
        with patch.object(mcp_server, "MCP_PROGRESS_HEARTBEAT_SEC", 0.02):
            async with mcp_server._McpProgressHeartbeat(ctx_live, "Stage 1") as hb:
                await asyncio.sleep(0.03)
                hb.set_stage("Stage 2")
                await asyncio.sleep(0.06)

        self.assertGreaterEqual(len(calls), 3)
        self.assertEqual(calls[0][2], "Stage 1")
        self.assertTrue(any(c[2] == "Stage 2" for c in calls))

        # Without progress token, report_progress is NEVER called
        no_tok_calls: list[tuple] = []

        async def _no_tok_report(progress, total=None, message=None):
            no_tok_calls.append((progress, message))

        ctx_no_tok = SimpleNamespace(
            request_context=SimpleNamespace(meta={}),
            report_progress=_no_tok_report,
        )
        with patch.object(mcp_server, "MCP_PROGRESS_HEARTBEAT_SEC", 0.01):
            async with mcp_server._McpProgressHeartbeat(ctx_no_tok, "Ignored"):
                await asyncio.sleep(0.03)
        self.assertEqual(no_tok_calls, [])

    async def test_ask_and_chat_inflight_join_shield_cache_and_invalidation(self) -> None:
        ws1 = self.root_tmp / "ws_cache_1"
        ws2 = self.root_tmp / "ws_cache_2"
        ws1.mkdir()
        ws2.mkdir()
        self._create_user_session(self.cid_a, "Cache Session")
        await self.bridge.init_client()

        # 1. In-flight join + shielded creator cancellation on gemini_web_ask
        gen_gate = asyncio.Event()
        gen_started = asyncio.Event()
        gen_calls = {"n": 0}
        progress_msgs: list[str] = []

        async def _slow_gen(prompt, model, ext):
            gen_calls["n"] += 1
            gen_started.set()
            await gen_gate.wait()
            return SimpleNamespace(text=f"Answer #{gen_calls['n']}: {prompt}", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].generate_handler = _slow_gen

        async def _report_p(progress, total=None, message=None):
            if message:
                progress_msgs.append(message)

        ctx_1 = SimpleNamespace(
            request_context=SimpleNamespace(meta={"progress_token": "p1"}),
            report_progress=_report_p,
        )
        ctx_2 = SimpleNamespace(
            request_context=SimpleNamespace(meta={"progressToken": "p2"}),
            report_progress=_report_p,
        )

        with patch.object(mcp_server, "MCP_PROGRESS_HEARTBEAT_SEC", 0.02):
            t1 = asyncio.create_task(
                mcp_server.gemini_web_ask(
                    prompt="Same question",
                    model="auto",
                    workspace_dir=str(ws1),
                    include_session_context=False,
                    ctx=ctx_1,
                )
            )
            await gen_started.wait()
            await asyncio.sleep(0.03)

            # Caller 2 joins in-flight task; Caller 1 gets cancelled
            t2 = asyncio.create_task(
                mcp_server.gemini_web_ask(
                    prompt="Same question",
                    model="auto",
                    workspace_dir=str(ws1),
                    include_session_context=False,
                    ctx=ctx_2,
                )
            )
            await asyncio.sleep(0.01)
            t1.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await t1

            # Background task keeps running and resolves Caller 2!
            gen_gate.set()
            res2 = await t2
            self.assertEqual(res2, "Answer #1: Same question")
            self.assertEqual(gen_calls["n"], 1)
            self.assertTrue(progress_msgs)

        # 2. Recent completed result cache hit (same workspace_dir)
        res3 = await mcp_server.gemini_web_ask(
            prompt="  Same question  ",
            model="auto",
            workspace_dir=str(ws1),
            include_session_context=False,
        )
        self.assertEqual(res3, "Answer #1: Same question")
        self.assertEqual(gen_calls["n"], 1)

        # 3. Different workspace_dir MUST NOT collide in cache
        res_ws2 = await mcp_server.gemini_web_ask(
            prompt="Same question",
            model="auto",
            workspace_dir=str(ws2),
            include_session_context=False,
        )
        self.assertEqual(res_ws2, "Answer #2: Same question")
        self.assertEqual(gen_calls["n"], 2)

        # 4. TTL expiration triggers fresh call
        for entry in mcp_server._MCP_EXEC_CACHE.values():
            entry["finished_at"] = time.monotonic() - (mcp_server.MCP_RESULT_CACHE_TTL_SEC + 10.0)
        res_expired = await mcp_server.gemini_web_ask(
            prompt="Same question",
            model="auto",
            workspace_dir=str(ws1),
            include_session_context=False,
        )
        self.assertEqual(res_expired, "Answer #3: Same question")
        self.assertEqual(gen_calls["n"], 3)

        # 5. Errors (and aborted_by_reset) MUST NEVER be cached
        fail_mode = {"fail": True}

        async def _flaky_gen(prompt, model, ext):
            gen_calls["n"] += 1
            if fail_mode["fail"]:
                raise RuntimeError("boom error")
            return SimpleNamespace(text="Recovered after error", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].generate_handler = _flaky_gen
        with patch.object(asyncio, "sleep", new=AsyncMock(return_value=None)):
            err_res = await mcp_server.gemini_web_ask(
                prompt="Will fail once",
                model="auto",
                include_session_context=False,
            )
        self.assertIn("Lỗi kết nối Gemini Web", err_res)
        fail_mode["fail"] = False
        ok_after_err = await mcp_server.gemini_web_ask(
            prompt="Will fail once",
            model="auto",
            include_session_context=False,
        )
        self.assertEqual(ok_after_err, "Recovered after error")

        # Max entries cap evicts oldest completed cache entries
        with patch.object(mcp_server, "MCP_RESULT_CACHE_MAX_ENTRIES", 2):
            await mcp_server.gemini_web_ask("cap 1", model="auto", include_session_context=False)
            await mcp_server.gemini_web_ask("cap 2", model="auto", include_session_context=False)
            await mcp_server.gemini_web_ask("cap 3", model="auto", include_session_context=False)
            done_entries = [e for e in mcp_server._MCP_EXEC_CACHE.values() if e.get("status") == "done"]
            self.assertLessEqual(len(done_entries), 2)

        # 6. gemini_web_chat invalidates prior completed entries for that session on a newer turn,
        #    and gemini_web_reset_session purges only that session's cache entries
        chat_calls = {"n": 0}

        async def _chat_h(sess, prompt, ext):
            chat_calls["n"] += 1
            return SimpleNamespace(text=f"Turn {chat_calls['n']}: {prompt}", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].chat_handler = _chat_h
        c1 = await mcp_server.gemini_web_chat(
            "ping", session_id="s_inv", model="auto", conversation_id=self.cid_a, include_session_context=False
        )
        self.assertEqual(c1, "Turn 1: ping")
        # Cache hit on repeat
        c1_rep = await mcp_server.gemini_web_chat(
            "ping", session_id="s_inv", model="auto", conversation_id=self.cid_a, include_session_context=False
        )
        self.assertEqual(c1_rep, "Turn 1: ping")
        self.assertEqual(chat_calls["n"], 1)

        # Other session on same cid_a stays cached
        c_other = await mcp_server.gemini_web_chat(
            "keep me", session_id="s_other", model="auto", conversation_id=self.cid_a, include_session_context=False
        )
        self.assertEqual(c_other, "Turn 2: keep me")

        # Newer turn on s_inv invalidates Turn 1 "ping" entry
        c2 = await mcp_server.gemini_web_chat(
            "next step", session_id="s_inv", model="auto", conversation_id=self.cid_a, include_session_context=False
        )
        self.assertEqual(c2, "Turn 3: next step")
        c3 = await mcp_server.gemini_web_chat(
            "ping", session_id="s_inv", model="auto", conversation_id=self.cid_a, include_session_context=False
        )
        self.assertEqual(c3, "Turn 4: ping")

        # Reset s_inv -> purges s_inv ("ping") cache, leaves s_other ("keep me") cached
        await mcp_server.gemini_web_reset_session(session_id="s_inv", conversation_id=self.cid_a)
        c_other_cached = await mcp_server.gemini_web_chat(
            "keep me", session_id="s_other", model="auto", conversation_id=self.cid_a, include_session_context=False
        )
        self.assertEqual(c_other_cached, "Turn 2: keep me")
        c_after_reset = await mcp_server.gemini_web_chat(
            "ping", session_id="s_inv", model="auto", conversation_id=self.cid_a, include_session_context=False
        )
        self.assertEqual(c_after_reset, "Turn 5: ping")

    async def test_call_bridge_chat_recycles_client_on_transient_retry(self) -> None:
        await self.bridge.init_client()
        attempts = {"n": 0}

        async def _flaky(sess, prompt, ext):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise ConnectionResetError("dropped socket")
            return SimpleNamespace(text="Cleanly recovered", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].chat_handler = _flaky
        with (
            patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0),
            patch.object(self.bridge, "ensure_healthy_client", wraps=self.bridge.ensure_healthy_client) as spy_ensure,
        ):
            res = await mcp_server._call_bridge_chat(
                message="Retry me",
                session_id="s_retry_recycle",
                model="auto",
                extended_thinking=True,
                expected_generation=0,
            )
        self.assertEqual(res["text"], "Cleanly recovered")
        self.assertEqual(attempts["n"], 2)
        self.assertTrue(
            any(call.kwargs.get("force_recycle") is True for call in spy_ensure.call_args_list),
            f"Expected ensure_healthy_client(force_recycle=True) on retry, got {spy_ensure.call_args_list}",
        )

    async def test_chat_cache_hits_after_synced_step_advances_with_session_context(self) -> None:
        self._create_user_session(self.cid_a, "Context Step Cache Session")
        await self.bridge.init_client()
        calls = {"n": 0}

        async def _chat_h(sess, prompt, ext):
            calls["n"] += 1
            return SimpleNamespace(text=f"CtxReply #{calls['n']}", thoughts=None, citations=[], images=[])

        self.fake_clients[-1].chat_handler = _chat_h
        eff_sid = f"mcp_{self.cid_a}:s_ctx_cache"
        self.assertIsNone(self.bridge.get_synced_step(eff_sid))

        r1 = await mcp_server.gemini_web_chat(
            "Explain current step",
            session_id="s_ctx_cache",
            model="auto",
            conversation_id=self.cid_a,
            include_session_context=True,
        )
        self.assertEqual(r1, "CtxReply #1")
        self.assertEqual(calls["n"], 1)
        self.assertIsNotNone(self.bridge.get_synced_step(eff_sid))

        # Retry with identical message AFTER synced_step advanced MUST hit completed cache!
        r1_retry = await mcp_server.gemini_web_chat(
            "Explain current step",
            session_id="s_ctx_cache",
            model="auto",
            conversation_id=self.cid_a,
            include_session_context=True,
        )
        self.assertEqual(r1_retry, "CtxReply #1")
        self.assertEqual(calls["n"], 1)

        # A newer turn invalidates BOTH pre-step and post-step alias keys for that session
        r2 = await mcp_server.gemini_web_chat(
            "Follow up",
            session_id="s_ctx_cache",
            model="auto",
            conversation_id=self.cid_a,
            include_session_context=True,
        )
        self.assertEqual(r2, "CtxReply #2")
        self.assertEqual(calls["n"], 2)

        r1_after_turn2 = await mcp_server.gemini_web_chat(
            "Explain current step",
            session_id="s_ctx_cache",
            model="auto",
            conversation_id=self.cid_a,
            include_session_context=True,
        )
        self.assertEqual(r1_after_turn2, "CtxReply #3")
        self.assertEqual(calls["n"], 3)

    async def test_cancelled_creator_with_failing_bg_task_leaves_no_unretrieved_exception(self) -> None:
        await self.bridge.init_client()
        started = asyncio.Event()
        release = asyncio.Event()

        async def _fail_gen(prompt, model, ext):
            started.set()
            await release.wait()
            raise RuntimeError("late bg failure")

        self.fake_clients[-1].generate_handler = _fail_gen
        t = asyncio.create_task(
            mcp_server.gemini_web_ask(
                prompt="Orphan fail",
                model="auto",
                include_session_context=False,
            )
        )
        await started.wait()
        t.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await t

        bg_entries = list(mcp_server._MCP_EXEC_CACHE.values())
        self.assertEqual(len(bg_entries), 1)
        bg_task = bg_entries[0]["task"]
        with patch.object(asyncio, "sleep", new=AsyncMock(return_value=None)):
            release.set()
            await asyncio.gather(bg_task, return_exceptions=True)

        self.assertEqual(mcp_server._MCP_EXEC_CACHE, {})
        # Task exception has already been retrieved by done callback
        self.assertIsNotNone(bg_task.exception())


if __name__ == "__main__":
    unittest.main()
