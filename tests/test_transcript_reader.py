import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from gemini2anti import transcript_reader


def _write_jsonl(path: Path, entries: list[dict], mtime: float | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for obj in entries:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    if mtime is not None:
        os.utime(path, (mtime, mtime))


class TestTranscriptReader(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.brain_dir = Path(self._tmp.name) / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self._patcher = patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir)
        self._patcher.start()

        self.cid_user_1 = "11111111-1111-4111-8111-111111111111"
        self.cid_user_2 = "22222222-2222-4222-8222-222222222222"
        self.cid_subagent = "99999999-9999-4999-8999-999999999999"

    def tearDown(self) -> None:
        self._patcher.stop()
        self._tmp.cleanup()

    def _create_user_conv(
        self,
        cid: str,
        first_msg: str = "Hello Antigravity",
        extra_entries: list[dict] | None = None,
        mtime: float | None = None,
        full_entries: list[dict] | None = None,
    ) -> Path:
        logs_dir = self.brain_dir / cid / ".system_generated" / "logs"
        entries = [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": f"<USER_REQUEST>\n{first_msg}\n</USER_REQUEST>",
            }
        ]
        if extra_entries:
            entries.extend(extra_entries)
        tp = logs_dir / "transcript.jsonl"
        _write_jsonl(tp, entries, mtime=mtime)
        if full_entries is not None:
            _write_jsonl(logs_dir / "transcript_full.jsonl", full_entries, mtime=mtime)
        return tp

    def _create_subagent_conv(self, cid: str, mtime: float | None = None) -> Path:
        tp = self.brain_dir / cid / ".system_generated" / "logs" / "transcript.jsonl"
        entries = [
            {
                "step_index": 0,
                "source": "SYSTEM",
                "type": "SYSTEM_MESSAGE",
                "content": "<Identity>Secret system prompt</Identity>",
            },
            {
                "step_index": 1,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>Task from parent</USER_REQUEST>",
            },
        ]
        _write_jsonl(tp, entries, mtime=mtime)
        return tp

    def test_subagent_rejected_everywhere(self) -> None:
        now = time.time()
        self._create_user_conv(self.cid_user_1, "User session 1", mtime=now - 10)
        self._create_subagent_conv(self.cid_subagent, mtime=now)

        self.assertTrue(transcript_reader.is_user_conversation(self.cid_user_1))
        self.assertFalse(transcript_reader.is_user_conversation(self.cid_subagent))
        self.assertIsNone(transcript_reader.get_conversation_meta(self.cid_subagent))

        recent = transcript_reader.list_recent_conversations(limit=10)
        recent_ids = [c["id"] for c in recent]
        self.assertEqual(recent_ids, [self.cid_user_1])

        res = transcript_reader.resolve_conversation_id_strict(self.cid_subagent)
        self.assertEqual(res["status"], "unpinned")
        self.assertIsNone(res["conversation_id"])
        self.assertIsNone(res["active_conversation"])
        self.assertTrue(res["error"])

    def test_explicit_missing_or_invalid_never_falls_back(self) -> None:
        self._create_user_conv(self.cid_user_1, "Real session", mtime=time.time())
        missing_uuid = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"

        for bad_id in (missing_uuid, "not-a-uuid!", "../etc/passwd", "123"):
            with self.subTest(bad_id=bad_id):
                self.assertIsNone(transcript_reader.get_conversation_meta(bad_id))
                self.assertIsNone(transcript_reader.resolve_conversation_id(bad_id))
                strict = transcript_reader.resolve_conversation_id_strict(bad_id)
                self.assertEqual(strict["status"], "unpinned")
                self.assertIsNone(strict["conversation_id"])
                self.assertIsNone(strict["active_conversation"])
                self.assertTrue(strict["error"])

    def test_resolve_strict_auto_zero_one_two_candidates(self) -> None:
        # 0 recent sessions -> unpinned
        res_empty = transcript_reader.resolve_conversation_id_strict("auto", max_auto_age_sec=180)
        self.assertEqual(res_empty["status"], "unpinned")
        self.assertIsNone(res_empty["conversation_id"])
        self.assertEqual(res_empty["ambiguous_candidates"], [])

        # Stale session outside max_auto_age_sec -> unpinned
        now = time.time()
        self._create_user_conv(self.cid_user_1, "Old session", mtime=now - 600)
        res_stale = transcript_reader.resolve_conversation_id_strict("auto", max_auto_age_sec=180)
        self.assertEqual(res_stale["status"], "unpinned")

        # 1 recent active session -> pinned with pin_source="auto_unique"
        self._create_user_conv(self.cid_user_1, "Active session 1", mtime=now - 10)
        res_one = transcript_reader.resolve_conversation_id_strict("auto", max_auto_age_sec=180)
        self.assertEqual(res_one["status"], "pinned")
        self.assertEqual(res_one["pin_source"], "auto_unique")
        self.assertEqual(res_one["conversation_id"], self.cid_user_1)
        self.assertEqual(res_one["ambiguous_candidates"], [])

        # >= 2 recent active sessions -> ambiguous with both candidates (never guesses)
        self._create_user_conv(self.cid_user_2, "Active session 2", mtime=now - 2)
        res_two = transcript_reader.resolve_conversation_id_strict("auto", max_auto_age_sec=180)
        self.assertEqual(res_two["status"], "ambiguous")
        self.assertIsNone(res_two["conversation_id"])
        self.assertIsNone(res_two["active_conversation"])
        cand_ids = {c["id"] for c in res_two["ambiguous_candidates"]}
        self.assertEqual(cand_ids, {self.cid_user_1, self.cid_user_2})

    def test_redact_secrets_strips_sensitive_tokens(self) -> None:
        samples = [
            ("google_cookie_g", "cookie g.a000lAgB1234567890abcdef", "g.a000lAgB1234567890abcdef"),
            ("google_cookie_sidts", "sidts-CjIB3EgA_secret_value_here", "sidts-CjIB3EgA_secret_value_here"),
            ("google_cookie_apd", "APD_1234567890xyz", "APD_1234567890xyz"),
            ("google_api_key", "key=AIzaSyDummyKey1234567890abcdef", "AIzaSyDummyKey1234567890abcdef"),
            ("openai_sk", "token sk-proj-AbCdEf1234567890XyZ", "sk-proj-AbCdEf1234567890XyZ"),
            ("github_pat", "ghp_1234567890abcdefghijklmnop", "ghp_1234567890abcdefghijklmnop"),
            ("github_fine_pat", "github_pat_11AAAAAA_0123456789abcdef", "github_pat_11AAAAAA_0123456789abcdef"),
            ("jwt", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.sig12345", "eyJhbGciOiJIUzI1NiJ9"),
            ("bearer_header", "Authorization: Bearer super_secret_token_987654", "super_secret_token_987654"),
            ("env_1psid", "GEMINI_SECURE_1PSID=very_secret_cookie_val", "very_secret_cookie_val"),
            ("env_firebase", "FIREBASE_TOKEN=1//0gFakeFirebaseTokenValue", "1//0gFakeFirebaseTokenValue"),
            ("env_csrf", "ANTIGRAVITY_CSRF_TOKEN=csrf-secret-999", "csrf-secret-999"),
            ("pem_key", "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n-----END RSA PRIVATE KEY-----", "MIIEowIBAAKCAQEA"),
        ]
        for label, raw, secret_fragment in samples:
            with self.subTest(label=label):
                redacted = transcript_reader.redact_secrets(raw)
                self.assertNotIn(secret_fragment, redacted)
                self.assertIn("[REDACTED]", redacted)

    def test_read_conversation_turns_captures_tools_generic_metadata_and_skips_system(self) -> None:
        workspace_file = Path(self._tmp.name) / "my_repo" / "app.py"
        entries = [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": (
                    "<USER_REQUEST>\nCheck app.py\n</USER_REQUEST>\n"
                    f"<ADDITIONAL_METADATA>\nActive Document: {workspace_file}\n"
                    "Cursor is on line: 42\n</ADDITIONAL_METADATA>"
                ),
            },
            {
                "step_index": 1,
                "source": "SYSTEM",
                "type": "SYSTEM_MESSAGE",
                "content": "<Identity>INTERNAL_SYSTEM_SECRET_DO_NOT_LEAK</Identity>",
            },
            {
                # Tool-only PLANNER_RESPONSE (empty content)
                "step_index": 2,
                "source": "MODEL",
                "type": "PLANNER_RESPONSE",
                "content": "",
                "tool_calls": [
                    {"name": "read_file", "args": {"Path": str(workspace_file)}},
                    {"name": "run_command", "args": {"CommandLine": "pytest -q"}},
                ],
            },
            {
                "step_index": 3,
                "source": "MODEL",
                "type": "GENERIC",
                "status": "FAILED",
                "exit_code": 2,
                "error": "ModuleNotFoundError: foo",
                "content": "Traceback details with sk-secret1234567890abcdef",
            },
        ]
        self._create_user_conv(self.cid_user_1, extra_entries=entries[1:])
        # Overwrite step 0 with metadata
        tp = self.brain_dir / self.cid_user_1 / ".system_generated" / "logs" / "transcript.jsonl"
        _write_jsonl(tp, entries)

        turns, latest_step = transcript_reader.read_conversation_turns(self.cid_user_1)
        self.assertEqual(latest_step, 3)

        joined = "\n".join(t["text"] for t in turns)
        self.assertNotIn("INTERNAL_SYSTEM_SECRET_DO_NOT_LEAK", joined)
        self.assertNotIn("sk-secret1234567890abcdef", joined)

        user_turn = next(t for t in turns if t["step_index"] == 0)
        self.assertEqual(user_turn.get("active_document"), str(workspace_file))
        self.assertEqual(user_turn.get("cursor_line"), 42)

        tool_only_turn = next(t for t in turns if t["step_index"] == 2)
        self.assertEqual(tool_only_turn["role"], "Antigravity")
        self.assertIn("read_file(app.py)", tool_only_turn["text"])
        self.assertIn("run_command(pytest -q)", tool_only_turn["text"])

        generic_turn = next(t for t in turns if t["step_index"] == 3)
        self.assertEqual(generic_turn["role"], "Tool")
        self.assertEqual(generic_turn["exit_code"], 2)
        self.assertIn("ModuleNotFoundError: foo", generic_turn["text"])
        self.assertIn("[REDACTED]", generic_turn["text"])

    def test_streaming_lines_over_360kb_without_truncation_loss(self) -> None:
        huge_payload = "A" * 400_000 + "_TAIL_MARKER_XYZ"
        full_entries = [
            {
                "step_index": 0,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>Run large output</USER_REQUEST>",
            },
            {
                "step_index": 1,
                "source": "SYSTEM",
                "type": "SYSTEM_MESSAGE",
                "content": "TOP_SECRET_SYSTEM_PROMPT",
            },
            {
                "step_index": 2,
                "source": "MODEL",
                "type": "GENERIC",
                "exit_code": 0,
                "content": huge_payload,
            },
            {
                "step_index": 3,
                "source": "USER_EXPLICIT",
                "type": "USER_INPUT",
                "content": "<USER_REQUEST>After huge line</USER_REQUEST>",
            },
        ]
        self._create_user_conv(
            self.cid_user_1,
            first_msg="Run large output",
            extra_entries=full_entries[1:],
            full_entries=full_entries,
        )

        # read_step_from_transcript_full streams the >360 KB line completely when max_chars allows
        step_data = transcript_reader.read_step_from_transcript_full(
            self.cid_user_1, step_index=2, max_chars=500_000
        )
        self.assertIsNotNone(step_data)
        self.assertFalse(step_data["restricted"])
        self.assertFalse(step_data["truncated"])
        self.assertIn("_TAIL_MARKER_XYZ", step_data["text"])
        self.assertGreater(len(step_data["text"]), 400_000)

        # SYSTEM_MESSAGE step must be restricted
        sys_step = transcript_reader.read_step_from_transcript_full(self.cid_user_1, step_index=1)
        self.assertEqual(sys_step, {"step_index": 1, "restricted": True, "text": ""})

        # read_conversation_turns streams past >360 KB lines without losing earlier or later turns
        turns, latest = transcript_reader.read_conversation_turns(self.cid_user_1, min_step_index=-1)
        self.assertEqual(latest, 3)
        step_indices = [t["step_index"] for t in turns]
        self.assertIn(0, step_indices)
        self.assertIn(2, step_indices)
        self.assertIn(3, step_indices)
        self.assertNotIn(1, step_indices)


if __name__ == "__main__":
    unittest.main()
