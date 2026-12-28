import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from gemini2anti import client as client_mod
from gemini2anti import delegation_policy as dp
from gemini2anti import mcp_server, session_context, transcript_reader


REPO_ROOT = Path(__file__).resolve().parent.parent
APP_JS_PATH = REPO_ROOT / "ui_src" / "app.js"

EXPECTED_COMMANDS = (
    "/kg4",
    "/plan",
    "/grill-me",
    "/boost",
    "/teamwork",
    "/goal",
    "/learn",
    "/browser",
    "/schedule",
    "/compact",
)

EXPECTED_TIER_DEFAULTS = {
    "low": {
        "/kg4": "web_only",
        "/plan": "antigravity_lead",
        "/grill-me": "antigravity_lead",
        "/boost": "antigravity_lead",
        "/teamwork": "antigravity_only",
        "/goal": "antigravity_only",
        "/learn": "antigravity_only",
        "/browser": "antigravity_only",
        "/schedule": "antigravity_only",
        "/compact": "antigravity_only",
    },
    "medium": {
        "/kg4": "web_only",
        "/plan": "hybrid",
        "/grill-me": "hybrid",
        "/boost": "hybrid",
        "/teamwork": "hybrid",
        "/goal": "hybrid",
        "/learn": "antigravity_lead",
        "/browser": "antigravity_only",
        "/schedule": "antigravity_only",
        "/compact": "antigravity_only",
    },
    "high": {
        "/kg4": "web_only",
        "/plan": "web_lead",
        "/grill-me": "web_lead",
        "/boost": "web_lead",
        "/teamwork": "hybrid",
        "/goal": "hybrid",
        "/learn": "hybrid",
        "/browser": "antigravity_only",
        "/schedule": "antigravity_only",
        "/compact": "antigravity_only",
    },
}


