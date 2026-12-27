import contextlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_doctor_module():
    doc_path = REPO_ROOT / "scripts" / "doctor.py"
    spec = importlib.util.spec_from_file_location("gemini_doctor", str(doc_path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["gemini_doctor"] = mod
    spec.loader.exec_module(mod)
    return mod


class TestDoctorAndPackaging(unittest.TestCase):
    def test_required_opensource_files_exist_and_are_clean(self) -> None:
        required_files = [
            "LICENSE",
            "README.md",
            "CONTRIBUTING.md",
            "docs/QUICKSTART.md",
            ".env.example",
            "mcp_config.example.json",
            "scripts/doctor.py",
            "pyproject.toml",
            ".gitignore",
        ]
        for rel in required_files:
            with self.subTest(file=rel):
                p = REPO_ROOT / rel
                self.assertTrue(p.is_file(), f"Missing required file: {rel}")

        lic = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("MIT License", lic)
        self.assertIn("Copyright (c) 2026 Tuấn Anh Nguyễn Văn", lic)

        cfg_ex = json.loads((REPO_ROOT / "mcp_config.example.json").read_text(encoding="utf-8"))
        self.assertIn("mcpServers", cfg_ex)
        self.assertIn("gemini-web", cfg_ex["mcpServers"])

        gi = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        for pat in (".env", "!.env.example", "panel_chats_history.json", "cookies*.json", "*.har"):
            with self.subTest(gitignore_pattern=pat):
                self.assertIn(pat, gi)

        # Ensure no personal local user directory leaked into packaging docs/configs
        for rel in ("README.md", "CONTRIBUTING.md", "docs/QUICKSTART.md", ".env.example", "mcp_config.example.json", "pyproject.toml"):
            txt = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertNotIn("Tuan Anh FPT", txt, f"Personal local path leaked in {rel}")

    def test_doctor_never_leaks_cookie_values_in_human_or_json_output(self) -> None:
        doctor = _load_doctor_module()
        fake_psid = "g.a000FAKE_SECRET_COOKIE_1234567890"
        fake_ts = "sidts-FAKE_SECRET_TS_1234567890"
        fake_cc = "APD_FAKE_SECRET_CC_1234567890"

        with patch(
            "gemini2anti.config.get_gemini_credentials",
            return_value=(fake_psid, fake_ts, fake_cc, "TEST_BROWSER"),
        ):
            buf_human = io.StringIO()
            with contextlib.redirect_stdout(buf_human):
                rc_human = doctor.main([])
            out_human = buf_human.getvalue()
            self.assertEqual(rc_human, 0)
            self.assertIn("found=True", out_human)
            self.assertIn("TEST_BROWSER", out_human)
            for secret in ("g.a000FAKE_SECRET", "sidts-FAKE_SECRET", "APD_FAKE_SECRET", "1234567890"):
                self.assertNotIn(secret, out_human)

            buf_json = io.StringIO()
            with contextlib.redirect_stdout(buf_json):
                rc_json = doctor.main(["--json"])
            out_json = buf_json.getvalue()
            self.assertEqual(rc_json, 0)
            parsed = json.loads(out_json)
            self.assertTrue(parsed["ok"])
            self.assertTrue(parsed["auth"]["found"])
            self.assertTrue(parsed["auth"]["has_psidts"])
            for secret in ("g.a000FAKE_SECRET", "sidts-FAKE_SECRET", "APD_FAKE_SECRET", "1234567890"):
                self.assertNotIn(secret, out_json)

    def test_doctor_offline_mode_succeeds(self) -> None:
        doctor = _load_doctor_module()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = doctor.main(["--offline", "--json"])
        self.assertEqual(rc, 0)
        parsed = json.loads(buf.getvalue())
        self.assertTrue(parsed["ok"])
        self.assertTrue(parsed["ui_bundle"]["csp_ok"])
        self.assertFalse(parsed["auth"]["checked"])


if __name__ == "__main__":
    unittest.main()
