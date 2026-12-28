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
from gemini2anti import mcp_server, routing_advisor, session_context, transcript_reader
from gemini2anti import web_context_budget as wcb


REPO_ROOT = Path(__file__).resolve().parent.parent


def _write_jsonl(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for obj in entries:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")


class _BudgetFakeSess:
    def __init__(self, client: "_BudgetFakeClient", metadata=None, model=None):
        self._client = client
        self.metadata = list(metadata) if metadata else []
        self.model = model

    async def send_message(self, prompt: str, extended_thinking: bool = True):
        return await self._client.on_send(self, prompt, extended_thinking)


class _BudgetFakeClient:
    def __init__(self, on_send=None):
        self._running = False
        self.account_status = SimpleNamespace(name="AUTHENTICATED")
        self.usage_info = {
            "tier": {"label": "PRO"},
            "current_5h": {"usage_percentage": 10},
            "weekly": {"usage_percentage": 20},
            "ai_credits_remaining": 100,
        }
        self.quotas = {}
        self.start_chat_calls: list[dict] = []
        self.sent_prompts: list[str] = []
        self._on_send = on_send
        self._turn = 0

    async def init(self, timeout: int = 180):
        self._running = True

    async def close(self):
        self._running = False

    def list_models(self):
        return [SimpleNamespace(model_name="gemini-argon")]

    def resolve_model(self, name: str):
        return f"resolved:{name}"

    def start_chat(self, metadata=None, model=None):
        self.start_chat_calls.append({"metadata": list(metadata) if metadata else None, "model": model})
        return _BudgetFakeSess(self, metadata=metadata, model=model)

    async def on_send(self, sess: _BudgetFakeSess, prompt: str, extended_thinking: bool):
        self._turn += 1
        self.sent_prompts.append(prompt)
        if not sess.metadata:
            sess.metadata = [f"c_ep_{self._turn}", f"r_{self._turn}", f"rc_{self._turn}"]
        else:
            sess.metadata = [sess.metadata[0], f"r_{self._turn}", f"rc_{self._turn}"]
        if self._on_send is not None:
            return await self._on_send(sess, prompt, extended_thinking, self._turn)
        return SimpleNamespace(text=f"Reply #{self._turn}", thoughts=None, citations=[], images=[])


class TestWebContextBudget(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root_tmp = Path(self._tmp.name).resolve()
        self.brain_dir = self.root_tmp / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.root_tmp / "panel_state.json"
        self.chats_file = self.root_tmp / "panel_chats.json"
        self.workspaces_file = self.root_tmp / "panel_workspaces.json"
        self.digests_file = self.root_tmp / "panel_digests.json"

        self.cid_a = "aaaaaaaa-1111-2222-3333-444444444444"
        self.cid_b = "bbbbbbbb-1111-2222-3333-444444444444"
        self.bridge = client_mod.GeminiWebBridge()
        self.fake_client = _BudgetFakeClient()

        self._patches = [
            patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir),
            patch.object(session_context, "BRAIN_DIR", self.brain_dir),
            patch.object(client_mod, "_PANEL_STATE_FILE", self.state_file),
            patch.object(client_mod, "_PANEL_CHATS_FILE", self.chats_file),
            patch.object(client_mod, "_PANEL_WORKSPACES_FILE", self.workspaces_file),
            patch.object(wcb, "_PANEL_DIGESTS_FILE", self.digests_file),
            patch.object(mcp_server, "bridge", self.bridge),
            patch.object(
                client_mod,
                "get_browser_cookie_list",
                return_value=(
                    [{"name": "__Secure-1PSID", "value": "psid", "domain": ".google.com"}],
                    "TEST",
                ),
            ),
            patch.object(
                client_mod,
                "get_gemini_credentials",
                return_value=("psid", "psidts", "psidcc", "TEST"),
            ),
            patch.object(client_mod, "GeminiClient", side_effect=lambda *a, **kw: self.fake_client),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _create_user_session(self, cid: str, title: str, extra_entries: list[dict] | None = None) -> Path:
        tp = self.brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
        entries = [
            {"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": title},
            {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "Đã hiểu yêu cầu."},
        ]
        if extra_entries:
            entries.extend(extra_entries)
        _write_jsonl(tp, entries)
        return tp

    async def test_layer1_ephemeral_tool_scratchpad_deferred_rollover_and_checkpoint(self) -> None:
        ws = self.root_tmp / "ws_l1"
        ws.mkdir()
        big_text = ("def line_item():\n    return 'x' * 60\n" * 420)  # > 18 KB each (capped at 12 KB/tool)
        (ws / "huge_a.py").write_text(big_text, encoding="utf-8")
        (ws / "huge_b.py").write_text(big_text, encoding="utf-8")
        self._create_user_session(self.cid_a, "Layer 1 Tool Scratchpad")
        await mcp_server.app_bind_workspace(self.cid_a, str(ws))

        async def _handler(sess, prompt, ext, turn_no):
            if turn_no == 1:
                return SimpleNamespace(
                    text=(
                        '[[SESSION_TOOL: {"op": "read_file", "path": "huge_a.py", "start_line": 1, "max_lines": 500, "root": ""}]]\n'
                        '[[SESSION_TOOL: {"op": "read_file", "path": "huge_b.py", "start_line": 1, "max_lines": 500, "root": ""}]]'
                    ),
                    thoughts=None,
                    citations=[],
                    images=[],
                )
            if turn_no == 2:
                return SimpleNamespace(
                    text="Đã phân tích xong huge_a.py và huge_b.py (không có lỗi cú pháp).",
                    thoughts=None,
                    citations=[],
                    images=[],
                )
            return SimpleNamespace(
                text="Tiếp tục ở Epoch 2 hoàn toàn sạch.",
                thoughts=None,
                citations=[],
                images=[],
            )

        self.fake_client._on_send = _handler

        # Turn 1 triggers two >12KB read_file tool results (>24KB total > 16KB threshold)
        r1 = await mcp_server.app_direct_chat("Hãy đọc huge_a.py và huge_b.py", conversation_id=self.cid_a, client_ts=1001)
        self.assertFalse(r1.is_error)
        # Mid-tool-loop Round 2 MUST share Round 1's remote metadata (no mid-loop reset!)
        self.assertIsNone(self.fake_client.start_chat_calls[0]["metadata"])
        self.assertIsNotNone(self.fake_client.start_chat_calls[1]["metadata"])
        self.assertEqual(self.fake_client.start_chat_calls[1]["metadata"][0], "c_ep_1")

        # Turn 1 checkpoint MUST remain intact for Undo/Revert!
        cp1 = self.bridge.get_session_checkpoint(f"panel_{self.cid_a}")
        self.assertEqual(cp1["session_metadata"][0], "c_ep_1")
        wch1 = r1.structured_content["web_context_health"]
        self.assertTrue(wch1["rollover_pending"])
        self.assertEqual(wch1["rollover_reason"], "tool_scratchpad_detach")
        self.assertEqual(wch1["epoch"], 1)

        # Turn 2 MUST automatically detach raw tool JSON and start Epoch 2 with metadata=None
        r2 = await mcp_server.app_direct_chat("Giờ tóm tắt bước tiếp theo", conversation_id=self.cid_a, client_ts=1002)
        self.assertFalse(r2.is_error)
        self.assertIsNone(self.fake_client.start_chat_calls[2]["metadata"])
        self.assertTrue(r2.structured_content["epoch_rolled_over"])
        wch2 = r2.structured_content["web_context_health"]
        self.assertEqual(wch2["epoch"], 2)
        self.assertFalse(wch2["rollover_pending"])
        self.assertGreater(wch2["detached_chars_total"], 16_000)

        turn2_prompt = self.fake_client.sent_prompts[2]
        self.assertIn("[BẢN TÓM TẮT LIÊN TỤC EPOCH #2", turn2_prompt)
        self.assertIn("read_file(huge_a.py)", turn2_prompt)
        self.assertNotIn("[KẾT QUẢ ĐỌC CHỈ-ĐỌC TỪ HỆ THỐNG]", turn2_prompt)
        self.assertLess(len(turn2_prompt), 16_000)
        self.assertIn("[[SESSION_TOOL:", turn2_prompt)

    def test_layer2_double_echo_suppression_in_transcript_and_snapshot(self) -> None:
        long_web_reply = (
            "### Kiến trúc 4 lớp\n"
            + ("Chi tiết thiết kế rất dài lặp lại.\n" * 60)
            + "### Bước kiểm chứng\nChạy test."
        )
        forwarded_msg = (
            "Dưới đây là kết quả/code do Google Gemini Web thiết kế sẵn. "
            "Hãy áp dụng trực tiếp vào workspace (kiểm tra file đích rồi ghi/chỉnh sửa):\n\n"
            + long_web_reply
        )
        compressed = wcb.compress_web_echo_in_text(forwarded_msg, role="Người dùng")
        self.assertIn("Đã lược bỏ", compressed)
        self.assertIn("Kiến trúc 4 lớp", compressed)
        self.assertNotIn("Chi tiết thiết kế rất dài lặp lại.", compressed)
        self.assertLess(len(compressed), 500)

        pill_msg = (
            "[Cấp quyền Cao · Web chủ trì suy luận] Gemini Web là Brain, AGY là Hands.\n"
            "Chi tiết dài...\n\nYêu cầu:\nSửa lỗi timeout ở client.py"
        )
        compressed_pill = wcb.compress_web_echo_in_text(pill_msg, role="Người dùng")
        self.assertEqual(compressed_pill, "[Giao từ Gemini Web Panel] Yêu cầu:\nSửa lỗi timeout ở client.py")

        long_mcp_out = "Kết quả phân tích từ Gemini Web: " + ("A" * 500)
        self._create_user_session(
            self.cid_a,
            "Layer 2 Echo Test",
            extra_entries=[
                {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": forwarded_msg},
                {
                    "step_index": 3,
                    "source": "MODEL",
                    "type": "PLANNER_RESPONSE",
                    "content": "Đang gọi web...",
                    "tool_calls": [
                        {
                            "name": "call_mcp_tool",
                            "args": {"ServerName": "gemini-web", "ToolName": "gemini_web_ask", "Arguments": {"prompt": "x"}},
                        }
                    ],
                },
                {"step_index": 4, "source": "MODEL", "type": "GENERIC", "content": long_mcp_out},
                {"step_index": 5, "source": "MODEL", "type": "GENERIC", "exit_code": 0, "content": "PYTEST_ALL_GREEN_128"},
            ],
        )
        snap = session_context.build_session_snapshot(self.cid_a, is_initial=True, suppress_web_echo=True)
        txt = snap["context_text"]
        self.assertIn("Đã lược bỏ", txt)
        self.assertIn("Kết quả Gemini Web MCP đã đồng bộ", txt)
        self.assertNotIn("A" * 200, txt)
        # Non-echo test output must stay visible
        self.assertIn("PYTEST_ALL_GREEN_128", txt)

    async def test_layer3_75pct_rolling_epoch_standalone_and_shared_mcp(self) -> None:
        # 1. Trao đổi riêng (panel_standalone)
        big_q = "Q" * 50_000
        big_a = "A" * 45_000

        async def _handler(sess, prompt, ext, turn_no):
            if turn_no in (1, 3):
                return SimpleNamespace(text=big_a, thoughts=None, citations=[], images=[])
            return SimpleNamespace(text="Epoch 2 standalone OK", thoughts=None, citations=[], images=[])

        self.fake_client._on_send = _handler
        r1 = await mcp_server.app_direct_chat(big_q, sync_transcript=False, client_ts=2001)
        self.assertFalse(r1.is_error)
        self.assertTrue(r1.structured_content["web_context_health"]["rollover_pending"])
        self.assertEqual(r1.structured_content["web_context_health"]["rollover_reason"], "epoch_budget_75pct")

        r2 = await mcp_server.app_direct_chat("Hỏi tiếp nhỏ", sync_transcript=False, client_ts=2002)
        self.assertFalse(r2.is_error)
        self.assertTrue(r2.structured_content["epoch_rolled_over"])
        self.assertEqual(r2.structured_content["web_context_health"]["epoch"], 2)
        self.assertIsNone(self.fake_client.start_chat_calls[1]["metadata"])

        # 2. Trao đổi chung (mcp_<cid>:default)
        self._create_user_session(self.cid_a, "Layer 3 Shared MCP")
        out1 = await mcp_server.gemini_web_chat(
            message="M" * 50_000,
            session_id="default",
            model="auto",
            conversation_id=self.cid_a,
        )
        self.assertEqual(out1, big_a)
        self.assertTrue(self.bridge.will_rollover_web_epoch(f"mcp_{self.cid_a}:default"))
        out2 = await mcp_server.gemini_web_chat(
            message="Tiếp tục ngắn gọn",
            session_id="default",
            model="auto",
            conversation_id=self.cid_a,
        )
        self.assertEqual(out2, "Epoch 2 standalone OK")
        self.assertEqual(self.bridge.get_web_context_health(f"mcp_{self.cid_a}:default")["epoch"], 2)
        self.assertIn("[[SESSION_TOOL:", self.fake_client.sent_prompts[-1])

    async def test_layer4_shared_session_digest_and_handover_copy(self) -> None:
        self._create_user_session(
            self.cid_a,
            "Layer 4 Shared Digest",
            extra_entries=[
                {"step_index": 2, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "Nội dung ban đầu " + ("B" * 3000)},
                {"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "Đã kiểm tra " + ("C" * 3000)},
            ],
        )
        seen_ephem_prompts: list[str] = []

        class _EphemSess:
            def __init__(self, metadata=None, model=None):
                self.metadata = []
                self.model = model

            async def send_message(self, prompt: str, extended_thinking: bool = True):
                seen_ephem_prompts.append(prompt)
                return SimpleNamespace(text="Kết luận MCP ngắn gọn.", thoughts=None, citations=[], images=[])

        orig_start_chat = self.fake_client.start_chat
        self.fake_client.start_chat = lambda metadata=None, model=None: _EphemSess(metadata=metadata, model=model)
        try:
            await mcp_server.gemini_web_ask(
                prompt="Câu hỏi đầu tiên qua MCP",
                model="auto",
                conversation_id=self.cid_a,
            )
            await mcp_server.gemini_web_ask(
                prompt="Câu hỏi thứ hai qua MCP",
                model="auto",
                conversation_id=self.cid_a,
            )
        finally:
            self.fake_client.start_chat = orig_start_chat

        self.assertEqual(len(seen_ephem_prompts), 2)
        self.assertIn("[NGỮ CẢNH PHIÊN ANTIGRAVITY", seen_ephem_prompts[0])
        self.assertIn("[CẬP NHẬT MỚI TỪ PHIÊN", seen_ephem_prompts[1])
        self.assertIn("[SỔ TAY PHIÊN CHUNG (PANEL + MCP)]", seen_ephem_prompts[1])
        self.assertIn("[[SESSION_TOOL:", seen_ephem_prompts[1])
        self.assertLess(len(seen_ephem_prompts[1]), len(seen_ephem_prompts[0]))

        # Handover copies shared digest to new conversation
        self._create_user_session(self.cid_b, "New Handover Session")
        fin = await mcp_server.app_finalize_new_session_handover(
            old_conversation_id=self.cid_a,
            new_conversation_id=self.cid_b,
            wait_sec=0.5,
        )
        self.assertFalse(fin.is_error)
        copied = wcb.load_shared_digest(self.cid_b)
        self.assertEqual(copied["last_step_index"], -1)
        self.assertEqual(len(copied["entries"]), 2)
        self.assertIn("Câu hỏi thứ hai qua MCP", wcb.format_shared_digest_block(self.cid_b))

    def test_ui_host_mode_bar_dedup_and_advisor_parity(self) -> None:
        node_bin = shutil.which("node")
        if not node_bin:
            self.skipTest("node not available")

        wch_near = {
            "epoch": 1,
            "active_chars": 96000,
            "ceiling_chars": 120000,
            "usage_pct": 80.0,
            "turn_count_in_epoch": 4,
            "near_limit": True,
            "level": "warn",
        }
        wch_fresh_e2 = {
            "epoch": 2,
            "active_chars": 3600,
            "ceiling_chars": 120000,
            "usage_pct": 3.0,
            "turn_count_in_epoch": 2,
            "near_limit": False,
            "level": "ok",
        }
        py_near = routing_advisor.evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="medium",
            panel_turn_count=4,
            web_context_health=wch_near,
        )
        py_e2 = routing_advisor.evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="medium",
            panel_turn_count=12,
            web_context_health=wch_fresh_e2,
        )

        app_js = (REPO_ROOT / "ui_src" / "app.js").read_text(encoding="utf-8")
        body = app_js[app_js.index("const ICON_SPARK ="):app_js.rindex("init();")]
        script = f"""
const vm = require("vm");
function makeEl(id) {{
  return {{ id, style: {{}}, innerHTML: "", textContent: "", className: "", querySelectorAll: () => [], addEventListener: () => {{}} }};
}}
const els = {{ hostModeBar: makeEl("hostModeBar") }};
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

const jsNear = vm.runInContext(`evaluateRoutingRiskLocal(${{JSON.stringify({{
  action: "direct_chat",
  selected_model: "auto",
  thinking_level: "medium",
  panel_turn_count: 4,
  web_context_health: {json.dumps(wch_near)}
}})}})`, sb);
const jsE2 = vm.runInContext(`evaluateRoutingRiskLocal(${{JSON.stringify({{
  action: "direct_chat",
  selected_model: "auto",
  thinking_level: "medium",
  panel_turn_count: 12,
  web_context_health: {json.dumps(wch_fresh_e2)}
}})}})`, sb);

// 1. Pinned with AGY 87% + advisory "Ngữ cảnh AGY 87%" + Web 3% E2 -> NO duplicate AGY badge!
vm.runInContext(`
  state.syncTranscript = true;
  state.pinnedConversationId = "11111111-1111-1111-1111-111111111111";
  state.hostMode = {{ raw_model: "gemini-carbon-high", label: "Gemini Carbon", effort_label: "Cao", mapped: true, panel_model: "gemini-carbon", panel_thinking: "high" }};
  state.contextHealth = {{ level: "warn", usage_pct: 87, estimated_tokens: 348000, ceiling_tokens: 400000, active_steps: 90, near_limit: true }};
  state.webContextHealth = {json.dumps(wch_fresh_e2)};
  state.routingAdvisory = {{ overall_level: "warn", pill_risk_summary: "Ngữ cảnh AGY 87%", primary_reason: "87%" }};
  renderHostModeBar();
`, sb);
const pinnedHtml = els.hostModeBar.innerHTML;

// 2. Standalone healthy -> hidden
vm.runInContext(`
  state.syncTranscript = false;
  state.pinnedConversationId = "";
  state.contextHealth = null;
  state.webContextHealth = {{ epoch: 1, active_chars: 0, ceiling_chars: 120000, usage_pct: 0, level: "ok" }};
  state.routingAdvisory = {{ overall_level: "ok", pill_risk_summary: "" }};
  renderHostModeBar();
`, sb);
const standaloneHidden = els.hostModeBar.style.display;

console.log(JSON.stringify({{ jsNear, jsE2, pinnedHtml, standaloneHidden }}));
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
        self.assertEqual(data["jsNear"], py_near)
        self.assertEqual(data["jsE2"], py_e2)
        self.assertIn("Ngữ cảnh AGY: 87%", data["pinnedHtml"])
        self.assertNotIn("Ngữ cảnh AGY 87%", data["pinnedHtml"])
        self.assertIn("Web: 3% · E2", data["pinnedHtml"])
        self.assertEqual(data["standaloneHidden"], "none")


if __name__ == "__main__":
    unittest.main()
