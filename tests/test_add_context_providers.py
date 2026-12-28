"""Unit tests for the unified 6-item Add Context providers (Shared-First, Split-When-Needed)."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from gemini2anti import client, context_providers, mcp_server, session_context, transcript_reader


class TestAddContextProviders(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.brain = self.root / "ag_root" / "brain"
        self.ag_root = self.brain.parent
        self.ws = self.root / "my_project"
        self.ws.mkdir(parents=True, exist_ok=True)
        (self.ws / "main.py").write_text(
            "def hello():\n    api_key = 'sk-secret-12345678901234567890'\n    return api_key\n",
            encoding="utf-8",
        )
        (self.ws / ".env").write_text("TOKEN=super_secret_should_not_leak\n", encoding="utf-8")
        (self.ws / "sub").mkdir(exist_ok=True)
        (self.ws / "sub" / "guide.md").write_text("# Guide\nHello world\n", encoding="utf-8")
        (self.ws / "diagram.png").write_bytes(b"\x89PNG\r\n\x1a\nfake_png_bytes")
        (self.ws / "workflows").mkdir(exist_ok=True)
        (self.ws / "workflows" / "deploy.md").write_text("# Deploy\nStep 1: build\n", encoding="utf-8")
        (self.ws / "skills" / "demo-skill").mkdir(parents=True, exist_ok=True)
        (self.ws / "skills" / "demo-skill" / "SKILL.md").write_text(
            "---\nname: demo-skill\ndescription: Skill demo for testing\n---\n# Demo\nToken=sk-proj-12345678901234567890123\n",
            encoding="utf-8",
        )

        # Mock Antigravity root: brain, mcp_config.json, skills
        self.cid = "11111111-2222-3333-4444-555555555555"
        self.conv_dir = self.brain / self.cid
        (self.conv_dir / ".system_generated" / "logs").mkdir(parents=True, exist_ok=True)
        (self.conv_dir / ".system_generated" / "logs" / "transcript.jsonl").write_text(
            json.dumps({"source": "USER_EXPLICIT", "type": "USER_INPUT", "text": "hello", "step_index": 1}) + "\n",
            encoding="utf-8",
        )
        (self.conv_dir / "plan.md").write_text("# Plan\nDo X\n", encoding="utf-8")
        (self.conv_dir / ".user_uploaded").mkdir(parents=True, exist_ok=True)
        (self.conv_dir / ".user_uploaded" / "shot.png").write_bytes(b"\x89PNG\r\n\x1a\nshot")

        (self.ag_root / "mcp_config.json").write_text(
            json.dumps(
                {
                    "mcpServers": {
                        "secret-server": {
                            "command": "node",
                            "args": ["server.js"],
                            "env": {"API_TOKEN": "SUPER_SECRET_MCP_TOKEN_999"},
                        },
                        "git": {"command": "git-mcp"},
                    }
                }
            ),
            encoding="utf-8",
        )
        self.stage_dir = self.root / "staged_uploads"

        self._patches = [
            patch.object(transcript_reader, "BRAIN_DIR", self.brain),
            patch.object(session_context, "BRAIN_DIR", self.brain),
            patch.object(context_providers, "STAGE_UPLOAD_DIR", self.stage_dir),
            patch.object(context_providers, "_antigravity_root", return_value=self.ag_root),
            patch.object(context_providers, "_DRIVE_STATUS_CACHE", {"ts": 0.0, "exe": "", "data": None}),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def test_files_and_folder_respect_denylist_and_redaction(self) -> None:
        reader = context_providers.StandaloneWorkspaceReader(workspace_roots=[str(self.ws)])
        files = context_providers.list_files_catalog(reader, scope_key="standalone", shared_mode=False)
        labels = [it["label"] for it in files]
        self.assertIn("main.py", labels)
        self.assertIn("diagram.png", labels)
        self.assertNotIn(".env", labels)

        diag_item = next(it for it in files if it["label"] == "diagram.png")
        self.assertTrue(diag_item["binary"])
        self.assertEqual(diag_item["transport"], "files")

        folders = context_providers.list_folders_catalog(reader, shared_mode=False)
        f_labels = [it["label"] for it in folders]
        self.assertTrue(any("sub/" in lbl for lbl in f_labels))

        summary = context_providers.summarize_folder(reader, path=".")
        self.assertTrue(summary["ok"])
        self.assertIn("main.py", summary["content"])
        self.assertNotIn(".env", summary["content"])

    def test_mentions_shared_vs_isolated_and_mcp_never_leaks_env(self) -> None:
        shared_reader = session_context.SafeSessionReader(self.cid, workspace_roots=[str(self.ws)])
        shared_items = context_providers.list_mentions_catalog(
            shared_reader, shared_mode=True, conversation_id=self.cid, scope_key=self.cid
        )
        shared_kinds = {it["kind"] for it in shared_items}
        self.assertIn("artifact", shared_kinds)
        self.assertIn("upload", shared_kinds)
        self.assertIn("mcp", shared_kinds)

        mcp_labels = [it["label"] for it in shared_items if it["kind"] == "mcp"]
        self.assertEqual(mcp_labels, ["git", "secret-server"])
        self.assertNotIn("SUPER_SECRET_MCP_TOKEN_999", json.dumps(shared_items))

        # Isolated mode MUST NOT expose brain artifacts, uploads, steps, MCP, or other conversations
        iso_reader = context_providers.StandaloneWorkspaceReader(workspace_roots=[str(self.ws)])
        iso_items = context_providers.list_mentions_catalog(
            iso_reader, shared_mode=False, conversation_id="", scope_key="standalone"
        )
        iso_kinds = {it["kind"] for it in iso_items}
        self.assertNotIn("artifact", iso_kinds)
        self.assertNotIn("upload", iso_kinds)
        self.assertNotIn("step", iso_kinds)
        self.assertNotIn("task", iso_kinds)
        self.assertNotIn("conversation", iso_kinds)
        self.assertNotIn("mcp", iso_kinds)

        # Resolving artifact in isolated mode must fail safely
        txt, bins, meta = context_providers.resolve_attachments_bundle(
            iso_reader,
            [{"kind": "artifact", "target": "plan.md"}],
            shared_mode=False,
            scope_key="standalone",
        )
        self.assertEqual(bins, [])
        self.assertFalse(meta[0]["ok"])
        self.assertNotIn("Do X", txt)

    def test_actions_slash_skills_workflows_and_traversal_block(self) -> None:
        actions = context_providers.list_actions_catalog([self.ws], prefs={}, shared_mode=True)
        targets = {a["target"] for a in actions}
        self.assertIn("/plan", targets)
        self.assertIn("/kg4", targets)
        self.assertIn("skill:workspace:demo-skill", targets)
        self.assertIn("workflow:deploy.md", targets)

        ctx = context_providers.read_action_context("skill:workspace:demo-skill", [self.ws], prefs={})
        self.assertTrue(ctx["ok"])
        self.assertNotIn("sk-proj-12345678901234567890123", ctx["content"])

        bad = context_providers.read_action_context("skill:workspace:../../etc", [self.ws], prefs={})
        self.assertFalse(bad["ok"])

    def test_browser_url_validation_and_brain_media_binary_transport(self) -> None:
        shared_reader = session_context.SafeSessionReader(self.cid, workspace_roots=[str(self.ws)])
        b_items = context_providers.list_browser_catalog(shared_reader, shared_mode=True)
        self.assertTrue(any(it["label"] == "shot.png" for it in b_items))

        txt, bins, meta = context_providers.resolve_attachments_bundle(
            shared_reader,
            [
                {"kind": "browser", "target": "https://example.com/docs", "title": "Docs", "excerpt": "Hello"},
                {"kind": "browser", "target": "javascript:alert(1)"},
                {"kind": "browser", "subkind": "brain_media", "target": ".user_uploaded/shot.png"},
            ],
            shared_mode=True,
            scope_key=self.cid,
        )
        self.assertIn("https://example.com/docs", txt)
        self.assertTrue(meta[0]["ok"])
        self.assertFalse(meta[1]["ok"])
        self.assertTrue(meta[2]["ok"])
        self.assertEqual(meta[2]["transport"], "files")
        self.assertEqual(len(bins), 1)
        self.assertTrue(bins[0].endswith("shot.png"))

    def test_drive_adapter_auth_required_and_connected_parsing(self) -> None:
        adapter = context_providers.DriveReadonlyAdapter()
        with patch.object(context_providers, "_find_gdrive_cli", return_value="gdrive.cmd"):
            with patch.object(
                context_providers,
                "_run_gdrive_cmd",
                return_value=(1, "", "gdrive: gdrive/google needs authentication (not signed in)."),
            ):
                st = adapter.probe_drive_status(force_refresh=True)
                self.assertTrue(st["installed"])
                self.assertFalse(st["connected"])
                self.assertTrue(st["auth_required"])
                self.assertEqual(st["badge"], "Log in")

            with patch.object(
                context_providers,
                "_run_gdrive_cmd",
                side_effect=[
                    (0, json.dumps([{"id": "1AbCdEfGhIjKlMnOp", "name": "Spec.md", "mimeType": "text/plain"}]), ""),
                ],
            ):
                ls = adapter.list_drive_files(query="Spec")
                self.assertTrue(ls["ok"])
                self.assertTrue(ls["drive_status"]["connected"])
                self.assertEqual(ls["items"][0]["label"], "Spec.md")

            with patch.object(
                context_providers,
                "_run_gdrive_cmd",
                return_value=(0, "api_key=sk-live-1234567890123456789012345", ""),
            ):
                rf = adapter.read_drive_file("1AbCdEfGhIjKlMnOp", name="Spec.md", mime_type="text/plain")
                self.assertTrue(rf["ok"])
                self.assertNotIn("sk-live-1234567890123456789012345", rf["content"])

    def test_stage_upload_and_rejects_sensitive_files(self) -> None:
        bad = context_providers.stage_local_upload(
            ".env",
            base64.b64encode(b"SECRET=1").decode("ascii"),
            mime_type="text/plain",
            scope_key="standalone",
        )
        self.assertFalse(bad["ok"])

        good = context_providers.stage_local_upload(
            "ui.png",
            base64.b64encode(b"\x89PNG\r\n\x1a\n12345").decode("ascii"),
            mime_type="image/png",
            scope_key="standalone",
        )
        self.assertTrue(good["ok"])
        self.assertEqual(good["transport"], "files")

        reader = context_providers.StandaloneWorkspaceReader(workspace_roots=[])
        _txt, bins, meta = context_providers.resolve_attachments_bundle(
            reader,
            [{"kind": "local_upload", "target": good["upload_id"], "label": "ui.png"}],
            shared_mode=False,
            scope_key="standalone",
        )
        self.assertTrue(meta[0]["ok"])
        self.assertEqual(len(bins), 1)
        self.assertTrue(os.path.isfile(bins[0]))

    def test_mcp_app_direct_chat_standalone_and_binary_files_round1_only(self) -> None:
        captured_calls = []

        async def _fake_chat(
            message,
            session_id="default",
            model=None,
            extended_thinking=None,
            expected_generation=None,
            cancel_event=None,
            stream_progress_cb=None,
            stream_chunk_cb=None,
            fallback_message=None,
            files=None,
        ):
            captured_calls.append({"message": message, "files": files, "session_id": session_id})
            return {
                "text": "ok reply",
                "session_id": session_id,
                "model": model or "auto",
                "images": [],
                "thoughts": None,
                "citations": [],
            }

        good = context_providers.stage_local_upload(
            "chart.png",
            base64.b64encode(b"\x89PNG\r\n\x1a\nchart").decode("ascii"),
            mime_type="image/png",
            scope_key="standalone",
        )
        self.assertTrue(good["ok"])

        with patch.object(mcp_server, "async_load_session_workspaces", return_value=[]), \
             patch.object(mcp_server, "async_load_panel_chat_history", return_value=[]), \
             patch.object(mcp_server, "async_append_panel_chat_exchange", return_value=[]), \
             patch.object(mcp_server, "async_list_panel_chat_threads", return_value={"active_thread_id": "t1", "is_new_empty": False, "threads": []}), \
             patch.object(mcp_server.bridge, "chat", side_effect=_fake_chat), \
             patch.object(mcp_server.bridge, "has_session", return_value=False):
            res = asyncio.run(
                mcp_server.app_direct_chat(
                    message="Phân tích ảnh này",
                    sync_transcript=False,
                    attachments=[
                        {"kind": "local_upload", "target": good["upload_id"], "label": "chart.png"},
                        {"kind": "browser", "target": "https://example.org/info", "title": "Info"},
                    ],
                )
            )
            self.assertFalse(res.is_error)
            self.assertEqual(len(captured_calls), 1)
            self.assertIsNotNone(captured_calls[0]["files"])
            self.assertEqual(len(captured_calls[0]["files"]), 1)
            self.assertIn("https://example.org/info", captured_calls[0]["message"])

    def test_client_chat_omits_files_kwarg_when_empty(self) -> None:
        seen_kwargs = []

        class _NoFilesSession:
            metadata = ["c1", "r1", "rc1"]
            model = None

            async def send_message(self, prompt, extended_thinking=False):
                seen_kwargs.append({"prompt": prompt, "extended_thinking": extended_thinking})
                return SimpleNamespace(text="hi", images=[], thoughts=None, citations=[])

        class _FakeClient:
            _running = True
            usage_info = None

            def start_chat(self, metadata=None, model=None):
                return _NoFilesSession()

        b = client.GeminiWebBridge()
        b._client = _FakeClient()
        with patch.object(b, "ensure_healthy_client", return_value=b._client):
            res = asyncio.run(b.chat("hello", session_id="s1", model="auto", extended_thinking=False))
        self.assertEqual(res["text"], "hi")
        self.assertEqual(len(seen_kwargs), 1)


if __name__ == "__main__":
    unittest.main()
