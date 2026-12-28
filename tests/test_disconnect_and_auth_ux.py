import asyncio
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from gemini2anti import client as client_mod
from gemini2anti import mcp_server, session_context, transcript_reader


REPO_ROOT = Path(__file__).resolve().parent.parent
APP_JS_PATH = REPO_ROOT / "ui_src" / "app.js"
TEMPLATE_HTML_PATH = REPO_ROOT / "ui_src" / "template.html"
PANEL_HTML_PATH = Path(mcp_server.PANEL_HTML_PATH)


class _FakeBridgeClient:
    def __init__(self, *args, **kwargs):
        self._running = True
        self.account_status = SimpleNamespace(name="AUTHENTICATED")
        self.usage_info = {"tier": {"label": "PRO"}}
        self.quotas = {}
        self.watchdog_timeout = 300.0
        self._cookie_source = "Browser Cookies"
        self.cookies = {"__Secure-1PSID": "fake_psid_secret"}
        self.closed = False
        self.sync_calls = 0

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

    async def _sync_activity(self):
        self.sync_calls += 1

    def start_chat(self, metadata=None, model=None):
        return SimpleNamespace(metadata=list(metadata) if metadata else [], model=model)


class TestClassifyAndTransientErrors(unittest.TestCase):
    def test_classify_stream_watchdog_timeout_variants(self) -> None:
        self.assertEqual(client_mod.GEMINI_WEB_LOGIN_URL, "https://gemini.google.com/app")

        watchdog_cases = [
            (
                "elapsed_299_4_recovery",
                client_mod.GeminiError(
                    "The connection to Gemini was lost while generating the response, and recovery timed out."
                ),
                299.4,
                True,
            ),
            (
                "elapsed_300_1_silently_aborted",
                client_mod.APIError("The original request may have been silently aborted by Google."),
                300.1,
                True,
            ),
            (
                "elapsed_300_0_generic_timeout",
                TimeoutError("timed out"),
                300.0,
                True,
            ),
            (
                "none_elapsed_stream_suspended",
                client_mod.GeminiError("Stream suspended mid-turn"),
                None,
                False,
            ),
            (
                "none_elapsed_watchdog_keyword",
                client_mod.GeminiTimeoutError("[Watchdog] Connection idle for 300.0s"),
                None,
                False,
            ),
        ]
        for label, exc, elapsed_sec, expect_near_sec in watchdog_cases:
            with self.subTest(label=label):
                meta = client_mod.classify_gemini_error(exc, phase="direct_chat", elapsed_sec=elapsed_sec)
                self.assertEqual(meta["code"], "stream_watchdog_timeout")
                self.assertFalse(meta["auth_required"])
                self.assertTrue(meta["retryable"])
                self.assertEqual(meta["login_url"], "")
                self.assertTrue(meta["title"].strip())
                self.assertIn("watchdog", meta["reason"].lower())
                if expect_near_sec:
                    rounded = str(int(round(elapsed_sec)))
                    self.assertIn(rounded, meta["reason"])
                    self.assertIn("300", meta["reason"])
                else:
                    self.assertTrue("300" in meta["reason"] or "120" in meta["reason"])
                self.assertTrue(meta["action_hint"].strip())
                self.assertTrue(
                    "Tự động" in meta["action_hint"]
                    or "GEMINI_WEB_STREAM_WATCHDOG_SEC" in meta["action_hint"]
                    or "chat mới" in meta["action_hint"].lower()
                )

    def test_classify_auth_required_variants(self) -> None:
        auth_cases = [
            ("auth_error", client_mod.AuthError("Invalid cookies")),
            ("api_401", client_mod.APIError("Failed to generate contents. Status: 401")),
            ("api_403", client_mod.APIError("Batch execution failed with status code 403")),
            (
                "gemini_unauth_perm",
                client_mod.GeminiError("Permission denied. Account status: UNAUTHENTICATED. Please sign in."),
            ),
            (
                "runtime_expired",
                RuntimeError(
                    "Phiên đăng nhập Google Gemini Web trên trình duyệt đã hết hạn hoặc chưa xác thực."
                ),
            ),
            (
                "value_missing_cookie",
                ValueError("Thiếu cookie đăng nhập Gemini Web (__Secure-1PSID)."),
            ),
        ]
        for label, exc in auth_cases:
            with self.subTest(label=label):
                meta = client_mod.classify_gemini_error(exc, phase="init_client")
                self.assertEqual(meta["code"], "auth_required")
                self.assertTrue(meta["auth_required"])
                self.assertFalse(meta["retryable"])
                self.assertEqual(meta["login_url"], "https://gemini.google.com/app")
                self.assertTrue(meta["title"].strip())
                self.assertTrue(meta["reason"].strip())
                self.assertTrue(meta["action_hint"].strip())

    def test_classify_other_error_categories(self) -> None:
        cases = [
            ("rate_429", client_mod.APIError("Too many requests. Status: 429"), "rate_limited", False, True),
            ("temp_blocked", client_mod.TemporarilyBlockedError("429 blocked"), "rate_limited", False, True),
            ("usage_limit", client_mod.UsageLimitExceededError("daily quota"), "usage_limit", False, False),
            ("usage_api", client_mod.APIError("Usage limit reached for this model"), "usage_limit", False, False),
            (
                "init_timeout",
                client_mod.GeminiTimeoutError(
                    "TimeoutError: Khởi tạo phiên Gemini Web vượt quá 45s (pha: cookie_token)."
                ),
                "init_timeout",
                False,
                True,
            ),
            ("conn_reset", ConnectionResetError("connection reset by peer"), "network_reset", False, True),
            ("broken_pipe", BrokenPipeError("broken pipe"), "network_reset", False, True),
            ("server_502", client_mod.APIError("Status: 502 Bad Gateway"), "server_5xx", False, True),
            ("server_503", client_mod.APIError("Status: 503 Service Unavailable"), "server_5xx", False, True),
        ]
        for label, exc, expected_code, expected_auth, expected_retryable in cases:
            with self.subTest(label=label):
                meta = client_mod.classify_gemini_error(exc)
                self.assertEqual(meta["code"], expected_code)
                self.assertIs(meta["auth_required"], expected_auth)
                self.assertIs(meta["retryable"], expected_retryable)
                self.assertEqual(meta["login_url"], "")
                self.assertTrue(meta["reason"].strip())
                self.assertTrue(meta["action_hint"].strip())

    def test_classify_redacts_json_and_dict_quoted_cookie_secrets(self) -> None:
        exc = RuntimeError(
            'Cookie dump {"__Secure-1PSID": "JSON_SECRET_000"} and {\'__Secure-1PSIDTS\': \'SECRET_123\'} failed'
        )
        meta = client_mod.classify_gemini_error(exc, phase="init_client")
        joined = " ".join(str(meta.get(k, "")) for k in ("title", "reason", "action_hint"))
        self.assertNotIn("JSON_SECRET_000", joined)
        self.assertNotIn("SECRET_123", joined)

    def test_is_transient_network_error_excludes_auth_and_keeps_transient(self) -> None:
        non_transient_auth = [
            client_mod.AuthError("expired"),
            client_mod.APIError("Failed to generate contents. Status: 401"),
            client_mod.APIError("Batch execution failed with status code 403"),
            client_mod.APIError("Status: 401 Unauthorized"),
            client_mod.APIError("Status: 403 Forbidden"),
            client_mod.GeminiError("Permission denied. Account status: UNAUTHENTICATED"),
            client_mod.GeminiError("Account status: UNAUTHENTICATED"),
            RuntimeError("Phiên đăng nhập Google Gemini Web trên trình duyệt đã hết hạn hoặc chưa xác thực."),
            ValueError("Thiếu cookie đăng nhập Gemini Web"),
        ]
        for exc in non_transient_auth:
            with self.subTest(non_transient=repr(exc)):
                self.assertFalse(client_mod.is_transient_network_error(exc))

        still_transient = [
            client_mod.APIError("Status: 502 Bad Gateway"),
            client_mod.APIError("Status: 503 Service Unavailable"),
            client_mod.APIError("Status: 429 Too Many Requests"),
            client_mod.GeminiTimeoutError("Read timed out"),
            client_mod.GeminiError(
                "The connection to Gemini was lost while generating the response, and recovery timed out."
            ),
            client_mod.GeminiError("Stream suspended"),
            client_mod.APIError("The original request may have been silently aborted by Google."),
            ConnectionResetError("reset"),
        ]
        for exc in still_transient:
            with self.subTest(transient=repr(exc)):
                self.assertTrue(client_mod.is_transient_network_error(exc))


