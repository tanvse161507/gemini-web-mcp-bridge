import json
from pathlib import Path
import shutil
import subprocess
import unittest

from gemini2anti import delegation_policy as dp
from gemini2anti import routing_advisor as ra


REPO_ROOT = Path(__file__).resolve().parent.parent
APP_JS_PATH = REPO_ROOT / "ui_src" / "app.js"


def _run_app_js_scenario(scenario_js: str) -> dict:
    node_bin = shutil.which("node")
    if not node_bin:
        raise AssertionError("Node.js is required for UI resilience tests")

    src = APP_JS_PATH.read_text(encoding="utf-8")
    body_start = src.index("const ICON_SPARK =")
    body_end = src.rindex("init();")
    app_body = src[body_start:body_end]

    harness = (
        """
const vm = require("vm");
const fs = require("fs");

function makeEl(id, extra = {}) {
  return {
    id,
    value: "",
    innerHTML: "",
    textContent: "",
    className: "",
    disabled: false,
    checked: false,
    style: {},
    dataset: {},
    selectionStart: 0,
    scrollTop: 0,
    scrollHeight: 100,
    clientHeight: 100,
    _children: [],
    _listeners: {},
    setAttribute() {},
    focus() {},
    select() {},
    setSelectionRange() {},
    addEventListener(ev, fn) {
      if (!this._listeners[ev]) this._listeners[ev] = [];
      this._listeners[ev].push(fn);
    },
    removeEventListener(ev, fn) {
      if (!this._listeners[ev]) return;
      this._listeners[ev] = this._listeners[ev].filter((f) => f !== fn);
    },
    querySelectorAll() { return []; },
    ...extra,
  };
}

function makeHarness({ fastTimers = false } = {}) {
  const toastLog = [];
  const docListeners = {};
  const winListeners = {};
  const elements = {
    toast: makeEl("toast"),
    hostModeBar: makeEl("hostModeBar"),
    routingAdvisorModal: makeEl("routingAdvisorModal"),
    compactGuardModal: makeEl("compactGuardModal"),
    promptInput: makeEl("promptInput"),
    inlineEditInput: makeEl("inlineEditInput"),
    chatList: makeEl("chatList"),
    busyStatusText: makeEl("busyStatusText"),
    chkAdvisorSnooze: makeEl("chkAdvisorSnooze"),
    btnCancelAdvisorModal: makeEl("btnCancelAdvisorModal"),
    btnCancelCompactModal: makeEl("btnCancelCompactModal"),
    btnConfirmCompactRun: makeEl("btnConfirmCompactRun"),
    btnSkipCompactOnce: makeEl("btnSkipCompactOnce"),
    btnRunNowWithoutWait: makeEl("btnRunNowWithoutWait"),
  };
  Object.defineProperty(elements.toast, "className", {
    get() { return this._cls || ""; },
    set(v) {
      this._cls = v;
      if (String(v).includes("show")) {
        toastLog.push({ text: this.textContent, isError: String(v).includes("toast-error") });
      }
    },
  });

  const mockHost = {
    caps: { updateModelContext: true, message: true },
    modelContextCalls: [],
    serverToolCalls: [],
    sentMessages: [],
    callServerTool: async (req) => {
      mockHost.serverToolCalls.push(JSON.parse(JSON.stringify(req)));
      return { structuredContent: { ok: true } };
    },
    updateModelContext: async (ctx) => {
      mockHost.modelContextCalls.push(JSON.parse(JSON.stringify(ctx)));
    },
    sendMessage: async (msg) => {
      mockHost.sentMessages.push(JSON.parse(JSON.stringify(msg)));
      return { isError: false };
    },
  };

  class App {
    getHostCapabilities() { return mockHost.caps; }
    getHostContext() { return {}; }
    callServerTool(req, opts) { return mockHost.callServerTool(req, opts); }
    updateModelContext(ctx) { return mockHost.updateModelContext(ctx); }
    sendMessage(msg) { return mockHost.sendMessage(msg); }
    setViewState() { return Promise.resolve(); }
  }
  class Marked {
    parse(s) { return String(s || ""); }
  }

  const sleepDelays = [];
  const wrappedSetTimeout = (cb, ms, ...args) => {
    sleepDelays.push(ms);
    if (fastTimers) {
      return setTimeout(cb, 0, ...args);
    }
    return setTimeout(cb, ms, ...args);
  };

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
    setTimeout: wrappedSetTimeout,
    clearTimeout,
    setInterval,
    clearInterval,
    document: {
      hidden: false,
      getElementById: (id) => elements[id] || null,
      addEventListener: (ev, fn) => {
        if (!docListeners[ev]) docListeners[ev] = [];
        docListeners[ev].push(fn);
      },
      removeEventListener: (ev, fn) => {
        if (!docListeners[ev]) return;
        docListeners[ev] = docListeners[ev].filter((f) => f !== fn);
      },
      createElement: () => makeEl("tmp"),
      body: { appendChild: () => {}, removeChild: () => {} },
    },
    window: {
      addEventListener: (ev, fn) => {
        if (!winListeners[ev]) winListeners[ev] = [];
        winListeners[ev].push(fn);
      },
      removeEventListener: (ev, fn) => {
        if (!winListeners[ev]) return;
        winListeners[ev] = winListeners[ev].filter((f) => f !== fn);
      },
    },
    navigator: {},
    __mockHost: mockHost,
    __toastLog: toastLog,
    __elements: elements,
    __sleepDelays: sleepDelays,
    __emitDocEvent: (ev) => { (docListeners[ev] || []).slice().forEach((fn) => fn()); },
    __emitWinEvent: (ev) => { (winListeners[ev] || []).slice().forEach((fn) => fn()); },
  };
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  return sandbox;
}

const appCode = fs.readFileSync(0, "utf8") + "\\nthis.__state = state; this.__POLL_MAX = POLL_MAX_TRANSIENT_ERRS;\\n";
(async () => {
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
    if proc.returncode != 0:
        raise AssertionError(f"Node UI harness failed:\nSTDERR:\n{proc.stderr}\nSTDOUT:\n{proc.stdout}")
    return json.loads(proc.stdout)


class TestUiResilienceAndPreReasoningGate(unittest.TestCase):
    def test_python_js_routing_advisor_and_pill_risk_parity(self) -> None:
        cases = [
            {
                "name": "healthy",
                "kwargs": {
                    "action": "direct_chat",
                    "selected_model": "auto",
                    "thinking_level": "high",
                    "prompt_text": "hello",
                    "sync_transcript": True,
                    "panel_turn_count": 2,
                    "prefs": {"pill_permission": "medium"},
                },
            },
            {
                "name": "neon_degraded_and_ctx_warn",
                "kwargs": {
                    "action": "direct_chat",
                    "selected_model": "gemini-neon",
                    "thinking_level": "high",
                    "prompt_text": "refactor architecture",
                    "degraded_models": ["gemini-neon"],
                    "circuit_breakers": {
                        "gemini-neon": {"state": "open", "last_error": "upstream_refusal", "remaining_sec": 120.0}
                    },
                    "context_health": {
                        "usage_pct": 78.0,
                        "estimated_tokens": 312000,
                        "ceiling_tokens": 400000,
                        "active_steps": 40,
                        "checkpoint_count": 1,
                        "threshold_pct": 75,
                        "level": "warn",
                        "near_limit": True,
                    },
                    "sync_transcript": True,
                    "panel_turn_count": 4,
                    "prefs": {"pill_permission": "high"},
                },
            },
            {
                "name": "carbon_locked_and_long_thread",
                "kwargs": {
                    "action": "direct_chat",
                    "selected_model": "gemini-carbon",
                    "thinking_level": "medium",
                    "prompt_text": "explain",
                    "sync_transcript": False,
                    "panel_turn_count": 12,
                    "prefs": {"pill_permission": "medium"},
                },
            },
            {
                "name": "send_agent_low_perm_heavy_and_host_degraded",
                "kwargs": {
                    "action": "send_agent",
                    "selected_model": "auto",
                    "thinking_level": "high",
                    "prompt_text": "audit entire repo and debug root cause " + ("x" * 4500),
                    "attachments": [{"bytes": 1000}, {"bytes": 1000}, {"bytes": 1000}],
                    "host_mode": {
                        "raw_model": "Gemini Neon",
                        "label": "Gemini Neon",
                        "panel_model": "gemini-neon",
                        "mapped": True,
                        "upstream_degraded": True,
                    },
                    "client_health": {"needs_recycle": True, "cookie_rotation_risk": True},
                    "degraded_models": ["gemini-neon"],
                    "sync_transcript": True,
                    "panel_turn_count": 0,
                    "prefs": {"pill_permission": "low"},
                },
            },
            {
                "name": "ctx_critical_escalation",
                "kwargs": {
                    "action": "direct_chat",
                    "selected_model": "gemini-helium",
                    "thinking_level": "low",
                    "prompt_text": "next step",
                    "context_health": {
                        "usage_pct": 92.0,
                        "estimated_tokens": 368000,
                        "ceiling_tokens": 400000,
                        "active_steps": 95,
                        "checkpoint_count": 2,
                        "threshold_pct": 75,
                        "level": "critical",
                        "near_limit": True,
                    },
                    "sync_transcript": True,
                    "panel_turn_count": 3,
                    "prefs": {"pill_permission": "medium"},
                },
            },
        ]

        scenario = f"""
const sb = makeHarness();
vm.runInContext(appCode, sb);
const cases = {json.dumps(cases, ensure_ascii=False)};
const out = cases.map((c) => {{
  const adv = sb.evaluateRoutingRiskLocal(c.kwargs);
  const prefs = {{
    selected_model: c.kwargs.selected_model || "auto",
    thinking_level: c.kwargs.thinking_level || "high",
    pill_permission: (c.kwargs.prefs && c.kwargs.prefs.pill_permission) || "medium",
    command_overrides: {{}},
  }};
  const pillFromAdv = sb.buildPillDirectiveLocal(prefs, adv);
  const compactCtx = {{
    action: c.kwargs.action,
    degraded_models: c.kwargs.degraded_models || [],
    circuit_breakers: c.kwargs.circuit_breakers || {{}},
    host_mode: c.kwargs.host_mode || null,
    context_health: c.kwargs.context_health || null,
    client_health: c.kwargs.client_health || null,
    sync_transcript: c.kwargs.sync_transcript,
    panel_turn_count: c.kwargs.panel_turn_count || 0,
  }};
  const pillFromCompact = sb.buildPillDirectiveLocal(prefs, compactCtx);
  return {{ name: c.name, adv, pillFromAdv, pillFromCompact }};
}});
process.stdout.write(JSON.stringify(out));
"""
        js_out = _run_app_js_scenario(scenario)
        for case, js_item in zip(cases, js_out):
            py_adv = ra.evaluate_routing_risk(**case["kwargs"])
            prefs = {
                "selected_model": case["kwargs"].get("selected_model", "auto"),
                "thinking_level": case["kwargs"].get("thinking_level", "high"),
                "pill_permission": (case["kwargs"].get("prefs") or {}).get("pill_permission", "medium"),
                "command_overrides": {},
            }
            py_pill_adv = dp.build_pill_directive(
                prefs["selected_model"],
                prefs["thinking_level"],
                prefs["pill_permission"],
                risk_context=py_adv,
            )
            compact_ctx = {
                "action": case["kwargs"].get("action", "direct_chat"),
                "degraded_models": case["kwargs"].get("degraded_models") or [],
                "circuit_breakers": case["kwargs"].get("circuit_breakers") or {},
                "host_mode": case["kwargs"].get("host_mode"),
                "context_health": case["kwargs"].get("context_health"),
                "client_health": case["kwargs"].get("client_health"),
                "sync_transcript": case["kwargs"].get("sync_transcript", True),
                "panel_turn_count": case["kwargs"].get("panel_turn_count", 0),
            }
            py_pill_compact = dp.build_pill_directive(
                prefs["selected_model"],
                prefs["thinking_level"],
                prefs["pill_permission"],
                risk_context=compact_ctx,
            )
            with self.subTest(case=case["name"]):
                js_adv = js_item["adv"]
                self.assertEqual(js_adv["should_confirm"], py_adv["should_confirm"])
                self.assertEqual(js_adv["overall_level"], py_adv["overall_level"])
                self.assertEqual(js_adv["recommended_option_id"], py_adv["recommended_option_id"])
                self.assertEqual(js_adv["snooze_key"], py_adv["snooze_key"])
                self.assertEqual(js_adv["pill_risk_summary"], py_adv["pill_risk_summary"])
                self.assertEqual(
                    [(r["code"], r["severity"]) for r in js_adv["risks"]],
                    [(r["code"], r["severity"]) for r in py_adv["risks"]],
                )
                self.assertEqual(
                    [o["id"] for o in js_adv["options"]],
                    [o["id"] for o in py_adv["options"]],
                )
                self.assertEqual(js_item["pillFromAdv"], py_pill_adv)
                self.assertEqual(js_item["pillFromCompact"], py_pill_compact)
                self.assertLessEqual(len(js_item["pillFromAdv"]["text"]), 1200)

    def test_build_pill_text_cache_bypass_and_sync_composer_pill_risk_tracking(self) -> None:
        scenario = """
const sb = makeHarness();
vm.runInContext(appCode, sb);
sb.__state.hostCaps = { updateModelContext: true };
sb.__state.prefs.selected_model = "gemini-neon";
sb.__state.prefs.thinking_level = "medium";
sb.__state.prefs.pill_permission = "high";
sb.__state.prefs.attach_pill = true;

const sig = sb.computePillSignatureLocal(sb.__state.prefs);
const cleanPreview = sb.buildPillDirectiveLocal(sb.__state.prefs);
sb.__state.delegationMatrix = {
  signature: sig,
  pill_preview: { ...cleanPreview, text: cleanPreview.text + " [CACHED_CLEAN]" },
};

// 1. Healthy -> uses cached pill_preview
const healthyText = sb.buildPillText().text;
await sb.syncComposerPill(true);
const callsAfterClean = sb.__mockHost.modelContextCalls.length;
const cleanRiskKey = sb.__state.lastPillRiskKey;

// 2. Degraded model appears with same prefs signature -> bypasses stale cache & updates pill
sb.__state.degradedModels = ["gemini-neon"];
const degradedText = sb.buildPillText().text;
await sb.syncComposerPill(true);
const callsAfterDegraded = sb.__mockHost.modelContextCalls.length;
const degradedRiskKey = sb.__state.lastPillRiskKey;

// 3. Disabling pill clears both lastPillSignature and lastPillRiskKey
await sb.syncComposerPill(false);

process.stdout.write(JSON.stringify({
  healthyText,
  degradedText,
  callsAfterClean,
  callsAfterDegraded,
  cleanRiskKey,
  degradedRiskKey,
  clearedSig: sb.__state.lastPillSignature,
  clearedRiskKey: sb.__state.lastPillRiskKey,
  lastCallText: sb.__mockHost.modelContextCalls[callsAfterDegraded - 1]?.content?.[0]?.text || "",
}));
"""
        out = _run_app_js_scenario(scenario)
        self.assertIn("[CACHED_CLEAN]", out["healthyText"])
        self.assertNotIn("[CACHED_CLEAN]", out["degradedText"])
        self.assertIn("Preflight:", out["degradedText"])
        self.assertEqual(out["callsAfterClean"], 1)
        self.assertEqual(out["callsAfterDegraded"], 2)
        self.assertEqual(out["cleanRiskKey"], "")
        self.assertIn("model_degraded", out["degradedRiskKey"])
        self.assertIn("Preflight:", out["lastCallText"])
        self.assertEqual(out["clearedSig"], "")
        self.assertEqual(out["clearedRiskKey"], "")

    def test_host_mode_bar_visible_in_standalone_mode_when_risks_active(self) -> None:
        scenario = """
const sb = makeHarness();
vm.runInContext(appCode, sb);
sb.__state.syncTranscript = false;
sb.__state.pinnedConversationId = "";

// 1. Standalone & healthy -> hidden
sb.renderHostModeBar();
const hiddenDisplay = sb.__elements.hostModeBar.style.display;

// 2. Standalone & degraded model -> visible with risk badge
sb.__state.degradedModels = ["gemini-neon"];
sb.renderHostModeBar();
const degDisplay = sb.__elements.hostModeBar.style.display;
const degHtml = sb.__elements.hostModeBar.innerHTML;

// 3. Standalone & clientHealth needs_recycle -> visible
sb.__state.degradedModels = [];
sb.__state.clientHealth = { needs_recycle: true, cookie_rotation_risk: true };
sb.renderHostModeBar();
const clientDisplay = sb.__elements.hostModeBar.style.display;
const clientHtml = sb.__elements.hostModeBar.innerHTML;

// 4. Standalone & routingAdvisory warn -> visible
sb.__state.clientHealth = { needs_recycle: false, cookie_rotation_risk: false };
sb.__state.routingAdvisory = { overall_level: "warn", pill_risk_summary: "Payload nặng" };
sb.renderHostModeBar();
const advDisplay = sb.__elements.hostModeBar.style.display;
const advHtml = sb.__elements.hostModeBar.innerHTML;

process.stdout.write(JSON.stringify({
  hiddenDisplay,
  degDisplay,
  degHtml,
  clientDisplay,
  clientHtml,
  advDisplay,
  advHtml,
}));
"""
        out = _run_app_js_scenario(scenario)
        self.assertEqual(out["hiddenDisplay"], "none")
        self.assertEqual(out["degDisplay"], "flex")
        self.assertIn("Neon nghẽn", out["degHtml"])
        self.assertEqual(out["clientDisplay"], "flex")
        self.assertIn("Kết nối cũ", out["clientHtml"])
        self.assertIn("Cookie sắp xoay", out["clientHtml"])
        self.assertEqual(out["advDisplay"], "flex")
        self.assertIn("Payload nặng", out["advHtml"])

    def test_pre_reasoning_gate_options_no_double_modal_and_snooze_escalation(self) -> None:
        scenario = """
const sb = makeHarness({ fastTimers: true });
vm.runInContext(appCode, sb);
sb.__state.hostCaps = { updateModelContext: true, message: true };
sb.__state.syncTranscript = true;
sb.__state.pinnedConversationId = "11111111-1111-1111-1111-111111111111";
sb.__state.prefs.selected_model = "gemini-neon";
sb.__state.prefs.auto_compact_guard = true;
sb.__state.contextHealth = {
  usage_pct: 80,
  near_limit: true,
  level: "warn",
  checkpoint_count: 0,
  threshold_pct: 75,
};

let preflightMode = "warn_neon";
let ctxHealthLevel = "warn";
sb.__mockHost.callServerTool = async (req) => {
  sb.__mockHost.serverToolCalls.push(JSON.parse(JSON.stringify(req)));
  if (req.name === "app_preflight_check") {
    if (preflightMode === "throw") throw new Error("preflight unavailable");
    if (preflightMode === "ok") {
      return { structuredContent: { ok: true, advisory: { should_confirm: false, overall_level: "ok", risks: [], options: [], snooze_key: "ok" } } };
    }
    const level = ctxHealthLevel;
    return {
      structuredContent: {
        ok: true,
        advisory: {
          should_confirm: true,
          overall_level: level === "critical" ? "critical" : "warn",
          action: req.arguments.action,
          primary_reason: "Neon lỗi & ngữ cảnh cao",
          risks: [
            { code: "model_degraded", severity: "high", title: "Neon lỗi", reason: "upstream_refusal" },
            { code: "context_near_limit", severity: level === "critical" ? "high" : "medium", title: "Ngữ cảnh cao", reason: "80%" },
          ],
          recommended_option_id: "switch_model_and_run",
          options: [
            { id: "switch_model_and_run", label: "Chuyển Tự động", kind: "primary", target_model: "auto" },
            { id: "handover_new_session_and_run", label: "Sang phiên mới", kind: "secondary" },
            { id: "new_panel_thread_and_run", label: "Mở đoạn chat mới", kind: "secondary" },
            { id: "route_to_gemini_web_panel", label: "Chạy trên Panel", kind: "secondary" },
            { id: "route_to_agent", label: "Giao Agent", kind: "secondary" },
            { id: "keep_and_run", label: "Giữ nguyên", kind: "ghost" },
          ],
          snooze_key: `direct_chat|gemini-neon|cp0|${level}|context_near_limit,model_degraded`,
          pill_risk_summary: "Neon lỗi",
        },
      },
    };
  }
  if (req.name === "app_check_context_health") {
    return { structuredContent: { ok: true, context_health: { ...sb.__state.contextHealth, level: ctxHealthLevel } } };
  }
  if (req.name === "app_save_prefs") {
    return { structuredContent: { ok: true, prefs: { ...sb.__state.prefs, ...req.arguments } } };
  }
  if (req.name === "app_start_direct_chat") {
    return { structuredContent: { ok: true, job_id: "job_1", status: "running" } };
  }
  if (req.name === "app_poll_direct_chat") {
    return { structuredContent: { ok: true, status: "done", reply: "OK done", chat_history: [{ role: "user", text: "hi" }, { role: "assistant", text: "OK done" }] } };
  }
  return { structuredContent: { ok: true } };
};

// A. Send is gated by #routingAdvisorModal; no start call yet; no compact modal
await sb.sendDirectChat({ text: "hello world" });
const modalOpenA = sb.__elements.routingAdvisorModal.className.includes("open");
const compactOpenA = sb.__elements.compactGuardModal.className.includes("open");
const startCallsBeforeChoice = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_start_direct_chat").length;

// B. Choose switch_model_and_run -> switches to auto, runs without opening compactGuardModal
await sb.executeAdvisorOption("switch_model_and_run");
const modelAfterSwitch = sb.__state.prefs.selected_model;
const compactOpenAfterSwitch = sb.__elements.compactGuardModal.className.includes("open");
const startCallsAfterSwitch = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_start_direct_chat").length;

// C. route_to_agent hidden when !hostCaps.message
sb.__state.hostCaps.message = false;
const filteredNoMsg = sb.filterAdvisorOptionsForCapabilities([
  { id: "route_to_agent" },
  { id: "keep_and_run" },
]).map((o) => o.id);
sb.__state.hostCaps.message = true;

// D. Keep & snooze on warn -> same warn skips modal, escalation to critical re-triggers modal
await sb.sendDirectChat({ text: "turn warn 1" });
sb.__state.advisorModal.snoozeChecked = true;
await sb.executeAdvisorOption("keep_and_run");

await sb.sendDirectChat({ text: "turn warn 2 snoozed" });
const gatedWhileSnoozedWarn = Boolean(sb.__state.advisorModal);

ctxHealthLevel = "critical";
await sb.sendDirectChat({ text: "turn critical escalated" });
const gatedOnCriticalEscalation = Boolean(sb.__state.advisorModal);
sb.closeRoutingAdvisorModal();

// E. Fallback to evaluateRoutingRiskLocal when app_preflight_check throws
preflightMode = "throw";
sb.__state.degradedModels = ["gemini-neon"];
sb.__state.prefs.selected_model = "gemini-neon";
await sb.sendDirectChat({ text: "fallback local check" });
const gatedByLocalFallback = Boolean(sb.__state.advisorModal);
sb.closeRoutingAdvisorModal();

process.stdout.write(JSON.stringify({
  modalOpenA,
  compactOpenA,
  startCallsBeforeChoice,
  modelAfterSwitch,
  compactOpenAfterSwitch,
  startCallsAfterSwitch,
  filteredNoMsg,
  gatedWhileSnoozedWarn,
  gatedOnCriticalEscalation,
  gatedByLocalFallback,
}));
"""
        out = _run_app_js_scenario(scenario)
        self.assertTrue(out["modalOpenA"])
        self.assertFalse(out["compactOpenA"])
        self.assertEqual(out["startCallsBeforeChoice"], 0)
        self.assertEqual(out["modelAfterSwitch"], "auto")
        self.assertFalse(out["compactOpenAfterSwitch"])
        self.assertEqual(out["startCallsAfterSwitch"], 1)
        self.assertEqual(out["filteredNoMsg"], ["keep_and_run"])
        self.assertFalse(out["gatedWhileSnoozedWarn"])
        self.assertTrue(out["gatedOnCriticalEscalation"])
        self.assertTrue(out["gatedByLocalFallback"])

    def test_retry_and_inline_edit_gate_before_revert(self) -> None:
        scenario = """
const sb = makeHarness({ fastTimers: true });
vm.runInContext(appCode, sb);
sb.__state.hostCaps = { updateModelContext: true, message: true };
sb.__state.syncTranscript = false;
sb.__state.prefs.selected_model = "gemini-neon";
sb.__state.messages = [
  { role: "user", text: "original prompt", ts: 1000, attachments: [] },
  { role: "assistant", text: "failed answer", error: true },
];

sb.__mockHost.callServerTool = async (req) => {
  sb.__mockHost.serverToolCalls.push(JSON.parse(JSON.stringify(req)));
  if (req.name === "app_preflight_check") {
    return {
      structuredContent: {
        ok: true,
        advisory: {
          should_confirm: true,
          overall_level: "critical",
          action: "direct_chat",
          primary_reason: "Neon đang lỗi",
          risks: [{ code: "model_degraded", severity: "high", title: "Neon lỗi", reason: "upstream_refusal" }],
          recommended_option_id: "switch_model_and_run",
          options: [
            { id: "switch_model_and_run", label: "Chuyển Tự động", kind: "primary", target_model: "auto" },
            { id: "route_to_agent", label: "Giao Agent", kind: "secondary" },
            { id: "keep_and_run", label: "Giữ nguyên", kind: "ghost" },
          ],
          snooze_key: "retry_test_key",
        },
      },
    };
  }
  if (req.name === "app_revert_chat") {
    return { structuredContent: { ok: true, found: true, chat_history: [] } };
  }
  if (req.name === "app_save_prefs") {
    return { structuredContent: { ok: true, prefs: { ...sb.__state.prefs, ...req.arguments } } };
  }
  if (req.name === "app_start_direct_chat") {
    return { structuredContent: { ok: true, job_id: "job_retry", status: "running" } };
  }
  if (req.name === "app_poll_direct_chat") {
    return {
      structuredContent: {
        ok: true,
        status: "done",
        reply: "Retried OK",
        chat_history: [
          { role: "user", text: req.arguments ? "original prompt" : "edited", ts: 2000 },
          { role: "assistant", text: "Retried OK" },
        ],
      },
    };
  }
  return { structuredContent: { ok: true } };
};

// 1. Retry opens modal BEFORE revertToUserMessage; cancelling leaves messages intact
await sb.retryFromAssistantMessage(1);
const revertCountOnModalOpen = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_revert_chat").length;
const msgLenBeforeCancel = sb.__state.messages.length;
sb.closeRoutingAdvisorModal();
const revertCountAfterCancel = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_revert_chat").length;
const msgLenAfterCancel = sb.__state.messages.length;

// 2. Inline edit gated & routed to Agent -> ZERO revert calls!
sb.__elements.inlineEditInput.value = "edited prompt for agent";
await sb.submitInlineEdit(0);
const revertCountBeforeRouteAgent = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_revert_chat").length;
await sb.executeAdvisorOption("route_to_agent");
const revertCountAfterRouteAgent = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_revert_chat").length;
const sentToAgentCount = sb.__mockHost.sentMessages.length;
const msgLenAfterRouteAgent = sb.__state.messages.length;

// 3. Retry confirmed with switch_model_and_run -> NOW reverts and re-sends!
await sb.retryFromAssistantMessage(1);
await sb.executeAdvisorOption("switch_model_and_run");
const revertCountAfterConfirm = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_revert_chat").length;
const startCountAfterConfirm = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_start_direct_chat").length;

process.stdout.write(JSON.stringify({
  revertCountOnModalOpen,
  msgLenBeforeCancel,
  revertCountAfterCancel,
  msgLenAfterCancel,
  revertCountBeforeRouteAgent,
  revertCountAfterRouteAgent,
  sentToAgentCount,
  msgLenAfterRouteAgent,
  revertCountAfterConfirm,
  startCountAfterConfirm,
}));
"""
        out = _run_app_js_scenario(scenario)
        self.assertEqual(out["revertCountOnModalOpen"], 0)
        self.assertEqual(out["msgLenBeforeCancel"], 2)
        self.assertEqual(out["revertCountAfterCancel"], 0)
        self.assertEqual(out["msgLenAfterCancel"], 2)
        self.assertEqual(out["revertCountBeforeRouteAgent"], 0)
        self.assertEqual(out["revertCountAfterRouteAgent"], 0)
        self.assertEqual(out["sentToAgentCount"], 1)
        self.assertEqual(out["msgLenAfterRouteAgent"], 2)
        self.assertEqual(out["revertCountAfterConfirm"], 1)
        self.assertEqual(out["startCountAfterConfirm"], 1)

    def test_pre_reasoning_gate_agent_forward_handover_and_new_thread_options(self) -> None:
        scenario = """
const sb = makeHarness({ fastTimers: true });
vm.runInContext(appCode, sb);
sb.__state.hostCaps = { updateModelContext: true, message: true };
sb.__state.syncTranscript = true;
sb.__state.pinnedConversationId = "11111111-1111-1111-1111-111111111111";
sb.__state.contextHealth = { usage_pct: 84, near_limit: true, level: "warn", checkpoint_count: 1, threshold_pct: 75 };

sb.__mockHost.sendMessage = async (msg) => {
  sb.__mockHost.sentMessages.push(JSON.parse(JSON.stringify(msg)));
  return {
    isError: false,
    _meta: { "com.google.antigravity/message": { conversationId: "22222222-2222-2222-2222-222222222222" } },
  };
};

sb.__mockHost.callServerTool = async (req) => {
  sb.__mockHost.serverToolCalls.push(JSON.parse(JSON.stringify(req)));
  if (req.name === "app_preflight_check") {
    return {
      structuredContent: {
        ok: true,
        advisory: {
          should_confirm: true,
          overall_level: "warn",
          action: req.arguments.action,
          primary_reason: "Ngữ cảnh cao",
          risks: [{ code: "context_near_limit", severity: "medium", title: "Ngữ cảnh cao", reason: "84%" }],
          recommended_option_id: "handover_new_session_and_run",
          options: [
            { id: "handover_new_session_and_run", label: "Sang phiên mới", kind: "primary" },
            { id: "new_panel_thread_and_run", label: "Mở đoạn chat mới", kind: "secondary" },
            { id: "route_to_gemini_web_panel", label: "Chạy trên Panel", kind: "secondary" },
            { id: "keep_and_run", label: "Giữ nguyên", kind: "ghost" },
          ],
          snooze_key: "agent_forward_test",
        },
      },
    };
  }
  if (req.name === "app_new_chat_thread") {
    return { structuredContent: { ok: true, active_thread_id: "t_new", is_new_empty: true, chat_threads: [], chat_history: [] } };
  }
  if (req.name === "app_build_session_handover") {
    return { structuredContent: { ok: true, handover_markdown: "### Handover", short_id: "11111111", workspace_roots: [] } };
  }
  if (req.name === "app_finalize_new_session_handover") {
    return {
      structuredContent: {
        ok: true,
        ready: true,
        active_conversation: { id: "22222222-2222-2222-2222-222222222222", short_id: "22222222", title: "New" },
        chat_history: [],
      },
    };
  }
  if (req.name === "app_start_direct_chat") {
    return { structuredContent: { ok: true, job_id: "job_opt", status: "running" } };
  }
  if (req.name === "app_poll_direct_chat") {
    return { structuredContent: { ok: true, status: "done", reply: "Panel OK", chat_history: [{ role: "user", text: "u" }, { role: "assistant", text: "Panel OK" }] } };
  }
  return { structuredContent: { ok: true } };
};

// 1. sendTaskToAgent gated -> choose route_to_gemini_web_panel -> runs on direct chat without sending to agent
await sb.sendTaskToAgent({ text: "complex architecture task" });
const gatedAgent = Boolean(sb.__state.advisorModal);
await sb.executeAdvisorOption("route_to_gemini_web_panel");
const sentAfterRoutePanel = sb.__mockHost.sentMessages.length;
const startAfterRoutePanel = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_start_direct_chat").length;

// 2. forwardReplyToAgent gated -> choose keep_and_run -> sends to agent without compact modal
await sb.forwardReplyToAgent("code patch ready");
const gatedForward = Boolean(sb.__state.advisorModal);
await sb.executeAdvisorOption("keep_and_run");
const sentAfterForwardKeep = sb.__mockHost.sentMessages.length;

// 3. sendDirectChat gated -> choose new_panel_thread_and_run -> calls app_new_chat_thread & app_start_direct_chat
await sb.sendDirectChat({ text: "fresh thread task" });
await sb.executeAdvisorOption("new_panel_thread_and_run");
const newThreadCalls = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_new_chat_thread").length;
const startAfterNewThread = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_start_direct_chat").length;

// 4. sendDirectChat gated -> choose handover_new_session_and_run -> runs handover + direct chat
await sb.sendDirectChat({ text: "handover task" });
await sb.executeAdvisorOption("handover_new_session_and_run");
const handoverBuildCalls = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_build_session_handover").length;
const handoverFinCalls = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_finalize_new_session_handover").length;
const finalPinnedCid = sb.__state.pinnedConversationId;
const startAfterHandover = sb.__mockHost.serverToolCalls.filter((c) => c.name === "app_start_direct_chat").length;

process.stdout.write(JSON.stringify({
  gatedAgent,
  sentAfterRoutePanel,
  startAfterRoutePanel,
  gatedForward,
  sentAfterForwardKeep,
  newThreadCalls,
  startAfterNewThread,
  handoverBuildCalls,
  handoverFinCalls,
  finalPinnedCid,
  startAfterHandover,
}));
"""
        out = _run_app_js_scenario(scenario)
        self.assertTrue(out["gatedAgent"])
        self.assertEqual(out["sentAfterRoutePanel"], 0)
        self.assertEqual(out["startAfterRoutePanel"], 1)
        self.assertTrue(out["gatedForward"])
        self.assertEqual(out["sentAfterForwardKeep"], 1)
        self.assertEqual(out["newThreadCalls"], 1)
        self.assertEqual(out["startAfterNewThread"], 2)
        self.assertEqual(out["handoverBuildCalls"], 1)
        self.assertEqual(out["handoverFinCalls"], 1)
        self.assertEqual(out["finalPinnedCid"], "22222222-2222-2222-2222-222222222222")
        self.assertEqual(out["startAfterHandover"], 3)

    def test_poll_direct_chat_job_resilience_backoff_wake_and_standalone_recovery(self) -> None:
        scenario = """
const result = {};

// Scenario 1: Transient poll errors -> livePhase = "recovering", capped backoff, recovers on 11th poll
{
  const sb = makeHarness({ fastTimers: true });
  vm.runInContext(appCode, sb);
  sb.__state.syncTranscript = false;
  sb.__state.busyChat = true;
  sb.__state.activeJobId = "job_flaky";
  sb.__state.messages = [{ role: "user", text: "long task", ts: 5000 }];

  let pollCalls = 0;
  let capturedRecoveringPhase = "";
  let capturedRecoveringStage = "";
  sb.__mockHost.callServerTool = async (req) => {
    if (req.name === "app_poll_direct_chat") {
      pollCalls += 1;
      if (pollCalls <= 10) {
        throw new Error("transient disconnect #" + pollCalls);
      }
      return {
        structuredContent: {
          ok: true,
          status: "done",
          reply: "Survived 10 transient drops!",
          chat_history: [
            { role: "user", text: "long task", ts: 5000 },
            { role: "assistant", text: "Survived 10 transient drops!", ts: 5010 },
          ],
        },
      };
    }
    return { structuredContent: { ok: true } };
  };

  const origRender = sb.renderChatList;
  sb.renderChatList = () => {
    if (sb.__state.livePhase === "recovering") {
      capturedRecoveringPhase = sb.__state.livePhase;
      capturedRecoveringStage = sb.__state.busyStage;
    }
    return origRender();
  };

  await sb.pollDirectChatJob("job_flaky");
  result.s1 = {
    pollMax: sb.__POLL_MAX,
    pollCalls,
    capturedRecoveringPhase,
    capturedRecoveringStage,
    backoffDelays: sb.__sleepDelays.slice(1),
    finalMessages: sb.__state.messages,
  };
}

// Scenario 2: poll returns not_found in standalone mode -> recovers completed reply via app_get_status
{
  const sb = makeHarness({ fastTimers: true });
  vm.runInContext(appCode, sb);
  sb.__state.syncTranscript = false;
  sb.__state.pinnedConversationId = "";
  sb.__state.busyChat = true;
  sb.__state.activeJobId = "job_done_bg";
  sb.__state.preSendCount = 0;
  sb.__state.pendingUserTs = 9000;
  sb.__state.messages = [{ role: "user", text: "bg prompt", ts: 9000 }];

  const statusCalls = [];
  sb.__mockHost.callServerTool = async (req) => {
    if (req.name === "app_poll_direct_chat") {
      return { structuredContent: { ok: false, status: "not_found", error: "missing" } };
    }
    if (req.name === "app_get_status") {
      statusCalls.push(req.arguments);
      return {
        structuredContent: {
          ok: true,
          chat_history: [
            { role: "user", text: "bg prompt", ts: 9000 },
            { role: "assistant", text: "Recovered standalone reply!", ts: 9050 },
          ],
        },
      };
    }
    return { structuredContent: { ok: true } };
  };

  await sb.pollDirectChatJob("job_done_bg");
  result.s2 = {
    statusCalls,
    messages: sb.__state.messages,
  };
}

// Scenario 3: attachToRunningJob sets pendingUserTs & preSendCount and re-attaches on active_job after 24 errs
{
  const sb = makeHarness({ fastTimers: true });
  vm.runInContext(appCode, sb);
  sb.__state.syncTranscript = false;
  sb.__state.messages = [{ role: "user", text: "reattach prompt", ts: 12000 }];

  let pollCalls = 0;
  let capturedAttachTs = 0;
  let capturedPreCount = -1;
  sb.__mockHost.callServerTool = async (req) => {
    if (req.name === "app_poll_direct_chat") {
      pollCalls += 1;
      if (capturedAttachTs === 0) {
        capturedAttachTs = sb.__state.pendingUserTs;
        capturedPreCount = sb.__state.preSendCount;
      }
      if (req.arguments.job_id === "job_old") {
        throw new Error("socket reset");
      }
      return {
        structuredContent: {
          ok: true,
          status: "done",
          reply: "Reattached & done!",
          chat_history: [
            { role: "user", text: "reattach prompt", ts: 12000 },
            { role: "assistant", text: "Reattached & done!", ts: 12050 },
          ],
        },
      };
    }
    if (req.name === "app_get_status") {
      return {
        structuredContent: {
          ok: true,
          active_job: { job_id: "job_new", status: "running", phase: "streaming", stage: "Resumed" },
        },
      };
    }
    return { structuredContent: { ok: true } };
  };

  await sb.attachToRunningJob("job_old", "Initial", { client_ts: 12000 });
  result.s3 = {
    pollCalls,
    capturedAttachTs,
    capturedPreCount,
    messages: sb.__state.messages,
  };
}

// Scenario 4: sleepWithWake wakes immediately on visibilitychange
{
  const sb = makeHarness({ fastTimers: false });
  vm.runInContext(appCode, sb);
  const t0 = Date.now();
  const p = sb.sleepWithWake(4500);
  setTimeout(() => sb.__emitDocEvent("visibilitychange"), 15);
  await p;
  result.s4 = { elapsedMs: Date.now() - t0 };
}

process.stdout.write(JSON.stringify(result));
"""
        out = _run_app_js_scenario(scenario)

        s1 = out["s1"]
        self.assertEqual(s1["pollMax"], 24)
        self.assertEqual(s1["pollCalls"], 11)
        self.assertEqual(s1["capturedRecoveringPhase"], "recovering")
        self.assertIn("tự phục hồi", s1["capturedRecoveringStage"])
        self.assertTrue(all(d <= 5000 for d in s1["backoffDelays"]))
        self.assertGreater(max(s1["backoffDelays"]), 1200)
        self.assertEqual(s1["finalMessages"][-1]["text"], "Survived 10 transient drops!")

        s2 = out["s2"]
        self.assertEqual(len(s2["statusCalls"]), 1)
        self.assertEqual(s2["statusCalls"][0]["sync_transcript"], False)
        self.assertEqual(s2["statusCalls"][0]["conversation_id"], "")
        self.assertEqual(len(s2["messages"]), 2)
        self.assertEqual(s2["messages"][-1]["text"], "Recovered standalone reply!")

        s3 = out["s3"]
        self.assertEqual(s3["pollCalls"], 25)
        self.assertEqual(s3["capturedAttachTs"], 12000)
        self.assertEqual(s3["capturedPreCount"], 0)
        self.assertEqual(s3["messages"][-1]["text"], "Reattached & done!")

        s4 = out["s4"]
        self.assertLess(s4["elapsedMs"], 1500)


if __name__ == "__main__":
    unittest.main()
