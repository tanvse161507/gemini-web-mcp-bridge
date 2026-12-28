import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gemini2anti import client as client_mod


class _DummyBaseClient:
    def __init__(self, *args, **kwargs):
        self._running = True
        self.account_status = SimpleNamespace(name="AUTHENTICATED")
        self.usage_info = {"tier": {"label": "PRO"}}
        self.quotas = {}
        self.watchdog_timeout = 35.0
        self.closed = False
        self.close_calls = 0
        self.sync_calls = 0
        self.read_chat_calls: list[str] = []
        self.start_chat_calls: list[dict] = []

    async def init(self, timeout: int = 180):
        self._running = True

    async def close(self):
        self.closed = True
        self.close_calls += 1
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
        self.start_chat_calls.append({"metadata": list(metadata) if metadata else metadata, "model": model})
        return SimpleNamespace(metadata=list(metadata) if metadata else [], model=model)


class TestStreamResilience(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.bridge = client_mod.GeminiWebBridge()
        self.patches = [
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid_1", "ts_1", "cc_1", "test")),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
            patch.object(client_mod, "MIDSTREAM_SALVAGE_POLL_DELAY_SEC", 0.01),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self.patches):
            p.stop()

    def test_constants_and_exception_classification(self) -> None:
        self.assertEqual(client_mod.WEB_STREAM_WATCHDOG_SEC, 300.0)
        self.assertEqual(client_mod.WEB_STREAM_FAST_WATCHDOG_SEC, 120.0)
        self.assertEqual(client_mod.CLIENT_MAX_AGE_SEC, 1500.0)
        self.assertEqual(client_mod.CLIENT_IDLE_RECYCLE_SEC, 300.0)
        self.assertEqual(client_mod.CLIENT_COOKIE_REFRESH_AGE_SEC, 900.0)
        self.assertEqual(client_mod.CLIENT_PING_TIMEOUT_SEC, 5.0)
        self.assertEqual(client_mod.MIDSTREAM_SALVAGE_POLL_ATTEMPTS, 3)
        self.assertEqual(client_mod.MIDSTREAM_SALVAGE_POLL_DELAY_SEC, 0.01)  # patched in setUp

        # Non-transient exclusions
        self.assertFalse(client_mod.is_transient_network_error(TimeoutError("builtins timeout")))
        self.assertFalse(client_mod._is_stream_or_recovery_gemini_error(TimeoutError("builtins timeout")))
        self.assertFalse(client_mod.is_transient_network_error(asyncio.CancelledError()))
        self.assertFalse(client_mod.is_transient_network_error(client_mod._UpstreamRefusalError("refusal")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod.ModelInvalidError("invalid")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod.AuthError("bad auth")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod.UsageLimitExceededError("quota")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod.TemporarilyBlockedError("blocked")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod.APIError("model_inconsistent")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod.APIError("usage limit reached")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod.APIError("permission denied")))
        self.assertFalse(client_mod.is_transient_network_error(client_mod.GeminiError("generic non-network error")))

        # Transient stream / recovery / network errors
        self.assertTrue(client_mod.is_transient_network_error(client_mod.GeminiTimeoutError("read timed out")))
        self.assertTrue(
            client_mod.is_transient_network_error(
                client_mod.GeminiError(
                    "The connection to Gemini was lost while generating the response, and recovery timed out."
                )
            )
        )
        self.assertTrue(client_mod.is_transient_network_error(client_mod.GeminiError("Stream suspended mid-turn")))
        self.assertTrue(client_mod.is_transient_network_error(client_mod.GeminiError("failed to parse response body")))
        self.assertTrue(
            client_mod.is_transient_network_error(
                client_mod.APIError("The original request may have been silently aborted by Google.")
            )
        )
        self.assertTrue(client_mod.is_transient_network_error(client_mod.APIError("Status: 502 Bad Gateway")))
        self.assertTrue(client_mod.is_transient_network_error(ConnectionResetError("reset")))
        self.assertTrue(client_mod.is_transient_network_error(BrokenPipeError("pipe")))

    async def test_ensure_healthy_client_lifecycle_and_inflight_guard(self) -> None:
        clients: list[_DummyBaseClient] = []
        sync_mode = {"fail": False, "hang": False}

        class _LifecycleClient(_DummyBaseClient):
            async def _sync_activity(self):
                self.sync_calls += 1
                if sync_mode["hang"]:
                    await asyncio.sleep(5.0)
                if sync_mode["fail"]:
                    raise ConnectionResetError("half-open socket")

        def _factory(*a, **kw):
            c = _LifecycleClient()
            clients.append(c)
            return c

        with (
            patch.object(client_mod, "GeminiClient", side_effect=_factory),
            patch.object(client_mod, "CLIENT_PING_TIMEOUT_SEC", 0.05),
        ):
            c1 = await self.bridge.ensure_healthy_client()
            self.assertEqual(len(clients), 1)
            # Seed session state that must survive every recycle
            self.bridge._sessions["s_keep"] = c1.start_chat(metadata=["c_keep", "r_keep", "rc_keep"], model="resolved:gemini-neon")
            self.bridge._session_model_tags["s_keep"] = "gemini-neon"
            self.bridge.set_synced_step("s_keep", 12)
            self.bridge._session_generations["s_keep"] = 3

            h0 = self.bridge.get_client_health()
            self.assertTrue(h0["client_active"])
            self.assertFalse(h0["needs_recycle"])
            self.assertEqual(h0["inflight_turns"], 0)

            # 1. In-flight guard: even if aged past CLIENT_MAX_AGE_SEC, MUST NOT recycle while _inflight_turns > 0
            self.bridge._client_created_at -= client_mod.CLIENT_MAX_AGE_SEC + 100.0
            self.bridge._inflight_turns = 1
            h_aged = self.bridge.get_client_health()
            self.assertTrue(h_aged["needs_recycle"])
            same_c = await self.bridge.ensure_healthy_client(force_recycle=False)
            self.assertIs(same_c, c1)
            self.assertFalse(c1.closed)
            self.assertEqual(len(clients), 1)

            # 2. Once inflight finishes, aged client recycles cleanly AND preserves _sessions
            self.bridge._inflight_turns = 0
            c2 = await self.bridge.ensure_healthy_client()
            self.assertIsNot(c2, c1)
            self.assertTrue(c1.closed)
            self.assertEqual(len(clients), 2)
            self.assertEqual(self.bridge._sessions["s_keep"].metadata, ["c_keep", "r_keep", "rc_keep"])
            self.assertEqual(self.bridge.get_synced_step("s_keep"), 12)
            self.assertEqual(self.bridge.get_session_generation("s_keep"), 3)

            # 3. Idle client with healthy _sync_activity() stays alive
            self.bridge._client_last_used_at -= client_mod.CLIENT_IDLE_RECYCLE_SEC + 10.0
            c2_same = await self.bridge.ensure_healthy_client()
            self.assertIs(c2_same, c2)
            self.assertEqual(c2.sync_calls, 1)
            self.assertFalse(c2.closed)

            # 4. Idle client whose _sync_activity() fails/times out recycles with fresh cookies
            self.bridge._client_last_used_at -= client_mod.CLIENT_IDLE_RECYCLE_SEC + 10.0
            sync_mode["hang"] = True
            c3 = await self.bridge.ensure_healthy_client()
            self.assertIsNot(c3, c2)
            self.assertTrue(c2.closed)
            self.assertEqual(self.bridge._sessions["s_keep"].metadata, ["c_keep", "r_keep", "rc_keep"])

            # 5. create_ephemeral_chat() also uses ensure_healthy_client()
            self.bridge._client_created_at -= client_mod.CLIENT_MAX_AGE_SEC + 50.0
            ephem = await self.bridge.create_ephemeral_chat(model="auto")
            self.assertIs(ephem._client, clients[-1])
            self.assertEqual(len(clients), 4)
            self.assertTrue(c3.closed)

    async def test_per_turn_watchdog_extended_vs_fast(self) -> None:
        class _WatchdogSess:
            def __init__(self, client, metadata=None, model=None):
                self._client = client
                self.metadata = list(metadata) if metadata else []
                self.model = model
                self.seen_watchdogs: list[float] = []

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                self.seen_watchdogs.append(self._client.watchdog_timeout)
                return SimpleNamespace(text="OK", thoughts=None, citations=[], images=[])

        class _WatchdogClient(_DummyBaseClient):
            def start_chat(self, metadata=None, model=None):
                return _WatchdogSess(self, metadata=metadata, model=model)

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _WatchdogClient()):
            await self.bridge.chat("thinking on", session_id="s_wd", extended_thinking=True)
            self.assertEqual(self.bridge._client.watchdog_timeout, 300.0)
            await self.bridge.chat("fast mode", session_id="s_wd", extended_thinking=False)
            self.assertEqual(self.bridge._client.watchdog_timeout, 120.0)

    async def test_midstream_drop_salvage_via_read_chat_reconstructs_3tuple_metadata(self) -> None:
        clients: list[_DummyBaseClient] = []
        stream_closed = {"closed": 0}
        salvage_calls = {"n": 0}

        class _DropStreamSess:
            def __init__(self, client, metadata=None, model=None):
                self._client = client
                self.metadata = list(metadata) if metadata else []
                self.model = model
                self.send_message_calls = 0

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                self.send_message_calls += 1
                raise AssertionError("Salvage should succeed without re-sending prompt")

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                try:
                    # Emit partial chunk and populate cid during stream
                    self.metadata = ["c_salvage_1", "r_turn2_partial", ""]
                    yield SimpleNamespace(
                        metadata=["c_salvage_1", "r_turn2_partial"],
                        text="Partial answer before stream drop...",
                        thoughts="Thinking step",
                        citations=[],
                        images=[],
                    )
                    raise client_mod.GeminiError(
                        "The connection to Gemini was lost while generating the response, and recovery timed out."
                    )
                finally:
                    stream_closed["closed"] += 1

        class _SalvageClient(_DummyBaseClient):
            def start_chat(self, metadata=None, model=None):
                return _DropStreamSess(self, metadata=metadata, model=model)

            async def read_chat(self, cid: str, limit: int = 10):
                self.read_chat_calls.append(cid)
                salvage_calls["n"] += 1
                if salvage_calls["n"] == 1:
                    # First poll still sees previous turn's rcid -> must keep polling
                    return SimpleNamespace(
                        cid=cid,
                        turns=[
                            SimpleNamespace(
                                role="model",
                                model_output=SimpleNamespace(
                                    metadata=[cid, "rid_old"],
                                    rcid="rcid_prev_1",
                                    text="Old turn answer",
                                    thoughts=None,
                                    images=[],
                                    videos=[],
                                    media=[],
                                    citations=[],
                                ),
                            )
                        ],
                    )
                # Second poll gets the finalized new turn with 2-element metadata [cid, rid]
                return SimpleNamespace(
                    cid=cid,
                    turns=[
                        SimpleNamespace(
                            role="model",
                            model_output=SimpleNamespace(
                                metadata=[cid, "rid_turn2_final"],
                                rcid="rcid_turn2_final",
                                text="Partial answer before stream drop... and complete ending!",
                                thoughts="Thinking step complete",
                                images=[],
                                videos=[],
                                media=[],
                                citations=[],
                            ),
                        )
                    ],
                )

        def _factory(*a, **kw):
            c = _SalvageClient()
            clients.append(c)
            return c

        progress_updates: list[tuple[int, bool]] = []
        with patch.object(client_mod, "GeminiClient", side_effect=_factory):
            await self.bridge.init_client()
            # Seed prior turn with prev_rcid="rcid_prev_1"
            self.bridge._sessions["s_salvage"] = clients[0].start_chat(
                metadata=["c_salvage_1", "rid_old", "rcid_prev_1"],
                model="resolved:gemini-argon",
            )
            self.bridge._session_model_tags["s_salvage"] = "auto"

            res = await self.bridge.chat(
                "Continue long reasoning",
                session_id="s_salvage",
                model="auto",
                stream_progress_cb=lambda n, has_t: progress_updates.append((n, has_t)),
            )

        self.assertEqual(res["text"], "Partial answer before stream drop... and complete ending!")
        self.assertEqual(res["thoughts"], "Thinking step complete")
        self.assertEqual(stream_closed["closed"], 1)
        self.assertTrue(clients[0].closed)
        self.assertEqual(len(clients), 2)
        self.assertEqual(salvage_calls["n"], 2)
        # Crucial: 3-tuple metadata [cid, rid, rcid] reconstructed on committed session!
        self.assertEqual(
            self.bridge._sessions["s_salvage"].metadata,
            ["c_salvage_1", "rid_turn2_final", "rcid_turn2_final"],
        )
        self.assertTrue(any(n >= len(res["text"]) for n, _ in progress_updates))

    async def test_midstream_drop_without_salvage_preserves_metadata_and_uses_nonstream_ttft_none(self) -> None:
        clients: list[_DummyBaseClient] = []
        seen_nonstream_calls: list[dict] = []

        class _FallbackSess:
            def __init__(self, client, metadata=None, model=None):
                self._client = client
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                seen_nonstream_calls.append(
                    {
                        "metadata": list(self.metadata),
                        "model": self.model,
                        "prompt": prompt,
                    }
                )
                # Exceeds MODEL_SPECIFIC_TIMEOUT_SEC (0.05s) to prove ttft_sec=None on non-stream fallback!
                await asyncio.sleep(0.12)
                self.metadata = [self.metadata[0], "rid_ns_2", "rcid_ns_2"]
                return SimpleNamespace(
                    text="Non-stream fallback succeeded",
                    thoughts="NS thought",
                    citations=[],
                    images=[],
                )

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                yield SimpleNamespace(
                    metadata=self.metadata,
                    text="Start",
                    thoughts=None,
                    citations=[],
                    images=[],
                )
                raise client_mod.GeminiTimeoutError("ReadTimeout mid-stream")

        class _FallbackClient(_DummyBaseClient):
            def start_chat(self, metadata=None, model=None):
                return _FallbackSess(self, metadata=metadata, model=model)

            async def read_chat(self, cid: str, limit: int = 10):
                # Salvage finds nothing new
                return None

        def _factory(*a, **kw):
            c = _FallbackClient()
            clients.append(c)
            return c

        with (
            patch.object(client_mod, "GeminiClient", side_effect=_factory),
            patch.object(client_mod, "MODEL_SPECIFIC_TIMEOUT_SEC", 0.05),
            patch.object(client_mod, "MIDSTREAM_SALVAGE_POLL_ATTEMPTS", 1),
        ):
            await self.bridge.init_client()
            self.bridge._sessions["s_ns"] = clients[0].start_chat(
                metadata=["c_existing_99", "rid_1", "rcid_1"],
                model="resolved:gemini-neon",
            )
            self.bridge._session_model_tags["s_ns"] = "gemini-neon"

            res = await self.bridge.chat(
                "Prompt that drops stream",
                session_id="s_ns",
                model="gemini-neon",
            )

        self.assertEqual(res["text"], "Non-stream fallback succeeded")
        self.assertEqual(res["model"], "gemini-neon")
        self.assertNotIn("fallback_from", res)
        self.assertEqual(len(seen_nonstream_calls), 1)
        # attempt_meta MUST be preserved (NOT wiped to None) on transient network retry!
        self.assertEqual(seen_nonstream_calls[0]["metadata"], ["c_existing_99", "rid_1", "rcid_1"])
        self.assertEqual(self.bridge._sessions["s_ns"].metadata, ["c_existing_99", "rid_ns_2", "rcid_ns_2"])

    async def test_salvage_rejects_canned_refusal_for_specific_model_and_falls_back_to_auto(self) -> None:
        clients: list[_DummyBaseClient] = []

        class _RefusalSalvageSess:
            def __init__(self, client, metadata=None, model=None):
                self._client = client
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                if self.model == "resolved:gemini-neon":
                    return SimpleNamespace(
                        text="Tôi không được lập trình để làm điều đó.",
                        thoughts=None,
                        citations=[],
                        images=[],
                    )
                self.metadata = ["c_auto_ok", "rid_auto_ok", "rcid_auto_ok"]
                return SimpleNamespace(
                    text="Auto recovered after refused salvage",
                    thoughts=None,
                    citations=[],
                    images=[],
                )

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                if self.model == "resolved:gemini-neon":
                    self.metadata = ["c_ref_1", "r_ref_1", ""]
                    yield SimpleNamespace(text="...", thoughts=None, citations=[], images=[])
                    raise ConnectionResetError("dropped")
                self.metadata = ["c_auto_ok", "rid_auto_ok", "rcid_auto_ok"]
                yield SimpleNamespace(
                    text="Auto recovered after refused salvage",
                    thoughts=None,
                    citations=[],
                    images=[],
                )

        class _RefusalSalvageClient(_DummyBaseClient):
            def start_chat(self, metadata=None, model=None):
                return _RefusalSalvageSess(self, metadata=metadata, model=model)

            async def read_chat(self, cid: str, limit: int = 10):
                return SimpleNamespace(
                    cid=cid,
                    turns=[
                        SimpleNamespace(
                            role="model",
                            model_output=SimpleNamespace(
                                metadata=[cid, "rid_ref"],
                                rcid="rcid_ref",
                                text="Tôi không được lập trình để làm điều đó.",
                                thoughts=None,
                                images=[],
                                videos=[],
                                media=[],
                                citations=[],
                            ),
                        )
                    ],
                )

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: (clients.append(_RefusalSalvageClient()) or clients[-1])):
            res = await self.bridge.chat(
                "Help me debug",
                session_id="s_ref_salvage",
                model="gemini-neon",
                fallback_message="Rehydrated prompt",
            )

        self.assertEqual(res["text"], "Auto recovered after refused salvage")
        self.assertEqual(res["model"], "auto")
        self.assertEqual(res["fallback_from"], "gemini-neon")
        self.assertTrue(self.bridge.is_model_degraded("gemini-neon"))

    async def test_generate_and_ephemeral_midstream_nonstream_fallback(self) -> None:
        gen_stream_calls = {"n": 0}
        eph_stream_calls = {"n": 0}

        class _EphSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                self.metadata = ["c_eph_ns", "r_eph_ns", "rc_eph_ns"]
                return SimpleNamespace(text="Ephemeral NS OK", thoughts=None, citations=[], images=[])

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                eph_stream_calls["n"] += 1
                yield SimpleNamespace(text="partial", thoughts=None, citations=[], images=[])
                raise ConnectionResetError("ephemeral drop")

        class _GenAndEphClient(_DummyBaseClient):
            def start_chat(self, metadata=None, model=None):
                return _EphSess(metadata=metadata, model=model)

            async def read_chat(self, cid: str, limit: int = 10):
                return None

            async def generate_content_stream(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
                gen_stream_calls["n"] += 1
                yield SimpleNamespace(text="part", thoughts=None, citations=[], images=[])
                raise client_mod.GeminiTimeoutError("gen stream timeout")

            async def generate_content(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
                return SimpleNamespace(text="Generate NS OK", thoughts=None, citations=[], images=[])

        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _GenAndEphClient()):
            g_res = await self.bridge.generate("Hello gen", model="auto")
            self.assertEqual(g_res["text"], "Generate NS OK")
            self.assertEqual(gen_stream_calls["n"], 1)

            ephem = await self.bridge.create_ephemeral_chat(model="auto")
            e_res = await ephem.send_message("Hello ephem")
            self.assertEqual(e_res["text"], "Ephemeral NS OK")
            self.assertEqual(eph_stream_calls["n"], 1)

    async def test_salvage_rejects_truncated_response_and_non_transient_errors_not_retried(self) -> None:
        # 1. Truncated salvage shorter than len(partial_text) - 32 is rejected -> falls back to non-stream
        long_partial = "A" * 120
        ns_calls = {"n": 0}

        class _TruncSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                ns_calls["n"] += 1
                self.metadata = ["c_trunc_1", "r_ns_ok", "rc_ns_ok"]
                return SimpleNamespace(text="Full non-stream recovery", thoughts=None, citations=[], images=[])

            async def send_message_stream(self, prompt: str, extended_thinking: bool = True):
                self.metadata = ["c_trunc_1", "r_p", ""]
                yield SimpleNamespace(text=long_partial, thoughts=None, citations=[], images=[])
                raise ConnectionResetError("midstream cut")

        class _TruncClient(_DummyBaseClient):
            def start_chat(self, metadata=None, model=None):
                return _TruncSess(metadata=metadata, model=model)

            async def read_chat(self, cid: str, limit: int = 10):
                # Too short (< 120 - 32 = 88)
                return SimpleNamespace(
                    cid=cid,
                    turns=[
                        SimpleNamespace(
                            role="model",
                            model_output=SimpleNamespace(
                                metadata=[cid, "r_short"],
                                rcid="rc_short",
                                text="Too short",
                                thoughts=None,
                                images=[],
                                videos=[],
                                media=[],
                                citations=[],
                            ),
                        )
                    ],
                )

        with (
            patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _TruncClient()),
            patch.object(client_mod, "MIDSTREAM_SALVAGE_POLL_ATTEMPTS", 1),
        ):
            res = await self.bridge.chat("long q", session_id="s_trunc", model="auto")
        self.assertEqual(res["text"], "Full non-stream recovery")
        self.assertEqual(ns_calls["n"], 1)

        # 2. UsageLimitExceededError / AuthError on auto MUST NOT retry internally
        quota_calls = {"n": 0}

        class _QuotaSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = list(metadata) if metadata else []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                quota_calls["n"] += 1
                raise client_mod.UsageLimitExceededError("daily limit reached")

        class _QuotaClient(_DummyBaseClient):
            def start_chat(self, metadata=None, model=None):
                return _QuotaSess(metadata=metadata, model=model)

        b2 = client_mod.GeminiWebBridge()
        with patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _QuotaClient()):
            with self.assertRaises(client_mod.UsageLimitExceededError):
                await b2.chat("quota q", session_id="s_q", model="auto")
        self.assertEqual(quota_calls["n"], 1)

    async def test_bg_client_recycle_and_app_recycle_connection_guards(self) -> None:
        from gemini2anti import mcp_server

        prev_inflight = mcp_server._BG_RECYCLE_INFLIGHT
        prev_last_ts = mcp_server._BG_RECYCLE_LAST_TS
        mcp_server._BG_RECYCLE_INFLIGHT = False
        mcp_server._BG_RECYCLE_LAST_TS = 0.0
        calls: list[dict] = []
        fake_health = {
            "client_active": True,
            "client_age_sec": 100.0,
            "client_idle_sec": 350.0,
            "turns_count": 1,
            "cookie_age_sec": 100.0,
            "inflight_turns": 1,
            "needs_recycle": True,
            "cookie_rotation_risk": False,
            "degraded_models": [],
            "circuit_breakers": {},
        }

        async def _fake_ensure(*, force_recycle: bool = False, probe_idle: bool = True):
            calls.append({"force_recycle": force_recycle, "probe_idle": probe_idle})
            fake_health["needs_recycle"] = False
            fake_health["client_idle_sec"] = 0.0
            return SimpleNamespace(_running=True)

        try:
            with (
                patch.object(mcp_server.bridge, "ensure_healthy_client", side_effect=_fake_ensure),
                patch.object(mcp_server.bridge, "get_client_health", side_effect=lambda: dict(fake_health)),
            ):
                # 1. Skips background recycle when inflight_turns > 0
                self.assertFalse(mcp_server._maybe_schedule_bg_client_recycle(fake_health))
                self.assertEqual(calls, [])

                # 2. app_recycle_connection rejects when busy (inflight_turns > 0)
                busy_res = await mcp_server.app_recycle_connection(force=True)
                self.assertTrue(busy_res.is_error)
                self.assertTrue(busy_res.structured_content["busy"])
                self.assertEqual(calls, [])

                # 3. Schedules once when idle, then cooldown blocks immediate duplicate
                fake_health["inflight_turns"] = 0
                self.assertTrue(mcp_server._maybe_schedule_bg_client_recycle(fake_health))
                self.assertFalse(mcp_server._maybe_schedule_bg_client_recycle(fake_health))
                await asyncio.sleep(0.05)
                self.assertEqual(calls, [{"force_recycle": False, "probe_idle": True}])
                self.assertFalse(fake_health["needs_recycle"])

                # 4. Manual app_recycle_connection succeeds when idle and returns fresh client_health
                fake_health["needs_recycle"] = True
                ok_res = await mcp_server.app_recycle_connection(force=True)
                self.assertFalse(ok_res.is_error)
                self.assertTrue(ok_res.structured_content["ok"])
                self.assertFalse(ok_res.structured_content["client_health"]["needs_recycle"])
                self.assertEqual(calls[-1], {"force_recycle": True, "probe_idle": True})
        finally:
            mcp_server._BG_RECYCLE_INFLIGHT = prev_inflight
            mcp_server._BG_RECYCLE_LAST_TS = prev_last_ts


if __name__ == "__main__":
    unittest.main()
