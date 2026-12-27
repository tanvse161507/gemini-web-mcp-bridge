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
from gemini2anti import mcp_server, session_context, transcript_reader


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


if __name__ == "__main__":
    unittest.main()
