import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from gemini2anti import client, host_sync, mcp_server, transcript_reader


class TestCompactGuard(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.brain_dir = Path(self._tmp.name) / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = Path(self._tmp.name) / "panel_state.json"
        self.cid = "11111111-2222-3333-4444-555555555555"
        self.log_dir = self.brain_dir / self.cid / ".system_generated" / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.full_log = self.log_dir / "transcript_full.jsonl"
        self.compact_log = self.log_dir / "transcript.jsonl"
        host_sync._CONTEXT_HEALTH_CACHE.clear()

        self._p1 = mock.patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir)
        self._p2 = mock.patch.object(client, "_PANEL_STATE_FILE", self.state_file)
        self._p1.start()
        self._p2.start()

    def tearDown(self) -> None:
        self._p1.stop()
        self._p2.stop()
        host_sync._CONTEXT_HEALTH_CACHE.clear()
        self._tmp.cleanup()

    def _write_lines(self, path: Path, rows) -> None:
        path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")

    def test_context_health_tracks_ceiling_checkpoint_reset_and_slash_literal(self) -> None:
        # ~1.3M chars (~325k tokens => ~81.3% of 400k ceiling => warn at 75%)
        big_chunk = "x" * 650_000
        rows = [
            {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 1, "content": "<USER_REQUEST>hi</USER_REQUEST>"},
            {"source": "MODEL", "type": "GENERIC", "step_index": 2, "content": big_chunk},
            {"source": "MODEL", "type": "GENERIC", "step_index": 3, "content": big_chunk},
        ]
        self._write_lines(self.full_log, rows)
        self._write_lines(self.compact_log, rows[:1])

        h = host_sync.read_context_health(self.cid, threshold_pct=75)
        self.assertIsNotNone(h)
        self.assertTrue(h["near_limit"])
        self.assertEqual(h["level"], "warn")
        self.assertEqual(h["checkpoint_count"], 0)
        self.assertEqual(h["active_steps"], 3)
        self.assertGreater(h["usage_pct"], 75.0)
        self.assertEqual(h["slash_literal_step"], -1)

        # IPC "/compact" treated as plain chat message (no SYSTEM:CHECKPOINT followed)
        rows.append({"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 4, "content": "<USER_REQUEST>/compact</USER_REQUEST>"})
        rows.append({"source": "MODEL", "type": "PLANNER_RESPONSE", "step_index": 5, "content": "Literal reply"})
        self._write_lines(self.full_log, rows)
        h_lit = host_sync.read_context_health(self.cid, threshold_pct=75)
        self.assertEqual(h_lit["slash_literal_step"], 4)

        # Real SYSTEM:CHECKPOINT resets active token count, increments checkpoint_count, clears slash_literal_step
        rows.append({"source": "SYSTEM", "type": "CHECKPOINT", "step_index": 6, "content": "# Resuming from a compaction"})
        rows.append({"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 7, "content": "<USER_REQUEST>after compact</USER_REQUEST>"})
        self._write_lines(self.full_log, rows)
        h_after = host_sync.read_context_health(self.cid, threshold_pct=75)
        self.assertEqual(h_after["checkpoint_count"], 1)
        self.assertEqual(h_after["last_checkpoint_step"], 6)
        self.assertEqual(h_after["active_steps"], 1)
        self.assertFalse(h_after["near_limit"])
        self.assertEqual(h_after["level"], "ok")
        self.assertEqual(h_after["slash_literal_step"], -1)

    def test_context_health_rejects_subagent_conversation(self) -> None:
        sub_cid = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
        sub_log = self.brain_dir / sub_cid / ".system_generated" / "logs" / "transcript.jsonl"
        sub_log.parent.mkdir(parents=True, exist_ok=True)
        self._write_lines(
            sub_log,
            [{"source": "SYSTEM", "type": "SYSTEM_MESSAGE", "step_index": 0, "content": "<Identity>Subagent</Identity>"}],
        )
        self.assertIsNone(host_sync.read_context_health(sub_cid, threshold_pct=75))

    async def test_mcp_tools_save_prefs_and_check_context_health(self) -> None:
        self._write_lines(
            self.full_log,
            [
                {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 1, "content": "<USER_REQUEST>hello</USER_REQUEST>"},
                {"source": "MODEL", "type": "PLANNER_RESPONSE", "step_index": 2, "content": "ok"},
            ],
        )
        self._write_lines(
            self.compact_log,
            [
                {"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 1, "content": "<USER_REQUEST>hello</USER_REQUEST>"},
            ],
        )

        save_res = await mcp_server.app_save_prefs(
            selected_model="auto",
            thinking_level="high",
            attach_pill=False,
            auto_compact_guard=False,
            compact_threshold_pct=60,
        )
        self.assertFalse(save_res.structured_content["prefs"]["auto_compact_guard"])
        self.assertEqual(save_res.structured_content["prefs"]["compact_threshold_pct"], 60)

        # Clamps out-of-range thresholds safely
        clamp_res = await mcp_server.app_save_prefs(
            auto_compact_guard=True,
            compact_threshold_pct=15,
        )
        self.assertTrue(clamp_res.structured_content["prefs"]["auto_compact_guard"])
        self.assertEqual(clamp_res.structured_content["prefs"]["compact_threshold_pct"], 40)

        health_res = await mcp_server.app_check_context_health(conversation_id=self.cid)
        self.assertTrue(health_res.structured_content["ok"])
        self.assertEqual(health_res.structured_content["context_health"]["conversation_id"], self.cid)
        self.assertEqual(health_res.structured_content["context_health"]["threshold_pct"], 40)

        sync_res = await mcp_server.app_sync_host(conversation_id=self.cid)
        self.assertTrue(sync_res.structured_content["ok"])
        self.assertEqual(sync_res.structured_content["context_health"]["conversation_id"], self.cid)

        bad_res = await mcp_server.app_check_context_health(conversation_id="auto")
        self.assertTrue(bad_res.is_error)

    async def test_app_build_session_handover_redacts_and_skips_system(self) -> None:
        ws_dir = Path(self._tmp.name) / "my_project"
        ws_dir.mkdir(parents=True, exist_ok=True)
        (ws_dir / "main.py").write_text("print('hi')\n", encoding="utf-8")

        rows = [
            {
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "step_index": 1,
                "content": "<USER_REQUEST>Triển khai handover với token=sk-1234567890abcdefghijklmnop</USER_REQUEST>",
            },
            {
                "source": "SYSTEM",
                "type": "SYSTEM_MESSAGE",
                "step_index": 2,
                "content": "TOP_SECRET_SYSTEM_PROMPT_SHOULD_NOT_LEAK",
            },
            {
                "source": "SYSTEM",
                "type": "CHECKPOINT",
                "step_index": 3,
                "content": "# Resuming from a compaction\nĐã sửa client.py và mcp_server.py với api_key=AIzaSy1234567890abcdef123456.",
            },
            {
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "step_index": 4,
                "content": "Hoàn tất bước chuẩn bị handover.",
            },
        ]
        self._write_lines(self.compact_log, rows)
        self._write_lines(self.full_log, rows)

        with mock.patch.object(client, "_PANEL_WORKSPACES_FILE", Path(self._tmp.name) / "panel_ws.json"):
            await client.async_save_session_workspaces(self.cid, [str(ws_dir)])
            res = await mcp_server.app_build_session_handover(conversation_id=self.cid)
            self.assertFalse(res.is_error)
            sc = res.structured_content
            self.assertTrue(sc["ok"])
            self.assertEqual(sc["old_conversation_id"], self.cid)
            md = sc["handover_markdown"]
            self.assertIn(f"conversation://{self.cid}", md)
            self.assertIn("Bàn giao ngữ cảnh gọn từ phiên", md)
            self.assertIn("Đã sửa client.py và mcp_server.py", md)
            self.assertNotIn("Resuming from a compaction", md)
            self.assertNotIn("TOP_SECRET_SYSTEM_PROMPT_SHOULD_NOT_LEAK", md)
            self.assertNotIn("sk-1234567890abcdefghijklmnop", md)
            self.assertNotIn("AIzaSy1234567890abcdef123456", md)
            self.assertIn("[REDACTED]", md)
            self.assertLessEqual(len(md), 6000)

        # Rejects subagent conversations
        sub_cid = "bbbbbbbb-cccc-dddd-eeee-ffffffffffff"
        sub_log = self.brain_dir / sub_cid / ".system_generated" / "logs" / "transcript.jsonl"
        sub_log.parent.mkdir(parents=True, exist_ok=True)
        self._write_lines(
            sub_log,
            [{"source": "SYSTEM", "type": "SYSTEM_MESSAGE", "step_index": 0, "content": "<Identity>Subagent</Identity>"}],
        )
        sub_res = await mcp_server.app_build_session_handover(conversation_id=sub_cid)
        self.assertTrue(sub_res.is_error)
        self.assertFalse(sub_res.structured_content["ok"])

    async def test_app_finalize_new_session_handover_transfers_workspace_and_wait_states(self) -> None:
        ws_dir = Path(self._tmp.name) / "proj_handover"
        ws_dir.mkdir(parents=True, exist_ok=True)
        new_cid_ready = "22222222-3333-4444-5555-666666666666"
        new_cid_pending = "33333333-4444-5555-6666-777777777777"

        self._write_lines(
            self.compact_log,
            [{"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 1, "content": "<USER_REQUEST>old</USER_REQUEST>"}],
        )
        ready_log = self.brain_dir / new_cid_ready / ".system_generated" / "logs" / "transcript.jsonl"
        ready_log.parent.mkdir(parents=True, exist_ok=True)
        self._write_lines(
            ready_log,
            [{"source": "USER_EXPLICIT", "type": "USER_INPUT", "step_index": 1, "content": "<USER_REQUEST>new handover</USER_REQUEST>"}],
        )

        with mock.patch.object(client, "_PANEL_WORKSPACES_FILE", Path(self._tmp.name) / "panel_ws.json"):
            await client.async_save_session_workspaces(self.cid, [str(ws_dir)])

            # Pending (not yet created on disk) -> ready=False, workspace still transferred
            res_pending = await mcp_server.app_finalize_new_session_handover(
                old_conversation_id=self.cid,
                new_conversation_id=new_cid_pending,
                wait_sec=0.0,
            )
            self.assertFalse(res_pending.is_error)
            self.assertTrue(res_pending.structured_content["ok"])
            self.assertFalse(res_pending.structured_content["ready"])
            saved_pending_ws = await client.async_load_session_workspaces(new_cid_pending)
            self.assertEqual(saved_pending_ws, [str(ws_dir.resolve())])

            # Ready on disk -> ready=True + full state
            res_ready = await mcp_server.app_finalize_new_session_handover(
                old_conversation_id=self.cid,
                new_conversation_id=new_cid_ready,
                wait_sec=0.5,
            )
            self.assertFalse(res_ready.is_error)
            sc = res_ready.structured_content
            self.assertTrue(sc["ok"])
            self.assertTrue(sc["ready"])
            self.assertEqual(sc["pin_source"], "handover")
            self.assertEqual(sc["active_conversation"]["id"], new_cid_ready)
            saved_ready_ws = await client.async_load_session_workspaces(new_cid_ready)
            self.assertEqual(saved_ready_ws, [str(ws_dir.resolve())])

            # Invalid UUID rejected
            bad_uuid = await mcp_server.app_finalize_new_session_handover(
                old_conversation_id=self.cid,
                new_conversation_id="not-a-uuid",
                wait_sec=0.0,
            )
            self.assertTrue(bad_uuid.is_error)


if __name__ == "__main__":
    unittest.main()
