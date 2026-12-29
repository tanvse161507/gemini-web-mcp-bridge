import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gemini2anti import client, host_sync, mcp_server, routing_advisor, stream_checkpoint, transcript_reader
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
        self.cp_file = Path(self._tmp.name) / "panel_stream_checkpoints.json"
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
        self._p5 = mock.patch.object(stream_checkpoint, "_STREAM_CHECKPOINTS_FILE", self.cp_file)
        self._p1.start()
        self._p2.start()
        self._p3.start()
        self._p4.start()
        self._p5.start()

    def tearDown(self) -> None:
        self._p1.stop()
        self._p2.stop()
        self._p3.stop()
        self._p4.stop()
        self._p5.stop()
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

    async def test_stream_checkpoint_25_50_75_drop_salvage_and_resume_chaos(self) -> None:
        full_text = (
            "PART_1_HEADER: thiết kế khung xử lý chunking an toàn. "
            "PART_2_MIDDLE: lưu cursor_offset và input_hash sau từng chặng. "
            "PART_3_TAIL: nối tiếp bằng model Tự động không lặp đoạn cũ. "
            "PART_4_END: kiểm chứng bằng unittest và git diff."
        )
        drops = [
            (0.25, client.GeminiTimeoutError("read timed out at 25%")),
            (0.50, client.APIError("Status: 502 Bad Gateway at 50%")),
            (0.75, ConnectionResetError("connection reset at 75%")),
        ]
        prior_cp_id = ""
        for frac, exc in drops:
            cut = int(len(full_text) * frac)
            chunk = full_text[:cut]

            async def _chaos_chat(**kwargs):
                cb = kwargs.get("stream_chunk_cb")
                on_retry = kwargs.get("on_retry")
                if cb:
                    cb(chunk, "Đang suy luận...")
                if on_retry:
                    # Simulate transient retry clearing live current_partial_text
                    on_retry(1, exc)
                raise exc

            with (
                self.subTest(drop_frac=frac),
                mock.patch.object(mcp_server, "_call_bridge_chat", side_effect=_chaos_chat),
            ):
                res = await mcp_server.app_direct_chat(
                    message="Thực hiện nâng cấp P0 cho Neon stream",
                    model="gemini-neon",
                    sync_transcript=False,
                    resume_checkpoint_id=prior_cp_id,
                )
                self.assertTrue(res.is_error)
                sc = res.structured_content
                self.assertFalse(sc["ok"])
                self.assertTrue(sc["can_resume"])
                self.assertEqual(sc["recommended_fallback"], "auto")
                self.assertTrue(sc["checkpoint_id"])
                self.assertTrue(sc["input_hash"])
                self.assertGreaterEqual(sc["cursor_offset"], cut)
                self.assertIn(chunk[:30], sc["partial_output"])
                if prior_cp_id:
                    self.assertEqual(sc["checkpoint_id"], prior_cp_id)
                prior_cp_id = sc["checkpoint_id"]

        # Cross-session resume MUST be rejected (strict isolation)
        other_row = [{"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST>other</USER_REQUEST>"}]
        self._write_lines(self.compact_log, other_row)
        cross = await mcp_server.app_resume_stream_checkpoint(
            checkpoint_id=prior_cp_id,
            conversation_id=self.cid,
            sync_transcript=True,
        )
        self.assertTrue(cross.is_error)

        # Resume in original standalone scope falls back to 'auto' and stitches overlapping seam cleanly
        overlap_start = max(0, int(len(full_text) * 0.75) - 24)
        continuation = full_text[overlap_start:]
        seen_resume_args = {}

        async def _resume_ok(**kwargs):
            seen_resume_args.update(kwargs)
            return {
                "text": continuation,
                "model": "auto",
                "thoughts": "",
                "citations": [],
                "images": [],
            }

        with mock.patch.object(mcp_server, "_call_bridge_chat", side_effect=_resume_ok):
            res_ok = await mcp_server.app_resume_stream_checkpoint(
                checkpoint_id=prior_cp_id,
                sync_transcript=False,
                fallback_to_auto=True,
            )
        self.assertFalse(res_ok.is_error)
        sc_ok = res_ok.structured_content
        self.assertEqual(seen_resume_args.get("model"), "auto")
        self.assertEqual(sc_ok["model"], "auto")
        self.assertEqual(sc_ok["fallback_from"], "gemini-neon")
        self.assertEqual(sc_ok["resumed_from_checkpoint"], prior_cp_id)
        self.assertEqual(sc_ok["reply"], full_text)

        # Listed checkpoint is now marked completed
        listed = await mcp_server.app_stream_checkpoints(sync_transcript=False)
        self.assertFalse(listed.is_error)
        cp_entry = next(c for c in listed.structured_content["checkpoints"] if c["checkpoint_id"] == prior_cp_id)
        self.assertEqual(cp_entry["status"], "completed")

    def test_stream_checkpoint_chunk_dedup_by_input_hash(self) -> None:
        cp_id = "cp_chunk_dedup"
        ih = stream_checkpoint.compute_input_hash("standalone", "gemini-neon", "msg")
        s1 = stream_checkpoint.checkpoint_store.save_chunk_progress(
            cp_id, "standalone", ih, "gemini-neon", 0, "file_a.py", "ALPHA_CHUNK_DATA_123"
        )
        s2 = stream_checkpoint.checkpoint_store.save_chunk_progress(
            cp_id, "standalone", ih, "gemini-neon", 0, "file_a.py", "ALPHA_CHUNK_DATA_123"
        )
        self.assertEqual(len(s1["completed_chunks"]), 1)
        self.assertEqual(len(s2["completed_chunks"]), 1)
        self.assertEqual(s2["partial_output"], "ALPHA_CHUNK_DATA_123")
        self.assertEqual(s2["cursor_offset"], len("ALPHA_CHUNK_DATA_123"))

        # Distinct chunk appends cleanly
        s3 = stream_checkpoint.checkpoint_store.save_chunk_progress(
            cp_id, "standalone", ih, "gemini-neon", 1, "file_b.py", "_BETA_CHUNK_DATA"
        )
        self.assertEqual(len(s3["completed_chunks"]), 2)
        self.assertEqual(s3["partial_output"], "ALPHA_CHUNK_DATA_123_BETA_CHUNK_DATA")

        # Secret redaction enforced on save
        s_sec = stream_checkpoint.checkpoint_store.save_interrupted(
            conv_key="standalone",
            input_hash=ih,
            model="gemini-neon",
            original_message="run",
            partial_output="token=sk-1234567890abcdefghijklmnop",
            error="api_key=AIzaSy1234567890abcdef123456",
        )
        self.assertNotIn("sk-1234567890abcdefghijklmnop", s_sec["partial_output"])
        self.assertNotIn("AIzaSy1234567890abcdef123456", s_sec["error"])
        self.assertIn("[REDACTED]", s_sec["partial_output"])

    def test_neon_context_48_7_preflight_python_js_parity(self) -> None:
        case = {
            "action": "direct_chat",
            "selected_model": "gemini-neon",
            "thinking_level": "medium",
            "prompt_text": "Kiểm tra phân rã chặng P0",
            "context_health": {
                "usage_pct": 48.7,
                "estimated_tokens": 194800,
                "ceiling_tokens": 400000,
                "active_steps": 38,
                "checkpoint_count": 0,
                "threshold_pct": 75,
                "near_limit": False,
                "level": "ok",
            },
            "sync_transcript": True,
        }
        py_res = routing_advisor.evaluate_routing_risk(**case)
        js_res = _run_js_advisor(case)
        self.assertTrue(py_res["should_confirm"])
        self.assertEqual(py_res["recommended_option_id"], "switch_model_and_run")
        self.assertIn("long_running_stream_risk", {r["code"] for r in py_res["risks"]})
        self.assertEqual(py_res["should_confirm"], js_res["should_confirm"])
        self.assertEqual(py_res["overall_level"], js_res["overall_level"])
        self.assertEqual(py_res["recommended_option_id"], js_res["recommended_option_id"])
        self.assertEqual(py_res["pill_risk_summary"], js_res["pill_risk_summary"])
        self.assertEqual(py_res["snooze_key"], js_res["snooze_key"])
        self.assertEqual(
            [r["code"] for r in py_res["risks"]],
            [r["code"] for r in js_res["risks"]],
        )
        self.assertEqual(
            [o["id"] for o in py_res["options"]],
            [o["id"] for o in js_res["options"]],
        )

        # Standalone neon guard helper check at 48.7%
        guard = stream_checkpoint.evaluate_neon_stream_preflight(
            selected_model="gemini-neon",
            context_health=case["context_health"],
            degraded_models=["gemini-neon"],
        )
        self.assertTrue(guard["is_neon"])
        self.assertTrue(guard["context_high"])
        self.assertTrue(guard["upstream_degraded"])
        self.assertTrue(guard["should_guard"])
        self.assertEqual(guard["recommended_fallback"], "auto")
        self.assertIn("context_above_45pct", guard["preflight_flags"])
        self.assertIn("neon_upstream_degraded", guard["preflight_flags"])

    def test_neon_high_clean_session_no_false_positive_and_parity(self) -> None:
        clean_case = {
            "action": "direct_chat",
            "selected_model": "gemini-neon",
            "thinking_level": "high",
            "prompt_text": "Xin chào, kiểm tra ngắn.",
            "context_health": {
                "usage_pct": 5.0,
                "estimated_tokens": 20000,
                "ceiling_tokens": 400000,
                "active_steps": 2,
                "checkpoint_count": 0,
                "threshold_pct": 75,
                "near_limit": False,
                "level": "ok",
            },
            "sync_transcript": True,
        }
        py_clean = routing_advisor.evaluate_routing_risk(**clean_case)
        js_clean = _run_js_advisor(clean_case)
        self.assertFalse(py_clean["should_confirm"])
        self.assertEqual(py_clean["overall_level"], "ok")
        self.assertEqual(py_clean["risks"], [])
        self.assertEqual(py_clean["pill_risk_summary"], "")
        self.assertEqual(py_clean["should_confirm"], js_clean["should_confirm"])
        self.assertEqual(py_clean["overall_level"], js_clean["overall_level"])
        self.assertEqual(py_clean["risks"], js_clean["risks"])
        self.assertEqual(py_clean["pill_risk_summary"], js_clean["pill_risk_summary"])
        self.assertEqual(py_clean["snooze_key"], js_clean["snooze_key"])

        long_case = {
            **clean_case,
            "prompt_text": "x" * 2500,
        }
        py_long = routing_advisor.evaluate_routing_risk(**long_case)
        js_long = _run_js_advisor(long_case)
        self.assertTrue(py_long["should_confirm"])
        self.assertEqual(py_long["overall_level"], "warn")
        self.assertEqual(py_long["recommended_option_id"], "switch_model_and_run")
        lr = next(r for r in py_long["risks"] if r["code"] == "long_running_stream_risk")
        self.assertEqual(lr["severity"], "medium")
        self.assertEqual(py_long["should_confirm"], js_long["should_confirm"])
        self.assertEqual(py_long["overall_level"], js_long["overall_level"])
        self.assertEqual(py_long["recommended_option_id"], js_long["recommended_option_id"])
        self.assertEqual(py_long["pill_risk_summary"], js_long["pill_risk_summary"])
        self.assertEqual(py_long["snooze_key"], js_long["snooze_key"])
        self.assertEqual(
            [r["code"] for r in py_long["risks"]],
            [r["code"] for r in js_long["risks"]],
        )
        self.assertEqual(
            [r["reason"] for r in py_long["risks"]],
            [r["reason"] for r in js_long["risks"]],
        )

    async def test_warn_heavy_host_burn_pref_persistence_and_suppression(self) -> None:
        self.assertTrue(client.load_panel_prefs()["warn_heavy_host_burn"])
        save_off = await mcp_server.app_save_prefs(warn_heavy_host_burn=False)
        self.assertFalse(save_off.structured_content["prefs"]["warn_heavy_host_burn"])
        self.assertFalse(client.load_panel_prefs()["warn_heavy_host_burn"])

        heavy_hm = {
            "raw_model": "gemini-4-neon-high",
            "family": "neon",
            "effort": "high",
            "label": "Gemini Neon",
            "panel_model": "gemini-neon",
            "mapped": True,
            "is_heavy_host": True,
        }
        outline = "Dàn ý kiến trúc tổng thể: " + ("chi tiết bước triển khai, " * 10)
        for action in ("send_agent", "forward_agent"):
            with self.subTest(action=action):
                case = {
                    "action": action,
                    "selected_model": "auto",
                    "thinking_level": "medium",
                    "prompt_text": outline,
                    "host_mode": heavy_hm,
                    "prefs": {"warn_heavy_host_burn": False},
                }
                py_res = routing_advisor.evaluate_routing_risk(**case)
                js_res = _run_js_advisor(case)
                self.assertNotIn("heavy_host_quota_burn", {r["code"] for r in py_res["risks"]})
                self.assertNotIn("heavy_host_quota_burn", {r["code"] for r in js_res["risks"]})
                self.assertEqual(
                    [r["code"] for r in py_res["risks"]],
                    [r["code"] for r in js_res["risks"]],
                )

        save_on = await mcp_server.app_save_prefs(warn_heavy_host_burn=True)
        self.assertTrue(save_on.structured_content["prefs"]["warn_heavy_host_burn"])
        self.assertTrue(client.load_panel_prefs()["warn_heavy_host_burn"])

    async def test_mirror_mode_persistence_and_helium_recycle_no_cascade(self) -> None:
        self.assertTrue(client.load_panel_prefs()["mirror_mode"])
        off_res = await mcp_server.app_save_prefs(mirror_mode=False)
        self.assertFalse(off_res.structured_content["prefs"]["mirror_mode"])
        self.assertFalse(client.load_panel_prefs()["mirror_mode"])
        on_res = await mcp_server.app_save_prefs(mirror_mode=True)
        self.assertTrue(on_res.structured_content["prefs"]["mirror_mode"])
        self.assertTrue(client.load_panel_prefs()["mirror_mode"])

        case = {
            "action": "direct_chat",
            "selected_model": "gemini-helium",
            "thinking_level": "high",
            "prompt_text": "Kiểm tra kết nối idle",
            "client_health": {
                "needs_recycle": True,
                "cookie_rotation_risk": False,
                "client_idle_sec": 340,
            },
            "sync_transcript": True,
        }
        py_res = routing_advisor.evaluate_routing_risk(**case)
        js_res = _run_js_advisor(case)
        self.assertEqual([r["code"] for r in py_res["risks"]], ["client_connection_risk"])
        self.assertEqual(
            [r["code"] for r in py_res["risks"]],
            [r["code"] for r in js_res["risks"]],
        )
        self.assertEqual(py_res["pill_risk_summary"], js_res["pill_risk_summary"])
        self.assertEqual(py_res["overall_level"], js_res["overall_level"])
        self.assertEqual(py_res["snooze_key"], js_res["snooze_key"])

    def test_per_model_thinking_effort_profiles_and_parsing(self) -> None:
        # Neon supports 4 efforts including Extra High
        neon_xh = host_sync.parse_model_id("Gemini Neon (Extra High)")
        self.assertEqual(neon_xh["family"], "neon")
        self.assertEqual(neon_xh["effort"], "xhigh")
        self.assertEqual(neon_xh["effort_label"], "Rất cao")
        self.assertEqual(neon_xh["supported_efforts"], ["low", "medium", "high", "xhigh"])
        self.assertTrue(neon_xh["is_heavy_host"])
        self.assertTrue(neon_xh["is_high_effort_host"])
        self.assertEqual(neon_xh["recommended_lower_effort"], "medium")

        # Carbon supports 3 efforts (no Extra High)
        carbon_h = host_sync.parse_model_id("Gemini Carbon (High)")
        self.assertEqual(carbon_h["family"], "carbon")
        self.assertEqual(carbon_h["supported_efforts"], ["low", "medium", "high"])
        self.assertTrue(carbon_h["is_heavy_host"])
        self.assertTrue(carbon_h["is_high_effort_host"])

        # Helium / Hydrogen are light models, but High/Extra High still flag is_high_effort_host
        helium_h = host_sync.parse_model_id("gemini-4-helium-high")
        self.assertEqual(helium_h["family"], "helium")
        self.assertEqual(helium_h["supported_efforts"], ["low", "medium", "high", "xhigh"])
        self.assertFalse(helium_h["is_heavy_host"])
        self.assertTrue(helium_h["is_high_effort_host"])

        hydrogen_xh = host_sync.parse_model_id("Gemini Hydrogen (Extra High)")
        self.assertEqual(hydrogen_xh["family"], "hydrogen")
        self.assertEqual(hydrogen_xh["effort"], "xhigh")
        self.assertFalse(hydrogen_xh["is_heavy_host"])
        self.assertTrue(hydrogen_xh["is_high_effort_host"])

        # Helium Medium & Neon Low do NOT flag is_high_effort_host
        self.assertFalse(host_sync.parse_model_id("gemini-helium-medium")["is_high_effort_host"])
        neon_low = host_sync.parse_model_id("gemini-4-neon-low")
        self.assertTrue(neon_low["is_heavy_host"])
        self.assertFalse(neon_low["is_high_effort_host"])

        # Orchestrator detected as orchestrator (not neon) and has no standalone effort menu
        orch = host_sync.parse_model_id("Orchestrator Gemini Neon High")
        self.assertEqual(orch["family"], "orchestrator")
        self.assertTrue(orch["is_heavy_host"])
        self.assertEqual(orch["supported_efforts"], [])
        self.assertFalse(orch["is_high_effort_host"])

    def test_high_host_thinking_burn_and_lower_thinking_option_parity(self) -> None:
        helium_high = host_sync.parse_model_id("gemini-4-helium-high")
        carbon_high = host_sync.parse_model_id("Gemini Carbon (High)")

        # 1. Light model + High thinking on send_agent/forward_agent -> high_host_thinking_burn (NOT on direct_chat)
        for action in ("send_agent", "forward_agent"):
            case = {
                "action": action,
                "selected_model": "auto",
                "thinking_level": "medium",
                "prompt_text": "```diff\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-1\n+2\n```",
                "host_mode": helium_high,
            }
            py_res = routing_advisor.evaluate_routing_risk(**case)
            js_res = _run_js_advisor(case)
            self.assertEqual([r["code"] for r in py_res["risks"]], ["high_host_thinking_burn"])
            self.assertEqual([r["code"] for r in py_res["risks"]], [r["code"] for r in js_res["risks"]])
            self.assertEqual([o["id"] for o in py_res["options"]], [o["id"] for o in js_res["options"]])
            self.assertEqual(py_res["recommended_option_id"], js_res["recommended_option_id"])
            self.assertEqual(py_res["pill_risk_summary"], js_res["pill_risk_summary"])
            self.assertIn("Low / Medium / High / Extra High", py_res["risks"][0]["reason"])

        # direct_chat must NEVER trigger high_host_thinking_burn
        dc_res = routing_advisor.evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="medium",
            prompt_text="Hỏi đáp nhanh",
            host_mode=helium_high,
        )
        self.assertNotIn("high_host_thinking_burn", {r["code"] for r in dc_res["risks"]})

        # Carbon High mentions its exact 3-level profile (no Extra High)
        carb_res = routing_advisor.evaluate_routing_risk(
            action="send_agent",
            selected_model="auto",
            thinking_level="medium",
            prompt_text="Áp patch nhỏ",
            host_mode=carbon_high,
        )
        burn = next(r for r in carb_res["risks"] if r["code"] == "heavy_host_quota_burn")
        self.assertIn("Low / Medium / High)", burn["reason"])
        self.assertNotIn("Extra High", burn["reason"])

        # 2. Panel Web direct_chat with high thinking under pressure offers lower_thinking_and_run
        panel_cases = [
            {
                "action": "direct_chat",
                "selected_model": "gemini-helium",
                "thinking_level": "high",
                "prompt_text": "Phân tích log dài",
                "client_health": {"needs_recycle": False, "cookie_rotation_risk": True},
            },
            {
                "action": "direct_chat",
                "selected_model": "gemini-neon",
                "thinking_level": "high",
                "prompt_text": "x" * 2500,
            },
        ]
        for case in panel_cases:
            py_res = routing_advisor.evaluate_routing_risk(**case)
            js_res = _run_js_advisor(case)
            py_opts = [o["id"] for o in py_res["options"]]
            js_opts = [o["id"] for o in js_res["options"]]
            self.assertIn("lower_thinking_and_run", py_opts)
            self.assertEqual(py_opts, js_opts)
            self.assertEqual(py_res["recommended_option_id"], js_res["recommended_option_id"])
            if case["selected_model"] == "gemini-helium":
                self.assertEqual(py_res["recommended_option_id"], "lower_thinking_and_run")

    def test_host_mode_bar_renders_thinking_downgrade_badge_per_model(self) -> None:
        scenario = """
const sb = makeHarness();
vm.runInContext(appCode, sb);
const out = vm.runInContext(`(() => {
  const runCase = (hm, heavySteps) => {
    state.syncTranscript = true;
    state.pinnedConversationId = "11111111-2222-3333-4444-555555555555";
    state.hostMode = hm;
    state.contextHealth = { usage_pct: 43, estimated_tokens: 172000, ceiling_tokens: 400000, active_steps: 12, level: "ok", near_limit: false };
    state.sessionTelemetry = { transcript_metrics: { heavy_steps: heavySteps }, diagnostics: {} };
    state.prefs.warn_heavy_host_burn = true;
    renderHostModeBar();
    return document.getElementById("hostModeBar").innerHTML;
  };
  return {
    heliumHigh: runCase({ raw_model: "gemini-4-helium-high", family: "helium", label: "Gemini Helium", effort: "high", effort_label: "Cao", panel_model: "gemini-helium", panel_thinking: "high", mapped: true, is_heavy_host: false }, 0),
    neonXHigh: runCase({ raw_model: "Gemini Neon (Extra High)", family: "neon", label: "Gemini Neon", effort: "xhigh", effort_label: "Rất cao", panel_model: "gemini-neon", panel_thinking: "high", mapped: true, is_heavy_host: true }, 2),
    carbonHigh: runCase({ raw_model: "Gemini Carbon (High)", family: "carbon", label: "Gemini Carbon", effort: "high", effort_label: "Cao", panel_model: "auto", panel_thinking: "high", mapped: false, is_heavy_host: true }, 2),
    heliumMedium: runCase({ raw_model: "gemini-4-helium-medium", family: "helium", label: "Gemini Helium", effort: "medium", effort_label: "Trung bình", panel_model: "gemini-helium", panel_thinking: "medium", mapped: true, is_heavy_host: false }, 0),
  };
})()`, sb);
process.stdout.write(JSON.stringify(out));
"""
        res = _run_app_js_scenario(scenario)
        self.assertIn("Thinking Cao · Hạ → Medium/Low", res["heliumHigh"])
        self.assertIn("4 mức Thinking effort (Low / Medium / High / Extra High)", res["heliumHigh"])
        self.assertNotIn("Host nặng · Hạ AGY", res["heliumHigh"])

        self.assertIn("Host nặng · Hạ AGY → Helium/Hydrogen", res["neonXHigh"])
        self.assertIn("Thinking Rất cao · Hạ → Medium/Low", res["neonXHigh"])
        self.assertIn("4 mức Thinking effort (Low / Medium / High / Extra High)", res["neonXHigh"])

        self.assertIn("3 mức Thinking effort (Low / Medium / High)", res["carbonHigh"])
        self.assertNotIn("Extra High", res["carbonHigh"])

        self.assertNotIn("Thinking ", res["heliumMedium"])
        self.assertNotIn("Host nặng", res["heliumMedium"])

        # Also verify second-brain runtime block for light model + High thinking
        rt = {
            "conversation_id": self.cid,
            "model_label": "Gemini Helium (Cao)",
            "effort": "high",
            "effort_label": "Cao",
            "recommended_lower_effort": "medium",
            "is_heavy_host": False,
            "is_high_effort_host": True,
            "is_coordinator": False,
            "run_status": "IDLE",
            "has_waiting_steps": False,
            "context_used_tokens": 40000,
            "context_remaining_tokens": 360000,
            "context_ceiling_tokens": 400000,
            "context_usage_pct": 10.0,
            "session_tokens_total": {"fresh_input": 1000, "cache_read": 2000, "output": 300, "heavy_steps": 0},
        }
        block = host_sync.format_host_runtime_block(rt)
        self.assertIn("hạ Thinking effort AGY xuống Medium/Low", block)


if __name__ == "__main__":
    unittest.main()