class TestBridgeAuthAndCookieLifecycle(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.bridge = client_mod.GeminiWebBridge()
        self.patches = [
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid_1", "ts_1", "cc_1", "EDGE")),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
            patch.object(client_mod, "MIDSTREAM_SALVAGE_POLL_DELAY_SEC", 0.01),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()

    async def test_init_client_breaks_immediately_and_clears_cookie_cache_on_auth_error(self) -> None:
        init_attempts = {"n": 0}

        class _AuthErrClient(_FakeBridgeClient):
            async def init(self, timeout: int = 180):
                init_attempts["n"] += 1
                raise client_mod.AuthError("401 cookie rejected")

        self.bridge._cookie_mem_cache = (0.0, [{"name": "__Secure-1PSID", "value": "stale"}], "EDGE")
        sleep_mock = AsyncMock(return_value=None)
        with (
            patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _AuthErrClient()),
            patch.object(asyncio, "sleep", new=sleep_mock),
        ):
            with self.assertRaises(client_mod.AuthError):
                await self.bridge.init_client(force_refresh=True)

        self.assertEqual(init_attempts["n"], 1, "AuthError must break immediately without 3x retries")
        self.assertEqual(sleep_mock.await_count, 0)
        self.assertIsNone(self.bridge._cookie_mem_cache)
        self.assertIsNone(self.bridge._client)
        self.assertTrue(self.bridge._cookie_cache_dirty)

    async def test_init_client_breaks_immediately_on_unauthenticated_with_browser_agnostic_msg(self) -> None:
        init_attempts = {"n": 0}

        class _UnauthClient(_FakeBridgeClient):
            async def init(self, timeout: int = 180):
                init_attempts["n"] += 1
                self._running = True
                self.account_status = SimpleNamespace(name="UNAUTHENTICATED")
                self._cookie_source = "Guest"

        self.bridge._cookie_mem_cache = (1e12, [{"name": "__Secure-1PSID", "value": "stale_psid"}], "CHROME")
        sleep_mock = AsyncMock(return_value=None)
        with (
            patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _UnauthClient()),
            patch.object(asyncio, "sleep", new=sleep_mock),
        ):
            with self.assertRaises(RuntimeError) as ctx:
                await self.bridge.init_client(force_refresh=False)

        msg = str(ctx.exception)
        self.assertEqual(init_attempts["n"], 1, "UNAUTHENTICATED/Guest must break immediately without 3x retries")
        self.assertEqual(sleep_mock.await_count, 0)
        self.assertIn("hết hạn hoặc chưa xác thực", msg)
        self.assertIn("https://gemini.google.com/app", msg)
        self.assertNotIn("trên Firefox", msg)
        self.assertIsNone(self.bridge._cookie_mem_cache)
        self.assertIsNone(self.bridge._client)
        self.assertNotIn("stale_psid", msg)

    async def test_invalidate_cookie_cache_and_ensure_healthy_client_refresh_branches(self) -> None:
        init_calls: list[dict] = []

        async def _fake_init(*, force_refresh: bool = False, refresh_cookies: bool = False):
            init_calls.append({"force_refresh": force_refresh, "refresh_cookies": refresh_cookies})
            cl = _FakeBridgeClient()
            self.bridge._client = cl
            self.bridge._client_created_at = 1000.0
            self.bridge._client_last_used_at = 1000.0
            self.bridge._client_cookie_checked_at = 1000.0
            self.bridge._cookie_cache_dirty = False
            return cl

        # Seed active state & caches
        self.bridge._client = _FakeBridgeClient()
        self.bridge._cookie_mem_cache = (9999.0, [{"name": "__Secure-1PSID", "value": "p"}], "EDGE")
        self.bridge._status_cache = (9999.0, {"status": "connected"})
        self.bridge._client_cookie_checked_at = 9999.0
        self.bridge._cookie_cache_dirty = False

        self.bridge.invalidate_cookie_cache()
        self.assertIsNone(self.bridge._cookie_mem_cache)
        self.assertIsNone(self.bridge._status_cache)
        self.assertTrue(self.bridge._cookie_cache_dirty)
        self.assertEqual(self.bridge._client_cookie_checked_at, 0.0)

        with patch.object(self.bridge, "init_client", side_effect=_fake_init):
            # Branch 1: not is_active with dirty cookie cache -> forces refresh_cookies=True
            self.bridge._client._running = False
            await self.bridge.ensure_healthy_client()
            self.assertEqual(init_calls[-1], {"force_refresh": True, "refresh_cookies": True})

            # Branch 2: force_recycle=True after invalidate_cookie_cache (even if cookie_age < 900s) -> refresh_cookies=True
            self.bridge.invalidate_cookie_cache()
            await self.bridge.ensure_healthy_client(force_recycle=True)
            self.assertEqual(init_calls[-1], {"force_refresh": True, "refresh_cookies": True})

            # Branch 3: idle-recycle when _sync_activity fails -> refresh_cookies=True
            async def _boom_sync():
                raise ConnectionResetError("idle socket dead")

            self.bridge._client._sync_activity = _boom_sync
            self.bridge._client_last_used_at -= client_mod.CLIENT_IDLE_RECYCLE_SEC + 30.0
            await self.bridge.ensure_healthy_client(force_recycle=False, probe_idle=True)
            self.assertEqual(init_calls[-1], {"force_refresh": True, "refresh_cookies": True})

    async def test_ephemeral_chat_and_generate_do_not_swallow_or_retry_auth_errors(self) -> None:
        auth_errors = [
            ("api_401", client_mod.APIError("Failed to generate contents. Status: 401")),
            ("api_403", client_mod.APIError("Batch execution failed with status code 403")),
            ("gemini_unauth", client_mod.GeminiError("Permission denied. Account status: UNAUTHENTICATED")),
        ]

        for label, exc_to_raise in auth_errors:
            with self.subTest(err=label):
                counts = {"chat_stream": 0, "chat_ns": 0, "gen_stream": 0, "gen_ns": 0}

                class _AuthFailSess:
                    def __init__(self, metadata=None, model=None):
                        self.metadata = list(metadata) if metadata else []
                        self.model = model

                    async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                        counts["chat_stream"] += 1
                        raise exc_to_raise
                        yield  # pragma: no cover

                    async def send_message(self, prompt: str, extended_thinking: bool = True):
                        counts["chat_ns"] += 1
                        raise exc_to_raise

                class _AuthFailClient(_FakeBridgeClient):
                    def start_chat(self, metadata=None, model=None):
                        return _AuthFailSess(metadata=metadata, model=model)

                    async def generate_content_stream(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
                        counts["gen_stream"] += 1
                        raise exc_to_raise
                        yield  # pragma: no cover

                    async def generate_content(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
                        counts["gen_ns"] += 1
                        raise exc_to_raise

                b = client_mod.GeminiWebBridge()
                sleep_mock = AsyncMock(return_value=None)
                with (
                    patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _AuthFailClient()),
                    patch.object(asyncio, "sleep", new=sleep_mock),
                ):
                    # 1. EphemeralChatHandle.send_message() with specific model must NOT fallback to auto or non-stream
                    ephem = await b.create_ephemeral_chat(model="gemini-neon")
                    with self.assertRaises(type(exc_to_raise)):
                        await ephem.send_message("hello")
                    self.assertEqual(counts["chat_stream"], 1)
                    self.assertEqual(counts["chat_ns"], 0)
                    self.assertFalse(b.is_model_degraded("gemini-neon"))

                    # 2. bridge.chat() with specific model must NOT fallback to auto or non-stream
                    with self.assertRaises(type(exc_to_raise)):
                        await b.chat("hello", session_id="s_auth", model="gemini-neon")
                    self.assertEqual(counts["chat_stream"], 2)
                    self.assertEqual(counts["chat_ns"], 0)
                    self.assertFalse(b.is_model_degraded("gemini-neon"))

                    # 3. bridge.generate() must NOT sleep/retry 3x and must invalidate cookie cache
                    b._cookie_mem_cache = (9999.0, [{"name": "__Secure-1PSID", "value": "p"}], "EDGE")
                    with self.assertRaises(type(exc_to_raise)):
                        await b.generate("hello gen", model="auto")
                    self.assertEqual(counts["gen_stream"], 1)
                    self.assertEqual(counts["gen_ns"], 0)
                    self.assertEqual(sleep_mock.await_count, 0)
                    self.assertIsNone(b._cookie_mem_cache)


class TestMcpServerDisconnectAndAuthTransparency(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root_tmp = Path(self._tmp.name).resolve()
        self.brain_dir = self.root_tmp / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.root_tmp / "panel_state.json"
        self.chats_file = self.root_tmp / "panel_chats.json"
        self.workspaces_file = self.root_tmp / "panel_workspaces.json"

        self.bridge = client_mod.GeminiWebBridge()
        mcp_server._MCP_EXEC_CACHE.clear()
        mcp_server._DIRECT_CHAT_JOBS.clear()
        self._patches = [
            patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir),
            patch.object(session_context, "BRAIN_DIR", self.brain_dir),
            patch.object(client_mod, "_PANEL_STATE_FILE", self.state_file),
            patch.object(client_mod, "_PANEL_CHATS_FILE", self.chats_file),
            patch.object(client_mod, "_PANEL_WORKSPACES_FILE", self.workspaces_file),
            patch.object(client_mod, "bridge", self.bridge),
            patch.object(mcp_server, "bridge", self.bridge),
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid", "ts", "cc", "EDGE")),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        mcp_server._MCP_EXEC_CACHE.clear()
        mcp_server._DIRECT_CHAT_JOBS.clear()
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    async def test_call_bridge_chat_auth_short_circuit_and_transient_cookie_invalidation(self) -> None:
        # 1. auth_required error MUST NOT retry or call ensure_healthy_client
        for exc in (
            client_mod.APIError("Status: 401"),
            client_mod.GeminiError("Permission denied. Account status: UNAUTHENTICATED"),
            client_mod.AuthError("expired"),
        ):
            with self.subTest(exc=repr(exc)):
                chat_mock = AsyncMock(side_effect=exc)
                ensure_mock = AsyncMock()
                retry_events: list[tuple[int, BaseException]] = []
                with (
                    patch.object(self.bridge, "chat", new=chat_mock),
                    patch.object(self.bridge, "ensure_healthy_client", new=ensure_mock),
                ):
                    with self.assertRaises(type(exc)):
                        await mcp_server._call_bridge_chat(
                            message="hi",
                            session_id="s_no_retry",
                            model="auto",
                            extended_thinking=True,
                            expected_generation=0,
                            on_retry=lambda n, e: retry_events.append((n, e)),
                        )
                self.assertEqual(chat_mock.await_count, 1)
                self.assertEqual(ensure_mock.await_count, 0)
                self.assertEqual(retry_events, [])

        # 2. Transient error calls invalidate_cookie_cache BEFORE strict-signature ensure_healthy_client(force_recycle=True)
        #    and passes exc to on_retry
        order: list[str] = []
        seen_retries: list[tuple[int, BaseException]] = []
        attempts = {"n": 0}
        dropped_exc = client_mod.GeminiError(
            "The connection to Gemini was lost while generating the response, and recovery timed out."
        )

        async def _flaky_chat(**kwargs):
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise dropped_exc
            return {
                "text": "Recovered cleanly",
                "thoughts": None,
                "citations": [],
                "images": [],
                "model": "auto",
            }

        def _spy_invalidate():
            order.append("invalidate")

        # Strict signature (no refresh_cookies kwarg!) wrapped in MagicMock like test_stream_resilience.py
        async def _strict_ensure(*, force_recycle: bool = False):
            order.append(f"ensure:{force_recycle}")
            return SimpleNamespace(_running=True)

        ensure_spy = MagicMock(side_effect=_strict_ensure)
        with (
            patch.object(self.bridge, "chat", side_effect=_flaky_chat),
            patch.object(self.bridge, "invalidate_cookie_cache", side_effect=_spy_invalidate),
            patch.object(self.bridge, "ensure_healthy_client", ensure_spy),
            patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0),
        ):
            res = await mcp_server._call_bridge_chat(
                message="retry me",
                session_id="s_trans",
                model="auto",
                extended_thinking=True,
                expected_generation=0,
                on_retry=lambda n, e: seen_retries.append((n, e)),
            )

        self.assertEqual(res["text"], "Recovered cleanly")
        self.assertEqual(attempts["n"], 2)
        self.assertEqual(order, ["invalidate", "ensure:True"])
        self.assertEqual(len(seen_retries), 1)
        self.assertEqual(seen_retries[0][0], 1)
        self.assertIs(seen_retries[0][1], dropped_exc)

    async def test_execute_direct_chat_core_live_retry_stage_and_structured_error_meta(self) -> None:
        watchdog_exc = client_mod.GeminiError(
            "The connection to Gemini was lost while generating the response, and recovery timed out."
        )
        stages: list[str] = []

        # 1. Watchdog timeout across all retries -> live retry stage mentions watchdog/reason AND final error_sc has rich meta
        with (
            patch.object(self.bridge, "chat", new=AsyncMock(side_effect=watchdog_exc)),
            patch.object(self.bridge, "ensure_healthy_client", new=AsyncMock(return_value=SimpleNamespace(_running=True))),
            patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0),
        ):
            res = await mcp_server._execute_direct_chat_core(
                message="Deep analysis",
                model="gemini-4",
                thinking_level="high",
                sync_transcript=False,
                progress_cb=lambda s: stages.append(s),
            )

        self.assertTrue(res.is_error)
        self.assertTrue(
            any("watchdog" in s.lower() or "300" in s or "stream" in s.lower() for s in stages),
            f"Expected live retry stage to mention disconnect reason, got: {stages}",
        )
        sc = res.structured_content
        self.assertFalse(sc["ok"])
        self.assertEqual(sc["error_code"], "stream_watchdog_timeout")
        self.assertTrue(sc["error_title"].strip())
        self.assertIn("watchdog", sc["error_reason"].lower())
        self.assertTrue(sc["error_hint"].strip())
        self.assertFalse(sc["auth_required"])
        self.assertEqual(sc["login_url"], "")
        self.assertTrue(sc["retryable"])

        # 2. Auth error in _execute_direct_chat_core -> no retry, auth_required=True, login_url set, can_resume=False
        auth_chat = AsyncMock(side_effect=client_mod.APIError("Failed to generate contents. Status: 401"))
        with patch.object(self.bridge, "chat", new=auth_chat):
            auth_res = await mcp_server._execute_direct_chat_core(
                message="Hello",
                model="gemini-4",
                thinking_level="high",
                sync_transcript=False,
            )
        self.assertEqual(auth_chat.await_count, 1)
        self.assertTrue(auth_res.is_error)
        asc = auth_res.structured_content
        self.assertEqual(asc["error_code"], "auth_required")
        self.assertTrue(asc["auth_required"])
        self.assertFalse(asc["retryable"])
        self.assertEqual(asc["login_url"], "https://gemini.google.com/app")
        self.assertTrue(asc["error_title"].strip())
        self.assertTrue(asc["error_reason"].strip())
        self.assertTrue(asc["error_hint"].strip())
        self.assertFalse(bool(asc.get("can_resume", False)))

    def test_build_error_meta_watchdog_timeout_and_cookie_redaction(self) -> None:
        wd_meta = mcp_server._build_error_meta(TimeoutError(), phase="direct_chat", elapsed_sec=300.0)
        self.assertEqual(wd_meta["error_code"], "stream_watchdog_timeout")
        self.assertIn("watchdog", wd_meta["error_reason"].lower())
        self.assertIn("300", wd_meta["error_reason"])
        self.assertIn("watchdog", wd_meta["error"].lower())
        self.assertIn("300", wd_meta["error"])
        self.assertIn("TimeoutError:", wd_meta["error"])

        secret_exc = RuntimeError(
            'Request failed: {"__Secure-1PSID": "JSON_SECRET_000"} {\'__Secure-1PSIDTS\': \'SECRET_123\'}'
        )
        red_meta = mcp_server._build_error_meta(secret_exc, phase="direct_chat")
        joined = " ".join(
            str(red_meta.get(k, ""))
            for k in ("error", "error_title", "error_reason", "error_hint")
        )
        self.assertNotIn("JSON_SECRET_000", joined)
        self.assertNotIn("SECRET_123", joined)

    async def test_gemini_web_ask_and_chat_surface_reasons_and_stop_on_auth(self) -> None:
        # 1a. gemini_web_ask (standalone, bridge.generate) stops on auth_required and returns reason + hint + login URL
        gen_mock = AsyncMock(side_effect=client_mod.APIError("Status: 403 Forbidden"))
        with (
            patch.object(self.bridge, "generate", new=gen_mock),
            patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0),
        ):
            ask_out = await mcp_server.gemini_web_ask(
                prompt="Auth check ask standalone",
                model="auto",
                include_session_context=False,
            )
        self.assertEqual(gen_mock.await_count, 1)
        self.assertIn("https://gemini.google.com/app", ask_out)
        self.assertIn("Lý do:", ask_out)
        self.assertIn("Hướng xử lý:", ask_out)

        # 1b. gemini_web_ask (with session context -> create_ephemeral_chat/_send_ephem) stops on auth_required without retrying
        cid = "cccccccc-3333-4333-8333-cccccccccccc"
        tp = self.brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
        tp.parent.mkdir(parents=True, exist_ok=True)
        tp.write_text(
            json.dumps({"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "<USER_REQUEST>Ask</USER_REQUEST>"}) + "\n",
            encoding="utf-8",
        )
        ask_send = AsyncMock(side_effect=client_mod.APIError("Status: 403 Forbidden"))
        fake_ephem = SimpleNamespace(send_message=ask_send)
        with (
            patch.object(self.bridge, "create_ephemeral_chat", new=AsyncMock(return_value=fake_ephem)),
            patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0),
        ):
            ask_ctx_out = await mcp_server.gemini_web_ask(
                prompt="Auth check ask ctx",
                model="auto",
                conversation_id=cid,
                include_session_context=True,
            )
        self.assertEqual(ask_send.await_count, 1)
        self.assertIn("https://gemini.google.com/app", ask_ctx_out)
        self.assertIn("Lý do:", ask_ctx_out)
        self.assertIn("Hướng xử lý:", ask_ctx_out)

        # 2. gemini_web_chat stops on auth_required and surfaces reason + hint + login URL
        chat_mock = AsyncMock(side_effect=client_mod.GeminiError("Permission denied. Account status: UNAUTHENTICATED"))
        with (
            patch.object(self.bridge, "chat", new=chat_mock),
            patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0),
        ):
            chat_out = await mcp_server.gemini_web_chat(
                message="Auth check chat",
                session_id="s_auth_mcp",
                model="auto",
                include_session_context=False,
            )
        self.assertEqual(chat_mock.await_count, 1)
        self.assertIn("https://gemini.google.com/app", chat_out)
        self.assertIn("Lý do:", chat_out)
        self.assertIn("Hướng xử lý:", chat_out)

        # 3. gemini_web_ask on stream watchdog timeout surfaces reason & hint
        watchdog_send = AsyncMock(
            side_effect=client_mod.GeminiError(
                "The connection to Gemini was lost while generating the response, and recovery timed out."
            )
        )
        fake_ephem_wd = SimpleNamespace(send_message=watchdog_send)
        with (
            patch.object(self.bridge, "create_ephemeral_chat", new=AsyncMock(return_value=fake_ephem_wd)),
            patch.object(self.bridge, "ensure_healthy_client", new=AsyncMock(return_value=SimpleNamespace(_running=True))),
            patch.object(mcp_server, "CHAT_NETWORK_RETRY_BACKOFF_SEC", 0.0),
        ):
            wd_out = await mcp_server.gemini_web_ask(
                prompt="Long reasoning",
                model="gemini-4",
                conversation_id=cid,
                include_session_context=True,
            )
        self.assertIn("Lý do:", wd_out)
        self.assertIn("Hướng xử lý:", wd_out)
        self.assertIn("watchdog", wd_out.lower())

    async def test_app_get_status_force_refresh_and_app_recycle_invalidate_cookie_cache(self) -> None:
        order: list[str] = []

        def _inv():
            order.append("invalidate")

        async def _status(*, force_refresh: bool = False, wait_timeout=None):
            order.append(f"get_status:{force_refresh}")
            return {
                "status": "connected",
                "auth_source": "EDGE",
                "usage_summary": {"tier_label": "PRO", "current_5h": {}, "weekly": {}},
                "quotas": {},
                "available_models": ["auto", "gemini-4"],
                "default_model": "gemini-4",
                "updated_at": "12:00:00",
            }

        async def _ensure(*, force_recycle: bool = False, probe_idle: bool = True):
            order.append(f"ensure:{force_recycle}:{probe_idle}")
            return SimpleNamespace(_running=True)

        with (
            patch.object(self.bridge, "invalidate_cookie_cache", side_effect=_inv),
            patch.object(self.bridge, "get_status", side_effect=_status),
            patch.object(self.bridge, "ensure_healthy_client", side_effect=_ensure),
            patch.object(mcp_server.host_sync, "build_sidebar", return_value={"projects": [], "conversations": []}),
            patch.object(mcp_server.host_sync, "detect_viewed_conversation_info", return_value={"cid": "", "source": "", "ann_view_ns": 0}),
        ):
            # force_refresh=False should NOT invalidate cookie cache
            await mcp_server.app_get_status(force_refresh=False, sync_transcript=False)
            self.assertEqual(order, ["get_status:False"])

            order.clear()
            # force_refresh=True MUST invalidate cookie cache before get_status(force_refresh=True)
            await mcp_server.app_get_status(force_refresh=True, sync_transcript=False)
            self.assertEqual(order, ["invalidate", "get_status:True"])

            order.clear()
            # app_recycle_connection MUST invalidate cookie cache before ensure_healthy_client
            res = await mcp_server.app_recycle_connection(force=True)
            self.assertFalse(res.is_error)
            self.assertEqual(order, ["invalidate", "ensure:True:True"])