class TestDelegationPolicyUnit(unittest.TestCase):
    def test_tiers_meta_and_normalize_pill_permission(self) -> None:
        self.assertEqual(dp.VALID_PILL_PERMISSIONS, ("low", "medium", "high"))
        self.assertEqual(dp.DEFAULT_PILL_PERMISSION, "medium")

        for tier in dp.VALID_PILL_PERMISSIONS:
            meta = dp.TIER_META[tier]
            self.assertEqual(meta["id"], tier)
            for key in ("label", "short_label", "badge", "brain_owner", "hands_owner", "description"):
                self.assertTrue(meta[key], f"Missing {key} in TIER_META[{tier}]")

        self.assertEqual(dp.normalize_pill_permission("low"), "low")
        self.assertEqual(dp.normalize_pill_permission("  HIGH "), "high")
        self.assertEqual(dp.normalize_pill_permission("MeDiUm"), "medium")
        self.assertEqual(dp.normalize_pill_permission("invalid"), "medium")
        self.assertEqual(dp.normalize_pill_permission("", fallback="low"), "low")
        self.assertEqual(dp.normalize_pill_permission(None, fallback="high"), "high")
        self.assertEqual(dp.normalize_pill_permission(123, fallback="bad"), "medium")

    def test_all_ten_slash_commands_across_all_tiers(self) -> None:
        self.assertEqual(
            tuple(spec["command"] for spec in dp.SLASH_COMMAND_SPECS),
            EXPECTED_COMMANDS,
        )

        for tier in dp.VALID_PILL_PERMISSIONS:
            resolved = dp.resolve_command_allocation(tier)
            self.assertEqual(len(resolved), 10)
            by_cmd = {item["command"]: item for item in resolved}
            self.assertEqual(tuple(by_cmd.keys()), EXPECTED_COMMANDS)

            for cmd, expected_mode in EXPECTED_TIER_DEFAULTS[tier].items():
                with self.subTest(tier=tier, command=cmd):
                    entry = by_cmd[cmd]
                    self.assertEqual(entry["mode"], expected_mode)
                    self.assertEqual(entry["default_mode"], expected_mode)
                    self.assertFalse(entry["is_overridden"])
                    self.assertFalse(entry["explicit_override"])
                    self.assertTrue(entry["web_role"])
                    self.assertTrue(entry["antigravity_role"])
                    self.assertTrue(entry["web_strength"])
                    self.assertTrue(entry["antigravity_strength"])
                    self.assertIn(entry["mode"], entry["allowed_modes"])
                    if cmd in ("/browser", "/schedule", "/compact"):
                        self.assertTrue(entry["locked"])
                        self.assertEqual(entry["allowed_modes"], ["antigravity_only"])
                        self.assertTrue(entry["locked_reason"])
                    else:
                        self.assertFalse(entry["locked"])

    def test_capability_locks_and_sanitize_command_overrides(self) -> None:
        # Locked host commands can NEVER be overridden away from antigravity_only
        for locked_cmd in ("/browser", "/schedule", "/compact"):
            for bad_mode in ("web_only", "web_lead", "hybrid", "antigravity_lead"):
                self.assertEqual(dp.sanitize_command_overrides({locked_cmd: bad_mode}), {})
            # Even explicit antigravity_only stays antigravity_only and is never marked overridden
            resolved = dp.resolve_command_allocation("high", {locked_cmd: "antigravity_only"})
            item = next(r for r in resolved if r["command"] == locked_cmd)
            self.assertEqual(item["mode"], "antigravity_only")
            self.assertFalse(item["is_overridden"])

        # /teamwork and /goal (plus /learn) can NEVER be overridden to web_only or web_lead
        for agy_bound_cmd in ("/teamwork", "/goal", "/learn"):
            for forbidden_mode in ("web_only", "web_lead"):
                self.assertEqual(
                    dp.sanitize_command_overrides({agy_bound_cmd: forbidden_mode}),
                    {},
                )
            for allowed_mode in ("hybrid", "antigravity_lead", "antigravity_only"):
                self.assertEqual(
                    dp.sanitize_command_overrides({agy_bound_cmd: allowed_mode}),
                    {agy_bound_cmd: allowed_mode},
                )

        # Case normalization, leading slash, unknown commands/modes dropped, canonical order
        cleaned = dp.sanitize_command_overrides(
            {
                "TEAMWORK": "antigravity_lead",
                "PLAN": " HYBRID ",
                " /Grill-Me ": "WEB_LEAD",
                "/unknown": "hybrid",
                "/boost": "bogus_mode",
                "/browser": "web_only",
                "/kg4": "antigravity_only",
                "": "hybrid",
                123: "hybrid",
                "/learn": 456,
            }
        )
        self.assertEqual(
            list(cleaned.items()),
            [
                ("/plan", "hybrid"),
                ("/grill-me", "web_lead"),
                ("/teamwork", "antigravity_lead"),
            ],
        )
        self.assertEqual(dp.sanitize_command_overrides(None), {})
        self.assertEqual(dp.sanitize_command_overrides(["/plan"]), {})

    def test_is_overridden_only_when_differs_from_tier_default(self) -> None:
        # On medium, /plan default is hybrid -> explicit hybrid is NOT overridden
        res_same = dp.resolve_command_allocation("medium", {"/plan": "hybrid"})
        plan_same = next(r for r in res_same if r["command"] == "/plan")
        self.assertEqual(plan_same["mode"], "hybrid")
        self.assertTrue(plan_same["explicit_override"])
        self.assertFalse(plan_same["is_overridden"])

        # Same override on high (where /plan default is web_lead) -> IS overridden
        res_diff = dp.resolve_command_allocation("high", {"/plan": "hybrid"})
        plan_diff = next(r for r in res_diff if r["command"] == "/plan")
        self.assertEqual(plan_diff["mode"], "hybrid")
        self.assertEqual(plan_diff["default_mode"], "web_lead")
        self.assertTrue(plan_diff["explicit_override"])
        self.assertTrue(plan_diff["is_overridden"])

    def test_build_pill_directive_bounds_kg4_precedence_and_boundaries(self) -> None:
        models = ("auto", "gemini-3-pro", "gemini-4", "gemini-3-flash", "gemini-helium", "gemini-neon", "gemini-carbon")
        thinking_levels = ("low", "medium", "high")
        override_sets = (
            {},
            {"/kg4": "web_lead", "/plan": "web_lead", "/grill-me": "antigravity_lead", "/boost": "web_lead"},
            {"/plan": "antigravity_lead", "/teamwork": "antigravity_only", "/goal": "antigravity_only", "/learn": "hybrid"},
        )

        texts_by_tier: dict[str, str] = {}
        for tier in dp.VALID_PILL_PERMISSIONS:
            for model in models:
                for thinking in thinking_levels:
                    for overrides in override_sets:
                        with self.subTest(tier=tier, model=model, thinking=thinking, overrides=overrides):
                            res = dp.build_pill_directive(model, thinking, tier, overrides)
                            txt = res["text"]
                            self.assertLessEqual(len(txt), dp.MAX_PILL_DIRECTIVE_CHARS)
                            self.assertLessEqual(len(txt), 1200)
                            self.assertTrue(res["label"])
                            self.assertTrue(res["description"])
                            self.assertTrue(res["summary_line"])
                            self.assertIn('model="panel"', txt)
                            self.assertIn("/kg4", txt)
                            self.assertIn('model="gemini-4"', txt)
                            self.assertIn("extended_thinking=True", txt)
                            self.assertIn("chỉ-đọc", txt)
                            self.assertIn("/browser", txt)
                            self.assertIn("/schedule", txt)
                            self.assertIn("/compact", txt)
                            self.assertIn("/teamwork", txt)
            texts_by_tier[tier] = dp.build_pill_directive("auto", "high", tier)["text"]

        self.assertIn("QUYỀN THẤP", texts_by_tier["low"])
        self.assertIn("QUYỀN TRUNG BÌNH", texts_by_tier["medium"])
        self.assertIn("QUYỀN CAO", texts_by_tier["high"])
        self.assertEqual(len(set(texts_by_tier.values())), 3)

    def test_long_unmapped_model_does_not_clip_directive_tail_python(self) -> None:
        long_model = "custom-model-" + "x" * 1200
        all_overrides = {
            "/kg4": "web_lead",
            "/plan": "web_lead",
            "/grill-me": "web_lead",
            "/boost": "web_lead",
            "/teamwork": "antigravity_lead",
            "/goal": "antigravity_only",
            "/learn": "hybrid",
        }
        res = dp.build_pill_directive(long_model, "medium", "high", all_overrides)
        txt = res["text"]
        self.assertLessEqual(len(txt), dp.MAX_PILL_DIRECTIVE_CHARS)
        self.assertLessEqual(len(txt), 1200)
        self.assertIn("custom-model-", res["label"])
        self.assertIn("…", res["label"])
        for expected in (
            'model="panel"',
            "/kg4",
            'model="gemini-4"',
            "extended_thinking=True",
            "chỉ-đọc",
            "/browser",
            "/schedule",
            "/compact",
            "/teamwork",
            "Phân bổ slash:",
        ):
            self.assertIn(expected, txt)

    def test_get_delegation_matrix_payload(self) -> None:
        payload = dp.get_delegation_matrix_payload(
            {
                "selected_model": "gemini-helium",
                "thinking_level": "medium",
                "pill_permission": "high",
                "command_overrides": {"PLAN": "hybrid", "/browser": "web_only"},
            }
        )
        expected_keys = {
            "selected_model",
            "thinking_level",
            "pill_permission",
            "tier_meta",
            "command_overrides",
            "commands",
            "pill_preview",
            "signature",
        }
        self.assertEqual(set(payload.keys()), expected_keys)
        self.assertEqual(payload["selected_model"], "gemini-helium")
        self.assertEqual(payload["thinking_level"], "medium")
        self.assertEqual(payload["pill_permission"], "high")
        self.assertEqual(payload["tier_meta"]["id"], "high")
        self.assertEqual(payload["command_overrides"], {"/plan": "hybrid"})
        self.assertEqual(len(payload["commands"]), 10)
        self.assertIn("text", payload["pill_preview"])
        self.assertLessEqual(len(payload["pill_preview"]["text"]), 1200)
        self.assertEqual(payload["signature"], 'gemini-helium|medium|high|{"/plan": "hybrid"}')

    def test_build_pill_directive_with_risk_context_and_truncation_safety(self) -> None:
        base_prefs = {
            "selected_model": "gemini-neon",
            "thinking_level": "high",
            "pill_permission": "high",
            "command_overrides": {"/plan": "hybrid"},
        }
        base_dir = dp.build_pill_directive("gemini-neon", "high", "high", {"/plan": "hybrid"})
        base_mat = dp.get_delegation_matrix_payload(base_prefs)

        # risk_context={"overall_level": "ok"} -> byte-for-byte identical to baseline
        ok_ctx = {
            "overall_level": "ok",
            "should_confirm": False,
            "pill_risk_summary": "",
            "snooze_key": "direct_chat|gemini-neon|cp0|ok|none",
        }
        self.assertEqual(
            dp.build_pill_directive("gemini-neon", "high", "high", {"/plan": "hybrid"}, risk_context=ok_ctx),
            base_dir,
        )
        self.assertEqual(
            dp.get_delegation_matrix_payload(base_prefs, risk_context=ok_ctx),
            base_mat,
        )

        # Full RoutingAdvisory with warn/critical -> appends Preflight clause within 1200 chars
        for tier in dp.VALID_PILL_PERMISSIONS:
            advisory = {
                "overall_level": "critical",
                "should_confirm": True,
                "pill_risk_summary": "Neon lỗi upstream; Ngữ cảnh AGY 86%",
                "snooze_key": "direct_chat|gemini-neon|cp0|warn|context_near_limit,model_degraded",
            }
            res = dp.build_pill_directive("gemini-neon", "high", tier, {"/plan": "hybrid"}, risk_context=advisory)
            txt = res["text"]
            self.assertLessEqual(len(txt), dp.MAX_PILL_DIRECTIVE_CHARS)
            self.assertIn("Preflight: Neon lỗi upstream; Ngữ cảnh AGY 86%.", txt)
            for expected in (
                'model="panel"',
                "/kg4",
                'model="gemini-4"',
                "extended_thinking=True",
                "chỉ-đọc",
                "/browser",
                "/schedule",
                "/compact",
                "/teamwork",
                "Phân bổ slash:",
            ):
                self.assertIn(expected, txt)

        # Compact risk_context {degraded_models, host_model, context_health, client_health}
        compact_warn = {
            "degraded_models": ["gemini-neon"],
            "host_model": "gemini-neon",
            "context_health": {"usage_pct": 85.0, "near_limit": True, "level": "warn", "checkpoint_count": 1},
            "client_health": {"needs_recycle": False, "cookie_rotation_risk": False},
        }
        mat_warn = dp.get_delegation_matrix_payload(base_prefs, risk_context=compact_warn)
        self.assertIn("Preflight:", mat_warn["pill_preview"]["text"])
        self.assertLessEqual(len(mat_warn["pill_preview"]["text"]), 1200)
        self.assertTrue(mat_warn.get("risk_key"))

        compact_ok = {
            "degraded_models": [],
            "host_model": "gemini-helium",
            "context_health": {"usage_pct": 20.0, "near_limit": False, "level": "ok", "checkpoint_count": 0},
            "client_health": {"needs_recycle": False, "cookie_rotation_risk": False},
        }
        self.assertEqual(
            dp.get_delegation_matrix_payload(
                {**base_prefs, "selected_model": "gemini-helium"},
                risk_context=compact_ok,
            ),
            dp.get_delegation_matrix_payload({**base_prefs, "selected_model": "gemini-helium"}),
        )

        # Overlong summary truncates ONLY the Preflight clause, keeping core clauses intact
        huge_advisory = {
            "overall_level": "critical",
            "pill_risk_summary": "Cảnh báo cực dài " + ("x" * 1000),
            "snooze_key": "direct_chat|gemini-neon|cp0|critical|model_degraded",
        }
        bounded = dp.build_pill_directive("gemini-neon", "high", "high", {"/plan": "hybrid"}, risk_context=huge_advisory)
        self.assertLessEqual(len(bounded["text"]), 1200)
        self.assertIn("Preflight:", bounded["text"])
        for expected in (
            'model="panel"',
            "/kg4",
            'model="gemini-4"',
            "extended_thinking=True",
            "chỉ-đọc",
            "/browser",
            "/schedule",
            "/compact",
            "/teamwork",
            "Phân bổ slash:",
        ):
            self.assertIn(expected, bounded["text"])


