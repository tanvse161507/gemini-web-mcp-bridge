from pathlib import Path
import re
import unittest

from gemini2anti import mcp_server


class TestUiBundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.panel_path = Path(mcp_server.PANEL_HTML_PATH)
        cls.html = mcp_server.gemini_web_panel_html()

    def test_bundle_exists_loads_and_has_strict_csp(self) -> None:
        self.assertTrue(self.panel_path.is_file())
        self.assertGreater(len(self.html), 50_000)
        csp_match = re.search(
            r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"',
            self.html,
            re.IGNORECASE,
        )
        self.assertIsNotNone(csp_match)
        csp = csp_match.group(1)
        self.assertIn("default-src 'none'", csp)
        self.assertIn("img-src data:", csp)
        self.assertIn("connect-src 'none'", csp)

    def test_zero_external_network_dependencies(self) -> None:
        self.assertEqual(re.findall(r"<script\b[^>]*\bsrc\s*=", self.html, re.IGNORECASE), [])
        self.assertEqual(re.findall(r"<link\b[^>]*\bhref\s*=", self.html, re.IGNORECASE), [])
        self.assertEqual(re.findall(r"\bfetch\s*\(", self.html), [])
        self.assertEqual(re.findall(r"\bXMLHttpRequest\b", self.html), [])
        self.assertNotIn("cdn.jsdelivr.net", self.html)
        self.assertNotIn("unpkg.com", self.html)

    def test_xss_and_markdown_image_sanitization_hooks(self) -> None:
        # Minified esbuild bundle retains the HTML escaping transforms and marked renderer overrides
        self.assertRegex(self.html, r'replaceAll\(["\']&["\'],\s*["\']&amp;["\']\)')
        self.assertRegex(self.html, r'replaceAll\(["\']<["\'],\s*["\']&lt;["\']\)')
        self.assertRegex(self.html, r"\bimage\s*\([^)]*\)\s*\{")
        self.assertRegex(self.html, r"\bhtml\s*\([^)]*\)\s*\{")
        self.assertIn("[Image:", self.html)
        self.assertIn("data-ext-link=", self.html)
        self.assertRegex(self.html, r"data:image\\?/")
        self.assertNotRegex(self.html, r'<img[^>]+src=["\']https?://')

    def test_antigravity_theme_vars_svg_and_components(self) -> None:
        for css_var in (
            "--font-sans",
            "--font-mono",
            "--color-background-primary",
            "--color-background-secondary",
            "--color-text-primary",
            "--color-text-secondary",
            "--color-border-primary",
        ):
            with self.subTest(css_var=css_var):
                self.assertIn(css_var, self.html)

        for hook in (
            "<svg",
            "thought-block",
            "Thought",
            "inspected-card",
            "inspected-list",
            "callout-note",
            "callout-tip",
            "callout-warning",
            "callout-important",
            "callout-caution",
            "task-checkbox",
            "code-card",
            "code-copy-btn",
            "contextDrawer",
            "app_bind_workspace",
            "app_inspect_session_context",
            "btnBindWorkspace",
            "btnClearWorkspace",
            "btnFollowHost",
            "btnDrawerFollowHost",
            "ambiguityBanner",
            "ambiguous_candidates",
            "data-pick-cid",
            "app_start_direct_chat",
            "app_poll_direct_chat",
            "app_cancel_direct_chat",
            "btnCancelChat",
            "app_copy_clipboard",
            "request_id",
            "upstream_degraded",
            "--bg-float",
            "liveThoughtDetails",
            "liveThoughtLabel",
            "thought-live",
            "msg-live",
            "partial_thoughts",
            "partial_text",
            "thinking_sec",
            "app_revert_chat",
            "data-undo-user",
            "data-edit-user",
            "data-retry",
            "inlineEditInput",
            "btnSubmitInlineEdit",
            "btnCancelInlineEdit",
            "app_new_chat_thread",
            "app_select_chat_thread",
            "app_delete_chat_thread",
            "app_clear_chat_history",
            "app_remote_history",
            "historyDrawer",
            "btnNewThread",
            "btnHistoryDrawer",
            "btnClearSessionHistory",
            "btnClearAllHistory",
            "data-open-thread",
            "data-del-thread",
            "app_check_context_health",
            "compactGuardModal",
            "btnConfirmCompactRun",
            "btnSkipCompactOnce",
            "auto_compact_guard",
            "compact_threshold_pct",
            "btnTriggerCompactBar",
            "btnToggleCompactGuard",
            "selectCompactThreshold",
            "viewed_conversation_id",
            "viewed_annotation_ns",
            "handoverBaselineAnnNs",
            "lastObservedViewedCid",
            "com.google.antigravity/message",
            "app_build_session_handover",
            "app_finalize_new_session_handover",
            "handoverTargetCid",
            # M3 Pill Permission Tiers & Slash-Command Allocation UI hooks
            "pillPermissionGroup",
            "slashAllocSection",
            "btnToggleSlashMatrix",
            "btnResetCmdOverrides",
            "pill-tier-badge",
            "data-pill-perm",
            "data-cmd-override",
            "pill-perm-panel",
            "pill-perm-group",
            "pill-perm-btn",
            "slash-select",
            "slash-lock-badge",
            "pill_permission",
            "command_overrides",
            "delegation_matrix",
            # All 10 canonical slash commands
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
            # M4 Pre-Reasoning Advisor, Pill Preflight & Stream Polling Resilience hooks
            "routingAdvisorModal",
            "app_preflight_check",
            "switch_model_and_run",
            "handover_new_session_and_run",
            "new_panel_thread_and_run",
            "route_to_gemini_web_panel",
            "route_to_agent",
            "keep_and_run",
            "chkAdvisorSnooze",
            "btnCancelAdvisorModal",
            "skipAdvisorGate",
            "skipCompactGate",
            "pendingUserTs",
            "preSendCount",
            "lastPillRiskKey",
            "Preflight:",
            "recovering",
            # Unified 6-item Add Context hooks
            "app_context_catalog",
            "app_stage_context_upload",
            "ctxLocalFileInput",
            "Add Context",
            "Files",
            "Folder",
            "Mentions",
            "Actions",
            "Browser",
            "Drive",
            "Log in",
            "btnToggleCtxMode",
            # Quota-reduction optimization hooks
            "btnTogglePatchMode",
            "patch_first_mode",
            "sessionTelemetryCard",
            "request_web_patch_first",
            "outline_not_patch_ready",
            "heavy_host_quota_burn",
            "high_host_thinking_burn",
            "lower_thinking_and_run",
            "web_delegation_gap",
            "data-convert-patch",
            "btnTogglePatchFirstPref",
            "warn_heavy_host_burn",
            "btnToggleHeavyHostWarn",
            "app_recycle_connection",
            "btnRecycleConn",
            "mirror_mode",
            "pendingHostSync",
            # P0-P3 Neon stream checkpoint/resume hooks
            "data-resume-cp",
            "resume_checkpoint_id",
            "checkpoint-salvage-box",
            "resumed_from_checkpoint",
        ):
            with self.subTest(hook=hook):
                self.assertIn(hook, self.html)

        # Tier controls for all 3 permission tiers rendered from VALID_PILL_PERMISSIONS / TIER_META_LOCAL
        for tier_id in ("low", "medium", "high"):
            with self.subTest(tier_id=tier_id):
                self.assertRegex(self.html, rf'\b{tier_id}\b')
        dot = r"(?:·|\\xB7|\\u00[bB]7)"
        self.assertRegex(self.html, rf'Th(?:ấ|\\u1EA5)p\s*{dot}\s*T(?:ư|\\u01B0)\s*v(?:ấ|\\u1EA5)n')
        self.assertRegex(self.html, rf'Trung\s*b(?:ì|\\xEC|\\u00[eE]C)nh\s*{dot}\s*(?:Đ|\\u0110)(?:ồ|\\u1ED3)ng\s*d(?:ẫ|\\u1EAB)n')
        self.assertRegex(self.html, rf'Cao\s*{dot}\s*Web\s*ch(?:ủ|\\u1EE7)\s*tr(?:ì|\\xEC|\\u00[eE]C)')

        self.assertNotIn('text:"/compact"', self.html)
        self.assertNotIn("text: \"/compact\"", self.html)
        self.assertNotIn("window.confirm(", self.html)
        self.assertEqual(re.findall(r"\bfetch\s*\(", self.html), [])
        self.assertEqual(re.findall(r"\bXMLHttpRequest\b", self.html), [])

        self.assertRegex(self.html, r"\.toast\s*\{[^}]*top:\s*48px")
        self.assertNotIn("Trình duyệt chặn clipboard", self.html)

        # Status bar must wrap gracefully on resize without truncating/cutting off text
        self.assertRegex(self.html, r"\.host-mode-text\s*\{[^}]*white-space:\s*normal")
        self.assertRegex(self.html, r"\.host-mode-text\s*>\s*svg\s*\{[^}]*flex-shrink:\s*0")
        self.assertRegex(self.html, r"\.ctx-health-group\s*\{[^}]*flex-wrap:\s*wrap")

        # Unicode-escaped Vietnamese label in esbuild output ("Theo dõi Host" -> "Theo d\xF5i Host")
        self.assertRegex(self.html, r"Theo d(?:õ|\\xF5|\\u00[fF]5)i Host")


if __name__ == "__main__":
    unittest.main()
