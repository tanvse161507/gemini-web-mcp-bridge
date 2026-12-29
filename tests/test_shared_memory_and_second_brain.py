import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gemini2anti import (
    client,
    delegation_policy as dp,
    host_sync,
    mcp_server,
    routing_advisor,
    session_context,
    transcript_reader,
    web_context_budget as wcb,
)
from tests.test_ui_resilience import _run_app_js_scenario


class TestSharedMemoryAndSecondBrain(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.antigravity_root = self.root / "antigravity"
        self.brain_dir = self.antigravity_root / "brain"
        self.ann_dir = self.antigravity_root / "annotations"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.ann_dir.mkdir(parents=True, exist_ok=True)

        self.state_file = self.root / "panel_state.json"
        self.chats_file = self.root / "panel_chats.json"
        self.ws_file = self.root / "panel_workspaces.json"
        self.digests_file = self.root / "panel_digests.json"
        self.shared_mem_file = self.root / "panel_shared_memory.json"

        self.cid = "11111111-2222-3333-4444-555555555555"
        self.cid2 = "66666666-7777-8888-9999-aaaaaaaaaaaa"
        self.cid3 = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"

        self._make_user_conv(self.cid)
        self._make_user_conv(self.cid2)

        host_sync._CONTEXT_HEALTH_CACHE.clear()
        host_sync._SESSION_TELEMETRY_CACHE.clear()

        self._patches = [
            mock.patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir),
            mock.patch.object(session_context, "BRAIN_DIR", self.brain_dir),
            mock.patch.object(client, "_PANEL_STATE_FILE", self.state_file),
            mock.patch.object(client, "_PANEL_CHATS_FILE", self.chats_file),
            mock.patch.object(client, "_PANEL_WORKSPACES_FILE", self.ws_file),
            mock.patch.object(wcb, "_PANEL_DIGESTS_FILE", self.digests_file),
            mock.patch.object(wcb, "_PANEL_SHARED_MEMORY_FILE", self.shared_mem_file),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        host_sync._CONTEXT_HEALTH_CACHE.clear()
        host_sync._SESSION_TELEMETRY_CACHE.clear()
        self._tmp.cleanup()

    def _make_user_conv(self, cid: str, rows=None) -> Path:
        log_dir = self.brain_dir / cid / ".system_generated" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        tp = log_dir / "transcript.jsonl"
        default_rows = rows or [
            {
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "step_index": 0,
                "content": "<USER_REQUEST>Khoi tao phien</USER_REQUEST>",
            }
        ]
        tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in default_rows) + "\n", encoding="utf-8")
        return tp

    def _create_summaries_db(self, rows) -> None:
        db_path = self.antigravity_root / "conversation_summaries.db"
        con = sqlite3.connect(db_path)
        con.execute(
            """
            CREATE TABLE conversation_summaries (
                conversation_id TEXT PRIMARY KEY,
                title TEXT,
                project_id TEXT,
                workspace_uris TEXT,
                pinned INTEGER,
                non_top_level INTEGER DEFAULT 0,
                parent_conversation_id TEXT DEFAULT '',
                status TEXT,
                not_fully_idle INTEGER,
                has_waiting_steps INTEGER,
                killed INTEGER,
                step_count INTEGER,
                agent_name TEXT,
                coordinator INTEGER
            )
            """
        )
        for r in rows:
            con.execute(
                """
                INSERT INTO conversation_summaries
                (conversation_id, title, project_id, workspace_uris, pinned, status,
                 not_fully_idle, has_waiting_steps, killed, step_count, agent_name, coordinator)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                r,
            )
        con.commit()
        con.close()

    async def test_shared_memory_rev_delta_pull_full_turn_and_search(self) -> None:
        # 1. Record a Panel turn (0 AGY tokens) -> rev=1, agy_last_rev=0 -> badge has_unread=True
        long_answer = (
            "Chốt: Dùng panel_shared_memory.json với rev tăng đơn điệu.\n"
            "Bước tiếp theo: Thêm tool gemini_web_sync_memory.\n"
            + ("Chi tiết thiết kế patch và kiểm thử đầy đủ. " * 90)
        )
        # Also persist full text in panel_chats_history.json via client helper
        await client.async_append_panel_chat_exchange(
            self.cid,
            {"role": "user", "text": "Thiết kế Shared Memory + rev", "ts": 1000},
            {"role": "assistant", "text": long_answer, "ts": 1001},
        )
        tstate = await client.async_list_panel_chat_threads(self.cid)
        tid = tstate["active_thread_id"]

        rec1 = await wcb.async_record_shared_memory_turn(
            self.cid,
            source="panel",
            question="Thiết kế Shared Memory + rev",
            answer=long_answer,
            inspected_items=[{"kind": "file", "target": "gemini2anti/web_context_budget.py"}],
            last_step_index=12,
            thread_id=tid,
            msg_ts=1001,
            model="gemini-neon",
            patch_readiness="patch_ready",
            target_files=["gemini2anti/mcp_server.py"],
        )
        self.assertEqual(rec1["rev"], 1)
        self.assertEqual(rec1["cursors"]["agy_last_rev"], 0)
        self.assertEqual(rec1["cursors"]["web_last_step_index"], 12)
        self.assertTrue(any("panel_shared_memory.json" in d["text"] for d in rec1["summary_state"]["decisions"]))
        self.assertIn("gemini_web_sync_memory", rec1["summary_state"]["next_action"])

        badge = await wcb.async_get_shared_memory_sync_badge(self.cid)
        self.assertTrue(badge["has_unread"])
        self.assertEqual(badge["delta_count"], 1)
        self.assertEqual(badge["current_rev"], 1)
        self.assertEqual(badge["agy_last_rev"], 0)

        # 2. AGY calls gemini_web_sync_memory(mode="delta") -> pulls rev 1 and advances agy_last_rev=1
        delta_txt = await mcp_server.gemini_web_sync_memory(
            conversation_id=self.cid,
            mode="delta",
        )
        self.assertIn("WebSync Delta", delta_txt)
        self.assertIn("rev 0 → 1", delta_txt)
        self.assertIn("t_0001", delta_txt)
        self.assertIn("panel_shared_memory.json", delta_txt)

        badge_after = await wcb.async_get_shared_memory_sync_badge(self.cid)
        self.assertFalse(badge_after["has_unread"])
        self.assertEqual(badge_after["delta_count"], 0)
        self.assertEqual(badge_after["agy_last_rev"], 1)

        # Calling delta again returns ultra-compact 1-line no-op
        delta_noop = await mcp_server.gemini_web_sync_memory(
            conversation_id=self.cid,
            mode="delta",
        )
        self.assertIn("Không có lượt Panel mới", delta_noop)
        self.assertLess(len(delta_noop), 120)

        # 3. mode="full_turn" retrieves verbatim text from panel_chats_history.json without rewinding agy_last_rev
        full_txt = await mcp_server.gemini_web_sync_memory(
            conversation_id=self.cid,
            mode="full_turn",
            turn_id="t_0001",
        )
        self.assertIn("WebSync Full Turn | t_0001", full_txt)
        self.assertIn("Chi tiết thiết kế patch", full_txt)
        self.assertEqual((await wcb.async_load_shared_memory(self.cid))["cursors"]["agy_last_rev"], 1)

        # 4. mode="search" strictly scoped to pinned cid (never leaks cid2)
        await wcb.async_record_shared_memory_turn(
            self.cid2,
            source="panel",
            question="Secret project ZETA",
            answer="Chốt: Dự án ZETA riêng biệt hoàn toàn.",
        )
        s_ok = await mcp_server.gemini_web_sync_memory(
            conversation_id=self.cid,
            mode="search",
            query="panel_shared_memory",
        )
        self.assertIn("WebSync Search", s_ok)
        self.assertIn("panel_shared_memory", s_ok)
        s_iso = await mcp_server.gemini_web_sync_memory(
            conversation_id=self.cid,
            mode="search",
            query="ZETA",
        )
        self.assertIn("Không tìm thấy", s_iso)

    async def test_mcp_source_does_not_create_false_websync_badge(self) -> None:
        # When AGY calls gemini_web_ask/chat (source="mcp") with no prior unread Panel turns,
        # AGY already received the answer -> badge must stay synced (delta_count=0).
        await wcb.async_record_shared_memory_turn(
            self.cid,
            source="mcp",
            question="Hỏi qua MCP tool",
            answer="Trả lời trực tiếp cho AGY",
        )
        badge = await wcb.async_get_shared_memory_sync_badge(self.cid)
        self.assertFalse(badge["has_unread"])
        self.assertEqual(badge["delta_count"], 0)
        self.assertEqual(badge["agy_last_rev"], 1)

    async def test_revert_keeps_rev_monotonic_and_hides_superseded_turn(self) -> None:
        await wcb.async_record_shared_memory_turn(
            self.cid,
            source="panel",
            question="Lượt sẽ hoàn tác",
            answer="Nội dung cũ bị bỏ",
            thread_id="th_1",
            msg_ts=2001,
        )
        self.assertEqual((await wcb.async_load_shared_memory(self.cid))["rev"], 1)
        await wcb.async_mark_shared_memory_turns_superseded(
            self.cid,
            from_msg_ts=2001,
            thread_id="th_1",
        )
        mem = await wcb.async_load_shared_memory(self.cid)
        # Monotonic rev increased to 2, never decreased!
        self.assertEqual(mem["rev"], 2)
        self.assertTrue(mem["turns"][0]["superseded"])
        # Unread badge drops to 0 since the reverted turn is superseded
        badge = await wcb.async_get_shared_memory_sync_badge(self.cid)
        self.assertEqual(badge["delta_count"], 0)

    async def test_handover_clone_and_auto_inherit_survive_deleting_old_session(self) -> None:
        await wcb.async_record_shared_memory_turn(
            self.cid,
            source="panel",
            question="Chốt kiến trúc v2",
            answer="Chốt: Giữ Web làm Brain, hạ AGY sang Helium Medium.",
            inspected_items=[{"kind": "file", "target": "gemini2anti/host_sync.py"}],
        )
        # Scenario 1: Handover clone -> rev=1, agy_last_rev=1 (no redundant pull)
        cloned = await wcb.async_clone_shared_memory_for_handover(self.cid, self.cid2)
        self.assertEqual(cloned["rev"], 1)
        self.assertEqual(cloned["cursors"]["agy_last_rev"], 1)
        self.assertEqual(cloned["inherited_from"], self.cid)
        self.assertFalse((await wcb.async_get_shared_memory_sync_badge(self.cid2))["has_unread"])

        # Delete old session directory from Antigravity brain -> cid2 STILL retains full decisions!
        import shutil
        shutil.rmtree(self.brain_dir / self.cid)
        mem2 = await wcb.async_load_shared_memory(self.cid2)
        self.assertTrue(any("Helium Medium" in d["text"] for d in mem2["summary_state"]["decisions"]))

        # Scenario 3: Manual + New Conversation with conversation://<old_cid> reference
        # STILL inherits summary_state from panel_shared_memory.json even after brain/<old_cid> was deleted!
        self._make_user_conv(
            self.cid3,
            rows=[
                {
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "step_index": 0,
                    "content": (
                        f"<USER_REQUEST>Bàn giao từ [Phiên cũ](conversation://{self.cid})</USER_REQUEST>"
                    ),
                }
            ],
        )
        inherited = wcb.try_auto_inherit_shared_memory(
            self.cid3,
            f"Bàn giao từ [Phiên cũ](conversation://{self.cid})",
        )
        self.assertEqual(inherited["inherited_from"], self.cid)
        self.assertEqual(inherited["rev"], 1)
        self.assertEqual(inherited["cursors"]["agy_last_rev"], 1)
        self.assertTrue(any("Helium Medium" in d["text"] for d in inherited["summary_state"]["decisions"]))

    def test_suppress_web_echo_compresses_sync_memory_output(self) -> None:
        big_sync_output = "[WebSync Delta | phiên #11111111]\n" + ("Nội dung dài đã có trên Panel. " * 30)
        self._make_user_conv(
            self.cid,
            rows=[
                {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST>làm tiếp</USER_REQUEST>"},
                {
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "content": "Đang kéo bộ nhớ chung",
                    "tool_calls": [
                        {
                            "name": "call_mcp_tool",
                            "args": {"ServerName": "gemini-web", "ToolName": "gemini_web_sync_memory"},
                        }
                    ],
                },
                {"source": "MODEL", "type": "GENERIC", "step_index": 2, "content": big_sync_output},
            ],
        )
        turns, _ = transcript_reader.read_conversation_turns(
            self.cid,
            min_step_index=-1,
            include_tools=True,
            suppress_web_echo=True,
        )
        tool_turn = next(t for t in turns if t["role"] == "Tool")
        self.assertIn("Kết quả Gemini Web MCP đã đồng bộ", tool_turn["text"])
        self.assertLess(len(tool_turn["text"]), 300)

    def test_compact_pill_and_websync_badge_python_js_parity(self) -> None:
        prefs = {
            "selected_model": "gemini-neon",
            "thinking_level": "high",
            "pill_permission": "medium",
            "command_overrides": {},
        }
        # Synced (delta_count=0) -> 0 extra characters vs None
        d_none = dp.build_pill_directive("gemini-neon", "high", "medium", {})
        d_zero = dp.build_pill_directive(
            "gemini-neon",
            "high",
            "medium",
            {},
            sync_badge={"conversation_id": self.cid, "current_rev": 3, "agy_last_rev": 3, "delta_count": 0},
        )
        self.assertEqual(d_none, d_zero)
        # Compact Pill is meaningfully shorter (< 620 chars base) to save AGY tokens on every turn
        self.assertLess(len(d_none["text"]), 620)

        # Unread Panel turns -> appends compact [WebSync: ...] line, NEVER truncated even with long Preflight
        badge = {"conversation_id": self.cid, "current_rev": 5, "agy_last_rev": 3, "delta_count": 2}
        adv = {
            "overall_level": "critical",
            "should_confirm": True,
            "pill_risk_summary": "Neon lỗi upstream; " + ("Cảnh báo rất dài " * 20),
            "snooze_key": "k",
        }
        d_sync = dp.build_pill_directive("gemini-neon", "high", "medium", {}, risk_context=adv, sync_badge=badge)
        self.assertLessEqual(len(d_sync["text"]), dp.MAX_PILL_DIRECTIVE_CHARS)
        self.assertIn(f'[WebSync: rev=5 (+2 lượt Panel mới). Gọi gemini_web_sync_memory(conversation_id="{self.cid}") nếu cần ngữ cảnh.]', d_sync["text"])

        # Verify byte-for-byte parity with JS buildPillDirectiveLocal
        js_scenario = f"""
const sb = makeHarness();
vm.runInContext(appCode, sb);
const out = sb.buildPillDirectiveLocal(
  {json.dumps(prefs, ensure_ascii=False)},
  {json.dumps(adv, ensure_ascii=False)},
  {json.dumps(badge, ensure_ascii=False)}
);
process.stdout.write(JSON.stringify(out));
"""
        js_out = _run_app_js_scenario(js_scenario)
        self.assertEqual(js_out["text"], d_sync["text"])
        self.assertEqual(js_out["label"], d_sync["label"])

    def test_second_brain_host_runtime_step0_exact_tokens_and_no_fake_data(self) -> None:
        # Step 0 <USER_SETTINGS_CHANGE> detected even before any PLANNER_RESPONSE
        self._make_user_conv(
            self.cid,
            rows=[
                {
                    "source": "USER_EXPLICIT",
                    "type": "USER_INPUT",
                    "step_index": 0,
                    "content": (
                        "<USER_REQUEST>Bắt đầu</USER_REQUEST>\n"
                        "<USER_SETTINGS_CHANGE>\n"
                        "The user changed setting `Model Selection` from None to Gemini Neon (High).\n"
                        "</USER_SETTINGS_CHANGE>"
                    ),
                }
            ],
        )
        hm0 = host_sync.read_host_mode(self.cid)
        self.assertIsNotNone(hm0)
        self.assertEqual(hm0["family"], "neon")
        self.assertEqual(hm0["effort"], "high")
        self.assertTrue(hm0["is_heavy_host"])
        self.assertEqual(hm0["source"], "user_settings_change")

        # Add PLANNER_RESPONSE with real input_tokens + cache_read_tokens + summaries DB row
        self._make_user_conv(
            self.cid,
            rows=[
                {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 0, "content": "<USER_REQUEST>Work</USER_REQUEST>"},
                {
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "step_index": 1,
                    "model": "gemini-4-neon-high",
                    "input_tokens": 2875,
                    "cache_read_tokens": 98007,
                    "output_tokens": 500,
                },
                {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 2, "content": "<USER_REQUEST>Next</USER_REQUEST>"},
            ],
        )
        self._create_summaries_db(
            [
                (
                    self.cid,
                    "Shared Memory Design",
                    "proj1",
                    "[]",
                    0,
                    "CASCADE_RUN_STATUS_RUNNING",
                    1,
                    0,
                    0,
                    3,
                    "cascade",
                    1,
                )
            ]
        )
        (self.ann_dir / f"{self.cid}.pbtxt").write_text("plan_execute: true\n", encoding="utf-8")

        host_sync._CONTEXT_HEALTH_CACHE.clear()
        ch = host_sync.read_context_health(self.cid)
        self.assertEqual(ch["context_source"], "exact_plus_delta")
        self.assertGreaterEqual(ch["estimated_tokens"], 100882)
        self.assertEqual(ch["remaining_tokens"], ch["ceiling_tokens"] - ch["estimated_tokens"])

        rt = host_sync.read_host_runtime_state(
            self.cid,
            web_quota={"current_5h": {"left_pct": 92}, "weekly": {"left_pct": 84}},
        )
        self.assertIsNotNone(rt)
        self.assertEqual(rt["run_status"], "RUNNING")
        self.assertTrue(rt["is_heavy_host"])
        self.assertTrue(rt["is_coordinator"])
        self.assertTrue(rt["plan_execute"])
        self.assertEqual(rt["quota_visibility"], "session_consumption_only")
        self.assertNotIn("view_usage_pct", rt)
        self.assertNotIn("turbo_enabled", rt)

        block = host_sync.format_host_runtime_block(rt)
        self.assertIn("[BỘ NÃO THỨ 2 · HOST AGY]", block)
        self.assertIn("RUNNING", block)
        self.assertIn("Helium/Hydrogen Medium", block)
        self.assertNotIn("hạ model Web", block)

    def test_heavy_host_advisor_targets_agy_model_only_not_web_model(self) -> None:
        heavy_hm = {
            "raw_model": "gemini-4-neon-high",
            "family": "neon",
            "effort": "high",
            "label": "Gemini Neon",
            "panel_model": "gemini-neon",
            "mapped": True,
            "is_heavy_host": True,
        }
        # direct_chat on Gemini Web must NEVER warn to downgrade Web model for AGY quota burn
        adv_web = routing_advisor.evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-helium",
            thinking_level="high",
            host_mode=heavy_hm,
        )
        self.assertFalse(any(r["code"] == "heavy_host_quota_burn" for r in adv_web["risks"]))

        # forward_agent warns specifically to downgrade Antigravity's model to Helium/Hydrogen
        adv_fwd = routing_advisor.evaluate_routing_risk(
            action="forward_agent",
            selected_model="gemini-neon",
            thinking_level="high",
            prompt_text="```diff\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-1\n+2\n```",
            host_mode=heavy_hm,
        )
        burn = next(r for r in adv_fwd["risks"] if r["code"] == "heavy_host_quota_burn")
        self.assertIn("Gemini Helium Medium", burn["reason"])
        self.assertIn("Hydrogen Medium", burn["reason"])

    def test_session_context_denylist_blocks_shared_memory_files(self) -> None:
        self.assertIn("panel_shared_memory.json", session_context._DENYLIST_EXACT_NAMES)
        self.assertIn("panel_digests.json", session_context._DENYLIST_EXACT_NAMES)


if __name__ == "__main__":
    unittest.main()