class TestClientPanelPrefsDelegation(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_file = Path(self._tmp.name) / "panel_state.json"
        self._patch = patch.object(client_mod, "_PANEL_STATE_FILE", self.state_file)
        self._patch.start()

    def tearDown(self) -> None:
        self._patch.stop()
        self._tmp.cleanup()

    def test_legacy_panel_state_loads_with_safe_defaults(self) -> None:
        legacy_data = {
            "selected_model": "gemini-neon",
            "thinking_level": "low",
            "attach_pill": True,
            "sync_transcript": False,
            "auto_compact_guard": False,
            "compact_threshold_pct": 80,
        }
        self.state_file.write_text(json.dumps(legacy_data), encoding="utf-8")

        loaded = client_mod.load_panel_prefs()
        self.assertEqual(loaded["selected_model"], "gemini-neon")
        self.assertEqual(loaded["thinking_level"], "low")
        self.assertTrue(loaded["attach_pill"])
        self.assertFalse(loaded["sync_transcript"])
        self.assertFalse(loaded["auto_compact_guard"])
        self.assertEqual(loaded["compact_threshold_pct"], 80)
        self.assertEqual(loaded["pill_permission"], "medium")
        self.assertEqual(loaded["command_overrides"], {})

    def test_save_panel_prefs_atomic_preserves_omitted_and_sanitizes(self) -> None:
        first = client_mod.save_panel_prefs(
            {
                "selected_model": "gemini-helium",
                "thinking_level": "medium",
                "attach_pill": True,
                "pill_permission": "high",
                "command_overrides": {"PLAN": "hybrid", "/browser": "web_only"},
                "auto_compact_guard": False,
                "compact_threshold_pct": 65,
            }
        )
        self.assertEqual(first["pill_permission"], "high")
        self.assertEqual(first["command_overrides"], {"/plan": "hybrid"})

        # Partial save preserves all omitted fields
        second = client_mod.save_panel_prefs({"thinking_level": "high"})
        self.assertEqual(second["selected_model"], "gemini-helium")
        self.assertEqual(second["thinking_level"], "high")
        self.assertTrue(second["attach_pill"])
        self.assertEqual(second["pill_permission"], "high")
        self.assertEqual(second["command_overrides"], {"/plan": "hybrid"})
        self.assertFalse(second["auto_compact_guard"])
        self.assertEqual(second["compact_threshold_pct"], 65)

        # No stray temp files left around
        leftovers = [p.name for p in self.state_file.parent.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])