def _run_app_js_scenario(scenario_js: str) -> dict:
    node_bin = shutil.which("node")
    if not node_bin:
        raise unittest.SkipTest("Node.js is required for UI tests")

    src = APP_JS_PATH.read_text(encoding="utf-8")
    body_start = src.index("const ICON_SPARK =")
    body_end = src.rindex("init();")
    app_body = src[body_start:body_end]

    harness = (
        """
const vm = require("vm");
const fs = require("fs");

function makeEl(id, extra = {}) {
  return {
    id,
    value: "",
    innerHTML: "",
    textContent: "",
    className: "",
    disabled: false,
    checked: false,
    style: {},
    dataset: {},
    selectionStart: 0,
    scrollTop: 0,
    scrollHeight: 100,
    clientHeight: 100,
    _listeners: {},
    setAttribute() {},
    focus() {},
    select() {},
    setSelectionRange() {},
    addEventListener(ev, fn) {
      if (!this._listeners[ev]) this._listeners[ev] = [];
      this._listeners[ev].push(fn);
    },
    removeEventListener(ev, fn) {
      if (!this._listeners[ev]) return;
      this._listeners[ev] = this._listeners[ev].filter((f) => f !== fn);
    },
    querySelectorAll() { return []; },
    ...extra,
  };
}

function makeHarness({ nullIds = [] } = {}) {
  const nullSet = new Set(nullIds);
  const toastLog = [];
  const elements = new Proxy({}, {
    get(target, prop) {
      const id = String(prop);
      if (nullSet.has(id)) return null;
      if (!target[id]) target[id] = makeEl(id);
      return target[id];
    },
  });
  Object.defineProperty(elements.toast, "className", {
    get() { return this._cls || ""; },
    set(v) {
      this._cls = v;
      if (String(v).includes("show")) {
        toastLog.push({ text: this.textContent, isError: String(v).includes("toast-error") });
      }
    },
  });

  const mockHost = {
    caps: { updateModelContext: true, message: true, openLinks: true },
    serverToolCalls: [],
    openLinkCalls: [],
    openLinkBehavior: "ok", // "ok" | "error_result" | "throw"
    callServerTool: async (req) => {
      mockHost.serverToolCalls.push(JSON.parse(JSON.stringify(req)));
      return { structuredContent: { ok: true } };
    },
    openLink: async (req) => {
      mockHost.openLinkCalls.push(JSON.parse(JSON.stringify(req)));
      if (mockHost.openLinkBehavior === "throw") {
        throw new Error("host blocked openLink");
      }
      if (mockHost.openLinkBehavior === "error_result") {
        return { isError: true };
      }
      return { isError: false };
    },
    updateModelContext: async () => {},
    sendMessage: async () => ({ isError: false }),
  };

  class App {
    getHostCapabilities() { return mockHost.caps; }
    getHostContext() { return {}; }
    callServerTool(req, opts) { return mockHost.callServerTool(req, opts); }
    openLink(req) { return mockHost.openLink(req); }
    updateModelContext(ctx) { return mockHost.updateModelContext(ctx); }
    sendMessage(msg) { return mockHost.sendMessage(msg); }
    setViewState() { return Promise.resolve(); }
  }
  class Marked {
    parse(s) { return String(s || ""); }
  }

  const sandbox = {
    console,
    Promise,
    Set,
    Map,
    Array,
    Object,
    String,
    Number,
    Boolean,
    JSON,
    Math,
    Date,
    RegExp,
    Error,
    TypeError,
    RangeError,
    parseInt,
    parseFloat,
    isNaN,
    isFinite,
    encodeURIComponent,
    decodeURIComponent,
    App,
    Marked,
    applyDocumentTheme: () => {},
    applyHostStyleVariables: () => {},
    requestAnimationFrame: (cb) => { if (typeof cb === "function") cb(); },
    setTimeout: (cb) => 1,
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    document: {
      hidden: false,
      getElementById: (id) => (nullSet.has(id) ? null : elements[id]),
      addEventListener: () => {},
      removeEventListener: () => {},
      createElement: () => makeEl("tmp"),
      body: { appendChild: () => {}, removeChild: () => {} },
    },
    window: {
      addEventListener: () => {},
      removeEventListener: () => {},
    },
    navigator: {},
    __mockHost: mockHost,
    __toastLog: toastLog,
    __elements: elements,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  return sandbox;
}

const appCode = fs.readFileSync(0, "utf8") + "\\nthis.__state = state;\\n";
(async () => {
"""
        + scenario_js
        + """
})().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
"""
    )

    proc = subprocess.run(
        [node_bin, "-e", harness],
        input=app_body,
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=False,
        timeout=20,
    )
    if proc.returncode != 0:
        raise AssertionError(f"Node UI harness failed:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}")
    return json.loads(proc.stdout)


