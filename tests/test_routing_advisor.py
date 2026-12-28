import unittest

from gemini2anti.routing_advisor import evaluate_routing_risk


class TestRoutingAdvisor(unittest.TestCase):
    def test_healthy_state_never_prompts(self) -> None:
        res = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="high",
            prompt_text="Giải thích ngắn gọn hàm này.",
            attachments=[],
            host_mode={"raw_model": "gemini-4-argon-high", "panel_model": "auto", "mapped": False},
            context_health={
                "usage_pct": 25.0,
                "estimated_tokens": 50_000,
                "ceiling_tokens": 400_000,
                "active_steps": 12,
                "checkpoint_count": 0,
                "threshold_pct": 75,
                "near_limit": False,
                "level": "ok",
            },
            client_health={"needs_recycle": False, "cookie_rotation_risk": False},
            degraded_models=[],
            circuit_breakers={},
            sync_transcript=True,
            panel_turn_count=3,
        )
        self.assertFalse(res["should_confirm"])
        self.assertEqual(res["overall_level"], "ok")
        self.assertEqual(res["risks"], [])
        self.assertEqual(res["options"], [])
        self.assertEqual(res["recommended_option_id"], "")
        self.assertEqual(res["pill_risk_summary"], "")
        self.assertEqual(res["snooze_key"], "direct_chat|auto|cp0|ok|none")

    def test_model_degraded_via_cb_and_locked_carbon(self) -> None:
        res_neon = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-neon",
            thinking_level="medium",
            degraded_models=["gemini-neon"],
            circuit_breakers={
                "gemini-neon": {
                    "state": "open",
                    "failures": 2,
                    "remaining_sec": 158.4,
                    "last_error": "upstream_refusal",
                }
            },
        )
        self.assertTrue(res_neon["should_confirm"])
        self.assertEqual(res_neon["overall_level"], "critical")
        codes = {r["code"] for r in res_neon["risks"]}
        self.assertIn("model_degraded", codes)
        md_risk = next(r for r in res_neon["risks"] if r["code"] == "model_degraded")
        self.assertEqual(md_risk["severity"], "high")
        self.assertIn("upstream_refusal", md_risk["reason"])
        self.assertIn("158s", md_risk["reason"])
        self.assertEqual(res_neon["recommended_option_id"], "switch_model_and_run")
        opt_ids = [o["id"] for o in res_neon["options"]]
        self.assertIn("switch_model_and_run", opt_ids)
        self.assertIn("keep_and_run", opt_ids)

        # Half-open CB on helium
        res_helium_ho = evaluate_routing_risk(
            action="mcp_ask",
            selected_model="gemini-helium",
            thinking_level="medium",
            circuit_breakers={
                "gemini-helium": {
                    "state": "half_open",
                    "remaining_sec": 0.0,
                    "last_error": "ttft_timeout",
                }
            },
        )
        self.assertTrue(res_helium_ho["should_confirm"])
        self.assertEqual(res_helium_ho["overall_level"], "critical")
        self.assertEqual(res_helium_ho["recommended_option_id"], "switch_model_and_run")

        # Locked gemini-carbon
        res_carbon = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-carbon",
            thinking_level="low",
        )
        self.assertTrue(res_carbon["should_confirm"])
        self.assertEqual(res_carbon["overall_level"], "critical")
        self.assertIn("Carbon", res_carbon["pill_risk_summary"])
        self.assertEqual(res_carbon["recommended_option_id"], "switch_model_and_run")

    def test_host_model_degraded_severity_and_routing(self) -> None:
        hm = {
            "raw_model": "gemini-4-neon-high",
            "label": "Gemini Neon",
            "panel_model": "gemini-neon",
            "mapped": True,
        }
        # On direct_chat without mirror_mode -> medium severity
        res_chat = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="medium",
            host_mode=hm,
            degraded_models=["gemini-neon"],
        )
        self.assertTrue(res_chat["should_confirm"])
        self.assertEqual(res_chat["overall_level"], "warn")
        hr = next(r for r in res_chat["risks"] if r["code"] == "host_model_degraded")
        self.assertEqual(hr["severity"], "medium")
        # Never offer switch_model_and_run when selected_model == "auto"
        self.assertNotIn("switch_model_and_run", [o["id"] for o in res_chat["options"]])

        # On send_agent -> high severity + recommends route_to_gemini_web_panel
        res_agent = evaluate_routing_risk(
            action="send_agent",
            selected_model="auto",
            thinking_level="high",
            host_mode=hm,
            degraded_models=["gemini-neon"],
        )
        self.assertTrue(res_agent["should_confirm"])
        self.assertEqual(res_agent["overall_level"], "critical")
        hr_agent = next(r for r in res_agent["risks"] if r["code"] == "host_model_degraded")
        self.assertEqual(hr_agent["severity"], "high")
        self.assertEqual(res_agent["recommended_option_id"], "route_to_gemini_web_panel")
        self.assertIn("route_to_gemini_web_panel", [o["id"] for o in res_agent["options"]])

        # mirrorMode=True on direct_chat -> severity high
        res_mirror = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="medium",
            host_mode={**hm, "mirror_mode": True},
            degraded_models=["gemini-neon"],
        )
        hr_mirror = next(r for r in res_mirror["risks"] if r["code"] == "host_model_degraded")
        self.assertEqual(hr_mirror["severity"], "high")

    def test_host_panel_mismatch_info_does_not_block(self) -> None:
        hm = {
            "raw_model": "gemini-4-neon-high",
            "label": "Gemini Neon",
            "panel_model": "gemini-neon",
            "mapped": True,
        }
        res = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-helium",
            thinking_level="medium",
            host_mode=hm,
            degraded_models=[],
        )
        self.assertFalse(res["should_confirm"])
        self.assertEqual(res["overall_level"], "ok")
        self.assertEqual(len(res["risks"]), 1)
        self.assertEqual(res["risks"][0]["code"], "host_panel_mismatch")
        self.assertEqual(res["risks"][0]["severity"], "info")
        self.assertEqual(res["options"], [])
        self.assertEqual(res["pill_risk_summary"], "")

        # When selected_model == "auto", no mismatch emitted
        res_auto = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            host_mode=hm,
        )
        self.assertEqual(res_auto["risks"], [])

    def test_context_near_limit_snooze_key_and_unpinned_sync_rules(self) -> None:
        warn_ctx = {
            "usage_pct": 82.0,
            "estimated_tokens": 328_000,
            "ceiling_tokens": 400_000,
            "active_steps": 64,
            "checkpoint_count": 0,
            "threshold_pct": 75,
            "near_limit": True,
            "level": "warn",
        }
        crit_ctx = {
            **warn_ctx,
            "usage_pct": 92.0,
            "estimated_tokens": 368_000,
            "level": "critical",
        }

        res_warn = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-helium",
            thinking_level="medium",
            context_health=warn_ctx,
            sync_transcript=True,
        )
        self.assertTrue(res_warn["should_confirm"])
        self.assertEqual(res_warn["overall_level"], "warn")
        cr = next(r for r in res_warn["risks"] if r["code"] == "context_near_limit")
        self.assertEqual(cr["severity"], "high")
        self.assertEqual(cr["meta"]["usage_pct"], 82.0)
        self.assertEqual(cr["meta"]["estimated_tokens"], 328_000)
        self.assertEqual(cr["meta"]["ceiling_tokens"], 400_000)
        self.assertEqual(cr["meta"]["active_steps"], 64)
        self.assertEqual(cr["meta"]["checkpoint_count"], 0)
        self.assertEqual(res_warn["recommended_option_id"], "handover_new_session_and_run")
        self.assertIn("handover_new_session_and_run", [o["id"] for o in res_warn["options"]])
        self.assertNotIn("switch_model_and_run", [o["id"] for o in res_warn["options"]])
        self.assertIn("|cp0|warn|", res_warn["snooze_key"])

        res_crit = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-helium",
            thinking_level="medium",
            context_health=crit_ctx,
            sync_transcript=True,
        )
        self.assertEqual(res_crit["overall_level"], "critical")
        self.assertIn("|cp0|critical|", res_crit["snooze_key"])
        self.assertNotEqual(res_warn["snooze_key"], res_crit["snooze_key"])

        # Medium context pressure: active_steps >= 80 while usage_pct < threshold - 10
        res_steps = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="medium",
            context_health={
                "usage_pct": 52.0,
                "estimated_tokens": 208_000,
                "ceiling_tokens": 400_000,
                "active_steps": 85,
                "checkpoint_count": 1,
                "threshold_pct": 75,
                "near_limit": False,
                "level": "ok",
            },
            sync_transcript=True,
        )
        self.assertTrue(res_steps["should_confirm"])
        self.assertEqual(res_steps["overall_level"], "warn")
        cr_steps = next(r for r in res_steps["risks"] if r["code"] == "context_near_limit")
        self.assertEqual(cr_steps["severity"], "medium")

        # sync_transcript=False -> no context_near_limit, no handover option
        res_unsynced = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-helium",
            thinking_level="medium",
            context_health=crit_ctx,
            sync_transcript=False,
        )
        self.assertFalse(res_unsynced["should_confirm"])
        self.assertEqual(res_unsynced["overall_level"], "ok")
        self.assertEqual(res_unsynced["risks"], [])

        # context_health=None (unpinned) -> no handover option even when other risks confirm
        res_unpinned = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-neon",
            thinking_level="high",
            context_health=None,
            sync_transcript=True,
            degraded_models=["gemini-neon"],
        )
        self.assertTrue(res_unpinned["should_confirm"])
        self.assertNotIn("handover_new_session_and_run", [o["id"] for o in res_unpinned["options"]])

        # Two-decimal usage_pct rounds consistently to 1 decimal place (76.34 -> 76.3%, 80.0 -> 80%)
        res_two_dec = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="high",
            context_health={**warn_ctx, "usage_pct": 76.34},
            sync_transcript=True,
        )
        cr_td = next(r for r in res_two_dec["risks"] if r["code"] == "context_near_limit")
        self.assertIn("76.3%", cr_td["title"])
        self.assertIn("76.3%", cr_td["reason"])
        self.assertEqual(res_two_dec["pill_risk_summary"], "Ngữ cảnh AGY 76.3%")

        res_int_dec = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="high",
            context_health={**warn_ctx, "usage_pct": 80.0},
            sync_transcript=True,
        )
        self.assertEqual(res_int_dec["pill_risk_summary"], "Ngữ cảnh AGY 80%")

    def test_heavy_payload_variants(self) -> None:
        # 1. >= 3 attachments
        res_att_cnt = evaluate_routing_risk(
            attachments=[{"target": "a.py"}, {"target": "b.py"}, {"target": "c.py"}],
        )
        self.assertTrue(res_att_cnt["should_confirm"])
        self.assertIn("heavy_payload", {r["code"] for r in res_att_cnt["risks"]})

        # 2. >= 12_000 chars
        res_chars = evaluate_routing_risk(prompt_text="x" * 12_000, thinking_level="low")
        self.assertIn("heavy_payload", {r["code"] for r in res_chars["risks"]})

        # 3. >= 24_000 attachment bytes
        res_bytes = evaluate_routing_risk(
            attachments=[{"target": "big.log", "bytes": 24_500}],
            thinking_level="low",
        )
        self.assertIn("heavy_payload", {r["code"] for r in res_bytes["risks"]})

        # 4. heavy indicator + >= 4_000 chars
        res_ind = evaluate_routing_risk(
            prompt_text=("Hãy audit toàn bộ repo và kiểm tra các lỗi tiềm ẩn. " + "a" * 4_000),
            thinking_level="low",
        )
        self.assertIn("heavy_payload", {r["code"] for r in res_ind["risks"]})

        # 5. Below thresholds -> ok
        res_small = evaluate_routing_risk(
            prompt_text="a" * 3_500,
            attachments=[{"target": "a.py", "bytes": 1000}],
            thinking_level="low",
        )
        self.assertNotIn("heavy_payload", {r["code"] for r in res_small["risks"]})

    def test_panel_thread_long_and_client_connection_risk(self) -> None:
        res_long = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="medium",
            panel_turn_count=10,
        )
        self.assertTrue(res_long["should_confirm"])
        self.assertEqual(res_long["overall_level"], "warn")
        self.assertEqual(res_long["recommended_option_id"], "new_panel_thread_and_run")
        self.assertIn("new_panel_thread_and_run", [o["id"] for o in res_long["options"]])

        # Not triggered on send_agent
        res_agent = evaluate_routing_risk(
            action="send_agent",
            selected_model="auto",
            thinking_level="medium",
            panel_turn_count=20,
        )
        self.assertNotIn("panel_thread_long", {r["code"] for r in res_agent["risks"]})

        # Client connection risk
        res_conn = evaluate_routing_risk(
            action="direct_chat",
            selected_model="auto",
            thinking_level="low",
            client_health={"needs_recycle": True, "cookie_rotation_risk": True, "client_age_sec": 1600},
        )
        self.assertTrue(res_conn["should_confirm"])
        self.assertIn("client_connection_risk", {r["code"] for r in res_conn["risks"]})
        self.assertIn("Kết nối", res_conn["pill_risk_summary"])

        # Non-Neon + high thinking + needs_recycle alone (no cookie_rotation_risk)
        # keeps client_connection_risk WITHOUT cascading into long_running_stream_risk
        res_helium_idle = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-helium",
            thinking_level="high",
            client_health={"needs_recycle": True, "cookie_rotation_risk": False, "client_idle_sec": 320},
        )
        idle_codes = {r["code"] for r in res_helium_idle["risks"]}
        self.assertIn("client_connection_risk", idle_codes)
        self.assertNotIn("long_running_stream_risk", idle_codes)

        # Cookie rotation risk on Helium + high thinking STILL escalates to long_running_stream_risk
        res_helium_cookie = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-helium",
            thinking_level="high",
            client_health={"needs_recycle": False, "cookie_rotation_risk": True, "cookie_age_sec": 950},
        )
        self.assertIn("long_running_stream_risk", {r["code"] for r in res_helium_cookie["risks"]})

        # Neon + high thinking + needs_recycle STILL escalates to long_running_stream_risk
        res_neon_idle = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-neon",
            thinking_level="high",
            client_health={"needs_recycle": True, "cookie_rotation_risk": False, "client_idle_sec": 320},
        )
        self.assertIn("long_running_stream_risk", {r["code"] for r in res_neon_idle["risks"]})

    def test_long_running_stream_risk_branches(self) -> None:
        # High thinking + Neon on a clean session (no pressure) MUST NOT false-positive
        res_neon_clean = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-neon",
            thinking_level="high",
        )
        self.assertFalse(res_neon_clean["should_confirm"])
        self.assertEqual(res_neon_clean["overall_level"], "ok")
        self.assertEqual(res_neon_clean["risks"], [])
        self.assertEqual(res_neon_clean["pill_risk_summary"], "")

        # High thinking + Neon + long prompt (>=2000 chars) -> medium
        res_neon_long_prompt = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-neon",
            thinking_level="high",
            prompt_text="x" * 2500,
        )
        lr = next(r for r in res_neon_long_prompt["risks"] if r["code"] == "long_running_stream_risk")
        self.assertEqual(lr["severity"], "medium")
        self.assertIn("switch_model_and_run", [o["id"] for o in res_neon_long_prompt["options"]])

        # High thinking + Neon + heavy_payload -> high
        res_neon_heavy = evaluate_routing_risk(
            action="direct_chat",
            selected_model="gemini-neon",
            thinking_level="high",
            prompt_text="x" * 12_500,
        )
        lr2 = next(r for r in res_neon_heavy["risks"] if r["code"] == "long_running_stream_risk")
        self.assertEqual(lr2["severity"], "high")
        self.assertEqual(res_neon_heavy["overall_level"], "critical")

        # send_agent + pill_permission="low" + heavy reasoning prompt -> suggests Panel Web
        res_low_perm = evaluate_routing_risk(
            action="send_agent",
            selected_model="auto",
            thinking_level="medium",
            prompt_text="Hãy phân tích kiến trúc và debug nguyên nhân gốc rễ. " + ("z" * 1500),
            prefs={"pill_permission": "low"},
        )
        self.assertTrue(res_low_perm["should_confirm"])
        lr3 = next(r for r in res_low_perm["risks"] if r["code"] == "long_running_stream_risk")
        self.assertEqual(lr3["severity"], "medium")
        self.assertIn("route_to_gemini_web_panel", [o["id"] for o in res_low_perm["options"]])

    def test_skip_advisor_gate_and_determinism(self) -> None:
        kwargs = dict(
            action="direct_chat",
            selected_model="gemini-neon",
            thinking_level="high",
            degraded_models=["gemini-neon"],
            circuit_breakers={"gemini-neon": {"state": "open", "remaining_sec": 120, "last_error": "ttft_timeout"}},
            context_health={
                "usage_pct": 85.0,
                "estimated_tokens": 340_000,
                "ceiling_tokens": 400_000,
                "active_steps": 40,
                "checkpoint_count": 1,
                "threshold_pct": 75,
                "near_limit": True,
                "level": "warn",
            },
            panel_turn_count=12,
        )
        r1 = evaluate_routing_risk(**kwargs)
        r2 = evaluate_routing_risk(**kwargs)
        self.assertEqual(r1, r2)

        r_bypass = evaluate_routing_risk(**kwargs, prefs={"skipAdvisorGate": True})
        self.assertFalse(r_bypass["should_confirm"])
        self.assertEqual(r_bypass["overall_level"], "critical")
        self.assertTrue(len(r_bypass["risks"]) >= 3)
        self.assertEqual(r_bypass["options"], [])
        self.assertTrue(r_bypass["pill_risk_summary"])


if __name__ == "__main__":
    unittest.main()
