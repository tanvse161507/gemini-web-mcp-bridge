import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gemini2anti import client, host_sync, mcp_server, routing_advisor, transcript_reader
from tests.test_ui_resilience import _run_app_js_scenario


def _run_js_advisor(kwargs: dict) -> dict:
    scenario = f"""
const sb = makeHarness();
vm.runInContext(appCode, sb);
const out = sb.evaluateRoutingRiskLocal({json.dumps(kwargs, ensure_ascii=False)});
process.stdout.write(JSON.stringify(out));
"""
    return _run_app_js_scenario(scenario)


class TestQuotaOptimization(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.brain_dir = Path(self._tmp.name) / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = Path(self._tmp.name) / "panel_state.json"
        self.chats_file = Path(self._tmp.name) / "panel_chats.json"
        self.ws_file = Path(self._tmp.name) / "panel_ws.json"
        self.cid = "11111111-2222-3333-4444-555555555555"
        self.log_dir = self.brain_dir / self.cid / ".system_generated" / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.compact_log = self.log_dir / "transcript.jsonl"
        host_sync._CONTEXT_HEALTH_CACHE.clear()
        host_sync._SESSION_TELEMETRY_CACHE.clear()

        self._p1 = mock.patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir)
        self._p2 = mock.patch.object(client, "_PANEL_STATE_FILE", self.state_file)
        self._p3 = mock.patch.object(client, "_PANEL_CHATS_FILE", self.chats_file)
        self._p4 = mock.patch.object(client, "_PANEL_WORKSPACES_FILE", self.ws_file)
        self._p1.start()
        self._p2.start()
        self._p3.start()
        self._p4.start()

    def tearDown(self) -> None:
        self._p1.stop()
        self._p2.stop()
        self._p3.stop()
        self._p4.stop()
        host_sync._CONTEXT_HEALTH_CACHE.clear()
        host_sync._SESSION_TELEMETRY_CACHE.clear()
        self._tmp.cleanup()

    def _write_lines(self, path: Path, rows) -> None:
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def test_parse_model_id_is_heavy_host(self) -> None:
        for heavy in (
            "gemini-4-neon-high",
            "gemini-neon-low",
            "claude-opus-4-6",
            "orchestrator-neon",
            "gemini-carbon-medium",
            "gemini-4-argon-high",
            "claude-sonnet-4-6-high",
            "gemini-2.5-pro-xhigh",
            "gpt-5-extra",
        ):
            with self.subTest(heavy=heavy):
                self.assertTrue(host_sync.parse_model_id(heavy)["is_heavy_host"])

        for light in (
            "gemini-helium-low",
            "gemini-helium-medium",
            "gemini-3.8-flash",
            "gemini-hydrogen-high",
            "claude-sonnet-4-6-medium",
            "gemini-2.5-pro-low",
            "",
        ):
            with self.subTest(light=light):
                self.assertFalse(host_sync.parse_model_id(light)["is_heavy_host"])

    def test_read_session_telemetry_metrics_separation_and_cache(self) -> None:
        rows = [
            {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST>start</USER_REQUEST>"},
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "step_index": 1,
                "model": "gemini-4-neon-high",
                "input_tokens": 1000,
                "cache_read_tokens": 5000,
                "output_tokens": 200,
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": "a.py"}},
                    {"name": "call_mcp_tool", "args": {"ServerName": "gemini-web", "ToolName": "gemini_web_panel"}},
                ],
            },
        ]
        # Add 5 more steps with reads/edits/cmds and NO gemini_web_ask/chat
        for i in range(2, 7):
            rows.append(
                {
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "step_index": i,
                    "model": "gemini-4-neon-high",
                    "input_tokens": 500,
                    "cache_read_tokens": 1000,
                    "output_tokens": 100,
                    "tool_calls": [
                        {"name": "read_file", "args": {"Path": f"f{i}.py"}},
                        {"name": "edit_file", "args": {"Path": f"f{i}.py"}},
                        {"name": "run_command", "args": {"CommandLine": "echo hi"}},
                    ],
                }
            )
        self._write_lines(self.compact_log, rows)

        panel_chats = [
            {"role": "user", "text": "x" * 40},
            {"role": "assistant", "text": "y" * 160},
        ]
        tel = host_sync.read_session_telemetry(self.cid, panel_chats=panel_chats)
        self.assertIsNotNone(tel)
        tm = tel["transcript_metrics"]
        pm = tel["panel_metrics"]
        diag = tel["diagnostics"]

        self.assertEqual(tm["planner_steps"], 6)
        self.assertEqual(tm["heavy_steps"], 6)
        self.assertEqual(tm["fresh_input_tokens"], 3500)
        self.assertEqual(tm["cache_read_tokens"], 10000)
        self.assertEqual(tm["output_tokens"], 700)
        self.assertEqual(tm["web_mcp_reasoning_calls"], 0)
        self.assertEqual(tm["web_mcp_panel_calls"], 1)
        self.assertEqual(tm["read_calls"], 6)
        self.assertEqual(tm["write_calls"], 5)
        self.assertEqual(tm["command_calls"], 5)
        self.assertEqual(tm["recent_window_web_mcp_calls"], 0)

        # Panel metrics strictly separated and 0 AGY token cost
        self.assertEqual(pm["panel_user_turns"], 1)
        self.assertEqual(pm["panel_assistant_turns"], 1)
        self.assertEqual(pm["panel_total_chars"], 200)
        self.assertEqual(pm["estimated_web_tokens_offloaded"], 50)
        self.assertEqual(pm["antigravity_tokens_cost"], 0)

        self.assertTrue(diag["web_delegation_gap"])
        self.assertTrue(diag["heavy_host_burn"])
        self.assertFalse(diag["read_loop_heavy"])

        # Subagent conversation rejected
        sub_cid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        sub_log = self.brain_dir / sub_cid / ".system_generated" / "logs" / "transcript.jsonl"
        sub_log.parent.mkdir(parents=True, exist_ok=True)
        self._write_lines(
            sub_log,
            [{"source": "SYSTEM", "type": "SYSTEM_MESSAGE", "step_index": 0, "content": "<Identity>sub</Identity>"}],
        )
        self.assertIsNone(host_sync.read_session_telemetry(sub_cid))

    def test_read_session_telemetry_detects_web_reasoning_calls_and_cache(self) -> None:
        rows = [
            {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST>go</USER_REQUEST>"},
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "step_index": 1,
                "model": "gemini-helium-medium",
                "input_tokens": 100,
                "cache_read_tokens": 200,
                "output_tokens": 50,
                "tool_calls": [
                    {"name": "mcp_gemini-web_gemini_web_ask", "args": {"prompt": "hi"}},
                ],
            },
        ]
        self._write_lines(self.compact_log, rows)
        tel1 = host_sync.read_session_telemetry(self.cid, panel_chats=[])
        tel2 = host_sync.read_session_telemetry(self.cid, panel_chats=[{"role": "user", "text": "abcd"}])
        self.assertEqual(tel1["transcript_metrics"]["web_mcp_reasoning_calls"], 1)
        self.assertFalse(tel1["diagnostics"]["web_delegation_gap"])
        self.assertFalse(tel1["diagnostics"]["heavy_host_burn"])
        # Panel metrics refreshed even when transcript metrics hit cache
        self.assertEqual(tel2["panel_metrics"]["panel_user_turns"], 1)
        self.assertEqual(tel2["panel_metrics"]["estimated_web_tokens_offloaded"], 1)

    def test_analyze_reply_patch_readiness(self) -> None:
        diff_reply = (
            "File: gemini2anti/client.py\n"
            "```diff\n"
            "--- a/gemini2anti/client.py\n"
            "+++ b/gemini2anti/client.py\n"
            "@@ -1,2 +1,2 @@\n"
            "-a = 1\n"
            "+a = 2\n"
            "```\n"
            "Verification: `python -m unittest`"
        )
        r_diff = routing_advisor.analyze_reply_patch_readiness(diff_reply)
        self.assertEqual(r_diff["readiness"], "patch_ready")
        self.assertTrue(r_diff["has_unified_diff"])
        self.assertTrue(r_diff["has_verify_commands"])
        self.assertIn("gemini2anti/client.py", r_diff["target_files"])

        code_with_file = "Edit `ui_src/app.js`:\n```js\nconst x = 1;\n```\n"
        r_cf = routing_advisor.analyze_reply_patch_readiness(code_with_file)
        self.assertEqual(r_cf["readiness"], "patch_ready")
        self.assertTrue(r_cf["has_code_blocks"])
        self.assertTrue(r_cf["has_target_files"])

        code_only = "```python\ndef foo():\n    return 42\n```"
        self.assertEqual(routing_advisor.analyze_reply_patch_readiness(code_only)["readiness"], "partial")

        outline = (
            "Bạn nên tách vai Brain và Hands ở tầng điều phối, sau đó thêm chế độ cảnh báo "
            "khi host dùng model nặng và tạo bộ đếm telemetry đọc trực tiếp từ nhật ký phiên "
            "để giảm chi phí quota Antigravity đáng kể."
        )
        r_out = routing_advisor.analyze_reply_patch_readiness(outline)
        self.assertEqual(r_out["readiness"], "outline_only")
        self.assertFalse(r_out["has_unified_diff"])

        self.assertEqual(routing_advisor.analyze_reply_patch_readiness("OK, done.")["readiness"], "short")

    def test_advisor_quota_risks_and_direct_chat_isolation(self) -> None:
        outline = "Dàn ý kiến trúc tổng thể cho hệ thống: " + ("bước triển khai chi tiết, " * 10)
        heavy_hm = {
            "raw_model": "gemini-4-neon-high",
            "family": "neon",
            "effort": "high",
            "label": "Gemini Neon",
            "panel_model": "gemini-neon",
            "mapped": True,
            "is_heavy_host": True,
        }
        tel_gap = {
            "transcript_metrics": {"planner_steps": 12, "recent_window_web_mcp_calls": 0},
            "diagnostics": {"web_delegation_gap": True, "heavy_host_burn": True},
        }

        # direct_chat MUST NEVER trigger the 3 new quota risks
        dc = routing_advisor.evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="medium",
            prompt_text=outline,
            host_mode=heavy_hm,
            session_telemetry=tel_gap,
            prefs={"pill_permission": "high"},
        )
        dc_codes = {r["code"] for r in dc["risks"]}
        self.assertNotIn("outline_not_patch_ready", dc_codes)
        self.assertNotIn("heavy_host_quota_burn", dc_codes)
        self.assertNotIn("web_delegation_gap", dc_codes)
        self.assertFalse(dc["should_confirm"])

        # forward_agent with outline + heavy host
        fa = routing_advisor.evaluate_routing_risk(
            action="forward_agent",
            selected_model="auto",
            thinking_level="medium",
            prompt_text=outline,
            host_mode=heavy_hm,
        )
        fa_codes = {r["code"] for r in fa["risks"]}
        self.assertIn("outline_not_patch_ready", fa_codes)
        self.assertIn("heavy_host_quota_burn", fa_codes)
        self.assertEqual(fa["recommended_option_id"], "request_web_patch_first")

        # send_agent with heavy host + web_delegation_gap (pill high)
        sa = routing_advisor.evaluate_routing_risk(
            action="send_agent",
            selected_model="auto",
            thinking_level="medium",
            prompt_text="Triển khai tính năng mới",
            host_mode=heavy_hm,
            session_telemetry=tel_gap,
            prefs={"pill_permission": "high"},
        )
        sa_codes = {r["code"] for r in sa["risks"]}
        self.assertIn("heavy_host_quota_burn", sa_codes)
        self.assertIn("web_delegation_gap", sa_codes)
        self.assertEqual(sa["recommended_option_id"], "route_to_gemini_web_panel")

    def test_python_js_parity_for_new_quota_risks(self) -> None:
        outline = "Hướng nâng cấp kiến trúc giảm quota: " + ("chi tiết bước thực hiện, " * 8)
        heavy_hm = {
            "raw_model": "gemini-4-neon-high",
            "family": "neon",
            "effort": "high",
            "label": "Gemini Neon",
            "panel_model": "gemini-neon",
            "mapped": True,
            "is_heavy_host": True,
        }
        tel_gap = {
            "transcript_metrics": {"planner_steps": 8, "recent_window_web_mcp_calls": 0},
            "diagnostics": {"web_delegation_gap": True, "heavy_host_burn": True},
        }
        cases = [
            {
                "action": "forward_agent",
                "selected_model": "auto",
                "thinking_level": "medium",
                "prompt_text": outline,
                "host_mode": heavy_hm,
            },
            {
                "action": "send_agent",
                "selected_model": "auto",
                "thinking_level": "medium",
                "prompt_text": "Sửa lỗi auth",
                "host_mode": heavy_hm,
                "session_telemetry": tel_gap,
                "prefs": {"pill_permission": "high"},
            },
            {
                "action": "direct_chat",
                "selected_model": "auto",
                "thinking_level": "medium",
                "prompt_text": outline,
                "host_mode": heavy_hm,
                "session_telemetry": tel_gap,
                "prefs": {"pill_permission": "high"},
            },
        ]
        for case in cases:
            with self.subTest(action=case["action"]):
                py_res = routing_advisor.evaluate_routing_risk(**case)
                js_res = _run_js_advisor(case)
                self.assertEqual(py_res["should_confirm"], js_res["should_confirm"])
                self.assertEqual(py_res["overall_level"], js_res["overall_level"])
                self.assertEqual(py_res["recommended_option_id"], js_res["recommended_option_id"])
                self.assertEqual(py_res["pill_risk_summary"], js_res["pill_risk_summary"])
                self.assertEqual(
                    [r["code"] for r in py_res["risks"]],
                    [r["code"] for r in js_res["risks"]],
                )
                self.assertEqual(
                    [o["id"] for o in py_res["options"]],
                    [o["id"] for o in js_res["options"]],
                )

    async def test_patch_first_pref_and_direct_chat_contract(self) -> None:
        save_res = await mcp_server.app_save_prefs(patch_first_mode=True)
        self.assertTrue(save_res.structured_content["prefs"]["patch_first_mode"])
        self.assertTrue(client.load_panel_prefs()["patch_first_mode"])

        captured_prompts = []

        async def _fake_chat(**kwargs):
            captured_prompts.append(kwargs.get("message", ""))
            return {
                "text": "```diff\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-1\n+2\n```",
                "thoughts": "",
                "citations": [],
                "images": [],
            }

        with mock.patch.object(mcp_server, "_call_bridge_chat", side_effect=_fake_chat):
            r_default = await mcp_server.app_direct_chat(
                message="Fix x.py",
                sync_transcript=False,
            )
            self.assertFalse(r_default.is_error)
            self.assertIn(mcp_server.PATCH_FIRST_CONTRACT_APPENDIX, captured_prompts[-1])
            self.assertEqual(r_default.structured_content["patch_readiness"]["readiness"], "patch_ready")

            r_normal = await mcp_server.app_direct_chat(
                message="Explain x.py",
                sync_transcript=False,
                output_contract="normal",
            )
            self.assertFalse(r_normal.is_error)
            self.assertNotIn(mcp_server.PATCH_FIRST_CONTRACT_APPENDIX, captured_prompts[-1])

        save_off = await mcp_server.app_save_prefs(patch_first_mode=False)
        self.assertFalse(save_off.structured_content["prefs"]["patch_first_mode"])

    async def test_app_session_telemetry_and_handover_snapshot(self) -> None:
        ws_dir = Path(self._tmp.name) / "git_proj"
        ws_dir.mkdir(parents=True, exist_ok=True)
        (ws_dir / ".git").mkdir()

        rows = [
            {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST>hi</USER_REQUEST>"},
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "step_index": 1,
                "model": "gemini-4-neon-high",
                "input_tokens": 1200,
                "cache_read_tokens": 3400,
                "output_tokens": 300,
                "tool_calls": [{"name": "read_file", "args": {"Path": "a.py"}}],
            },
        ]
        self._write_lines(self.compact_log, rows)
        await client.async_save_session_workspaces(self.cid, [str(ws_dir)])

        # Unpinned rejected
        bad = await mcp_server.app_session_telemetry(conversation_id="auto")
        self.assertTrue(bad.is_error)

        # Pinned returns telemetry
        ok_res = await mcp_server.app_session_telemetry(conversation_id=self.cid)
        self.assertFalse(ok_res.is_error)
        self.assertEqual(
            ok_res.structured_content["session_telemetry"]["transcript_metrics"]["fresh_input_tokens"],
            1200,
        )

        # Handover includes git snapshot + telemetry + secret redaction + <= 6000 cap
        fake_proc = mock.Mock(returncode=0, stdout=" M ui_src/app.js api_key=AIzaSy1234567890abcdef123456\n")
        with mock.patch.object(mcp_server.subprocess, "run", return_value=fake_proc):
            ho = await mcp_server.app_build_session_handover(conversation_id=self.cid)
        self.assertFalse(ho.is_error)
        md = ho.structured_content["handover_markdown"]
        self.assertIn("Trạng thái Git hiện tại", md)
        self.assertIn("Telemetry phiên cũ", md)
        self.assertIn("Fresh In 1,200", md)
        self.assertNotIn("AIzaSy1234567890abcdef123456", md)
        self.assertIn("[REDACTED]", md)
        self.assertLessEqual(len(md), 6000)


if __name__ == "__main__":
    unittest.main()