class TestUiDisconnectAndAuthUx(unittest.TestCase):
    def test_error_banner_auth_and_non_auth_rendering_with_null_guards(self) -> None:
        scenario = """
const sb = makeHarness();
vm.runInContext(appCode, sb);

// 1. Auth error banner renders title, reason, hint, and 3 auth recovery buttons
sb.__state.status = "error";
sb.__state.error = "Phiên đăng nhập Google Gemini Web đã hết hạn hoặc chưa xác thực.";
sb.__state.errorMeta = {
  error_code: "auth_required",
  error_title: "Phiên đăng nhập Gemini Web đã hết hạn",
  error_reason: "Cookie phiên đã hết hạn trên trình duyệt.",
  error_hint: "Mở https://gemini.google.com/app để đăng nhập lại rồi bấm Kết nối lại.",
  auth_required: true,
  login_url: "https://gemini.google.com/app",
  retryable: false,
};
sb.renderBanners();
const authDisplay = sb.__elements.errorBanner.style.display;
const authHtml = sb.__elements.errorBanner.innerHTML;
const hasBtnLogin = Boolean(sb.__elements.btnLoginGeminiWeb?.onclick);
const hasBtnReconnectAfter = Boolean(sb.__elements.btnReconnectAfterLogin?.onclick);
const hasBtnCopyUrl = Boolean(sb.__elements.btnCopyLoginUrl?.onclick);

// 2. Non-auth error (300s watchdog) renders structured hint + #btnReconnectNow
sb.__state.error = "Đứt luồng stream sau ~300s (ngưỡng watchdog 300s).";
sb.__state.errorMeta = {
  error_code: "stream_watchdog_timeout",
  error_title: "Ngắt kết nối do quá ngưỡng watchdog 300s",
  error_reason: "Luồng phản hồi im lặng vượt ngưỡng 300s.",
  error_hint: "Chuyển sang model Tự động hoặc chia nhỏ yêu cầu.",
  auth_required: false,
  login_url: "",
  retryable: true,
};
sb.renderBanners();
const nonAuthDisplay = sb.__elements.errorBanner.style.display;
const nonAuthHtml = sb.__elements.errorBanner.innerHTML;
const hasBtnReconnectNow = Boolean(sb.__elements.btnReconnectNow?.onclick);

// 3. Clearing error hides #errorBanner
sb.__state.error = "";
sb.__state.errorMeta = null;
sb.renderBanners();
const clearedDisplay = sb.__elements.errorBanner.style.display;

// 4. Null-guard safety when optional button elements are missing (partial DOM mock)
const sbPartial = makeHarness({
  nullIds: ["btnLoginGeminiWeb", "btnReconnectAfterLogin", "btnCopyLoginUrl", "btnReconnectNow", "btnPopLoginGeminiWeb"],
});
vm.runInContext(appCode, sbPartial);
sbPartial.__state.status = "error";
sbPartial.__state.error = "Auth expired";
sbPartial.__state.errorMeta = { auth_required: true, login_url: "https://gemini.google.com/app" };
sbPartial.renderBanners();
sbPartial.renderSettingsPopover();

process.stdout.write(JSON.stringify({
  authDisplay,
  authHtml,
  hasBtnLogin,
  hasBtnReconnectAfter,
  hasBtnCopyUrl,
  nonAuthDisplay,
  nonAuthHtml,
  hasBtnReconnectNow,
  clearedDisplay,
}));
"""
        out = _run_app_js_scenario(scenario)
        self.assertEqual(out["authDisplay"], "flex")
        self.assertIn("btnLoginGeminiWeb", out["authHtml"])
        self.assertIn("btnReconnectAfterLogin", out["authHtml"])
        self.assertIn("btnCopyLoginUrl", out["authHtml"])
        self.assertIn("Phiên đăng nhập Gemini Web đã hết hạn", out["authHtml"])
        self.assertIn("https://gemini.google.com/app", out["authHtml"])
        self.assertTrue(out["hasBtnLogin"])
        self.assertTrue(out["hasBtnReconnectAfter"])
        self.assertTrue(out["hasBtnCopyUrl"])

        self.assertEqual(out["nonAuthDisplay"], "flex")
        self.assertIn("btnReconnectNow", out["nonAuthHtml"])
        self.assertIn("Ngắt kết nối do quá ngưỡng watchdog 300s", out["nonAuthHtml"])
        self.assertIn("Chuyển sang model Tự động", out["nonAuthHtml"])
        self.assertNotIn("btnLoginGeminiWeb", out["nonAuthHtml"])
        self.assertTrue(out["hasBtnReconnectNow"])

        self.assertEqual(out["clearedDisplay"], "none")

    def test_open_external_url_and_clipboard_fallbacks(self) -> None:
        scenario = """
const sb = makeHarness();
vm.runInContext(appCode, sb);
const loginUrl = "https://gemini.google.com/app";

// 1. openLinks supported & succeeds -> calls app.openLink({ url }) and skips clipboard
sb.__mockHost.caps.openLinks = true;
sb.__mockHost.openLinkBehavior = "ok";
await sb.openExternalUrl(loginUrl);
const calls1 = sb.__mockHost.openLinkCalls.length;
const lastUrl1 = sb.__mockHost.openLinkCalls[0]?.url || "";
const clip1 = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_copy_clipboard").length;

// 2. openLinks false -> skips openLink and falls back to clipboard
sb.__mockHost.caps.openLinks = false;
await sb.openExternalUrl(loginUrl);
const calls2 = sb.__mockHost.openLinkCalls.length;
const clip2 = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_copy_clipboard");

// 3. openLink throws -> falls back to clipboard
sb.__mockHost.caps.openLinks = true;
sb.__mockHost.openLinkBehavior = "throw";
await sb.openExternalUrl(loginUrl);
const clip3 = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_copy_clipboard");

// 4. openLink returns { isError: true } -> falls back to clipboard
sb.__mockHost.openLinkBehavior = "error_result";
await sb.openExternalUrl(loginUrl);
const clip4 = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_copy_clipboard");

process.stdout.write(JSON.stringify({
  calls1,
  lastUrl1,
  clip1,
  calls2,
  clip2Count: clip2.length,
  clip2Text: clip2[0]?.arguments?.text || "",
  clip3Count: clip3.length,
  clip4Count: clip4.length,
  clip4Text: clip4[clip4.length - 1]?.arguments?.text || "",
}));
"""
        out = _run_app_js_scenario(scenario)
        self.assertEqual(out["calls1"], 1)
        self.assertEqual(out["lastUrl1"], "https://gemini.google.com/app")
        self.assertEqual(out["clip1"], 0)
        self.assertEqual(out["calls2"], 1)
        self.assertEqual(out["clip2Count"], 1)
        self.assertEqual(out["clip2Text"], "https://gemini.google.com/app")
        self.assertEqual(out["clip3Count"], 2)
        self.assertEqual(out["clip4Count"], 3)
        self.assertEqual(out["clip4Text"], "https://gemini.google.com/app")

    def test_msg_error_bubble_and_apply_direct_chat_payload_recovery(self) -> None:
        scenario = """
const sb = makeHarness();
vm.runInContext(appCode, sb);

// 1. Render .msg-error for auth_required and stream_watchdog_timeout
sb.__state.messages = [
  { role: "user", text: "Câu hỏi 1", ts: 1000 },
  {
    role: "assistant",
    error: true,
    text: "Cookie đã hết hạn hoặc chưa xác thực.",
    error_code: "auth_required",
    error_title: "Phiên đăng nhập hết hạn",
    error_reason: "Cookie phiên đã hết hạn.",
    error_hint: "Mở Gemini Web đăng nhập lại rồi thử lại.",
    auth_required: true,
    login_url: "https://gemini.google.com/app",
  },
  { role: "user", text: "Câu hỏi 2", ts: 2000 },
  {
    role: "assistant",
    error: true,
    text: "Luồng stream bị ngắt sau ~300s (watchdog).",
    error_code: "stream_watchdog_timeout",
    error_title: "Đứt kết nối tại ngưỡng watchdog 300s",
    error_reason: "Model im lặng quá 300s.",
    error_hint: "Chuyển sang Tự động hoặc chia nhỏ prompt.",
    auth_required: false,
    login_url: "",
  },
];
sb.renderChatList();
const chatHtml = sb.__elements.chatList.innerHTML;

// 2. Successful applyDirectChatPayload clears state.error & state.errorMeta and restores connected status
sb.__state.status = "error";
sb.__state.error = "Old auth error";
sb.__state.errorMeta = { error_code: "auth_required", auth_required: true, login_url: "https://gemini.google.com/app" };
sb.applyDirectChatPayload({
  ok: true,
  reply: "Recovered answer",
  model: "auto",
  thinking_level: "high",
  elapsed_sec: 1.2,
});

process.stdout.write(JSON.stringify({
  chatHtml,
  statusAfter: sb.__state.status,
  errorAfter: sb.__state.error,
  errorMetaAfter: sb.__state.errorMeta,
}));
"""
        out = _run_app_js_scenario(scenario)
        html = out["chatHtml"]
        self.assertIn("msg-error", html)
        self.assertIn("error-meta-title", html)
        self.assertIn("error-hint-box", html)
        self.assertIn("Phiên đăng nhập hết hạn", html)
        self.assertIn("Mở Gemini Web đăng nhập lại rồi thử lại.", html)
        self.assertIn("data-open-login=", html)
        self.assertIn("data-reauth-retry=", html)
        self.assertIn("Đứt kết nối tại ngưỡng watchdog 300s", html)
        self.assertIn("Chuyển sang Tự động hoặc chia nhỏ prompt.", html)

        self.assertEqual(out["statusAfter"], "connected")
        self.assertEqual(out["errorAfter"], "")
        self.assertIsNone(out["errorMetaAfter"])

    def test_strict_csp_compliance_on_template_and_bundle(self) -> None:
        sources = [("template.html", TEMPLATE_HTML_PATH.read_text(encoding="utf-8"))]
        if PANEL_HTML_PATH.is_file():
            sources.append(("ui_panel.html", PANEL_HTML_PATH.read_text(encoding="utf-8")))
        app_js = APP_JS_PATH.read_text(encoding="utf-8")

        for name, html in sources:
            with self.subTest(file=name):
                csp_match = re.search(
                    r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"',
                    html,
                    re.IGNORECASE,
                )
                self.assertIsNotNone(csp_match)
                csp = csp_match.group(1)
                self.assertIn("default-src 'none'", csp)
                self.assertIn("connect-src 'none'", csp)
                self.assertIn("img-src data:", csp)
                self.assertEqual(re.findall(r"\bfetch\s*\(", html), [])
                self.assertEqual(re.findall(r"\bXMLHttpRequest\b", html), [])
                self.assertEqual(re.findall(r'<a\b[^>]*\bhref\s*=\s*["\']https?://', html, re.IGNORECASE), [])
                self.assertEqual(re.findall(r"<script\b[^>]*\bsrc\s*=", html, re.IGNORECASE), [])
                self.assertEqual(re.findall(r"<link\b[^>]*\bhref\s*=", html, re.IGNORECASE), [])

        self.assertEqual(re.findall(r"\bfetch\s*\(", app_js), [])
        self.assertEqual(re.findall(r"\bXMLHttpRequest\b", app_js), [])
        self.assertEqual(re.findall(r'<a\b[^>]*\bhref\s*=\s*["\']https?://', app_js, re.IGNORECASE), [])


if __name__ == "__main__":
    unittest.main()
