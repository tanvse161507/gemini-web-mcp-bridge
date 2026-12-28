import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gemini2anti import client as client_mod
from gemini2anti import delegation_policy as dp
from gemini2anti import mcp_server, routing_advisor as ra, session_context, transcript_reader
from gemini2anti.openai_server import OpenAIBridgeServer


def _write_jsonl(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for obj in entries:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class TestChallengerRegressions(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root_tmp = Path(self._tmp.name).resolve()
        self.brain_dir = self.root_tmp / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self._p1 = patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir)
        self._p2 = patch.object(session_context, "BRAIN_DIR", self.brain_dir)
        self._p1.start()
        self._p2.start()
        self.cid = "aaaaaaaa-1111-4111-8111-aaaaaaaaaaaa"
        _write_jsonl(
            self.brain_dir / self.cid / ".system_generated" / "logs" / "transcript.jsonl",
            [
                {
                    "step_index": 0,
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "content": "<USER_REQUEST>Challenger probe</USER_REQUEST>",
                }
            ],
        )

    def tearDown(self) -> None:
        self._p2.stop()
        self._p1.stop()
        self._tmp.cleanup()

    @unittest.skipUnless(shutil.which("git"), "git CLI not installed")
    def test_git_diff_blocks_denylisted_files_with_spaces_and_mnemonic_prefix(self) -> None:
        repo = self.root_tmp / "git_space_repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@e.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True, capture_output=True)

        (repo / "dir with space").mkdir()
        (repo / "dir with space" / ".env").write_text("SECRET=v1\n", encoding="utf-8")
        (repo / "my secret.key").write_text("KEY_V1\n", encoding="utf-8")
        (repo / "plain.key").write_text("PLAIN_V1\n", encoding="utf-8")
        (repo / "ok.py").write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(repo), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)

        (repo / "dir with space" / ".env").write_text("SECRET=LEAKED_SPACE_ENV\n", encoding="utf-8")
        (repo / "my secret.key").write_text("KEY_V2_LEAKED_SPACE\n", encoding="utf-8")
        (repo / "plain.key").write_text("PLAIN_V2_LEAKED_MNEMONIC\n", encoding="utf-8")
        (repo / "ok.py").write_text("x = 2\n", encoding="utf-8")

        reader = session_context.SafeSessionReader(self.cid, workspace_roots=[str(repo)])
        df = reader.git_diff()
        self.assertTrue(df["ok"], df)
        self.assertNotIn("LEAKED_SPACE_ENV", df["content"])
        self.assertNotIn("KEY_V2_LEAKED_SPACE", df["content"])

        subprocess.run(["git", "-C", str(repo), "config", "diff.mnemonicPrefix", "true"], check=True, capture_output=True)
        df_m = reader.git_diff()
        self.assertTrue(df_m["ok"], df_m)
        self.assertNotIn("PLAIN_V2_LEAKED_MNEMONIC", df_m["content"])

    @unittest.skipUnless(shutil.which("git"), "git CLI not installed")
    def test_git_roots_rejects_symlinked_dot_git_escaping_workspace(self) -> None:
        outside_repo = self.root_tmp / "outside_repo"
        outside_repo.mkdir()
        subprocess.run(["git", "-C", str(outside_repo), "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(outside_repo), "config", "user.email", "t@e.com"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(outside_repo), "config", "user.name", "T"], check=True, capture_output=True)
        (outside_repo / "outside_secret.py").write_text("S = 'OUTSIDE_SECRET'\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(outside_repo), "add", "."], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(outside_repo), "commit", "-m", "init"], check=True, capture_output=True)
        (outside_repo / "outside_secret.py").write_text("S = 'OUTSIDE_MODIFIED'\n", encoding="utf-8")

        ws = self.root_tmp / "ws_sym_git"
        ws.mkdir()
        link_created = False
        try:
            os.symlink(outside_repo / ".git", ws / ".git", target_is_directory=True)
            link_created = True
        except OSError:
            if os.name == "nt":
                p = subprocess.run(
                    ["cmd", "/c", "mklink", "/J", str(ws / ".git"), str(outside_repo / ".git")],
                    capture_output=True,
                    text=True,
                )
                link_created = p.returncode == 0
        if not link_created:
            self.skipTest("Unable to create symlink/junction for .git")

        reader = session_context.SafeSessionReader(self.cid, workspace_roots=[str(ws)])
        df = reader.git_diff()
        self.assertFalse(df["ok"], f"Symlinked .git escaping workspace should be rejected: {df}")

    def test_workspace_root_named_with_denylist_substring_still_readable(self) -> None:
        ws = self.root_tmp / "my_cookies_project"
        ws.mkdir()
        (ws / "main.py").write_text("print('ok')\n", encoding="utf-8")

        reader = session_context.SafeSessionReader(self.cid, workspace_roots=[str(ws)])
        res = reader.read_file("main.py")
        self.assertTrue(res["ok"], f"Valid file in workspace 'my_cookies_project' should be readable: {res}")

    def test_read_file_rejects_binary_file_with_null_byte_past_8kb(self) -> None:
        ws = self.root_tmp / "bin_ws"
        ws.mkdir()
        (ws / "late_bin.dat").write_bytes(b"A" * 10_000 + b"\x00\x01\x02\x03")

        reader = session_context.SafeSessionReader(self.cid, workspace_roots=[str(ws)])
        res = reader.read_file("late_bin.dat")
        self.assertFalse(res["ok"], "Binary file with null byte past 8192 bytes must be rejected")

    def test_app_direct_chat_reset_between_tool_rounds_leaves_no_orphan_session(self) -> None:
        ws = self.root_tmp / "race_ws"
        ws.mkdir()
        (ws / "f.txt").write_text("hello\n", encoding="utf-8")

        state_file = self.root_tmp / "panel_state.json"
        chats_file = self.root_tmp / "panel_chats.json"
        ws_file = self.root_tmp / "panel_workspaces.json"
        bridge = client_mod.GeminiWebBridge()

        class _FakeSess:
            def __init__(self, cl, metadata=None, model=None):
                self._cl = cl
                self.metadata = list(metadata) if metadata else ["m1", "m2"]
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                return await self._cl.on_send()

        class _FakeClient:
            def __init__(self, *a, **kw):
                self._running = True
                self.account_status = SimpleNamespace(name="AUTHENTICATED")
                self.usage_info = {"tier": {"label": "PRO"}}
                self.quotas = {}
                self.n = 0

            async def init(self, timeout=180):
                self._running = True

            async def close(self):
                self._running = False

            def list_models(self):
                return []

            def resolve_model(self, name):
                return f"res:{name}"

            def start_chat(self, metadata=None, model=None):
                return _FakeSess(self, metadata=metadata, model=model)

            async def on_send(self):
                self.n += 1
                if self.n == 1:
                    return SimpleNamespace(
                        text='[[SESSION_TOOL: {"op": "read_file", "path": "f.txt"}]]',
                        thoughts=None,
                        citations=[],
                        images=[],
                    )
                return SimpleNamespace(text="Round 1 orphaned", thoughts=None, citations=[], images=[])

        async def _run() -> None:
            with (
                patch.object(client_mod, "_PANEL_STATE_FILE", state_file),
                patch.object(client_mod, "_PANEL_CHATS_FILE", chats_file),
                patch.object(client_mod, "_PANEL_WORKSPACES_FILE", ws_file),
                patch.object(client_mod, "bridge", bridge),
                patch.object(mcp_server, "bridge", bridge),
                patch.object(client_mod, "get_gemini_credentials", return_value=("p", "t", "c", "test")),
                patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
                patch.object(client_mod, "GeminiClient", side_effect=_FakeClient),
            ):
                await mcp_server.app_bind_workspace(self.cid, str(ws))
                orig_chat = bridge.chat
                chat_calls = {"n": 0}

                async def wrapped_chat(*a, **kw):
                    chat_calls["n"] += 1
                    if chat_calls["n"] == 2:
                        await mcp_server.app_reset_chat(conversation_id=self.cid, sync_transcript=True)
                    return await orig_chat(*a, **kw)

                with patch.object(bridge, "chat", side_effect=wrapped_chat):
                    res = await mcp_server.app_direct_chat("Go", conversation_id=self.cid)

                self.assertTrue(res.is_error)
                self.assertTrue(res.structured_content.get("aborted_by_reset"))
                self.assertFalse(
                    bridge.has_session(f"panel_{self.cid}"),
                    "Orphaned round-1 ChatSession remained in bridge._sessions after reset",
                )

        asyncio.run(_run())


class TestChallengerResilienceRegressions(unittest.IsolatedAsyncioTestCase):
    async def test_concurrent_ensure_healthy_client_idle_probe_failure_never_closes_inflight_fresh_client(self) -> None:
        bridge = client_mod.GeminiWebBridge()
        clients = []

        class _IdleProbeClient:
            def __init__(self, idx: int):
                self.idx = idx
                self._running = True
                self.account_status = SimpleNamespace(name="AUTHENTICATED")
                self.usage_info = {"tier": {"label": "PRO"}}
                self.quotas = {}
                self.watchdog_timeout = 300.0
                self.closed = False

            async def init(self, timeout: int = 180):
                await asyncio.sleep(0.02)
                self._running = True

            async def close(self):
                self.closed = True
                self._running = False

            async def _sync_activity(self):
                await asyncio.sleep(0.03)
                raise ConnectionResetError("idle socket dead")

            def list_models(self):
                return []

            def resolve_model(self, name: str):
                return name

            def start_chat(self, metadata=None, model=None):
                return SimpleNamespace(metadata=list(metadata) if metadata else [], model=model)

        with (
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid", "ts", "cc", "test")),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
            patch.object(
                client_mod,
                "GeminiClient",
                side_effect=lambda *a, **kw: (clients.append(_IdleProbeClient(len(clients) + 1)) or clients[-1]),
            ),
        ):
            await bridge.ensure_healthy_client()
            bridge._client_last_used_at -= client_mod.CLIENT_IDLE_RECYCLE_SEC + 10.0

            async def caller_a():
                cl = await bridge.ensure_healthy_client()
                bridge._inflight_turns += 1
                try:
                    await asyncio.sleep(0.08)
                    return cl
                finally:
                    bridge._inflight_turns = max(0, bridge._inflight_turns - 1)

            async def caller_b():
                return await bridge.ensure_healthy_client()

            ca, cb = await asyncio.gather(caller_a(), caller_b())

        self.assertFalse(ca.closed, "Fresh client returned to in-flight caller_a was forcibly closed by concurrent caller_b")
        self.assertIs(ca, cb)

    async def test_build_panel_payload_error_fallback_includes_active_job(self) -> None:
        mcp_server._DIRECT_CHAT_JOBS.clear()
        bridge = client_mod.GeminiWebBridge()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with (
                patch.object(client_mod, "_PANEL_STATE_FILE", root / "panel_state.json"),
                patch.object(client_mod, "_PANEL_CHATS_FILE", root / "panel_chats.json"),
                patch.object(client_mod, "_PANEL_WORKSPACES_FILE", root / "panel_workspaces.json"),
                patch.object(client_mod, "bridge", bridge),
                patch.object(mcp_server, "bridge", bridge),
                patch.object(bridge, "get_status", side_effect=RuntimeError("Cookie check failed")),
            ):
                async def _never():
                    await asyncio.sleep(10)

                task = asyncio.create_task(_never())
                mcp_server._DIRECT_CHAT_JOBS["job_alive_1"] = {
                    "job_id": "job_alive_1",
                    "status": "running",
                    "stage": "Thinking...",
                    "conv_key": "standalone",
                    "started_at": 100.0,
                    "live": {
                        "phase": "thinking",
                        "partial_text": "",
                        "partial_thoughts": "",
                        "thinking_sec": 3,
                        "inspected_items": [],
                        "synced_turns": 0,
                    },
                    "task": task,
                }
                try:
                    res = await mcp_server.app_get_status(
                        force_refresh=False,
                        conversation_id="",
                        sync_transcript=False,
                    )
                    sc = res.structured_content
                    self.assertIsNotNone(sc.get("active_job"), "Error fallback payload must still expose active_job")
                    self.assertEqual(sc["active_job"]["job_id"], "job_alive_1")
                finally:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    mcp_server._DIRECT_CHAT_JOBS.clear()

    def test_poll_direct_chat_job_handles_null_payload_and_error_get_status_recovery(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not installed")

        app_js = (Path(__file__).resolve().parent.parent / "ui_src" / "app.js").read_text(encoding="utf-8")
        body_start = app_js.index("const ICON_SPARK =")
        body_end = app_js.rindex("init();")
        app_body = app_js[body_start:body_end]

        scenario = """
const vm = require("vm");
const fs = require("fs");
let handler = async () => ({ structuredContent: { ok: true } });
class App {
  getHostCapabilities() { return { updateModelContext: true, message: true }; }
  getHostContext() { return {}; }
  callServerTool(req) { return handler(req); }
  updateModelContext() { return Promise.resolve(); }
  sendMessage() { return Promise.resolve({ isError: false }); }
  setViewState() { return Promise.resolve(); }
}
class Marked { parse(s) { return String(s||""); } }
const els = {
  toast: { className: "", textContent: "" },
  hostModeBar: { style: {}, className: "", innerHTML: "" },
  routingAdvisorModal: { className: "", innerHTML: "" },
  compactGuardModal: { className: "", innerHTML: "" },
  promptInput: { value: "", style: {}, focus() {}, setSelectionRange() {} },
  chatList: { innerHTML: "", scrollTop: 0, scrollHeight: 100, clientHeight: 100, querySelectorAll() { return []; } },
  busyStatusText: { textContent: "" },
};
const sandbox = {
  console, Promise, Set, Map, Array, Object, String, Number, Boolean, JSON, Math, Date, RegExp,
  Error, TypeError, RangeError, parseInt, parseFloat, isNaN, isFinite, encodeURIComponent, decodeURIComponent,
  App, Marked, applyDocumentTheme: () => {}, applyHostStyleVariables: () => {},
  requestAnimationFrame: (cb) => cb && cb(),
  setTimeout: (cb, ms, ...a) => setTimeout(cb, 0, ...a),
  clearTimeout, setInterval, clearInterval,
  document: { hidden: false, getElementById: (id) => els[id] || null, addEventListener: () => {}, removeEventListener: () => {}, createElement: () => ({}), body: {} },
  window: { addEventListener: () => {}, removeEventListener: () => {} },
  navigator: {},
  __setHandler: (fn) => { handler = fn; },
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
const appCode = fs.readFileSync(0, "utf8") + "\\nthis.__state = state; this.__sendDirectChat = sendDirectChat;\\n";
vm.runInContext(appCode, sandbox);

(async () => {
  // Case 1: malformed/null app_poll_direct_chat response must surface an assistant error bubble
  sandbox.__state.syncTranscript = false;
  sandbox.__state.busyChat = false;
  sandbox.__state.messages = [];
  sandbox.__setHandler(async (req) => {
    if (req.name === "app_start_direct_chat") return { structuredContent: { ok: true, job_id: "j_null", status: "running" } };
    if (req.name === "app_poll_direct_chat") return { content: [{ type: "text", text: "invalid non-json" }] };
    return { structuredContent: { ok: true } };
  });
  await sandbox.__sendDirectChat({ text: "Hello?", attachments: [], skipAdvisorGate: true, skipCompactGate: true });
  const msgs1 = JSON.parse(JSON.stringify(sandbox.__state.messages));

  // Case 2: app_get_status returns status="error" without active_job -> must fall back to app_select_conversation
  sandbox.__state.messages = [];
  sandbox.__setHandler(async (req) => {
    if (req.name === "app_start_direct_chat") return { structuredContent: { ok: true, job_id: "j_rec", status: "running" } };
    if (req.name === "app_poll_direct_chat") {
      if (req.arguments.job_id === "j_rec") return { structuredContent: { ok: false, status: "not_found" } };
      return { structuredContent: { ok: true, status: "done", reply: "Recovered via select!", chat_history: [{ role: "user", text: "Hi" }, { role: "assistant", text: "Recovered via select!" }] } };
    }
    if (req.name === "app_get_status") {
      return { structuredContent: { status: "error", error: "bridge offline", chat_history: [] } };
    }
    if (req.name === "app_select_conversation") {
      return { structuredContent: { ok: true, active_job: { job_id: "j_rec2", status: "running", phase: "thinking", stage: "Resumed" }, chat_history: [] } };
    }
    return { structuredContent: { ok: true } };
  });
  await sandbox.__sendDirectChat({ text: "Hi", attachments: [], skipAdvisorGate: true, skipCompactGate: true });
  const msgs2 = JSON.parse(JSON.stringify(sandbox.__state.messages));

  process.stdout.write(JSON.stringify({ msgs1, msgs2 }));
})();
"""
        proc = subprocess.run(
            [node_bin, "-e", scenario],
            input=app_body,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=True,
        )
        out = json.loads(proc.stdout)
        self.assertEqual(len(out["msgs1"]), 2, f"Expected assistant error bubble on null pollPayload, got {out['msgs1']}")
        self.assertTrue(out["msgs1"][1].get("error"))
        self.assertEqual(out["msgs2"][-1].get("text"), "Recovered via select!")
        self.assertFalse(out["msgs2"][-1].get("error"))

    def test_routing_advisor_and_pill_parity_on_two_decimal_usage_pct_and_astral_unicode(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("Node.js not installed")

        app_js = (Path(__file__).resolve().parent.parent / "ui_src" / "app.js").read_text(encoding="utf-8")
        body_start = app_js.index("const ICON_SPARK =")
        body_end = app_js.rindex("init();")
        app_body = app_js[body_start:body_end]

        cases = [
            {
                "name": "usage_pct_two_decimals",
                "kwargs": {
                    "action": "direct_chat",
                    "selected_model": "auto",
                    "thinking_level": "high",
                    "prompt_text": "hi",
                    "context_health": {
                        "usage_pct": 76.34,
                        "estimated_tokens": 305360,
                        "ceiling_tokens": 400000,
                        "active_steps": 40,
                        "checkpoint_count": 0,
                        "threshold_pct": 75,
                        "level": "warn",
                        "near_limit": True,
                    },
                    "sync_transcript": True,
                    "panel_turn_count": 0,
                    "prefs": {"pill_permission": "medium"},
                },
            },
            {
                "name": "emoji_model_and_long_risk_summary_pill",
                "kwargs": {
                    "action": "send_agent",
                    "selected_model": "🔥" * 40 + "-custom-model",
                    "thinking_level": "high",
                    "prompt_text": "debug root cause " * 100,
                    "degraded_models": ["🔥" * 40 + "-custom-model", "gemini-neon"],
                    "host_mode": {
                        "raw_model": "Neon",
                        "label": "Neon",
                        "panel_model": "gemini-neon",
                        "mapped": True,
                        "upstream_degraded": True,
                    },
                    "client_health": {"needs_recycle": True, "cookie_rotation_risk": True},
                    "context_health": {
                        "usage_pct": 88.2,
                        "estimated_tokens": 352800,
                        "ceiling_tokens": 400000,
                        "active_steps": 88,
                        "checkpoint_count": 3,
                        "threshold_pct": 75,
                        "level": "critical",
                        "near_limit": True,
                    },
                    "sync_transcript": True,
                    "panel_turn_count": 0,
                    "prefs": {"pill_permission": "high"},
                },
            },
        ]

        harness = f"""
const vm = require("vm");
const fs = require("fs");
class App {{ getHostCapabilities() {{ return {{}}; }} getHostContext() {{ return {{}}; }} }}
class Marked {{ parse(s) {{ return String(s||""); }} }}
const sandbox = {{
  console, Promise, Set, Map, Array, Object, String, Number, Boolean, JSON, Math, Date, RegExp,
  Error, TypeError, RangeError, parseInt, parseFloat, isNaN, isFinite, encodeURIComponent, decodeURIComponent,
  App, Marked, applyDocumentTheme: () => {{}}, applyHostStyleVariables: () => {{}},
  requestAnimationFrame: () => {{}}, setTimeout, clearTimeout, setInterval, clearInterval,
  document: {{ hidden: false, getElementById: () => null, addEventListener: () => {{}}, removeEventListener: () => {{}}, createElement: () => ({{}}), body: {{}} }},
  window: {{ addEventListener: () => {{}}, removeEventListener: () => {{}} }},
  navigator: {{}},
}};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(0, "utf8"), sandbox);
const cases = {json.dumps(cases, ensure_ascii=False)};
const out = cases.map(c => {{
  const adv = sandbox.evaluateRoutingRiskLocal(c.kwargs);
  const prefs = {{
    selected_model: c.kwargs.selected_model,
    thinking_level: c.kwargs.thinking_level,
    pill_permission: (c.kwargs.prefs && c.kwargs.prefs.pill_permission) || "medium",
    command_overrides: {{}},
  }};
  const pill = sandbox.buildPillDirectiveLocal(prefs, adv);
  return {{ name: c.name, adv, pill }};
}});
process.stdout.write(JSON.stringify(out));
"""
        proc = subprocess.run(
            [node_bin, "-e", harness],
            input=app_body,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=True,
        )
        js_out = json.loads(proc.stdout)
        for case, js_item in zip(cases, js_out):
            py_adv = ra.evaluate_routing_risk(**case["kwargs"])
            py_pill = dp.build_pill_directive(
                case["kwargs"]["selected_model"],
                case["kwargs"]["thinking_level"],
                case["kwargs"]["prefs"]["pill_permission"],
                risk_context=py_adv,
            )
            with self.subTest(case=case["name"]):
                self.assertEqual(js_item["adv"]["pill_risk_summary"], py_adv["pill_risk_summary"])
                self.assertEqual(js_item["adv"]["primary_reason"], py_adv["primary_reason"])
                self.assertEqual(js_item["pill"]["text"], py_pill["text"])

    async def test_openai_streaming_specific_model_canned_refusal_falls_back_to_auto(self) -> None:
        bridge = client_mod.GeminiWebBridge()

        class _RefusalStreamClient:
            def __init__(self, *a, **kw):
                self._running = True
                self.account_status = SimpleNamespace(name="AUTHENTICATED")
                self.usage_info = {"tier": {"label": "PRO"}}
                self.quotas = {}
                self.watchdog_timeout = 300.0

            async def init(self, timeout: int = 180):
                self._running = True

            async def close(self):
                self._running = False

            def list_models(self):
                return [SimpleNamespace(model_name="gemini-argon"), SimpleNamespace(model_name="gemini-neon")]

            def resolve_model(self, name: str):
                return f"res:{name}"

            async def generate_content_stream(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
                if model == "res:gemini-neon":
                    yield SimpleNamespace(
                        text="Tôi không được lập trình để làm điều đó.",
                        thoughts=None,
                        citations=[],
                        images=[],
                    )
                    return
                yield SimpleNamespace(text="Auto fallback answer", thoughts=None, citations=[], images=[])

            async def generate_content(self, prompt: str, model=None, extended_thinking: bool = True, files=None):
                return SimpleNamespace(text="Auto fallback answer", thoughts=None, citations=[], images=[])

        with (
            patch.object(client_mod, "get_gemini_credentials", return_value=("psid", "ts", "cc", "test")),
            patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")),
            patch.object(client_mod, "GeminiClient", side_effect=_RefusalStreamClient),
        ):
            srv = OpenAIBridgeServer(bridge_instance=bridge, host="127.0.0.1", port=0, strict=True)
            await srv.start()
            try:
                reader, writer = await asyncio.open_connection("127.0.0.1", srv.actual_port)
                payload = json.dumps({
                    "model": "gemini-web-neon",
                    "stream": True,
                    "messages": [{"role": "user", "content": "Help"}],
                }).encode("utf-8")
                req = (
                    f"POST /v1/chat/completions HTTP/1.1\r\n"
                    f"Host: 127.0.0.1:{srv.actual_port}\r\n"
                    f"Content-Type: application/json\r\n"
                    f"Content-Length: {len(payload)}\r\n"
                    f"Connection: close\r\n\r\n"
                ).encode("ascii") + payload
                writer.write(req)
                await writer.drain()
                raw = await asyncio.wait_for(reader.read(), timeout=5.0)
                writer.close()
                await writer.wait_closed()
                body = raw.split(b"\r\n\r\n", 1)[1].decode("utf-8")
            finally:
                await srv.stop()

        self.assertNotIn("không được lập trình", body)
        self.assertIn("Auto fallback answer", body)
        self.assertNotIn('"error"', body)
        self.assertTrue(bridge.is_model_degraded("gemini-neon"))


if __name__ == "__main__":
    unittest.main()
