import asyncio
import json
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gemini2anti import client as client_mod
from gemini2anti import mcp_server


REPO_ROOT = Path(__file__).resolve().parent.parent


class TestV051TimeoutFixes(unittest.IsolatedAsyncioTestCase):
    def test_format_exc_empty_timeout_includes_phase_and_guidance(self) -> None:
        txt = mcp_server._format_exc(TimeoutError(), phase="tải trạng thái Panel")
        self.assertIn("TimeoutError:", txt)
        self.assertIn("tải trạng thái Panel", txt)
        self.assertIn("Làm mới", txt)
        self.assertNotEqual(txt.strip(), "TimeoutError")

        non_empty = mcp_server._format_exc(ValueError("Chi tiết cụ thể"), phase="abc")
        self.assertEqual(non_empty, "Chi tiết cụ thể")

    async def test_app_start_direct_chat_runner_formats_empty_timeout_error(self) -> None:
        mcp_server._DIRECT_CHAT_JOBS.clear()
        try:
            with patch.object(
                mcp_server,
                "_execute_direct_chat_core",
                side_effect=TimeoutError(),
            ):
                start = await mcp_server.app_start_direct_chat(
                    message="hello",
                    sync_transcript=False,
                    conversation_id="",
                )
                jid = start.structured_content["job_id"]
                final = None
                for _ in range(30):
                    await asyncio.sleep(0.02)
                    p = await mcp_server.app_poll_direct_chat(jid)
                    if p.structured_content.get("status") != "running":
                        final = p
                        break
                self.assertIsNotNone(final)
                self.assertTrue(final.is_error)
                err = final.structured_content["error"]
                self.assertIn("TimeoutError:", err)
                self.assertNotEqual(err.strip(), "TimeoutError")
        finally:
            mcp_server._DIRECT_CHAT_JOBS.clear()

    async def test_init_client_skips_sync_browser_scan_and_parallel_rpc_degrades_gracefully(self) -> None:
        import importlib

        gat = importlib.import_module("gemini_webapi.utils.get_access_token")

        orig_loader = gat.load_browser_cookies
        scan_calls: list[dict] = []

        def _spy_loader(*args, **kwargs):
            scan_calls.append({"args": args, "kwargs": kwargs})
            return {}

        class _FastRpcFakeClient:
            def __init__(self, *args, **kwargs):
                self._running = False
                self.account_status = SimpleNamespace(name="AUTHENTICATED")
                self.usage_info = {"tier": {"label": "PRO"}, "current_5h": {"usage_percentage": 5}, "weekly": {"usage_percentage": 10}}
                self.quotas = {}
                self.watchdog_timeout = 35.0
                self._cookie_source = "Base Cookies"
                self.order: list[str] = []

            async def init(self, timeout: int = 180):
                # Inside init, get_access_token calls load_browser_cookies synchronously
                gat.load_browser_cookies(domain_name="google.com")
                await self._init_rpc()
                self._running = True

            async def close(self):
                self._running = False

            def list_models(self):
                return [SimpleNamespace(model_name="gemini-argon")]

            def resolve_model(self, name: str):
                return f"resolved:{name}"

            def start_chat(self, metadata=None, model=None):
                return SimpleNamespace(metadata=metadata or [], model=model)

            async def _init_rpc(self):
                raise AssertionError("Should be replaced by _fast_init_rpc")

            async def _fetch_user_status(self):
                self.order.append("user_status")

            async def _fetch_preferences(self):
                await asyncio.sleep(0.05)

            async def _sync_activity(self):
                await asyncio.sleep(0.05)

            async def _fetch_recent_chats(self):
                await asyncio.sleep(5.0)  # intentionally stalls past rpc_timeout

            async def _fetch_usage_info(self):
                await asyncio.sleep(0.02)

            async def _fetch_quota(self):
                await asyncio.sleep(0.02)

            async def _fetch_extra_quota(self):
                await asyncio.sleep(0.02)

            async def _fetch_abuse_status(self):
                raise RuntimeError("transient abuse error")

        bridge = client_mod.GeminiWebBridge()
        try:
            with (
                patch.object(gat, "load_browser_cookies", _spy_loader),
                patch.object(client_mod, "CLIENT_INIT_RPC_TIMEOUT_SEC", 0.2),
                patch.object(
                    client_mod,
                    "get_browser_cookie_list",
                    return_value=(
                        [{"name": "__Secure-1PSID", "value": "psid_v", "domain": ".google.com", "path": "/", "secure": True}],
                        "FIREFOX",
                    ),
                ),
                patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _FastRpcFakeClient()),
            ):
                cl = await bridge.init_client(force_refresh=True)
                self.assertEqual(len(scan_calls), 0, "load_browser_cookies must be skipped when psid jar already loaded")
                self.assertTrue(getattr(cl, "_degraded_rpc", False))
                self.assertEqual(cl.order, ["user_status"])
                st = await bridge.get_status(force_refresh=False)
                self.assertEqual(st["status"], "connected")
                self.assertTrue(st["degraded_rpc"])
        finally:
            gat.load_browser_cookies = orig_loader

    async def test_init_client_timeout_maps_to_transient_gemini_timeout_error(self) -> None:
        hang_ev = asyncio.Event()

        class _HangInitClient:
            def __init__(self, *args, **kwargs):
                self._running = False
                self.account_status = SimpleNamespace(name="AUTHENTICATED")
                self.usage_info = {}
                self.quotas = {}

            async def init(self, timeout: int = 180):
                await hang_ev.wait()

            async def close(self):
                self._running = False

        bridge = client_mod.GeminiWebBridge()
        with (
            patch.object(client_mod, "CLIENT_INIT_TIMEOUT_SEC", 0.08),
            patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: _HangInitClient()),
            patch.object(
                client_mod,
                "get_browser_cookie_list",
                return_value=(
                    [{"name": "__Secure-1PSID", "value": "psid_t", "domain": ".google.com", "path": "/", "secure": True}],
                    "FIREFOX",
                ),
            ),
            patch.object(asyncio, "sleep", return_value=None),
        ):
            with self.assertRaises(client_mod.GeminiTimeoutError) as ctx:
                await bridge.init_client(force_refresh=True)
            msg = str(ctx.exception)
            self.assertIn("Khởi tạo phiên Gemini Web vượt quá", msg)
            self.assertIn("pha: cookie_token", msg)
            self.assertTrue(client_mod.is_transient_network_error(ctx.exception))
            self.assertFalse(client_mod.is_transient_network_error(TimeoutError("ttft")))

    async def test_read_remote_chat_timeout_returns_structured_retryable_dict(self) -> None:
        class _SlowReadClient:
            _running = True
            account_status = SimpleNamespace(name="AUTHENTICATED")

            async def read_chat(self, cid: str, limit: int = 12):
                await asyncio.sleep(5.0)

        bridge = client_mod.GeminiWebBridge()
        with (
            patch.object(bridge, "ensure_healthy_client", return_value=_SlowReadClient()),
            patch.object(client_mod, "REMOTE_CHAT_READ_TIMEOUT_SEC", 0.08),
        ):
            res = await bridge.read_remote_chat("c_test_timeout")
            self.assertFalse(res["ok"])
            self.assertEqual(res["cid"], "c_test_timeout")
            self.assertTrue(res["retryable"])
            self.assertIn("TimeoutError:", res["error"])
            self.assertIn("Đọc lịch sử hội thoại", res["error"])

    async def test_get_status_and_sync_host_not_starved_by_slow_init_lock(self) -> None:
        bridge = client_mod.GeminiWebBridge()
        release = asyncio.Event()

        async def _slow_init(*args, **kwargs):
            await release.wait()
            return SimpleNamespace(
                _running=True,
                account_status=SimpleNamespace(name="AUTHENTICATED"),
                usage_info={"tier": {"label": "PRO"}},
                quotas={},
                abuse_status="clean",
                _degraded_rpc=False,
            )

        with (
            patch.object(bridge, "init_client", side_effect=_slow_init),
            patch.object(mcp_server, "bridge", bridge),
            patch.object(mcp_server.host_sync, "build_sidebar", return_value={"projects": [], "conversations": []}),
            patch.object(mcp_server.host_sync, "detect_viewed_conversation_info", return_value={"cid": "", "source": "", "ann_view_ns": 0}),
        ):
            st = await bridge.get_status(force_refresh=False, wait_timeout=0.08)
            self.assertEqual(st["status"], "initializing")
            self.assertTrue(st["initializing"])

            sync_res = await mcp_server.app_sync_host("")
            self.assertTrue(sync_res.structured_content["ok"])
            release.set()

    def test_ui_error_banner_normalizes_bare_timeout_and_initializing_dot(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node not available")
        app_js = (REPO_ROOT / "ui_src" / "app.js").read_text(encoding="utf-8")
        body = app_js[app_js.index("const ICON_SPARK ="):app_js.rindex("init();")]
        script = f"""
const vm = require("vm");
function makeEl(id) {{
  return {{ id, style: {{}}, innerHTML: "", textContent: "", className: "", querySelectorAll: () => [], addEventListener: () => {{}} }};
}}
const els = new Proxy({{}}, {{
  get(target, prop) {{
    if (!target[prop]) target[prop] = makeEl(String(prop));
    return target[prop];
  }},
}});
class App {{ getHostCapabilities() {{ return {{}}; }} getHostContext() {{ return {{}}; }} }}
class Marked {{ parse(s) {{ return s; }} }}
const sb = {{
  console, Promise, Set, Map, Array, Object, String, Number, Boolean, JSON, Math, Date, RegExp, Error,
  App, Marked, applyDocumentTheme: () => {{}}, applyHostStyleVariables: () => {{}},
  setTimeout: () => 1, clearTimeout: () => {{}}, setInterval: () => 1, clearInterval: () => {{}}, requestAnimationFrame: (c) => c(),
  document: {{ hidden: false, getElementById: (id) => els[id] || null, addEventListener: () => {{}} }},
  window: {{ addEventListener: () => {{}} }},
  navigator: {{}},
}};
vm.createContext(sb);
vm.runInContext({json.dumps(body)}, sb);
const norm = vm.runInContext('normalizeUiErrorText("TimeoutError")', sb);
vm.runInContext('state.status = "initializing"; state.error = ""; renderTopBar();', sb);
const initTopHtml = els.topBar.innerHTML;
console.log(JSON.stringify({{ norm, initTopHtml }}));
"""
        proc = subprocess.run(
            [node_bin, "-"],
            input=script,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
            timeout=15,
        )
        data = json.loads(proc.stdout.strip())
        self.assertIn("TimeoutError: Khởi tạo kết nối Gemini Web", data["norm"])
        self.assertIn("dot-wait", data["initTopHtml"])
        self.assertIn("Đang khởi tạo phiên Gemini Web", data["initTopHtml"])


if __name__ == "__main__":
    unittest.main()
