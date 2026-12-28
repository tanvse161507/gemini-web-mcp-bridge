import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gemini2anti import __version__ as BRIDGE_VERSION
from gemini2anti import cli, config, mcp_server, transcript_reader


REPO_ROOT = Path(__file__).resolve().parent.parent


class TestV041Upgrades(unittest.IsolatedAsyncioTestCase):
    def test_summarize_tool_calls_mcp_subagent_and_send_message(self) -> None:
        calls = [
            {
                "name": "call_mcp_tool",
                "args": {
                    "ServerName": "gemini-web",
                    "ToolName": "gemini_web_ask",
                    "Arguments": {
                        "prompt": "hello",
                        "model": "gemini-4",
                        "workspace_dir": r"C:\projects\demo_repo",
                    },
                },
            },
            {
                "name": "invoke_subagent",
                "args": {
                    "TypeName": "research",
                    "Role": "Codebase Auditor",
                },
            },
            {
                "name": "send_message",
                "args": {
                    "Recipient": "abcdef12-3456-7890-abcd-ef1234567890",
                    "Message": "hi",
                },
            },
            {
                "name": "read_file",
                "args": {"Path": r"C:\projects\demo_repo\app.py"},
            },
        ]
        summaries, paths = transcript_reader._summarize_tool_calls(calls)
        by_name = {s["name"]: s["summary"] for s in summaries}
        self.assertEqual(by_name["call_mcp_tool"], "call_mcp_tool(gemini-web.gemini_web_ask, 3 args)")
        self.assertEqual(by_name["invoke_subagent"], "invoke_subagent(research, Codebase Auditor)")
        self.assertEqual(by_name["send_message"], "send_message(abcdef12-345)")
        self.assertEqual(by_name["read_file"], "read_file(app.py)")
        self.assertIn(r"C:\projects\demo_repo", paths)
        self.assertIn(r"C:\projects\demo_repo\app.py", paths)

    def test_cli_cmd_check_never_leaks_cookie_values(self) -> None:
        fake_psid = "g.a000SECRET_PSID_VALUE_9876543210"
        fake_ts = "sidts-SECRET_TS_VALUE_123456"
        fake_cc = "APD_SECRET_CC_VALUE_654321"

        async def _fake_status():
            return {
                "abuse_status": "clean",
                "default_model": "gemini-4",
                "available_models": ["gemini-tự-động", "gemini-helium"],
                "quotas": {},
            }

        buf = io.StringIO()
        with (
            patch.object(cli, "HAS_ROOKIEPY", False),
            patch.object(cli, "get_gemini_credentials", return_value=(fake_psid, fake_ts, fake_cc, "TEST")),
            patch.object(cli.bridge, "get_status", side_effect=_fake_status),
            contextlib.redirect_stdout(buf),
        ):
            rc = cli.cmd_check(SimpleNamespace())
        self.assertEqual(rc, 0)
        out = buf.getvalue()
        self.assertIn("Có (đã ẩn", out)
        for leak in (fake_psid[:10], fake_psid[-8:], fake_ts[:10], fake_cc[:8]):
            self.assertNotIn(leak, out)

    def test_cli_cmd_install_mcp_uses_antigravity_path_backup_and_corrupt_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            fake_home = Path(td)
            target_cfg = fake_home / ".gemini" / "antigravity" / "mcp_config.json"
            target_cfg.parent.mkdir(parents=True, exist_ok=True)
            target_cfg.write_text(json.dumps({"mcpServers": {"other": {"command": "echo"}}}), encoding="utf-8")

            buf = io.StringIO()
            with (
                patch.object(Path, "home", return_value=fake_home),
                patch.object(cli.shutil, "which", return_value=None),
                contextlib.redirect_stdout(buf),
            ):
                rc = cli.cmd_install_mcp(SimpleNamespace(name="gemini-web", config_path=""))
            self.assertEqual(rc, 0)
            self.assertTrue(target_cfg.is_file())
            self.assertFalse((fake_home / ".gemini" / "config" / "mcp_config.json").exists())
            saved = json.loads(target_cfg.read_text(encoding="utf-8"))
            self.assertIn("other", saved["mcpServers"])
            self.assertIn("gemini-web", saved["mcpServers"])
            backups = list(target_cfg.parent.glob("mcp_config.json.bak.*"))
            self.assertEqual(len(backups), 1)

            # Corrupt JSON must abort without overwriting
            target_cfg.write_text("{corrupt json", encoding="utf-8")
            buf2 = io.StringIO()
            with (
                patch.object(Path, "home", return_value=fake_home),
                patch.object(cli.shutil, "which", return_value=None),
                contextlib.redirect_stdout(buf2),
            ):
                rc2 = cli.cmd_install_mcp(SimpleNamespace(name="gemini-web", config_path=str(target_cfg)))
            self.assertEqual(rc2, 1)
            self.assertEqual(target_cfg.read_text(encoding="utf-8"), "{corrupt json")

    def test_cli_cmd_serve_defaults_to_openai_server_and_export_env_model(self) -> None:
        served = []

        async def _fake_serve(host: str, port: int):
            served.append((host, port))

        with (
            patch("gemini2anti.openai_server._serve_forever", side_effect=_fake_serve),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc = cli.cmd_serve(SimpleNamespace(host="127.0.0.1", port=8781, legacy_proxy=False))
        self.assertEqual(rc, 0)
        self.assertEqual(served, [("127.0.0.1", 8781)])

        with tempfile.TemporaryDirectory() as td:
            old_cwd = Path.cwd()
            try:
                os.chdir(td)
                with (
                    patch.object(cli, "get_gemini_credentials", return_value=("p", "t", "c", "TEST")),
                    contextlib.redirect_stdout(io.StringIO()),
                ):
                    rc_env = cli.cmd_export_env(SimpleNamespace())
                self.assertEqual(rc_env, 0)
                env_txt = (Path(td) / ".env").read_text(encoding="utf-8")
                self.assertIn("GEMINI_DEFAULT_MODEL=gemini-4", env_txt)
                self.assertNotIn("gemini-pro", env_txt)
            finally:
                os.chdir(old_cwd)

    def test_config_supported_browsers_include_opera_and_vivaldi(self) -> None:
        for b in ("edge", "firefox", "chrome", "brave", "opera", "vivaldi"):
            self.assertIn(b, config.SUPPORTED_BROWSERS)

        seen: list[str] = []

        def _fake_extract(browser: str):
            seen.append(browser)
            if browser == "vivaldi":
                return {"__Secure-1PSID": "p", "__Secure-1PSIDTS": "t"}
            return {}

        with (
            patch.object(config, "HAS_ROOKIEPY", True),
            patch.object(config, "extract_cookies_from_browser", side_effect=_fake_extract),
            patch.dict(os.environ, {"GEMINI_AUTO_BROWSER_COOKIES": "true", "GEMINI_PREFERRED_BROWSER": "edge"}, clear=False),
        ):
            psid, psidts, _cc, source = config.get_gemini_credentials()
        self.assertEqual((psid, psidts), ("p", "t"))
        self.assertIn("VIVALDI", source)
        self.assertIn("opera", seen)
        self.assertIn("vivaldi", seen)

    def test_proxy_server_loopback_origin_and_bearer_guard(self) -> None:
        try:
            from fastapi.testclient import TestClient
            from gemini2anti import proxy_server
        except ImportError:
            self.skipTest("fastapi/httpx not installed (optional legacy-proxy extra)")

        with patch.object(proxy_server.bridge, "get_status", return_value={"status": "connected", "available_models": ["auto"]}):
            client = TestClient(proxy_server.app, base_url="http://127.0.0.1:8000")

            # Non-loopback Host -> 403
            r_host = client.get("/v1/models", headers={"host": "evil.example.com"})
            self.assertEqual(r_host.status_code, 403)

            # Disallowed Origin -> 403
            r_origin = client.get("/v1/models", headers={"origin": "https://evil.example.com"})
            self.assertEqual(r_origin.status_code, 403)

            # Bearer token enforcement on /v1/*
            with patch.dict(os.environ, {"GEMINI_WEB_OPENAI_TOKEN": "topsecret"}, clear=False):
                r_no_tok = client.get("/v1/models")
                self.assertEqual(r_no_tok.status_code, 401)
                r_bad_tok = client.get("/v1/models", headers={"Authorization": "Bearer wrong"})
                self.assertEqual(r_bad_tok.status_code, 401)
                r_ok = client.get("/v1/models", headers={"Authorization": "Bearer topsecret"})
                self.assertEqual(r_ok.status_code, 200)

            self.assertEqual(proxy_server.app.version, BRIDGE_VERSION)

    async def test_version_sync_and_ui_mismatch_banner(self) -> None:
        pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(BRIDGE_VERSION, "0.4.1")
        self.assertEqual(pyproject["project"]["version"], BRIDGE_VERSION)
        deps = pyproject["project"]["dependencies"]
        self.assertFalse(any(d.startswith("httpx") for d in deps))
        self.assertFalse(any(d.startswith("fastapi") for d in deps))
        self.assertFalse(any(d.startswith("uvicorn") for d in deps))
        self.assertIn("legacy-proxy", pyproject["project"]["optional-dependencies"])

        # MCP responses include bridge_version
        with (
            patch.object(mcp_server.host_sync, "build_sidebar", return_value={"projects": [], "conversations": []}),
            patch.object(mcp_server.host_sync, "detect_viewed_conversation_info", return_value={"cid": "", "source": "", "ann_view_ns": 0}),
        ):
            sync_res = await mcp_server.app_sync_host("")
            self.assertEqual(sync_res.structured_content["bridge_version"], BRIDGE_VERSION)
        pre_res = await mcp_server.app_preflight_check(action="direct_chat", message="hi", sync_transcript=False)
        self.assertEqual(pre_res.structured_content["bridge_version"], BRIDGE_VERSION)

        # UI versionBanner shows on mismatch and hides on match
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
const els = {{ versionBanner: makeEl("versionBanner"), errorBanner: makeEl("errorBanner"), ambiguityBanner: makeEl("ambiguityBanner") }};
class App {{ getHostCapabilities() {{ return {{}}; }} getHostContext() {{ return {{}}; }} }}
class Marked {{ parse(s) {{ return s; }} }}
const sb = {{
  console, Promise, Set, Map, Array, Object, String, Number, Boolean, JSON, Math, Date, RegExp, Error,
  App, Marked, applyDocumentTheme: () => {{}}, applyHostStyleVariables: () => {{}},
  setTimeout, clearTimeout, setInterval, clearInterval, requestAnimationFrame: (c) => c(),
  document: {{ hidden: false, getElementById: (id) => els[id] || null, addEventListener: () => {{}} }},
  window: {{ addEventListener: () => {{}} }},
  navigator: {{}},
}};
vm.createContext(sb);
vm.runInContext({json.dumps(body)}, sb);
const ver = vm.runInContext("UI_BUNDLE_VERSION", sb);
vm.runInContext('state.bridgeVersion = "9.9.9"; renderBanners();', sb);
const mismatchDisplay = els.versionBanner.style.display;
const mismatchHtml = els.versionBanner.innerHTML;
vm.runInContext('state.bridgeVersion = UI_BUNDLE_VERSION; renderBanners();', sb);
const matchDisplay = els.versionBanner.style.display;
console.log(JSON.stringify({{ ver, mismatchDisplay, mismatchHtml, matchDisplay }}));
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
        self.assertEqual(data["ver"], BRIDGE_VERSION)
        self.assertEqual(data["mismatchDisplay"], "flex")
        self.assertIn("9.9.9", data["mismatchHtml"])
        self.assertEqual(data["matchDisplay"], "none")


if __name__ == "__main__":
    unittest.main()
