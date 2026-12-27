import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from gemini2anti import client, host_sync, mcp_server, session_context, transcript_reader


class TestAutoSwitchAndPerf(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.ag_root = Path(self._tmp.name)
        self.brain_dir = self.ag_root / "brain"
        self.ann_dir = self.ag_root / "annotations"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.ann_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.ag_root / "panel_state.json"

        host_sync._ANNOTATION_VIEW_CACHE.clear()
        host_sync._CONTEXT_HEALTH_CACHE.clear()
        transcript_reader._PATH_HINTS_CACHE.clear()
        session_context._DISCOVERED_WS_CACHE.clear()

        self._p1 = mock.patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir)
        self._p2 = mock.patch.object(client, "_PANEL_STATE_FILE", self.state_file)
        self._p1.start()
        self._p2.start()

    def tearDown(self) -> None:
        self._p1.stop()
        self._p2.stop()
        host_sync._ANNOTATION_VIEW_CACHE.clear()
        host_sync._CONTEXT_HEALTH_CACHE.clear()
        transcript_reader._PATH_HINTS_CACHE.clear()
        session_context._DISCOVERED_WS_CACHE.clear()
        self._tmp.cleanup()

    def _create_conv(self, cid: str, title: str, mtime: float, extra_rows=None) -> Path:
        log_dir = self.brain_dir / cid / ".system_generated" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        tp = log_dir / "transcript.jsonl"
        rows = [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": f"<USER_REQUEST>{title}</USER_REQUEST>",
            }
        ]
        if extra_rows:
            rows.extend(extra_rows)
        tp.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
        os.utime(tp, (mtime, mtime))
        return tp

    def _write_ann(self, cid: str, view_secs: int, view_nanos: int = 0, archived: bool = False) -> Path:
        p = self.ann_dir / f"{cid}.pbtxt"
        arch = "archived:true  " if archived else ""
        p.write_text(
            f'title:"Session"  {arch}last_user_view_time:{{seconds:{view_secs}  nanos:{view_nanos}}}',
            encoding="utf-8",
        )
        return p

    def test_detect_viewed_conversation_respects_view_time_archived_subagent_and_new_conv(self) -> None:
        now = time.time()
        c_old_viewed = "11111111-1111-4111-8111-111111111111"
        c_other = "22222222-2222-4222-8222-222222222222"
        c_archived = "33333333-3333-4333-8333-333333333333"
        c_subagent = "99999999-9999-4999-8999-999999999999"

        # Transcript is 12h old, yet user just clicked to view it in Antigravity!
        self._create_conv(c_old_viewed, "Old but currently viewed", mtime=now - 44_700)
        self._create_conv(c_other, "Viewed earlier", mtime=now - 3600)
        self._create_conv(c_archived, "Archived", mtime=now - 10)
        sub_tp = self.brain_dir / c_subagent / ".system_generated" / "logs" / "transcript.jsonl"
        sub_tp.parent.mkdir(parents=True, exist_ok=True)
        sub_tp.write_text(
            json.dumps({"step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE", "content": "<Identity>sub</Identity>"}) + "\n",
            encoding="utf-8",
        )

        self._write_ann(c_other, view_secs=int(now) - 100, view_nanos=100)
        self._write_ann(c_old_viewed, view_secs=int(now) - 10, view_nanos=500)
        self._write_ann(c_archived, view_secs=int(now) - 2, view_nanos=900, archived=True)
        self._write_ann(c_subagent, view_secs=int(now) - 1, view_nanos=999)

        self.assertEqual(host_sync.detect_viewed_conversation(), c_old_viewed)

        # Brand-new conversation without .pbtxt created 2s ago takes precedence
        c_brand_new = "44444444-4444-4444-8444-444444444444"
        self._create_conv(c_brand_new, "New conversation", mtime=now)
        self.assertEqual(host_sync.detect_viewed_conversation(), c_brand_new)

    async def test_select_conversation_and_empty_get_status_on_large_transcript(self) -> None:
        now = time.time()
        ws_dir = self.ag_root / "my_project"
        ws_dir.mkdir()
        (ws_dir / "package.json").write_text("{}", encoding="utf-8")
        sample_file = ws_dir / "index.js"
        sample_file.write_text("console.log('ok');\n", encoding="utf-8")

        cid = "55555555-5555-4555-8555-555555555555"
        pad = "Z" * 10_000
        extra = [
            {
                "step_index": i,
                "source": "MODEL",
                "type": "GENERIC",
                "content": pad,
            }
            for i in range(1, 500)  # ~5 MB transcript
        ]
        extra.append(
            {
                "step_index": 500,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "content": "Checking file",
                "tool_calls": [{"name": "read_file", "args": {"Path": str(sample_file)}}],
            }
        )
        self._create_conv(cid, "Large session", mtime=now - 5000, extra_rows=extra)
        self._write_ann(cid, view_secs=int(now) - 5)

        t0 = time.perf_counter()
        sel = await mcp_server.app_select_conversation(conversation_id=cid, sync_transcript=True)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        self.assertTrue(sel.structured_content["ok"])
        self.assertEqual(sel.structured_content["viewed_conversation_id"], cid)
        self.assertLess(elapsed_ms, 500.0)
        self.assertIn(str(ws_dir.resolve()), sel.structured_content["session_context"]["workspace_roots"])
        self.assertTrue(
            any(s["step_index"] == 500 for s in sel.structured_content["session_context"]["recent_steps"])
        )

        # Empty conversation_id in app_get_status auto-pins to viewed_conversation_id even if mtime is old
        fake_status = {"status": "connected", "auth_source": "test", "usage_summary": {}, "quotas": {}}
        with mock.patch.object(mcp_server.bridge, "get_status", return_value=fake_status):
            st = await mcp_server.app_get_status(force_refresh=False, conversation_id="")
        self.assertEqual(st.structured_content["pin_status"], "pinned")
        self.assertEqual(st.structured_content["viewed_conversation_id"], cid)
        self.assertEqual(st.structured_content["active_conversation"]["id"], cid)


if __name__ == "__main__":
    unittest.main()