class TestMcpDelegationIntegration(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root_tmp = Path(self._tmp.name).resolve()
        self.brain_dir = self.root_tmp / "brain"
        self.brain_dir.mkdir(parents=True, exist_ok=True)
        self.state_file = self.root_tmp / "panel_state.json"
        self.chats_file = self.root_tmp / "panel_chats.json"
        self.workspaces_file = self.root_tmp / "panel_workspaces.json"

        self.bridge = client_mod.GeminiWebBridge()
        self._patches = [
            patch.object(transcript_reader, "BRAIN_DIR", self.brain_dir),
            patch.object(session_context, "BRAIN_DIR", self.brain_dir),
            patch.object(client_mod, "_PANEL_STATE_FILE", self.state_file),
            patch.object(client_mod, "_PANEL_CHATS_FILE", self.chats_file),
            patch.object(client_mod, "_PANEL_WORKSPACES_FILE", self.workspaces_file),
            patch.object(client_mod, "bridge", self.bridge),
            patch.object(mcp_server, "bridge", self.bridge),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    async def test_app_save_prefs_partial_normalization_validation_and_matrix(self) -> None:
        # Initial full config
        init_res = await mcp_server.app_save_prefs(
            selected_model="gemini-helium",
            thinking_level="medium",
            attach_pill=True,
            pill_permission="low",
            command_overrides={"/plan": "hybrid"},
            sync_transcript=False,
            auto_compact_guard=False,
            compact_threshold_pct=65,
        )
        self.assertFalse(init_res.is_error)
        self.assertEqual(init_res.structured_content["prefs"]["pill_permission"], "low")
        self.assertEqual(init_res.structured_content["prefs"]["command_overrides"], {"/plan": "hybrid"})

        # Partial update: normalizes " HIGH " -> "high" and preserves omitted fields
        norm_res = await mcp_server.app_save_prefs(pill_permission=" HIGH ")
        self.assertFalse(norm_res.is_error)
        sc = norm_res.structured_content
        self.assertTrue(sc["ok"])
        prefs = sc["prefs"]
        self.assertEqual(prefs["pill_permission"], "high")
        self.assertEqual(prefs["selected_model"], "gemini-helium")
        self.assertEqual(prefs["thinking_level"], "medium")
        self.assertTrue(prefs["attach_pill"])
        self.assertEqual(prefs["command_overrides"], {"/plan": "hybrid"})
        self.assertFalse(prefs["sync_transcript"])
        self.assertFalse(prefs["auto_compact_guard"])
        self.assertEqual(prefs["compact_threshold_pct"], 65)
        self.assertIn("delegation_matrix", sc)
        self.assertEqual(sc["delegation_matrix"], dp.get_delegation_matrix_payload(prefs))

        # Partial update: sanitizes command_overrides and preserves pill_permission/model
        ov_res = await mcp_server.app_save_prefs(
            command_overrides={
                "PLAN": "antigravity_lead",
                "/browser": "web_only",
                "/teamwork": "web_lead",
                "/schedule": "hybrid",
            }
        )
        self.assertFalse(ov_res.is_error)
        ov_sc = ov_res.structured_content
        self.assertEqual(ov_sc["prefs"]["command_overrides"], {"/plan": "antigravity_lead"})
        self.assertEqual(ov_sc["prefs"]["pill_permission"], "high")
        self.assertEqual(ov_sc["prefs"]["selected_model"], "gemini-helium")
        self.assertEqual(
            ov_sc["delegation_matrix"]["command_overrides"],
            {"/plan": "antigravity_lead"},
        )

        # Rejects invalid pill_permission without mutating persisted state
        bad_perm = await mcp_server.app_save_prefs(pill_permission="superadmin")
        self.assertTrue(bad_perm.is_error)
        self.assertFalse(bad_perm.structured_content["ok"])
        self.assertEqual(client_mod.load_panel_prefs()["pill_permission"], "high")

        # Rejects non-dict command_overrides without mutating persisted state
        bad_ov = await mcp_server.app_save_prefs(command_overrides=["/plan"])  # type: ignore[arg-type]
        self.assertTrue(bad_ov.is_error)
        self.assertFalse(bad_ov.structured_content["ok"])
        self.assertEqual(client_mod.load_panel_prefs()["command_overrides"], {"/plan": "antigravity_lead"})

    async def test_status_and_panel_error_fallback_include_delegation_matrix(self) -> None:
        await mcp_server.app_save_prefs(
            selected_model="gemini-neon",
            thinking_level="low",
            attach_pill=True,
            pill_permission="high",
            command_overrides={"/plan": "hybrid", "/kg4": "web_lead"},
            sync_transcript=False,
        )
        prefs = client_mod.load_panel_prefs()
        expected_matrix = dp.get_delegation_matrix_payload(prefs)

        # 1. Direct _safe_status_payload_from_ctx_state check
        ctx_state = await mcp_server._context_state_strict(conversation_id="", sync_transcript=False)
        direct_payload = mcp_server._safe_status_payload_from_ctx_state(
            status={"status": "connected", "usage_summary": {}, "quotas": {}},
            ctx_state=ctx_state,
            prefs=prefs,
        )
        self.assertEqual(direct_payload["delegation_matrix"], expected_matrix)

        # 2. Connected _build_panel_payload path
        fake_status = {
            "status": "connected",
            "auth_source": "test",
            "usage_summary": {"tier_label": "PRO", "current_5h": {"left_pct": 90}, "weekly": {"left_pct": 80}},
            "quotas": {},
            "available_models": [],
            "default_model": "gemini-4",
        }
        with patch.object(self.bridge, "get_status", new=AsyncMock(return_value=fake_status)):
            _, conn_payload = await mcp_server._build_panel_payload(sync_transcript=False)
        self.assertEqual(conn_payload["status"], "connected")
        self.assertEqual(conn_payload["delegation_matrix"], expected_matrix)

        # 3. Error fallback path in _build_panel_payload when get_status / get_client raises (missing/expired cookies)
        with patch.object(
            self.bridge,
            "get_status",
            new=AsyncMock(side_effect=RuntimeError("CookieMismatch: expired cookies")),
        ):
            summary, err_payload = await mcp_server._build_panel_payload(sync_transcript=False)
        self.assertIn("Không thể kết nối Gemini Web", summary)
        self.assertEqual(err_payload["status"], "error")
        self.assertEqual(err_payload["delegation_matrix"], expected_matrix)

        # 4. Real get_status -> _get_client raising (simulating missing credentials in real flow)
        with patch.object(client_mod, "get_gemini_credentials", return_value=("", "", "", "")):
            with patch.object(client_mod, "get_browser_cookie_list", return_value=([], "")):
                _, cred_err_payload = await mcp_server._build_panel_payload(sync_transcript=False)
        self.assertIn("delegation_matrix", cred_err_payload)
        self.assertEqual(cred_err_payload["delegation_matrix"], expected_matrix)


class TestPythonJsDelegationParity(unittest.TestCase):
    @staticmethod
    def _extract_js_policy_source() -> str:
        src = APP_JS_PATH.read_text(encoding="utf-8")
        c_start = src.index("const MODELS =")
        c_end = src.index("const CALLOUT_META =")
        f_start = src.index("function normalizePillPermission(")
        f_end = src.index("async function syncComposerPill(")
        return (
            "const state = { prefs: {} };\n"
            + src[c_start:c_end]
            + "\n"
            + src[f_start:f_end]
        )

    def test_python_and_js_delegation_parity_via_node(self) -> None:
        node_bin = shutil.which("node")
        self.assertIsNotNone(node_bin, "Node.js is required for Python <-> JS parity verification")

        js_lib = self._extract_js_policy_source()
        cases = [
            {
                "selected_model": "custom-model-" + ("x" * 1200),
                "thinking_level": "medium",
                "pill_permission": "high",
                "command_overrides": {
                    "/kg4": "web_lead",
                    "/plan": "web_lead",
                    "/grill-me": "web_lead",
                    "/boost": "web_lead",
                    "/teamwork": "antigravity_lead",
                    "/goal": "antigravity_only",
                    "/learn": "hybrid",
                },
            }
        ]
        for perm in ("low", "medium", "high", " INVALID ", ""):
            for model in ("auto", "gemini-helium", "gemini-neon", "gemini-carbon", "gemini-4", "gemini-3-pro"):
                for thinking in ("low", "medium", "high"):
                    for overrides in (
                        {},
                        {"/plan": "hybrid", "/kg4": "web_lead"},
                        {"PLAN": "web_lead", "/browser": "web_only", "/teamwork": "web_only", "/compact": "hybrid", "bad": "hybrid"},
                        {"/teamwork": "antigravity_lead", "/goal": "antigravity_only", "/learn": "hybrid"},
                    ):
                        cases.append(
                            {
                                "selected_model": model,
                                "thinking_level": thinking,
                                "pill_permission": perm,
                                "command_overrides": overrides,
                            }
                        )

        driver = (
            js_lib
            + """
const fs = require("fs");
const input = JSON.parse(fs.readFileSync(0, "utf8"));
const results = input.map((prefs) => ({
  signature: computePillSignatureLocal(prefs),
  pill_preview: buildPillDirectiveLocal(prefs),
  command_overrides: sanitizeCommandOverrides(prefs.command_overrides),
  commands: resolveCommandAllocationLocal(prefs.pill_permission, prefs.command_overrides),
}));
process.stdout.write(JSON.stringify(results));
"""
        )

        proc = subprocess.run(
            [node_bin, "-e", driver],
            input=json.dumps(cases, ensure_ascii=False),
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node parity runner failed: {proc.stderr}")
        js_results = json.loads(proc.stdout)
        self.assertEqual(len(js_results), len(cases))

        for prefs, js_res in zip(cases, js_results):
            py_res = dp.get_delegation_matrix_payload(prefs)
            with self.subTest(prefs=prefs):
                self.assertEqual(js_res["signature"], py_res["signature"])
                self.assertEqual(js_res["command_overrides"], py_res["command_overrides"])
                self.assertEqual(js_res["pill_preview"], py_res["pill_preview"])
                self.assertLessEqual(len(js_res["pill_preview"]["text"]), 1200)

                self.assertEqual(len(js_res["commands"]), len(py_res["commands"]))
                for js_cmd, py_cmd in zip(js_res["commands"], py_res["commands"]):
                    for field in (
                        "command",
                        "aliases",
                        "label",
                        "mode",
                        "mode_label",
                        "default_mode",
                        "is_overridden",
                        "explicit_override",
                        "allowed_modes",
                        "locked",
                        "locked_reason",
                    ):
                        self.assertEqual(js_cmd[field], py_cmd[field])


class TestUiAppJsBehavioralRegressions(unittest.TestCase):
    def _run_app_js_scenario(self, scenario_js: str) -> dict:
        node_bin = shutil.which("node")
        if not node_bin:
            raise AssertionError("Node.js is required for UI app.js regression tests")

        src = APP_JS_PATH.read_text(encoding="utf-8")
        body_start = src.index("const ICON_SPARK =")
        body_end = src.rindex("init();")
        app_body = src[body_start:body_end]

        harness = (
            """
const vm = require("vm");

function makeHarness() {
  const toastLog = [];
  const toastEl = {
    _text: "",
    _cls: "",
    set textContent(v) { this._text = v; },
    get textContent() { return this._text; },
    set className(v) {
      this._cls = v;
      if (String(v).includes("show")) {
        toastLog.push({ text: this._text, isError: String(v).includes("toast-error") });
      }
    },
    get className() { return this._cls; },
  };
  const mockHost = {
    caps: { updateModelContext: true },
    modelContextCalls: [],
    serverToolCalls: [],
    callServerTool: async () => ({ structuredContent: { ok: true } }),
    updateModelContext: async (ctx) => {
      mockHost.modelContextCalls.push(JSON.parse(JSON.stringify(ctx)));
    },
  };
  class App {
    getHostCapabilities() { return mockHost.caps; }
    getHostContext() { return {}; }
    callServerTool(req, opts) { return mockHost.callServerTool(req, opts); }
    updateModelContext(ctx) { return mockHost.updateModelContext(ctx); }
    setViewState() { return Promise.resolve(); }
  }
  class Marked {
    parse(s) { return String(s || ""); }
  }
  const sandbox = {
    console,
    Promise,
    Set,
    Map,
    Array,
    Object,
    String,
    Number,
    Boolean,
    JSON,
    Math,
    Date,
    RegExp,
    Error,
    TypeError,
    RangeError,
    parseInt,
    parseFloat,
    isNaN,
    isFinite,
    encodeURIComponent,
    decodeURIComponent,
    App,
    Marked,
    applyDocumentTheme: () => {},
    applyHostStyleVariables: () => {},
    requestAnimationFrame: (cb) => { if (typeof cb === "function") cb(); },
    setTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    document: {
      hidden: false,
      getElementById: (id) => (id === "toast" ? toastEl : null),
      addEventListener: () => {},
      createElement: () => ({ style: {}, setAttribute: () => {}, focus: () => {}, select: () => {} }),
      body: { appendChild: () => {}, removeChild: () => {} },
    },
    window: { addEventListener: () => {} },
    navigator: {},
    __mockHost: mockHost,
    __toastLog: toastLog,
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  return sandbox;
}

const fs = require("fs");
const appCode = fs.readFileSync(0, "utf8") + "\\nthis.__state = state;\\n";
(async () => {
  const sandbox = makeHarness();
  vm.runInContext(appCode, sandbox);
  """
            + scenario_js
            + """
})().catch((err) => {
  console.error(err && err.stack ? err.stack : String(err));
  process.exit(1);
});
"""
        )

        proc = subprocess.run(
            [node_bin, "-e", harness],
            input=app_body,
            text=True,
            encoding="utf-8",
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"Node UI harness failed: {proc.stderr}\n{proc.stdout}")
        return json.loads(proc.stdout)

    def test_ui_save_prefs_out_of_order_race_no_stale_rollback(self) -> None:
        scenario = """
const result = {};

// Scenario A: Slow Call 1 fails AFTER fast Call 2 resolves "low"
{
  const sb = makeHarness();
  vm.runInContext(appCode, sb);
  sb.__state.hostCaps = { updateModelContext: true };
  sb.__state.prefs.pill_permission = "medium";
  sb.__state.prefs.attach_pill = true;

  const pending = [];
  sb.__mockHost.callServerTool = (req) => new Promise((resolve, reject) => {
    pending.push({ args: req.arguments, resolve, reject });
  });

  const p1 = sb.savePrefs({ pill_permission: "high" }, true);
  const p2 = sb.savePrefs({ pill_permission: "low" }, true);

  // Fast Call 2 resolves first with "low"
  pending[1].resolve({
    structuredContent: {
      ok: true,
      prefs: { ...sb.__state.prefs, pill_permission: "low", attach_pill: true },
      delegation_matrix: {
        signature: sb.computePillSignatureLocal({ ...sb.__state.prefs, pill_permission: "low" }),
        pill_preview: sb.buildPillDirectiveLocal({ ...sb.__state.prefs, pill_permission: "low" }),
      },
    },
  });
  await p2;

  // Slow Call 1 rejects late
  pending[0].reject(new Error("late network timeout"));
  await p1;

  result.scenarioA = {
    pillPermission: sb.__state.prefs.pill_permission,
    lastPillSignature: sb.__state.lastPillSignature,
    modelContextCalls: sb.__mockHost.modelContextCalls,
    toastErrors: sb.__toastLog.filter((t) => t.isError),
  };
}

// Scenario B: Slow Call 1 resolves late with "high" AFTER fast Call 2 already resolved "low"
{
  const sb = makeHarness();
  vm.runInContext(appCode, sb);
  sb.__state.hostCaps = { updateModelContext: true };
  sb.__state.prefs.pill_permission = "medium";
  sb.__state.prefs.attach_pill = true;

  const pending = [];
  sb.__mockHost.callServerTool = (req) => new Promise((resolve, reject) => {
    pending.push({ args: req.arguments, resolve, reject });
  });

  const p1 = sb.savePrefs({ pill_permission: "high" }, true);
  const p2 = sb.savePrefs({ pill_permission: "low" }, true);

  // Fast Call 2 resolves first with "low"
  pending[1].resolve({
    structuredContent: {
      ok: true,
      prefs: { ...sb.__state.prefs, pill_permission: "low", attach_pill: true },
      delegation_matrix: {
        signature: sb.computePillSignatureLocal({ ...sb.__state.prefs, pill_permission: "low" }),
        pill_preview: sb.buildPillDirectiveLocal({ ...sb.__state.prefs, pill_permission: "low" }),
      },
    },
  });
  await p2;

  // Slow Call 1 resolves late with stale "high"
  pending[0].resolve({
    structuredContent: {
      ok: true,
      prefs: { ...sb.__state.prefs, pill_permission: "high", attach_pill: true },
      delegation_matrix: {
        signature: sb.computePillSignatureLocal({ ...sb.__state.prefs, pill_permission: "high" }),
        pill_preview: sb.buildPillDirectiveLocal({ ...sb.__state.prefs, pill_permission: "high" }),
      },
    },
  });
  await p1;

  result.scenarioB = {
    pillPermission: sb.__state.prefs.pill_permission,
    lastPillSignature: sb.__state.lastPillSignature,
    modelContextCalls: sb.__mockHost.modelContextCalls,
  };
}

process.stdout.write(JSON.stringify(result));
"""
        out = self._run_app_js_scenario(scenario)

        # Scenario A assertions
        sa = out["scenarioA"]
        self.assertEqual(sa["pillPermission"], "low")
        self.assertEqual(sa["lastPillSignature"], "auto|high|low|{}")
        self.assertEqual(sa["toastErrors"], [])
        self.assertEqual(len(sa["modelContextCalls"]), 1)
        self.assertIn("QUYỀN THẤP", sa["modelContextCalls"][0]["content"][0]["text"])

        # Scenario B assertions
        sb = out["scenarioB"]
        self.assertEqual(sb["pillPermission"], "low")
        self.assertEqual(sb["lastPillSignature"], "auto|high|low|{}")
        self.assertEqual(len(sb["modelContextCalls"]), 1)
        self.assertIn("QUYỀN THẤP", sb["modelContextCalls"][0]["content"][0]["text"])

    def test_ui_apply_payload_attach_pill_true_to_false_clears_composer_pill(self) -> None:
        scenario = """
const basePrefs = {
  selected_model: "auto",
  thinking_level: "high",
  pill_permission: "medium",
  command_overrides: {},
  sync_transcript: false,
  auto_compact_guard: true,
  compact_threshold_pct: 75,
};

// 1. Standard applyPayload: attach_pill true -> false
sandbox.__state.hostCaps = { updateModelContext: true };
sandbox.applyPayload({
  status: "connected",
  usage_summary: { weekly: { left_pct: 80 }, current_5h: { left_pct: 90 } },
  prefs: { ...basePrefs, attach_pill: true },
});
await new Promise((r) => setTimeout(r, 0));
const afterAttach = {
  callCount: sandbox.__mockHost.modelContextCalls.length,
  attachedContentLen: sandbox.__mockHost.modelContextCalls[0]?.content?.length || 0,
  lastSig: sandbox.__state.lastPillSignature,
};

sandbox.applyPayload({
  status: "connected",
  usage_summary: { weekly: { left_pct: 80 }, current_5h: { left_pct: 90 } },
  prefs: { ...basePrefs, attach_pill: false },
});
await new Promise((r) => setTimeout(r, 0));
const afterDetach = {
  callCount: sandbox.__mockHost.modelContextCalls.length,
  lastCall: sandbox.__mockHost.modelContextCalls[sandbox.__mockHost.modelContextCalls.length - 1],
  lastSig: sandbox.__state.lastPillSignature,
  attachPill: sandbox.__state.prefs.attach_pill,
};

// 2. accountOnly applyPayload: attach_pill true -> false
sandbox.applyPayload({
  status: "connected",
  usage_summary: { weekly: { left_pct: 80 }, current_5h: { left_pct: 90 } },
  prefs: { ...basePrefs, attach_pill: true },
}, { accountOnly: true });
await new Promise((r) => setTimeout(r, 0));
const afterAccountAttachLen = sandbox.__mockHost.modelContextCalls[sandbox.__mockHost.modelContextCalls.length - 1]?.content?.length || 0;

sandbox.applyPayload({
  status: "connected",
  usage_summary: { weekly: { left_pct: 80 }, current_5h: { left_pct: 90 } },
  prefs: { ...basePrefs, attach_pill: false },
}, { accountOnly: true });
await new Promise((r) => setTimeout(r, 0));
const afterAccountDetach = {
  lastCall: sandbox.__mockHost.modelContextCalls[sandbox.__mockHost.modelContextCalls.length - 1],
  lastSig: sandbox.__state.lastPillSignature,
};

process.stdout.write(JSON.stringify({
  afterAttach,
  afterDetach,
  afterAccountAttachLen,
  afterAccountDetach,
}));
"""
        out = self._run_app_js_scenario(scenario)

        self.assertEqual(out["afterAttach"]["callCount"], 1)
        self.assertEqual(out["afterAttach"]["attachedContentLen"], 1)
        self.assertEqual(out["afterAttach"]["lastSig"], "auto|high|medium|{}")

        self.assertEqual(out["afterDetach"]["callCount"], 2)
        self.assertEqual(out["afterDetach"]["lastCall"], {"content": []})
        self.assertEqual(out["afterDetach"]["lastSig"], "")
        self.assertFalse(out["afterDetach"]["attachPill"])

        self.assertEqual(out["afterAccountAttachLen"], 1)
        self.assertEqual(out["afterAccountDetach"]["lastCall"], {"content": []})
        self.assertEqual(out["afterAccountDetach"]["lastSig"], "")


if __name__ == "__main__":
    unittest.main()
