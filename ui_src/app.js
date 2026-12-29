import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";
import { Marked } from "marked";

const ICON_SPARK = `<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M12 2l2.2 6.8L21 11l-6.8 2.2L12 20l-2.2-6.8L3 11l6.8-2.2L12 2z"/></svg>`;
const UI_BUNDLE_VERSION = "0.5.1";
const GEMINI_WEB_LOGIN_URL = "https://gemini.google.com/app";
const ICON_LOCK = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>`;
const ICON_ALERT = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`;
const ICON_FOLDER = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>`;
const ICON_FILE = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/></svg>`;
const ICON_TERMINAL = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/></svg>`;
const ICON_GIT = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="18" cy="18" r="3"/><circle cx="6" cy="6" r="3"/><path d="M6 21V9a9 9 0 0 0 9 9"/></svg>`;
const ICON_CHEVRON = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 18 15 12 9 6"/></svg>`;
const ICON_COPY = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`;
const ICON_CHECK = `<svg width="10" height="10" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>`;
const ICON_REFRESH = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>`;
const ICON_TRASH = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>`;
const ICON_SEND = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>`;
const ICON_BOT = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="10" rx="2"/><circle cx="12" cy="5" r="2"/><path d="M12 7v4"/><line x1="8" y1="16" x2="8" y2="16"/><line x1="16" y1="16" x2="16" y2="16"/></svg>`;
const ICON_SEND_FILE = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><path d="M12 18v-6"/><polyline points="9 15 12 12 15 15"/></svg>`;
const ICON_SLIDERS = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>`;
const ICON_CLOSE = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`;
const ICON_LINK = `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>`;
const ICON_BRAIN = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.5 2a2.5 2.5 0 0 1 2.45 2H12a3 3 0 0 1 3 3v1a2 2 0 0 1 2 2 2 2 0 0 1 1 1.73V14a3 3 0 0 1-2.5 2.96V19a2 2 0 0 1-2 2h-1.5a2 2 0 0 1-2-2v-1H10v1a2 2 0 0 1-2 2H6.5a2 2 0 0 1-2-2v-2.04A3 3 0 0 1 2 14v-2.27A2 2 0 0 1 3 10a2 2 0 0 1 2-2V7a3 3 0 0 1 3-3h.05A2.5 2.5 0 0 1 9.5 2z"/></svg>`;
const ICON_SEARCH = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="8"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`;
const ICON_INFO = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/></svg>`;
const ICON_TIP = `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.2 1.2 2h5.6c.2-.8.6-1.5 1.2-2A7 7 0 0 0 12 2z"/></svg>`;
const ICON_UNDO = `<svg width="11.5" height="11.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 14L4 9l5-5"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/></svg>`;
const ICON_EDIT = `<svg width="11.5" height="11.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>`;
const ICON_PLUS = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`;
const ICON_HISTORY = `<svg width="12.5" height="12.5" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3v5h5"/><path d="M3.05 13A9 9 0 1 0 6 5.3L3 8"/><path d="M12 7v5l4 2"/></svg>`;
const ICON_CLIP = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"/></svg>`;
const ICON_AT = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M16 8v5a3 3 0 0 0 6 0v-1a10 10 0 1 0-3.92 7.94"/></svg>`;
const ICON_SLASH_BOX = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="3"/><line x1="8" y1="16" x2="16" y2="8"/></svg>`;
const ICON_BROWSER = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3.5"/><line x1="12" y1="8.5" x2="20.5" y2="8.5"/><line x1="9" y1="13.8" x2="4.8" y2="6.6"/><line x1="15" y1="13.8" x2="10.8" y2="20.9"/></svg>`;
const ICON_DRIVE = `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="9 3 15 3 22 15 16 15"/><polygon points="2 15 9 3 12 8.2 5 20.2"/><polygon points="5 20.2 8.5 14.2 22 14.2 18.5 20.2"/></svg>`;
const ICON_BACK = `<svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"/></svg>`;

const MODELS = [
  { id: "auto", name: "Tự động", short: "Tự động", locked: false },
  { id: "gemini-helium", name: "Helium", short: "Helium", locked: false },
  { id: "gemini-neon", name: "Neon", short: "Neon", locked: false },
  { id: "gemini-carbon", name: "Carbon (Khóa)", short: "Carbon", locked: true },
];

const EFFORTS = [
  { id: "low", label: "Thấp", desc: "Nhanh" },
  { id: "medium", label: "Trung bình", desc: "Cân bằng" },
  { id: "high", label: "Cao", desc: "Kỹ lưỡng" },
];

const VALID_PILL_PERMISSIONS = ["low", "medium", "high"];
const DEFAULT_PILL_PERMISSION = "medium";
const VALID_ALLOCATION_MODES = [
  "web_only",
  "web_lead",
  "hybrid",
  "antigravity_lead",
  "antigravity_only",
];
const MAX_PILL_DIRECTIVE_CHARS = 1200;

const ALLOCATION_MODE_META_LOCAL = {
  web_only: { id: "web_only", label: "Web trực tiếp", badge_label: "Web trực tiếp", group: "web" },
  web_lead: { id: "web_lead", label: "Web chủ trì", badge_label: "Web chủ trì", group: "web" },
  hybrid: { id: "hybrid", label: "Song song (Web + AGY)", badge_label: "Song song", group: "hybrid" },
  antigravity_lead: { id: "antigravity_lead", label: "AGY chủ trì", badge_label: "AGY chủ trì", group: "antigravity" },
  antigravity_only: { id: "antigravity_only", label: "AGY độc quyền", badge_label: "AGY độc quyền", group: "antigravity" },
};

const TIER_META_LOCAL = {
  low: {
    id: "low",
    label: "Thấp · Tư vấn",
    short_label: "Thấp",
    topbar_badge: "Thấp",
    badge: "Tư vấn",
    brain_owner: "Antigravity chủ trì (Web tư vấn phụ)",
    hands_owner: "Antigravity",
    description: "AGY tự suy luận và thực thi; chỉ gọi Gemini Web khi cần ý kiến thứ 2, nghiên cứu ngoài hoặc /kg4.",
  },
  medium: {
    id: "medium",
    label: "Trung bình · Đồng dẫn",
    short_label: "Trung bình",
    topbar_badge: "Trung",
    badge: "Đồng dẫn",
    brain_owner: "Web dẫn suy luận nặng + AGY đồng tinh chỉnh",
    hands_owner: "Antigravity",
    description: "Web xử lý kiến trúc, kế hoạch, code dài và gỡ lỗi khó; AGY gom ngữ cảnh, sửa file và chạy test.",
  },
  high: {
    id: "high",
    label: "Cao · Web chủ trì",
    short_label: "Cao",
    topbar_badge: "Cao",
    badge: "Web chủ trì",
    brain_owner: "Gemini Web (Brain)",
    hands_owner: "Antigravity (Hands)",
    description: "Gemini Web chủ trì toàn bộ suy luận; AGY chỉ gom dữ liệu thô, thực thi patch và chạy kiểm chứng.",
  },
};

const SLASH_COMMAND_SPECS_LOCAL = [
  {
    command: "/kg4",
    aliases: ["/g4", "kg4:", "g4:"],
    label: "Suy luận Gemini 4 Argon",
    allowed_modes: ["web_only", "web_lead"],
    default_by_tier: { low: "web_only", medium: "web_only", high: "web_only" },
    locked_reason: "",
  },
  {
    command: "/plan",
    aliases: [],
    label: "Lập kế hoạch kiến trúc",
    allowed_modes: ["web_lead", "hybrid", "antigravity_lead"],
    default_by_tier: { low: "antigravity_lead", medium: "hybrid", high: "web_lead" },
    locked_reason: "",
  },
  {
    command: "/grill-me",
    aliases: [],
    label: "Phỏng vấn phản biện",
    allowed_modes: ["web_lead", "hybrid", "antigravity_lead"],
    default_by_tier: { low: "antigravity_lead", medium: "hybrid", high: "web_lead" },
    locked_reason: "",
  },
  {
    command: "/boost",
    aliases: [],
    label: "Suy luận tăng cường",
    allowed_modes: ["web_lead", "hybrid", "antigravity_lead"],
    default_by_tier: { low: "antigravity_lead", medium: "hybrid", high: "web_lead" },
    locked_reason: "",
  },
  {
    command: "/teamwork",
    aliases: [],
    label: "Điều phối đa tác nhân",
    allowed_modes: ["hybrid", "antigravity_lead", "antigravity_only"],
    default_by_tier: { low: "antigravity_only", medium: "hybrid", high: "hybrid" },
    locked_reason: "",
  },
  {
    command: "/goal",
    aliases: [],
    label: "Vòng lặp mục tiêu tự kiểm",
    allowed_modes: ["hybrid", "antigravity_lead", "antigravity_only"],
    default_by_tier: { low: "antigravity_only", medium: "hybrid", high: "hybrid" },
    locked_reason: "",
  },
  {
    command: "/learn",
    aliases: [],
    label: "Đúc kết quy tắc & kỹ năng",
    allowed_modes: ["hybrid", "antigravity_lead", "antigravity_only"],
    default_by_tier: { low: "antigravity_only", medium: "antigravity_lead", high: "hybrid" },
    locked_reason: "",
  },
  {
    command: "/browser",
    aliases: [],
    label: "Tương tác trình duyệt trực tiếp",
    allowed_modes: ["antigravity_only"],
    default_by_tier: { low: "antigravity_only", medium: "antigravity_only", high: "antigravity_only" },
    locked_reason: "Gemini Web không có quyền điều khiển trình duyệt/DevTools trực tiếp; chỉ AGY thực thi.",
  },
  {
    command: "/schedule",
    aliases: [],
    label: "Lập lịch & hẹn giờ nền",
    allowed_modes: ["antigravity_only"],
    default_by_tier: { low: "antigravity_only", medium: "antigravity_only", high: "antigravity_only" },
    locked_reason: "Gemini Web không có cron/timer runtime; chỉ AGY tạo và quản lý lịch nền.",
  },
  {
    command: "/compact",
    aliases: [],
    label: "Nén & bàn giao phiên mới",
    allowed_modes: ["antigravity_only"],
    default_by_tier: { low: "antigravity_only", medium: "antigravity_only", high: "antigravity_only" },
    locked_reason: "Chỉ AGY/Host nén ngữ cảnh phiên hoặc điều phối bàn giao 1-click.",
  },
];

const _SLASH_SPEC_BY_CMD = Object.fromEntries(
  SLASH_COMMAND_SPECS_LOCAL.map((s) => [s.command, s])
);

const PREFLIGHT_ACTION_GUIDANCE =
  "Nếu tác vụ nặng/dễ đứt stream, báo ngắn và hỏi người dùng đồng ý " +
  "chuyển model/phiên gọn hoặc chia nhỏ bước trước khi suy luận.";

const CALLOUT_META = {
  NOTE: { cls: "callout-note", label: "Note", icon: ICON_INFO },
  TIP: { cls: "callout-tip", label: "Tip", icon: ICON_TIP },
  IMPORTANT: { cls: "callout-important", label: "Important", icon: ICON_SPARK },
  WARNING: { cls: "callout-warning", label: "Warning", icon: ICON_ALERT },
  CAUTION: { cls: "callout-caution", label: "Caution", icon: ICON_ALERT },
};

const state = {
  status: "loading",
  authSource: "",
  error: "",
  errorMeta: null,
  usageSummary: {
    tier_label: "Google Gemini Web",
    current_5h: {},
    weekly: {},
    ai_credits_remaining: null,
  },
  quotas: {},
  prefs: {
    selected_model: "auto",
    thinking_level: "high",
    attach_pill: false,
    pill_permission: DEFAULT_PILL_PERMISSION,
    command_overrides: {},
    sync_transcript: true,
    auto_compact_guard: true,
    compact_threshold_pct: 75,
    patch_first_mode: false,
    warn_heavy_host_burn: true,
    mirror_mode: true,
  },
  delegationMatrix: null,
  lastPillSignature: "",
  lastPillRiskKey: "",
  lastPillSyncKey: "",
  sharedMemorySync: null,
  hostRuntime: null,
  slashMatrixExpanded: false,
  savePrefsSeq: 0,
  contextHealth: null,
  webContextHealth: null,
  sessionTelemetry: null,
  clientHealth: null,
  routingAdvisory: null,
  advisorModal: null,
  snoozedAdvisorKeys: new Set(),
  snoozedCheckpointCount: -1,
  compactModal: null,
  pendingUserTs: 0,
  preSendCount: 0,
  pinnedConversationId: "",
  pinSource: "",
  handoverFromCid: "",
  handoverTargetCid: "",
  handoverBaselineAnnNs: 0,
  lastHostCid: "",
  lastObservedViewedCid: "",
  lastObservedViewedSource: "",
  lastObservedAnnViewNs: 0,
  switchingConv: false,
  selectReqSeq: 0,
  refreshReqSeq: 0,
  pinStatus: "unpinned",
  ambiguousCandidates: [],
  syncTranscript: true,
  recentConversations: [],
  activeConversation: null,
  sessionContext: {
    workspace_roots: [],
    active_document: "",
    cursor_line: null,
    artifacts: [],
    recent_steps: [],
    tasks: [],
  },
  hasTranscriptFeature: false,
  lastUpdated: "",
  messages: [],
  pendingAttachments: [],
  busyChat: false,
  busyStage: "",
  busyStartedAt: 0,
  busyTimer: null,
  activeJobId: "",
  livePhase: "",
  livePartialText: "",
  livePartialThoughts: "",
  liveThinkingSec: 0,
  liveInspectedItems: [],
  liveSyncedTurns: 0,
  liveThoughtOpen: false,
  editingMsgIdx: -1,
  editingMsgText: "",
  busyRevert: false,
  activeThreadId: "",
  isNewEmptyThread: true,
  chatThreads: [],
  historyOpen: false,
  historyTab: "session",
  historySearch: "",
  deleteRemoteSync: true,
  confirmClearScope: "",
  confirmClearTimer: null,
  remoteChats: [],
  remoteLoading: false,
  remoteError: "",
  remotePreview: null,
  busyHistory: false,
  busyRefresh: false,
  _refreshPromise: null,
  autoHealedOnce: false,
  hostCaps: {},
  toastTimer: null,
  settingsOpen: false,
  drawerOpen: false,
  drawerTab: "artifacts",
  inspectorLoading: false,
  inspectorError: "",
  inspectorPreview: null,
  dirEntries: [],
  dirPath: ".",
  dirRoot: "",
  searchQuery: "",
  searchMatches: null,
  atPickerOpen: false,
  atFilter: "",
  atReplaceStart: -1,
  ctxView: "menu",
  ctxLoading: false,
  ctxError: "",
  ctxItems: [],
  ctxCounts: {},
  ctxWorkspaceRoots: [],
  ctxDriveStatus: { installed: true, connected: false, auth_required: true, badge: "Log in", status: "unknown", message: "" },
  ctxUploadAcceptMode: "file",
  cachedFiles: [],
  cachedFilesCid: "",
  restoredRefreshCid: "",
  hostMode: null,
  sidebar: { projects: [], conversations: [] },
  degradedModels: [],
  mirrorMode: true,
  lastMirrorKey: "",
  syncingHost: false,
  pendingHostSync: false,
  busyRecycle: false,
  bridgeVersion: "",
  initPollTimer: null,
  initRetryCount: 0,
};

const app = new App({ name: "Gemini Web", version: UI_BUNDLE_VERSION }, {});
const _codeBlockStore = [];

function el(id) {
  return document.getElementById(id);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function normalizeUiErrorText(errText) {
  const raw = String(errText ?? "").trim();
  if (raw === "TimeoutError") {
    return "TimeoutError: Khởi tạo kết nối Gemini Web vượt quá thời gian chờ — hãy bấm Làm mới hoặc mở ... → MCP Servers → Refresh gemini-web.";
  }
  return String(errText ?? "");
}

function classifyErrorMetaLocal(errText, payload = null) {
  const rawText = normalizeUiErrorText(errText || payload?.error || "");
  const p = payload && typeof payload === "object" ? payload : null;
  const lower = rawText.toLowerCase();

  let errorCode = "";
  let errorTitle = "";
  let errorReason = rawText;
  let errorHint = "";
  let authRequired = false;
  let loginUrl = "";
  let retryable = true;

  if (
    /(?:\b401\b|\b403\b|unauthenticated|unauthorized|permission denied|autherror|hết hạn hoặc chưa xác thực|cookie đăng nhập gemini|chưa xác thực|cần đăng nhập)/i.test(
      rawText
    )
  ) {
    errorCode = "auth_required";
    errorTitle = "Phiên đăng nhập Gemini Web đã hết hạn";
    errorHint =
      "Mở https://gemini.google.com/app trên trình duyệt (Edge/Chrome/Firefox), đăng nhập lại rồi bấm 'Đã đăng nhập · Kết nối lại'.";
    authRequired = true;
    loginUrl = GEMINI_WEB_LOGIN_URL;
    retryable = false;
  } else if (
    /(?:\b(?:28[5-9]|29\d|30\d)s\b|watchdog|recovery timed out|silently aborted|stream suspended)/i.test(
      rawText
    )
  ) {
    errorCode = "stream_watchdog_timeout";
    errorTitle = "Ngắt kết nối theo watchdog luồng stream (~300s)";
    errorHint =
      "Chuyển sang model Tự động, mở đoạn chat mới cho gọn ngữ cảnh, hoặc chia nhỏ yêu cầu nếu suy luận vượt ngưỡng watchdog (300s Extended Thinking / 120s chế độ nhanh).";
    retryable = true;
  } else if (/(?:\b429\b|temporar(?:ily)?\s*blocked|rate\s*limit)/i.test(rawText)) {
    errorCode = "rate_limited";
    errorTitle = "Gemini Web đang giới hạn tần suất tạm thời";
    errorHint = "Chờ một lát rồi bấm Thử lại hoặc chuyển sang model Tự động.";
    retryable = true;
  } else if (/usage limit/i.test(rawText)) {
    errorCode = "usage_limit";
    errorTitle = "Đã chạm giới hạn lượt dùng Gemini Web";
    errorHint = "Chuyển sang model Tự động hoặc chờ chu kỳ đặt lại quota.";
    retryable = false;
  } else if (/(?:timeout|timed out|vượt quá thời gian chờ)/i.test(rawText)) {
    errorCode = "stream_timeout";
    errorTitle = "Hết thời gian chờ phản hồi Gemini Web";
    errorHint = "Thử kết nối lại, rút gọn ngữ cảnh hoặc chuyển sang model Tự động.";
    retryable = true;
  } else if (
    /(?:connection|reset by peer|broken pipe|network|unreachable|disconnect|socket|mất kết nối)/i.test(
      lower
    )
  ) {
    errorCode = "network_reset";
    errorTitle = "Mất kết nối mạng tới Gemini Web";
    errorHint = "Kiểm tra kết nối mạng rồi bấm Thử kết nối lại.";
    retryable = true;
  } else {
    errorCode = "unknown";
    errorTitle = "Lỗi kết nối Gemini Web";
    errorHint = "Bấm Thử lại hoặc Thử kết nối lại; nếu lỗi tiếp diễn hãy làm mới phiên.";
    retryable = true;
  }

  if (p) {
    if (typeof p.error_code === "string" && p.error_code.trim()) {
      errorCode = p.error_code.trim();
    }
    if (typeof p.error_title === "string" && p.error_title.trim()) {
      errorTitle = p.error_title.trim();
    }
    if (typeof p.error_reason === "string" && p.error_reason.trim()) {
      errorReason = p.error_reason.trim();
    }
    if (typeof p.error_hint === "string" && p.error_hint.trim()) {
      errorHint = p.error_hint.trim();
    }
    if (typeof p.auth_required === "boolean") {
      authRequired = p.auth_required;
    }
    if (typeof p.login_url === "string" && p.login_url.trim()) {
      loginUrl = p.login_url.trim();
    }
    if (typeof p.retryable === "boolean") {
      retryable = p.retryable;
    }
  }

  if (authRequired && !loginUrl) {
    loginUrl = GEMINI_WEB_LOGIN_URL;
  }
  if (!authRequired) {
    loginUrl = "";
  }

  return {
    error_code: errorCode,
    error_title: errorTitle,
    error_reason: errorReason,
    error_hint: errorHint,
    auth_required: Boolean(authRequired),
    login_url: loginUrl,
    retryable: Boolean(retryable),
  };
}

function showToast(msg, isError = false) {
  const t = el("toast");
  if (!t) return;
  t.textContent = msg;
  t.className = "toast show" + (isError ? " toast-error" : "");
  if (state.toastTimer) clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => {
    t.className = "toast";
  }, 2600);
}

function modelMeta(modelId) {
  return MODELS.find((m) => m.id === modelId) || MODELS[0];
}

function effortMeta(level) {
  return EFFORTS.find((e) => e.id === level) || EFFORTS[2];
}

function leafName(p) {
  const parts = String(p || "").replace(/\\/g, "/").split("/").filter(Boolean);
  return parts[parts.length - 1] || String(p || "");
}

function formatResetVi(isoStr, mode = "time") {
  if (!isoStr) return "Chưa có dữ liệu";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return String(isoStr);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  if (mode === "time") return `Đặt lại lúc ${hh}:${mm}`;
  const dd = String(d.getDate()).padStart(2, "0");
  const mo = d.getMonth() + 1;
  return `Đặt lại ${dd} thg ${mo} lúc ${hh}:${mm}`;
}

function ringColor(pct) {
  if (pct == null) return "#64748b";
  if (pct >= 50) return "#22c55e";
  if (pct >= 15) return "#f59e0b";
  return "#ef4444";
}

function renderRing(pct) {
  const r = 12;
  const c = 2 * Math.PI * r;
  const clamped = pct == null ? 0 : Math.max(0, Math.min(100, pct));
  const offset = c * (1 - clamped / 100);
  const color = ringColor(pct);
  return `
    <svg width="30" height="30" viewBox="0 0 30 30" aria-hidden="true">
      <circle cx="15" cy="15" r="${r}" fill="none" stroke="rgba(148,163,184,0.22)" stroke-width="3" />
      <circle cx="15" cy="15" r="${r}" fill="none" stroke="${color}" stroke-width="3"
        stroke-linecap="round"
        stroke-dasharray="${c.toFixed(2)}"
        stroke-dashoffset="${offset.toFixed(2)}"
        transform="rotate(-90 15 15)" />
    </svg>
  `;
}

const SAFE_DATA_IMG_RE = /^data:image\/(?:png|jpeg|jpg|gif|webp);base64,[A-Za-z0-9+/=]+$/i;

const mdRenderer = new Marked({
  gfm: true,
  breaks: true,
  renderer: {
    html(token) {
      return escapeHtml(token?.text ?? token?.raw ?? "");
    },
    image(token) {
      const href = String(token?.href ?? "").trim();
      let alt = String(token?.text ?? "");
      if (token?.tokens && this.parser?.parseInline && this.parser?.textRenderer) {
        alt = this.parser.parseInline(token.tokens, this.parser.textRenderer);
      }
      if (SAFE_DATA_IMG_RE.test(href)) {
        return `<img class="md-inline-img" src="${escapeHtml(href)}" alt="${escapeHtml(alt)}" />`;
      }
      if (/^https?:\/\//i.test(href)) {
        const label = alt || href;
        return `<a href="#" class="md-link" data-ext-link="${escapeHtml(href)}" title="${escapeHtml(href)}">[Image: ${escapeHtml(label)}]</a>`;
      }
      return `<span class="md-img-placeholder">[Image: ${escapeHtml(alt || "blocked")}]</span>`;
    },
    link(token) {
      const href = String(token?.href ?? "").trim();
      const label = this.parser?.parseInline
        ? this.parser.parseInline(token.tokens || [])
        : escapeHtml(token?.text ?? href);
      if (/^https?:\/\//i.test(href)) {
        return `<a href="#" class="md-link" data-ext-link="${escapeHtml(href)}" title="${escapeHtml(href)}">${label}</a>`;
      }
      return label;
    },
    code(token) {
      const rawCode = token?.text ?? "";
      const lang = (token?.lang || "text").trim().split(/\s+/)[0] || "text";
      const idx = _codeBlockStore.length;
      _codeBlockStore.push(rawCode);
      return `<div class="code-card"><div class="code-header"><span class="code-lang-wrap">${ICON_TERMINAL}<span>${escapeHtml(lang)}</span></span><button type="button" class="code-copy-btn" data-code-copy="${idx}" title="Sao chép code">${ICON_COPY}<span>Copy</span></button></div><pre><code>${escapeHtml(rawCode)}</code></pre></div>`;
    },
    codespan(token) {
      return `<code class="inline-code">${escapeHtml(token?.text ?? "")}</code>`;
    },
    checkbox(token) {
      const checked = Boolean(token?.checked);
      return `<span class="task-checkbox${checked ? " checked" : ""}" role="checkbox" aria-checked="${checked ? "true" : "false"}">${checked ? ICON_CHECK : ""}</span>`;
    },
    blockquote(token) {
      const bodyHtml = this.parser ? this.parser.parse(token?.tokens || []) : escapeHtml(token?.text ?? "");
      const mParagraph = bodyHtml.match(
        /^\s*<p>\s*\[!(NOTE|TIP|WARNING|IMPORTANT|CAUTION)\](?:<br\s*\/?>|\s)*<\/p>\s*([\s\S]*)$/i
      );
      let kind = "";
      let restHtml = "";
      if (mParagraph) {
        kind = mParagraph[1].toUpperCase();
        restHtml = mParagraph[2] || "";
      } else {
        const mInline = bodyHtml.match(
          /^\s*<p>\s*\[!(NOTE|TIP|WARNING|IMPORTANT|CAUTION)\](?:<br\s*\/?>|\s)+([\s\S]*)$/i
        );
        if (mInline) {
          kind = mInline[1].toUpperCase();
          restHtml = "<p>" + (mInline[2] || "");
        }
      }
      if (kind && CALLOUT_META[kind]) {
        const meta = CALLOUT_META[kind];
        return `<div class="callout ${meta.cls}"><div class="callout-header">${meta.icon}<span>${escapeHtml(meta.label)}</span></div><div class="callout-body">${restHtml}</div></div>`;
      }
      return `<blockquote>${bodyHtml}</blockquote>`;
    },
  },
});

function renderMarkdown(text) {
  try {
    return mdRenderer.parse(String(text ?? ""));
  } catch {
    return escapeHtml(text ?? "").replace(/\n/g, "<br>");
  }
}

function formatMessageHtml(text) {
  return escapeHtml(text ?? "").replace(/\n/g, "<br>");
}

function parseStructured(result) {
  if (!result) return null;
  if (result.structuredContent && typeof result.structuredContent === "object") {
    return result.structuredContent;
  }
  const textBlock = Array.isArray(result.content)
    ? result.content.find((b) => b && b.type === "text" && b.text)
    : null;
  if (textBlock) {
    try {
      const parsed = JSON.parse(textBlock.text);
      if (parsed && typeof parsed === "object") return parsed;
    } catch {
      return null;
    }
  }
  return null;
}

function extractHostCid(ctx) {
  if (!ctx || typeof ctx !== "object") return "";
  const cand =
    ctx.conversationId ||
    ctx["com.google.antigravity/conversationId"] ||
    ctx["com.google.antigravity/context"]?.conversationId ||
    "";
  return typeof cand === "string" && /^[0-9a-fA-F-]{8,64}$/.test(cand.trim())
    ? cand.trim()
    : "";
}

async function saveViewPin() {
  try {
    const vsCap = app.getHostCapabilities?.()?.viewState;
    if (vsCap && !vsCap.readOnly) {
      await app.setViewState({
        version: 1,
        pinnedConversationId: state.pinnedConversationId || "",
        pinSource: state.pinSource || "",
        syncTranscript: Boolean(state.syncTranscript),
      });
    }
  } catch {}
}

function recordViewedMeta(payload) {
  if (!payload || typeof payload !== "object") return;
  const vCid =
    typeof payload.viewed_conversation_id === "string"
      ? payload.viewed_conversation_id.trim()
      : "";
  if (vCid) {
    state.lastObservedViewedCid = vCid;
  }
  if (typeof payload.viewed_conversation_source === "string") {
    state.lastObservedViewedSource = payload.viewed_conversation_source.trim();
  }
  const annNs = Number(payload.viewed_annotation_ns || 0);
  if (Number.isFinite(annNs) && annNs > 0) {
    state.lastObservedAnnViewNs = annNs;
  }
}

function applyPayload(payload, { fromPinnedFetch = false, accountOnly = false } = {}) {
  if (!payload || typeof payload !== "object") return;
  if (typeof payload.bridge_version === "string" && payload.bridge_version.trim()) {
    state.bridgeVersion = payload.bridge_version.trim();
  }
  if (payload.status) state.status = payload.status;
  if (typeof payload.auth_source === "string") state.authSource = payload.auth_source;
  if (typeof payload.error === "string" && payload.error.trim()) {
    state.error = normalizeUiErrorText(payload.error);
    state.errorMeta = classifyErrorMetaLocal(state.error, payload);
  } else if (typeof payload.error === "string") {
    state.error = "";
    state.errorMeta = null;
  } else if (payload.status === "connected" || payload.status === "initializing") {
    state.error = "";
    state.errorMeta = null;
  } else if (payload.status === "error") {
    if (!state.error) state.error = "Không thể kết nối Gemini Web.";
    state.errorMeta = classifyErrorMetaLocal(state.error, payload);
  }

  if (payload.status === "connected" || payload.status === "error") {
    state.initRetryCount = 0;
    if (state.initPollTimer) {
      clearTimeout(state.initPollTimer);
      state.initPollTimer = null;
    }
  } else if (
    payload.status === "initializing" &&
    !state.busyRefresh &&
    (state.initRetryCount || 0) < 2 &&
    !state.initPollTimer
  ) {
    state.initRetryCount = (state.initRetryCount || 0) + 1;
    state.initPollTimer = setTimeout(() => {
      state.initPollTimer = null;
      refreshStatus(false);
    }, 2500);
  }

  if (payload.usage_summary && typeof payload.usage_summary === "object") {
    state.usageSummary = payload.usage_summary;
  }
  if (payload.quotas && typeof payload.quotas === "object") {
    state.quotas = payload.quotas;
  }
  const hadPill = Boolean(state.lastPillSignature) || Boolean(state.prefs.attach_pill);
  if (payload.prefs && typeof payload.prefs === "object") {
    state.prefs = {
      ...state.prefs,
      ...payload.prefs,
      pill_permission: normalizePillPermission(
        payload.prefs.pill_permission ?? state.prefs.pill_permission
      ),
      command_overrides: sanitizeCommandOverrides(
        payload.prefs.command_overrides ?? state.prefs.command_overrides
      ),
    };
    if (typeof payload.prefs.sync_transcript === "boolean" && !state.pinnedConversationId) {
      state.syncTranscript = payload.prefs.sync_transcript;
    }
    if (typeof payload.prefs.mirror_mode === "boolean") {
      state.mirrorMode = payload.prefs.mirror_mode;
    }
  }
  if (payload.delegation_matrix && typeof payload.delegation_matrix === "object") {
    state.delegationMatrix = payload.delegation_matrix;
  }
  if (Array.isArray(payload.degraded_models)) {
    state.degradedModels = payload.degraded_models;
  }
  if (payload.client_health && typeof payload.client_health === "object") {
    state.clientHealth = payload.client_health;
  }
  if ("session_telemetry" in payload) {
    state.sessionTelemetry = payload.session_telemetry || null;
  }
  if ("shared_memory_sync" in payload) {
    state.sharedMemorySync = payload.shared_memory_sync || null;
  }
  if ("host_runtime" in payload) {
    state.hostRuntime = payload.host_runtime || null;
  }
  if (payload.routing_advisory && typeof payload.routing_advisory === "object") {
    state.routingAdvisory = payload.routing_advisory;
  }
  if (payload.updated_at) {
    state.lastUpdated = payload.updated_at;
  } else if (payload.status === "connected") {
    state.lastUpdated = "Vừa cập nhật";
  }

  recordViewedMeta(payload);

  if (accountOnly) {
    render();
    if (!state.prefs.attach_pill) {
      state.lastPillSignature = "";
      state.lastPillRiskKey = "";
      if (hadPill && state.hostCaps?.updateModelContext) {
        syncComposerPill(false);
      }
    } else if (state.hostCaps?.updateModelContext) {
      syncComposerPill(true);
    }
    return;
  }

  const incomingHostCid =
    typeof payload.host_conversation_id === "string"
      ? payload.host_conversation_id.trim()
      : "";
  if (incomingHostCid) {
    state.lastHostCid = incomingHostCid;
  }
  const viewedCid =
    typeof payload.viewed_conversation_id === "string"
      ? payload.viewed_conversation_id.trim()
      : "";
  if (viewedCid && !incomingHostCid) {
    state.lastHostCid = viewedCid;
  }
  const effectiveHostCid = incomingHostCid || viewedCid || state.lastHostCid;
  const hostSuperseded =
    Boolean(effectiveHostCid) &&
    effectiveHostCid !== state.pinnedConversationId &&
    state.pinSource !== "manual";
  const preserveRestoredPin =
    !fromPinnedFetch &&
    state.syncTranscript &&
    Boolean(state.pinnedConversationId) &&
    (state.pinSource === "viewState" || state.pinSource === "manual") &&
    !payload.active_conversation &&
    (payload.pin_status === "ambiguous" || payload.pin_status === "unpinned") &&
    !hostSuperseded;

  if (!preserveRestoredPin) {
    if (payload.session_context && typeof payload.session_context === "object") {
      state.sessionContext = payload.session_context;
    }
    if (typeof payload.pin_status === "string") {
      state.pinStatus = payload.pin_status;
    }
    if (Array.isArray(payload.ambiguous_candidates)) {
      state.ambiguousCandidates = payload.ambiguous_candidates;
    }
  }

  if (Array.isArray(payload.recent_conversations)) {
    state.hasTranscriptFeature = true;
    state.recentConversations = payload.recent_conversations;

    if (
      incomingHostCid &&
      ["", "host", "auto_unique", "viewState"].includes(state.pinSource)
    ) {
      state.pinnedConversationId = incomingHostCid;
      state.pinSource = "host";
      saveViewPin();
    } else if (!state.pinnedConversationId) {
      if (payload.active_conversation?.id) {
        state.pinnedConversationId = payload.active_conversation.id;
        state.pinSource =
          payload.pin_source === "auto_unique" ? "auto_unique" : payload.pin_source || "auto_unique";
        saveViewPin();
      } else {
        state.pinnedConversationId = "";
      }
    }

    if (
      state.pinnedConversationId &&
      payload.active_conversation?.id === state.pinnedConversationId
    ) {
      state.activeConversation = payload.active_conversation;
      state.pinStatus = "pinned";
    } else if (state.pinnedConversationId) {
      const matched = state.recentConversations.find((c) => c.id === state.pinnedConversationId);
      if (matched) {
        state.activeConversation = matched;
        if (preserveRestoredPin) state.pinStatus = "pinned";
      } else if (!preserveRestoredPin) {
        state.activeConversation = null;
      }
    } else {
      state.activeConversation = null;
    }
  }

  if (!preserveRestoredPin) {
    if (!state.syncTranscript) {
      if (Array.isArray(payload.chat_history) && !state.busyChat) {
        state.messages = payload.chat_history;
      }
    } else if (
      state.pinnedConversationId &&
      payload.active_conversation?.id === state.pinnedConversationId
    ) {
      if (Array.isArray(payload.chat_history) && !state.busyChat) {
        state.messages = payload.chat_history;
      }
    } else if (state.pinStatus === "ambiguous" || state.pinStatus === "unpinned") {
      if (!state.busyChat) state.messages = [];
    }
  } else if (!state.busyRefresh && state.restoredRefreshCid !== state.pinnedConversationId) {
    state.restoredRefreshCid = state.pinnedConversationId;
    setTimeout(() => refreshStatus(false), 0);
  }

  if (payload.updated_at) {
    state.lastUpdated = payload.updated_at;
  } else if (payload.status === "connected") {
    state.lastUpdated = "Vừa cập nhật";
  }

  if (Array.isArray(payload.degraded_models)) {
    state.degradedModels = payload.degraded_models;
  }
  if (typeof payload.active_thread_id === "string") {
    state.activeThreadId = payload.active_thread_id;
  }
  if (typeof payload.is_new_empty === "boolean") {
    state.isNewEmptyThread = payload.is_new_empty;
  }
  if (Array.isArray(payload.chat_threads)) {
    state.chatThreads = payload.chat_threads;
  }
  if (payload.context_health && typeof payload.context_health === "object") {
    state.contextHealth = payload.context_health;
  } else if (payload.active_conversation === null) {
    state.contextHealth = null;
  }
  if (payload.web_context_health && typeof payload.web_context_health === "object") {
    state.webContextHealth = payload.web_context_health;
  }
  if (payload.client_health && typeof payload.client_health === "object") {
    state.clientHealth = payload.client_health;
  }
  if ("session_telemetry" in payload) {
    state.sessionTelemetry = payload.session_telemetry || null;
  }
  if ("shared_memory_sync" in payload) {
    state.sharedMemorySync = payload.shared_memory_sync || null;
  }
  if ("host_runtime" in payload) {
    state.hostRuntime = payload.host_runtime || null;
  }
  if (payload.routing_advisory && typeof payload.routing_advisory === "object") {
    state.routingAdvisory = payload.routing_advisory;
  }

  const hasWeekly = typeof state.usageSummary?.weekly?.left_pct === "number";
  if (hasWeekly) {
    state.autoHealedOnce = false;
  } else if (state.status === "connected" && !state.autoHealedOnce && !state.busyRefresh) {
    state.autoHealedOnce = true;
    setTimeout(() => refreshStatus(true), 50);
  }
  render();

  if (!state.prefs.attach_pill) {
    state.lastPillSignature = "";
    state.lastPillRiskKey = "";
    state.lastPillSyncKey = "";
    if (hadPill && state.hostCaps?.updateModelContext) {
      syncComposerPill(false);
    }
  } else if (state.hostCaps?.updateModelContext) {
    syncComposerPill(true);
  }

  if (payload.active_job?.job_id && payload.active_job.status === "running" && !state.busyChat) {
    attachToRunningJob(payload.active_job.job_id, payload.active_job.stage, payload.active_job);
  }
}

function normalizePillPermission(value, fallback = DEFAULT_PILL_PERMISSION) {
  if (typeof value === "string") {
    const cand = value.trim().toLowerCase();
    if (VALID_PILL_PERMISSIONS.includes(cand)) return cand;
  }
  if (typeof fallback === "string") {
    const fb = fallback.trim().toLowerCase();
    if (VALID_PILL_PERMISSIONS.includes(fb)) return fb;
  }
  return DEFAULT_PILL_PERMISSION;
}

function sanitizeCommandOverrides(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return {};
  const rawNorm = {};
  for (const [k, v] of Object.entries(raw)) {
    if (typeof k !== "string" || typeof v !== "string") continue;
    let cmd = k.trim().toLowerCase();
    if (!cmd) continue;
    if (!cmd.startsWith("/")) cmd = "/" + cmd;
    const spec = _SLASH_SPEC_BY_CMD[cmd];
    if (!spec) continue;
    const mode = v.trim().toLowerCase();
    if (!VALID_ALLOCATION_MODES.includes(mode)) continue;
    if (spec.allowed_modes.includes(mode)) {
      rawNorm[cmd] = mode;
    }
  }
  const cleaned = {};
  for (const spec of SLASH_COMMAND_SPECS_LOCAL) {
    if (Object.prototype.hasOwnProperty.call(rawNorm, spec.command)) {
      cleaned[spec.command] = rawNorm[spec.command];
    }
  }
  return cleaned;
}

function resolveCommandAllocationLocal(pillPermission, commandOverrides) {
  const normPerm = normalizePillPermission(pillPermission);
  const cleanOverrides = sanitizeCommandOverrides(commandOverrides);
  return SLASH_COMMAND_SPECS_LOCAL.map((spec) => {
    const defaultMode = spec.default_by_tier[normPerm];
    const explicitOverride = Object.prototype.hasOwnProperty.call(cleanOverrides, spec.command);
    const mode = explicitOverride ? cleanOverrides[spec.command] : defaultMode;
    const modeMeta = ALLOCATION_MODE_META_LOCAL[mode] || ALLOCATION_MODE_META_LOCAL.hybrid;
    return {
      command: spec.command,
      aliases: [...spec.aliases],
      label: spec.label,
      mode,
      mode_label: modeMeta.label,
      default_mode: defaultMode,
      is_overridden: Boolean(explicitOverride && mode !== defaultMode),
      explicit_override: explicitOverride,
      allowed_modes: [...spec.allowed_modes],
      locked: spec.allowed_modes.length <= 1,
      locked_reason: spec.locked_reason || "",
    };
  });
}

function pySortJsonStringify(obj) {
  const keys = Object.keys(obj).sort();
  if (!keys.length) return "{}";
  return "{" + keys.map((k) => `${JSON.stringify(k)}: ${JSON.stringify(obj[k])}`).join(", ") + "}";
}

function computePillSignatureLocal(prefs = state.prefs) {
  const src = prefs && typeof prefs === "object" ? prefs : {};
  const selModel = String(src.selected_model || "auto").trim() || "auto";
  const thinkRaw = String(src.thinking_level || "high").trim().toLowerCase();
  const thinking = EFFORTS.some((e) => e.id === thinkRaw) ? thinkRaw : "high";
  const normPerm = normalizePillPermission(src.pill_permission);
  const cleanOverrides = sanitizeCommandOverrides(src.command_overrides);
  return `${selModel}|${thinking}|${normPerm}|${pySortJsonStringify(cleanOverrides)}`;
}

function cpLen(s) {
  return Array.from(String(s ?? "")).length;
}

function cpSlice(s, start = 0, end = undefined) {
  return Array.from(String(s ?? "")).slice(start, end).join("");
}

function compactModelLabel(value, maxLen = 48) {
  const text = String(value || "").trim().replace(/\s+/g, " ") || "auto";
  if (cpLen(text) <= maxLen) return text;
  return cpSlice(text, 0, Math.max(1, maxLen - 1)).trimEnd() + "…";
}

function resolvePillRiskWarningLocal(riskContext, selectedModel, thinkingLevel) {
  if (!riskContext || typeof riskContext !== "object" || Array.isArray(riskContext)) {
    return { summary: "", riskKey: "", level: "ok" };
  }
  if (Object.keys(riskContext).length === 0) {
    return { summary: "", riskKey: "", level: "ok" };
  }
  if ("overall_level" in riskContext) {
    const lvl = String(riskContext.overall_level || "ok").trim().toLowerCase();
    if (lvl !== "warn" && lvl !== "critical") {
      return { summary: "", riskKey: "", level: "ok" };
    }
    let summary = String(riskContext.pill_risk_summary || "").trim().replace(/\s+/g, " ");
    if (!summary) {
      const parts = [];
      for (const r of riskContext.risks || []) {
        if (r && typeof r === "object" && (r.severity === "high" || r.severity === "medium")) {
          const piece = String(r.title || r.code || "").trim();
          if (piece) parts.push(piece);
        }
      }
      summary = parts.join("; ");
    }
    if (!summary) {
      summary = String(riskContext.primary_reason || "").trim().replace(/\s+/g, " ");
    }
    if (!summary) summary = "Cảnh báo rủi ro phiên/model";
    const riskKey = String(riskContext.snooze_key || `${lvl}|${summary}`);
    return { summary, riskKey, level: lvl };
  }

  if (typeof evaluateRoutingRiskLocal !== "function") {
    return { summary: "", riskKey: "", level: "ok" };
  }
  let hm = null;
  if (riskContext.host_mode && typeof riskContext.host_mode === "object") {
    hm = riskContext.host_mode;
  } else if (riskContext.host_model && typeof riskContext.host_model === "object") {
    hm = riskContext.host_model;
  } else if (typeof riskContext.host_model === "string" && riskContext.host_model.trim()) {
    const hmStr = riskContext.host_model.trim();
    hm = { panel_model: hmStr, mapped: true, label: hmStr };
  }
  const advisory = evaluateRoutingRiskLocal({
    action: String(riskContext.action || "direct_chat"),
    selected_model: selectedModel,
    thinking_level: thinkingLevel,
    host_mode: hm,
    context_health: riskContext.context_health && typeof riskContext.context_health === "object" ? riskContext.context_health : null,
    client_health: riskContext.client_health && typeof riskContext.client_health === "object" ? riskContext.client_health : null,
    degraded_models: Array.isArray(riskContext.degraded_models) ? riskContext.degraded_models : null,
    circuit_breakers: riskContext.circuit_breakers && typeof riskContext.circuit_breakers === "object" ? riskContext.circuit_breakers : null,
    sync_transcript: riskContext.sync_transcript !== undefined ? Boolean(riskContext.sync_transcript) : true,
    panel_turn_count: parseInt(riskContext.panel_turn_count || 0, 10) || 0,
  });
  if (advisory.overall_level !== "warn" && advisory.overall_level !== "critical") {
    return { summary: "", riskKey: "", level: "ok" };
  }
  const summary = String(advisory.pill_risk_summary || advisory.primary_reason || "").trim();
  const riskKey = String(advisory.snooze_key || `${advisory.overall_level}|${summary}`);
  return { summary, riskKey, level: advisory.overall_level };
}

function formatWebSyncLineLocal(syncBadge) {
  if (!syncBadge || typeof syncBadge !== "object") {
    return { line: "", syncKey: "" };
  }
  const curRev = Number(syncBadge.current_rev || 0);
  const agyRev = Number(syncBadge.agy_last_rev || 0);
  const deltaCount = Number(syncBadge.delta_count || 0);
  if (deltaCount <= 0 || curRev <= agyRev) {
    return { line: "", syncKey: "" };
  }
  const cid = String(syncBadge.conversation_id || "").trim();
  const cidArg = cid ? `conversation_id="${cid}"` : "";
  const line = `[WebSync: rev=${curRev} (+${deltaCount} lượt Panel mới). Gọi gemini_web_sync_memory(${cidArg}) nếu cần ngữ cảnh.]`;
  const syncKey = `${cid}|${curRev}|${agyRev}|${deltaCount}`;
  return { line, syncKey };
}

function buildPillDirectiveLocal(prefs = state.prefs, riskContext = null, syncBadge = null) {
  const src = prefs && typeof prefs === "object" ? prefs : {};
  const rawModel = String(src.selected_model || "auto").trim() || "auto";
  const selKey = rawModel.toLowerCase();
  const foundModel = MODELS.find((m) => m.id === selKey);
  const modelInfo = foundModel
    ? {
        name: compactModelLabel(foundModel.name, 48),
        short: compactModelLabel(foundModel.short, 48),
      }
    : {
        name: compactModelLabel(rawModel, 48),
        short: compactModelLabel(rawModel, 48),
      };
  const thinkRaw = String(src.thinking_level || "high").trim().toLowerCase();
  const thinkObj = EFFORTS.find((e) => e.id === thinkRaw) || EFFORTS[2];
  const thinkLabel = thinkObj.label;

  const normPerm = normalizePillPermission(src.pill_permission);
  const tier = TIER_META_LOCAL[normPerm];
  const resolved = resolveCommandAllocationLocal(normPerm, src.command_overrides);

  const webCmds = [];
  const hybridCmds = [];
  const agyCmds = [];
  for (const item of resolved) {
    const grp = (ALLOCATION_MODE_META_LOCAL[item.mode] || {}).group || "antigravity";
    if (grp === "web") webCmds.push(item.command);
    else if (grp === "hybrid") hybridCmds.push(item.command);
    else agyCmds.push(item.command);
  }
  const summaryParts = [];
  if (webCmds.length) summaryParts.push("Web: " + webCmds.join(","));
  if (hybridCmds.length) summaryParts.push("Song song: " + hybridCmds.join(","));
  if (agyCmds.length) summaryParts.push("AGY: " + agyCmds.join(","));
  const summaryLine = summaryParts.join(" | ");

  const label = `Gemini Web · ${modelInfo.short} (${thinkLabel}) · ${tier.badge}`;
  const description = `Phân quyền ${tier.label} — ${tier.description}`;
  const metaLine =
    `Model: ${modelInfo.name} (${thinkLabel}) · Pill dùng model="panel"; ` +
    `/kg4 giữ model="gemini-4", extended_thinking=True. ` +
    "Web chỉ-đọc; AGY giữ ghi file, shell/test, /browser, /schedule, /compact, /teamwork.";

  let coreRule = "";
  if (normPerm === "low") {
    coreRule =
      "[PILL GEMINI WEB · QUYỀN THẤP (TƯ VẤN)] " +
      'AGY chủ trì đọc/sửa/test; chỉ gọi `gemini_web_ask` (`model="panel"`, `conversation_id`, `workspace_dir`) ' +
      "hoặc `gemini_web_deep_research` khi cần ý kiến thứ 2 hoặc tra cứu ngoài.";
  } else if (normPerm === "medium") {
    coreRule =
      "[PILL GEMINI WEB · QUYỀN TRUNG BÌNH (ĐỒNG DẪN)] " +
      "Thiết kế, lập kế hoạch, refactor nhiều file, gỡ lỗi khó: gọi `gemini_web_ask`/`gemini_web_chat` " +
      '(`model="panel"`, `conversation_id`, `workspace_dir`) xuất patch trước, rồi AGY áp & test. Việc nhỏ làm trực tiếp.';
  } else {
    coreRule =
      "[PILL GEMINI WEB · QUYỀN CAO (WEB CHỦ TRÌ)] " +
      "Web là Brain, AGY là Hands: không tự thiết kế cục bộ cho việc khó — chỉ gom dữ liệu thô thiếu, " +
      'gọi `gemini_web_ask`/`gemini_web_chat` (`model="panel"`, `conversation_id`, `workspace_dir`), ' +
      "áp đúng patch & chạy test kiểm chứng.";
  }

  let text = `${coreRule}\n${metaLine}\nPhân bổ slash: ${summaryLine}`;
  if (cpLen(text) > MAX_PILL_DIRECTIVE_CHARS) {
    text = cpSlice(text, 0, MAX_PILL_DIRECTIVE_CHARS - 1).trimEnd() + "…";
  }

  const { line: websyncLine } = formatWebSyncLineLocal(syncBadge);
  const websyncReserve = websyncLine ? cpLen(websyncLine) + 1 : 0;

  const { summary: riskSummary, level: riskLevel } = resolvePillRiskWarningLocal(
    riskContext,
    selKey,
    thinkObj.id
  );
  if ((riskLevel === "warn" || riskLevel === "critical") && riskSummary) {
    const summaryClean = riskSummary.replace(/\s+/g, " ").trim().replace(/[.\s]+$/, "");
    const remaining = MAX_PILL_DIRECTIVE_CHARS - cpLen(text) - 1 - websyncReserve;
    if (remaining > cpLen("Preflight: …")) {
      const prefix = "Preflight: ";
      const mid = `. ${PREFLIGHT_ACTION_GUIDANCE}`;
      let preflightLine = `${prefix}${summaryClean}${mid}`;
      if (cpLen(preflightLine) > remaining) {
        const availSummary = remaining - cpLen(prefix) - cpLen(mid);
        if (availSummary >= 12) {
          const shortSum = cpSlice(summaryClean, 0, availSummary - 1).trimEnd() + "…";
          preflightLine = `${prefix}${shortSum}${mid}`;
        } else {
          preflightLine = cpSlice(preflightLine, 0, remaining - 1).trimEnd() + "…";
        }
      }
      text = `${text}\n${preflightLine}`;
    }
  }

  if (websyncLine) {
    const remWs = MAX_PILL_DIRECTIVE_CHARS - cpLen(text) - 1;
    if (remWs >= cpLen(websyncLine)) {
      text = `${text}\n${websyncLine}`;
    } else if (remWs > 24) {
      text = `${text}\n${cpSlice(websyncLine, 0, remWs - 1).trimEnd()}…`;
    }
  }

  return {
    label,
    description,
    text,
    summary_line: summaryLine,
  };
}

function getActivePillRiskContext() {
  const selModelNorm = String(state?.prefs?.selected_model || "auto").trim().toLowerCase();
  const hasDynamicSignals =
    (Array.isArray(state?.degradedModels) && state.degradedModels.length > 0) ||
    selModelNorm === "gemini-neon" ||
    selModelNorm === "gemini-carbon" ||
    Boolean(state?.clientHealth?.needs_recycle || state?.clientHealth?.cookie_rotation_risk) ||
    Boolean(state?.contextHealth?.near_limit || (state?.contextHealth?.level && state?.contextHealth.level !== "ok")) ||
    Boolean(state?.hostMode);
  if (hasDynamicSignals) {
    const panelTurns = Array.isArray(state?.messages)
      ? state.messages.filter((m) => m?.role === "user").length
      : 0;
    return evaluateRoutingRiskLocal({
      action: "direct_chat",
      selected_model: state?.prefs?.selected_model || "auto",
      thinking_level: state?.prefs?.thinking_level || "high",
      host_mode: state?.hostMode || null,
      context_health: state?.contextHealth || null,
      web_context_health: state?.webContextHealth || null,
      client_health: state?.clientHealth || null,
      degraded_models: state?.degradedModels || [],
      sync_transcript: Boolean(state?.syncTranscript),
      panel_turn_count: panelTurns,
      prefs: state?.prefs || {},
    });
  }
  if (state?.routingAdvisory && typeof state.routingAdvisory === "object") {
    return state.routingAdvisory;
  }
  return null;
}

function getActivePillSyncBadge() {
  if (!state.syncTranscript || !state.pinnedConversationId) return null;
  const sb = state.sharedMemorySync;
  if (!sb || typeof sb !== "object") return null;
  return sb;
}

function buildPillText() {
  const sig = computePillSignatureLocal(state.prefs);
  const riskContext = getActivePillRiskContext();
  const syncBadge = getActivePillSyncBadge();
  const { syncKey } = formatWebSyncLineLocal(syncBadge);
  const matrixSyncKey = String(state.delegationMatrix?.sync_key || "");
  const selModel = String(state.prefs?.selected_model || "auto").trim().toLowerCase() || "auto";
  const thinkLevel = String(state.prefs?.thinking_level || "high").trim().toLowerCase() || "high";
  const { riskKey, level } = resolvePillRiskWarningLocal(riskContext, selModel, thinkLevel);
  const matrixRiskKey = String(state.delegationMatrix?.risk_key || "");
  const isRiskActive = level === "warn" || level === "critical";
  if (
    state.delegationMatrix?.pill_preview &&
    state.delegationMatrix.signature === sig &&
    matrixSyncKey === syncKey &&
    !isRiskActive &&
    !matrixRiskKey
  ) {
    return state.delegationMatrix.pill_preview;
  }
  if (
    state.delegationMatrix?.pill_preview &&
    state.delegationMatrix.signature === sig &&
    matrixSyncKey === syncKey &&
    isRiskActive &&
    riskKey &&
    matrixRiskKey === riskKey
  ) {
    return state.delegationMatrix.pill_preview;
  }
  return buildPillDirectiveLocal(state.prefs, riskContext, syncBadge);
}

async function syncComposerPill(enable, { force = false } = {}) {
  if (!state.hostCaps?.updateModelContext) return;
  try {
    if (enable) {
      const sig = computePillSignatureLocal(state.prefs);
      const riskContext = getActivePillRiskContext();
      const syncBadge = getActivePillSyncBadge();
      const { syncKey } = formatWebSyncLineLocal(syncBadge);
      const selModel = String(state.prefs?.selected_model || "auto").trim().toLowerCase() || "auto";
      const thinkLevel = String(state.prefs?.thinking_level || "high").trim().toLowerCase() || "high";
      const { riskKey } = resolvePillRiskWarningLocal(riskContext, selModel, thinkLevel);
      if (
        !force &&
        state.lastPillSignature === sig &&
        state.lastPillRiskKey === riskKey &&
        state.lastPillSyncKey === syncKey
      ) {
        return;
      }
      const { label, description, text } = buildPillText();
      await app.updateModelContext({
        content: [
          {
            type: "text",
            text,
            _meta: {
              "com.google.antigravity/ui": {
                label,
                description: description || "Tự động đẩy phần suy luận/viết code nặng sang Google Gemini Web MCP",
              },
            },
          },
        ],
      });
      state.lastPillSignature = sig;
      state.lastPillRiskKey = riskKey;
      state.lastPillSyncKey = syncKey;
    } else {
      state.lastPillSignature = "";
      state.lastPillRiskKey = "";
      state.lastPillSyncKey = "";
      await app.updateModelContext({ content: [] });
    }
  } catch (err) {
    showToast("Không thể cập nhật pill ô chat: " + (err?.message || err), true);
  }
}

function callTool(name, args, timeoutMs = 30000) {
  return app.callServerTool({ name, arguments: args }, { timeout: timeoutMs });
}

const POLL_MAX_TRANSIENT_ERRS = 24;

const ADVISOR_AUTO_MODEL_ALIASES = new Set([
  "",
  "auto",
  "default",
  "gemini",
  "gemini-web",
  "current",
  "gemini-4",
  "gemini 4",
  "gemini4",
  "argon",
  "gemini-argon",
  "4-argon",
  "4 argon",
]);

const ADVISOR_MODEL_SHORT_LABELS = {
  auto: "Tự động",
  "gemini-helium": "Helium",
  "gemini-neon": "Neon",
  "gemini-carbon": "Carbon",
};

const ADVISOR_ERROR_REASON_LABELS = {
  upstream_refusal: "vừa trả về từ chối rập khuôn (upstream_refusal)",
  ttft_timeout: "vừa bị timeout chờ phản hồi đầu (ttft_timeout)",
  stream_dropped: "vừa bị đứt đường truyền stream (stream_dropped)",
  timeout: "vừa bị timeout upstream",
};

const HEAVY_PROMPT_INDICATOR_RE =
  /(?:\b(?:audit|entire\s+repo|all\s+files|codebase|multi[- ]?file|full\s+review|scan\s+all)\b|toàn\s+bộ\s+repo|toàn\s+bộ\s+mã\s+nguồn|tất\s+cả\s+file|nhiều\s+file|kiểm\s+tra\s+toàn|rà\s+soát\s+toàn|kiến\s+trúc\s+toàn)/i;

const REASONING_PROMPT_INDICATOR_RE =
  /(?:\b(?:architect|architecture|refactor|debug|root\s+cause|design|review|audit|plan|analy[sz]e|investigate)\b|kiến\s+trúc|phân\s+tích|tìm\s+nguyên\s+nhân|thiết\s+kế|gỡ\s+lỗi|kế\s+hoạch|suy\s+luận|phản\s+biện)/i;

const HEAVY_ALWAYS_FAMILIES_LOCAL = new Set(["neon", "opus", "carbon", "orchestrator"]);
const HEAVY_HIGH_EFFORT_FAMILIES_LOCAL = new Set(["pro", "argon", "sonnet", "gpt", "claude"]);
const HEAVY_EFFORTS_LOCAL = new Set(["high", "xhigh", "extra"]);
const EFFORT_SUFFIX_RE_LOCAL = /[-_ (]+(extra[-_ ]+high|xhigh|extra|high|medium|low)\)?$/i;
const EFFORT_LABELS_VI_LOCAL = {
  low: "Thấp",
  medium: "Trung bình",
  high: "Cao",
  xhigh: "Rất cao",
};
const EFFORT_DISPLAY_EN_LOCAL = {
  low: "Low",
  medium: "Medium",
  high: "High",
  xhigh: "Extra High",
};
const EFFORT_ORDER_LOCAL = ["low", "medium", "high", "xhigh"];
const MODEL_EFFORT_PROFILES_LOCAL = {
  neon: ["low", "medium", "high", "xhigh"],
  carbon: ["low", "medium", "high"],
  helium: ["low", "medium", "high", "xhigh"],
  hydrogen: ["low", "medium", "high", "xhigh"],
  orchestrator: [],
  opus: ["low", "medium", "high"],
  sonnet: ["low", "medium", "high"],
  claude: ["low", "medium", "high"],
  pro: ["low", "medium", "high", "xhigh"],
  argon: ["low", "medium", "high", "xhigh"],
  gpt: ["low", "medium", "high"],
  flash: ["low", "medium", "high"],
};
const NON_CODE_FENCE_LANGS_LOCAL = new Set(["mermaid", "text", "txt", "markdown", "md"]);
const FENCED_BLOCK_RE_LOCAL = /```([A-Za-z0-9_+-]*)[ \t]*\r?\n([\s\S]*?)```/g;
const DIFF_HEADERS_RE_LOCAL = /^---\s+\S+[\s\S]*?^\+\+\+\s+\S+/m;
const DIFF_HUNK_RE_LOCAL = /^@@\s+-\d+/m;
const URL_RE_LOCAL = /https?:\/\/\S+/g;
const TARGET_FILE_RE_LOCAL =
  /(?<![A-Za-z0-9_/@])([A-Za-z0-9_.\-/\\]+\.(?:py|js|mjs|cjs|ts|tsx|jsx|html|css|json|md|yml|yaml|toml|sh|bat|ps1|sql|go|rs|java|kt|dart|c|cpp|h))\b/g;
const VERIFY_CMD_RE_LOCAL =
  /(?:\bunittest\b|\bpytest\b|\bnpm\s+run\b|\bnode\s+\S+|\bgit\s+diff\b|\bgit\s+status\b|\bcargo\s+test\b|\bgo\s+test\b|\bVerification\b|Kiểm\s+chứng)/i;

function analyzeReplyPatchReadinessLocal(replyText) {
  const text = String(replyText || "");
  const stripped = text.trim();
  let hasDiffFence = false;
  let codeBlockCount = 0;
  FENCED_BLOCK_RE_LOCAL.lastIndex = 0;
  let m;
  while ((m = FENCED_BLOCK_RE_LOCAL.exec(text)) !== null) {
    const lang = String(m[1] || "").trim().toLowerCase();
    const body = String(m[2] || "").trim();
    if (lang === "diff") {
      hasDiffFence = true;
      codeBlockCount += 1;
    } else if (NON_CODE_FENCE_LANGS_LOCAL.has(lang)) {
      continue;
    } else if (lang) {
      codeBlockCount += 1;
    } else {
      const nonEmpty = body.split(/\r?\n/).filter((ln) => ln.trim());
      if (nonEmpty.length >= 2) codeBlockCount += 1;
    }
  }
  const hasUnifiedDiff = Boolean(
    hasDiffFence || DIFF_HEADERS_RE_LOCAL.test(text) || DIFF_HUNK_RE_LOCAL.test(text)
  );
  const hasCodeBlocks = codeBlockCount > 0;
  const noUrls = text.replace(URL_RE_LOCAL, " ");
  const targetFiles = [];
  const seenFiles = new Set();
  TARGET_FILE_RE_LOCAL.lastIndex = 0;
  let fm;
  while ((fm = TARGET_FILE_RE_LOCAL.exec(noUrls)) !== null) {
    const fp = String(fm[1] || "").trim();
    const key = fp.toLowerCase();
    if (fp && !seenFiles.has(key)) {
      seenFiles.add(key);
      targetFiles.push(fp);
      if (targetFiles.length >= 12) break;
    }
  }
  const hasTargetFiles = targetFiles.length > 0;
  const hasVerifyCommands = VERIFY_CMD_RE_LOCAL.test(text);
  let readiness = "short";
  if (hasUnifiedDiff || (hasCodeBlocks && hasTargetFiles)) {
    readiness = "patch_ready";
  } else if (hasCodeBlocks) {
    readiness = "partial";
  } else if (cpLen(stripped) >= 120) {
    readiness = "outline_only";
  }
  return {
    has_unified_diff: hasUnifiedDiff,
    code_block_count: codeBlockCount,
    has_code_blocks: hasCodeBlocks,
    target_files: targetFiles,
    has_target_files: hasTargetFiles,
    has_verify_commands: hasVerifyCommands,
    readiness,
  };
}

function normalizeHostEffortLocal(rawEffort) {
  const low = String(rawEffort || "")
    .trim()
    .toLowerCase()
    .replace(/[-_\s]+/g, " ");
  if (low === "xhigh" || low === "extra" || low === "extra high") return "xhigh";
  if (low === "high" || low === "medium" || low === "low") return low;
  return "";
}

function resolveHostFamilyAndEffortLocal(hm) {
  if (!hm || typeof hm !== "object") return { family: "", effort: "" };
  let family = String(hm.family || "").trim().toLowerCase();
  let effort = normalizeHostEffortLocal(hm.effort);
  const raw = String(hm.raw_model || hm.panel_model || "").trim().toLowerCase();
  if (!family && raw) {
    for (const cand of [
      "orchestrator",
      "neon",
      "carbon",
      "helium",
      "hydrogen",
      "argon",
      "flash",
      "pro",
      "sonnet",
      "opus",
      "claude",
      "gpt",
    ]) {
      if (raw.includes(cand)) {
        family = cand;
        break;
      }
    }
  }
  if (!effort && raw) {
    const em = EFFORT_SUFFIX_RE_LOCAL.exec(raw);
    if (em) effort = normalizeHostEffortLocal(em[1]);
  }
  return { family, effort };
}

function isHeavyHostModeLocal(hm) {
  if (!hm || typeof hm !== "object") return false;
  if ("is_heavy_host" in hm) return Boolean(hm.is_heavy_host);
  const { family, effort } = resolveHostFamilyAndEffortLocal(hm);
  if (HEAVY_ALWAYS_FAMILIES_LOCAL.has(family)) return true;
  if (HEAVY_HIGH_EFFORT_FAMILIES_LOCAL.has(family) && HEAVY_EFFORTS_LOCAL.has(effort)) return true;
  return false;
}

function getHostEffortInfoLocal(hm) {
  if (!hm || typeof hm !== "object") {
    return {
      family: "",
      effort: "",
      effort_label: "",
      supported_efforts: [],
      supported_efforts_display: "",
      lower_effort_options: [],
      recommended_lower_effort: "",
      is_high_effort_host: false,
    };
  }
  const { family, effort } = resolveHostFamilyAndEffortLocal(hm);
  let supported = [];
  if (Array.isArray(hm.supported_efforts)) {
    supported = hm.supported_efforts
      .map((e) => normalizeHostEffortLocal(e))
      .filter(Boolean);
  } else {
    const base = Array.isArray(MODEL_EFFORT_PROFILES_LOCAL[family])
      ? [...MODEL_EFFORT_PROFILES_LOCAL[family]]
      : family
        ? ["low", "medium", "high"]
        : [];
    if (effort && family !== "orchestrator" && !base.includes(effort)) {
      base.push(effort);
    }
    supported = [...new Set(base)].sort((a, b) => {
      const ia = EFFORT_ORDER_LOCAL.indexOf(a);
      const ib = EFFORT_ORDER_LOCAL.indexOf(b);
      return (ia === -1 ? 99 : ia) - (ib === -1 ? 99 : ib);
    });
  }

  let lowerOptions = [];
  if (effort && supported.includes(effort)) {
    const curIdx = supported.indexOf(effort);
    lowerOptions = supported.slice(0, curIdx).reverse();
  }

  let recommendedLower = String(hm.recommended_lower_effort || "").trim().toLowerCase();
  if (!recommendedLower && (effort === "high" || effort === "xhigh") && lowerOptions.length) {
    recommendedLower = lowerOptions.includes("medium") ? "medium" : lowerOptions[0];
  }

  const isHighEffort =
    "is_high_effort_host" in hm
      ? Boolean(hm.is_high_effort_host)
      : Boolean(HEAVY_EFFORTS_LOCAL.has(effort) && supported.length > 0 && lowerOptions.length > 0);
  const effortLabel = String(hm.effort_label || EFFORT_LABELS_VI_LOCAL[effort] || "");
  const supportedDisplay = supported
    .map((e) => EFFORT_DISPLAY_EN_LOCAL[e] || e)
    .join(" / ");
  return {
    family,
    effort,
    effort_label: effortLabel,
    supported_efforts: supported,
    supported_efforts_display: supportedDisplay,
    lower_effort_options: lowerOptions,
    recommended_lower_effort: recommendedLower,
    is_high_effort_host: isHighEffort,
  };
}

function isHighEffortHostModeLocal(hm) {
  return getHostEffortInfoLocal(hm).is_high_effort_host;
}

function normalizeAdvisorModel(modelName) {
  const low = String(modelName || "").trim().toLowerCase();
  if (ADVISOR_AUTO_MODEL_ALIASES.has(low)) return "auto";
  if (low === "neon") return "gemini-neon";
  if (low === "helium") return "gemini-helium";
  if (low === "carbon") return "gemini-carbon";
  return low;
}

function advisorModelDisplayName(normModel) {
  return ADVISOR_MODEL_SHORT_LABELS[normModel] || normModel || "Tự động";
}

function describeCbErrorLocal(lastError, remainingSec) {
  const errKey = String(lastError || "").trim().toLowerCase();
  let reasonDesc = ADVISOR_ERROR_REASON_LABELS[errKey];
  if (!reasonDesc) {
    reasonDesc = lastError ? `vừa gặp lỗi (${lastError})` : "đang gặp sự cố upstream";
  }
  if (remainingSec > 0) {
    return `${reasonDesc}, còn ~${Math.round(remainingSec)}s hồi phục`;
  }
  return reasonDesc;
}

function collectAttachmentStatsLocal(attachments, promptText) {
  const atts = Array.isArray(attachments) ? attachments : [];
  const attCount = atts.length;
  let attBytes = 0;
  let attChars = 0;
  for (const item of atts) {
    if (!item || typeof item !== "object") continue;
    const rawBytes = item.bytes ?? item.size_bytes ?? item.size;
    if (rawBytes != null) {
      const n = parseInt(rawBytes, 10);
      if (Number.isFinite(n) && n > 0) attBytes += n;
    }
    const rawChars = item.chars ?? item.char_count;
    if (rawChars != null) {
      const c = parseInt(rawChars, 10);
      if (Number.isFinite(c) && c > 0) attChars += c;
    } else {
      const inlineTxt = item.content ?? item.text;
      if (typeof inlineTxt === "string") attChars += cpLen(inlineTxt);
    }
  }
  const promptStr = String(promptText || "");
  const promptChars = cpLen(promptStr);
  const totalChars = promptChars + attChars;
  return {
    attachment_count: attCount,
    attachment_bytes: attBytes,
    attachment_chars: attChars,
    prompt_chars: promptChars,
    total_chars: totalChars,
    heavy_indicator: HEAVY_PROMPT_INDICATOR_RE.test(promptStr),
    reasoning_indicator: REASONING_PROMPT_INDICATOR_RE.test(promptStr),
  };
}

function evaluateRoutingRiskLocal({
  action = "direct_chat",
  selected_model = "auto",
  thinking_level = "high",
  prompt_text = "",
  attachments = null,
  host_mode = null,
  context_health = null,
  client_health = null,
  degraded_models = null,
  circuit_breakers = null,
  sync_transcript = true,
  panel_turn_count = 0,
  prefs = null,
  web_context_health = null,
  session_telemetry = null,
} = {}) {
  const prefsDict = prefs && typeof prefs === "object" ? prefs : {};
  const validActions = new Set(["direct_chat", "send_agent", "forward_agent", "mcp_ask", "mcp_chat"]);
  let normAction = String(action || "direct_chat").trim().toLowerCase();
  if (!validActions.has(normAction)) normAction = "direct_chat";

  let rawModel = String(selected_model || "").trim();
  if (!rawModel && prefsDict.selected_model) rawModel = String(prefsDict.selected_model).trim();
  const normModel = normalizeAdvisorModel(rawModel || "auto");

  let rawThinking = String(thinking_level || "").trim().toLowerCase();
  if (!rawThinking && prefsDict.thinking_level) {
    rawThinking = String(prefsDict.thinking_level).trim().toLowerCase();
  }
  const normThinking = ["low", "medium", "high"].includes(rawThinking) ? rawThinking : "high";

  let pillPerm = String(prefsDict.pill_permission || "medium").trim().toLowerCase();
  if (!["low", "medium", "high"].includes(pillPerm)) pillPerm = "medium";

  const chClient = client_health && typeof client_health === "object" ? client_health : {};
  const rawDegraded = degraded_models != null ? degraded_models : chClient.degraded_models;
  const rawCbs = circuit_breakers != null ? circuit_breakers : chClient.circuit_breakers;

  const cbByModel = {};
  if (rawCbs && typeof rawCbs === "object") {
    for (const [k, v] of Object.entries(rawCbs)) {
      const mk = normalizeAdvisorModel(k);
      if (mk && v && typeof v === "object") cbByModel[mk] = { ...v };
    }
  }

  const degradedSet = new Set();
  if (Array.isArray(rawDegraded)) {
    for (const m of rawDegraded) {
      const nm = normalizeAdvisorModel(m);
      if (nm && nm !== "auto") degradedSet.add(nm);
    }
  }
  for (const [mk, entry] of Object.entries(cbByModel)) {
    const st = String(entry.state || "").trim().toLowerCase();
    if (mk !== "auto" && (st === "open" || st === "half_open")) degradedSet.add(mk);
  }

  const risks = [];
  const summaryParts = [];

  // 1. model_degraded
  const modelCb = cbByModel[normModel] || {};
  const modelCbState = String(modelCb.state || "closed").trim().toLowerCase();
  const isLockedModel = normModel === "gemini-carbon";
  const isModelDegraded =
    isLockedModel ||
    (normModel !== "auto" && degradedSet.has(normModel)) ||
    (normModel !== "auto" && (modelCbState === "open" || modelCbState === "half_open"));
  if (isModelDegraded) {
    const mLabel = advisorModelDisplayName(normModel);
    const lastErr = String(modelCb.last_error || "");
    const remRaw = Number(modelCb.remaining_sec || 0);
    const remSec = Number.isFinite(remRaw) ? Math.max(0, remRaw) : 0;
    let title = "";
    let reason = "";
    if (isLockedModel) {
      title = "Model Carbon đang bị khóa";
      reason = "gemini-carbon hiện bị khóa trên cầu nối Gemini Web; nên chuyển sang Tự động hoặc Helium.";
      summaryParts.push("Carbon bị khóa");
    } else {
      title = `Model ${mLabel} đang gặp sự cố upstream`;
      reason = `${normModel} ${describeCbErrorLocal(lastErr, remSec)}.`;
      summaryParts.push(`${mLabel} lỗi upstream`);
    }
    risks.push({
      code: "model_degraded",
      severity: "high",
      title,
      reason,
      meta: { model: normModel, cb_state: modelCbState, last_error: lastErr, remaining_sec: Math.round(remSec * 10) / 10, locked: isLockedModel },
    });
  }

  // 2. host_model_degraded & 3. host_panel_mismatch
  const hm = host_mode && typeof host_mode === "object" ? host_mode : null;
  const hostPanelModel = hm ? normalizeAdvisorModel(hm.panel_model) : "auto";
  const hostMapped = hm ? Boolean(hm.mapped) : false;
  const hostRawModel = hm ? String(hm.raw_model || "") : "";
  const hostLabel = hm ? String(hm.label || advisorModelDisplayName(hostPanelModel)) : "";
  const mirrorMode = Boolean(
    (hm && (hm.mirror_mode || hm.mirrorMode)) || prefsDict.mirror_mode || prefsDict.mirrorMode
  );
  const hostCb = cbByModel[hostPanelModel] || {};
  const hostCbState = String(hostCb.state || "closed").trim().toLowerCase();
  const isHostDegraded = Boolean(
    hm &&
      (Boolean(hm.upstream_degraded) ||
        (hostPanelModel !== "auto" &&
          (degradedSet.has(hostPanelModel) || hostCbState === "open" || hostCbState === "half_open")))
  );
  const hostDegradedSev = normAction === "send_agent" || mirrorMode ? "high" : "medium";
  if (isHostDegraded && hm) {
    const hLastErr = String(hostCb.last_error || "");
    const hRemRaw = Number(hostCb.remaining_sec || 0);
    const hRem = Number.isFinite(hRemRaw) ? Math.max(0, hRemRaw) : 0;
    const detail = describeCbErrorLocal(hLastErr, hRem);
    risks.push({
      code: "host_model_degraded",
      severity: hostDegradedSev,
      title: `Model Host (${hostLabel}) đang gặp sự cố upstream`,
      reason: `Antigravity Host đang dùng ${hostRawModel || hostLabel} (ánh xạ ${hostPanelModel}) nhưng ${hostPanelModel} ${detail}.`,
      meta: { host_raw_model: hostRawModel, host_label: hostLabel, panel_model: hostPanelModel, last_error: hLastErr, remaining_sec: Math.round(hRem * 10) / 10, mirror_mode: mirrorMode },
    });
    summaryParts.push(`Host ${hostLabel} lỗi`);
  }

  if (hm && hostMapped && normModel !== "auto" && hostPanelModel !== normModel) {
    const pairedDegraded = isModelDegraded || isHostDegraded;
    const mismatchSev = pairedDegraded || Boolean(prefsDict.warn_host_panel_mismatch) ? "medium" : "info";
    risks.push({
      code: "host_panel_mismatch",
      severity: mismatchSev,
      title: "Model Panel khác với model Host Antigravity",
      reason: `Panel đang chọn ${advisorModelDisplayName(normModel)} (${normModel}), trong khi Host Antigravity đang chạy ${hostLabel} (${hostPanelModel}).`,
      meta: { selected_model: normModel, host_panel_model: hostPanelModel, host_label: hostLabel },
    });
    if (mismatchSev === "medium") summaryParts.push("Lệch model Host/Panel");
  }

  // 4. context_near_limit
  const chCtx = context_health && typeof context_health === "object" ? context_health : null;
  const hasValidCtx = Boolean(sync_transcript && chCtx);
  let ctxLevel = "ok";
  let ctxCpToken = "none";
  let hasContextRisk = false;
  let ctxUsagePct = 0;
  if (hasValidCtx && chCtx) {
    const rawLevel = String(chCtx.level || "ok").trim().toLowerCase();
    ctxLevel = ["ok", "warn", "critical"].includes(rawLevel) ? rawLevel : "ok";
    let cpInt = 0;
    if (chCtx.checkpoint_count != null) {
      const parsedCp = parseInt(chCtx.checkpoint_count, 10);
      if (Number.isFinite(parsedCp)) {
        cpInt = parsedCp;
        ctxCpToken = `cp${parsedCp}`;
      }
    }
    const parsedUsage = Number(chCtx.usage_pct || 0);
    ctxUsagePct = Number.isFinite(parsedUsage) ? parsedUsage : 0;
    const estTokens = parseInt(chCtx.estimated_tokens || 0, 10) || 0;
    const ceilTokens = parseInt(chCtx.ceiling_tokens || 0, 10) || 0;
    const activeSteps = parseInt(chCtx.active_steps || 0, 10) || 0;
    const thrPct = parseInt(chCtx.threshold_pct ?? prefsDict.compact_threshold_pct ?? 75, 10) || 75;
    const nearLimit = Boolean(chCtx.near_limit);

    const ctxHigh = ctxLevel === "critical" || nearLimit;
    const ctxMed = activeSteps >= 80 || ctxUsagePct >= Math.max(60, thrPct - 10);
    if (ctxHigh || ctxMed) {
      hasContextRisk = true;
      const ctxSev = ctxHigh ? "high" : "medium";
      if (ctxLevel === "ok") ctxLevel = "warn";
      const pctLabel = Math.round(ctxUsagePct * 10) / 10;
      risks.push({
        code: "context_near_limit",
        severity: ctxSev,
        title: ctxHigh
          ? `Ngữ cảnh Antigravity sắp đầy (${pctLabel}%)`
          : `Ngữ cảnh Antigravity đang tăng cao (${pctLabel}%)`,
        reason: `Phiên AGY đã dùng ${pctLabel}% ngữ cảnh (${estTokens.toLocaleString("en-US")}/${ceilTokens.toLocaleString("en-US")} tokens, ${activeSteps} bước active, ${cpInt} checkpoint).`,
        meta: { usage_pct: ctxUsagePct, estimated_tokens: estTokens, ceiling_tokens: ceilTokens, active_steps: activeSteps, checkpoint_count: cpInt, threshold_pct: thrPct, level: ctxLevel, near_limit: nearLimit },
      });
      summaryParts.push(`Ngữ cảnh AGY ${pctLabel}%`);
    }
  }

  // 5. heavy_payload
  const payloadStats = collectAttachmentStatsLocal(attachments, prompt_text);
  const isHeavyPayload = Boolean(
    payloadStats.attachment_count >= 3 ||
      payloadStats.total_chars >= 12000 ||
      payloadStats.attachment_bytes >= 24000 ||
      (payloadStats.prompt_chars >= 4000 && payloadStats.heavy_indicator)
  );
  if (isHeavyPayload) {
    const reasonsHp = [];
    if (payloadStats.attachment_count >= 3) reasonsHp.push(`${payloadStats.attachment_count} tệp đính kèm`);
    if (payloadStats.total_chars >= 12000) reasonsHp.push(`${payloadStats.total_chars.toLocaleString("en-US")} ký tự`);
    if (payloadStats.attachment_bytes >= 24000) reasonsHp.push(`${payloadStats.attachment_bytes.toLocaleString("en-US")} bytes đính kèm`);
    if (payloadStats.prompt_chars >= 4000 && payloadStats.heavy_indicator) reasonsHp.push("yêu cầu phân tích/quét nhiều file");
    risks.push({
      code: "heavy_payload",
      severity: "medium",
      title: "Tải trọng prompt / đính kèm lớn",
      reason: `Ngữ cảnh gửi đi khá nặng (${reasonsHp.join(", ")}), dễ kéo dài thời gian suy luận hoặc tăng nguy cơ đứt stream.`,
      meta: payloadStats,
    });
    summaryParts.push("Payload nặng");
  }

  // 6. panel_thread_long
  const turnCount = Math.max(0, parseInt(panel_turn_count || 0, 10) || 0);
  const wch = web_context_health && typeof web_context_health === "object" ? web_context_health : null;
  const wchNearLimit = Boolean(wch && wch.near_limit);
  let wchEpoch = 1;
  let wchUsagePct = 0;
  let effTurnCount = turnCount;
  if (wch) {
    const parsedEpoch = parseInt(wch.epoch || 1, 10);
    wchEpoch = Number.isFinite(parsedEpoch) ? Math.max(1, parsedEpoch) : 1;
    const parsedWUsage = Number(wch.usage_pct || 0);
    wchUsagePct = Number.isFinite(parsedWUsage) ? parsedWUsage : 0;
    if (wchEpoch > 1 && "turn_count_in_epoch" in wch && !wchNearLimit) {
      const parsedTE = parseInt(wch.turn_count_in_epoch || 0, 10);
      effTurnCount = Number.isFinite(parsedTE) ? Math.max(0, parsedTE) : turnCount;
    }
  }
  let isPanelThreadLong = normAction === "direct_chat" && effTurnCount >= 10;
  const isWebNearLimit = normAction === "direct_chat" && !isPanelThreadLong && wchNearLimit;
  if (isPanelThreadLong) {
    risks.push({
      code: "panel_thread_long",
      severity: "medium",
      title: `Luồng chat Web hiện tại đã dài (${effTurnCount} lượt)`,
      reason: `Đoạn chat Gemini Web hiện có ${effTurnCount} tin nhắn/lượt; luồng dài làm tăng độ trễ upstream và nguy cơ lệch ngữ cảnh.`,
      meta: { panel_turn_count: effTurnCount },
    });
    summaryParts.push(`Luồng Web dài (${effTurnCount})`);
  } else if (isWebNearLimit) {
    const pctWLabel = Math.round(wchUsagePct * 10) / 10;
    risks.push({
      code: "panel_thread_long",
      severity: "medium",
      title: `Ngữ cảnh phiên Gemini Web sắp đầy (${pctWLabel}%)`,
      reason: `Phiên Gemini Web (Epoch ${wchEpoch}) đã dùng ${pctWLabel}% ngữ cảnh; hệ thống sẽ tự tách nháp & cuộn epoch sạch ở lượt kế tiếp.`,
      meta: { panel_turn_count: turnCount, web_usage_pct: wchUsagePct, epoch: wchEpoch },
    });
    summaryParts.push(`Ngữ cảnh Web ${pctWLabel}%`);
    isPanelThreadLong = true;
  }

  // 7. client_connection_risk
  const needsRecycle = Boolean(chClient.needs_recycle);
  const cookieRotationRisk = Boolean(chClient.cookie_rotation_risk);
  const hasClientConnRisk = needsRecycle || cookieRotationRisk;
  if (hasClientConnRisk) {
    const connDetails = [];
    if (needsRecycle) connDetails.push("kết nối HTTP/2 đã chạy lâu hoặc idle quá ngưỡng");
    if (cookieRotationRisk) connDetails.push("cookie phiên có thể sắp cần làm mới");
    risks.push({
      code: "client_connection_risk",
      severity: "medium",
      title: "Kết nối Gemini Web cần làm mới",
      reason: `Phát hiện ${connDetails.join(" và ")}; hệ thống sẽ tự làm mới sạch kết nối trước/cùng lượt chạy hoặc bạn có thể định tuyến lại.`,
      meta: { needs_recycle: needsRecycle, cookie_rotation_risk: cookieRotationRisk, client_age_sec: chClient.client_age_sec, client_idle_sec: chClient.client_idle_sec, cookie_age_sec: chClient.cookie_age_sec },
    });
    summaryParts.push("Kết nối cần làm mới");
  }

  // 8. long_running_stream_risk
  const highThinkingRiskFactors = [];
  const neonHighContext = Boolean(
    normModel === "gemini-neon" && hasValidCtx && ctxUsagePct >= 45.0
  );
  const neonCtxPctStr = `${Math.round(ctxUsagePct * 10) / 10}`;
  const neonCtxLabel = `ngữ cảnh AGY ${neonCtxPctStr}% (>=45%, Neon dễ nghẽn stream)`;
  if (normThinking === "high") {
    if (neonHighContext) highThinkingRiskFactors.push(neonCtxLabel);
    if (normModel === "gemini-neon" && isModelDegraded) {
      highThinkingRiskFactors.push("model Neon đang nghẽn upstream");
    }
    if (normModel === "gemini-neon" && !isHeavyPayload && payloadStats.prompt_chars >= 2000) {
      highThinkingRiskFactors.push(
        `prompt dài (${payloadStats.prompt_chars.toLocaleString("en-US")} ký tự trên Neon)`
      );
    }
    if (isHeavyPayload) highThinkingRiskFactors.push("payload nặng");
    if (isPanelThreadLong) {
      highThinkingRiskFactors.push(
        isWebNearLimit ? `ngữ cảnh Web ${Math.round(wchUsagePct * 10) / 10}%` : `luồng Web ${effTurnCount} lượt`
      );
    }
    if (cookieRotationRisk || (normModel === "gemini-neon" && hasClientConnRisk)) {
      highThinkingRiskFactors.push("kết nối cần recycle");
    }
  }
  const heavyReasoningPrompt = Boolean(
    isHeavyPayload ||
      (payloadStats.prompt_chars >= 1200 && payloadStats.reasoning_indicator) ||
      payloadStats.prompt_chars >= 6000
  );
  const lowPermHeavyAgent = normAction === "send_agent" && pillPerm === "low" && heavyReasoningPrompt;
  const hasLongStreamRisk = highThinkingRiskFactors.length > 0 || lowPermHeavyAgent || neonHighContext;
  let longStreamSev = "medium";
  if (hasLongStreamRisk) {
    if (
      highThinkingRiskFactors.length >= 2 ||
      (normModel === "gemini-neon" &&
        neonHighContext &&
        (normThinking === "high" || isHeavyPayload || isModelDegraded)) ||
      (normThinking === "high" &&
        normModel === "gemini-neon" &&
        (isModelDegraded || isHeavyPayload || isPanelThreadLong || hasClientConnRisk))
    ) {
      longStreamSev = "high";
    }
    const lrReasons = [];
    if (highThinkingRiskFactors.length) {
      lrReasons.push("Thinking Cao kết hợp với " + highThinkingRiskFactors.join(", "));
    } else if (neonHighContext) {
      lrReasons.push(
        `Model Neon kết hợp với ngữ cảnh AGY ${neonCtxPctStr}% (>=45%, dễ nghẽn/timeout stream)`
      );
    }
    if (lowPermHeavyAgent) {
      lrReasons.push(
        'giao Agent khi quyền Pill đang ở mức Thấp với tác vụ suy luận nặng (nên đưa phần suy luận sang Panel Gemini Web / model="panel")'
      );
    }
    risks.push({
      code: "long_running_stream_risk",
      severity: longStreamSev,
      title: "Nguy cơ đứt stream hoặc suy luận kéo dài",
      reason: lrReasons.join("; ") + ".",
      meta: {
        thinking_level: normThinking,
        factors: highThinkingRiskFactors,
        low_perm_heavy_agent: lowPermHeavyAgent,
        neon_high_context: neonHighContext,
      },
    });
    summaryParts.push("Nguy cơ đứt stream dài");
  }

  let hasOutlineNotPatchReady = false;
  if (normAction === "forward_agent") {
    const patchInfo = analyzeReplyPatchReadinessLocal(prompt_text);
    if (patchInfo.readiness === "outline_only") {
      hasOutlineNotPatchReady = true;
      risks.push({
        code: "outline_not_patch_ready",
        severity: "medium",
        title: "Phản hồi Web mới là dàn ý, chưa có patch/diff áp trực tiếp",
        reason:
          "Giao dàn ý thẳng cho Agent sẽ khiến Antigravity phải tự đọc nhiều file và tự sinh code (đốt quota mạnh). Nên yêu cầu Gemini Web xuất Unified Diff / code hoàn chỉnh trước.",
        meta: patchInfo,
      });
      summaryParts.push("Chưa có Patch/Diff");
    }
  }

  const hostEffortInfo = getHostEffortInfoLocal(hm);
  let hasHeavyHostBurn = false;
  let hasHighHostThinkingBurn = false;
  if (
    (normAction === "send_agent" || normAction === "forward_agent") &&
    hm &&
    isHeavyHostModeLocal(hm) &&
    !isHostDegraded &&
    prefsDict.warn_heavy_host_burn !== false
  ) {
    hasHeavyHostBurn = true;
    let effortHint = "";
    if (hostEffortInfo.is_high_effort_host) {
      const supStr = hostEffortInfo.supported_efforts_display;
      const supNote = supStr ? ` (${supStr})` : "";
      effortHint = ` Đồng thời hạ Thinking effort của ${hostLabel}${supNote} xuống Medium hoặc Low.`;
    }
    risks.push({
      code: "heavy_host_quota_burn",
      severity: "medium",
      title: `Host Antigravity đang chạy model nặng (${hostLabel})`,
      reason:
        "Giao Agent lúc này sẽ đốt mạnh quota Antigravity (Google AI Pro). Khuyên hạ model Antigravity ở góc dưới trái sang Gemini Helium Medium hoặc Hydrogen Medium để làm Hands (giữ nguyên sức mạnh suy luận trên Gemini Web)." +
        effortHint,
      meta: {
        host_raw_model: hostRawModel,
        host_label: hostLabel,
        panel_model: hostPanelModel,
        host_effort: hostEffortInfo.effort,
        supported_efforts: hostEffortInfo.supported_efforts,
        recommended_lower_effort: hostEffortInfo.recommended_lower_effort,
        is_high_effort_host: hostEffortInfo.is_high_effort_host,
      },
    });
    summaryParts.push(`Host nặng (${hostLabel})`);
  } else if (
    (normAction === "send_agent" || normAction === "forward_agent") &&
    hm &&
    hostEffortInfo.is_high_effort_host &&
    !isHostDegraded &&
    prefsDict.warn_heavy_host_burn !== false
  ) {
    hasHighHostThinkingBurn = true;
    const effLbl = hostEffortInfo.effort_label || "Cao";
    const supStr = hostEffortInfo.supported_efforts_display;
    const supNote = supStr ? ` (hỗ trợ ${supStr})` : "";
    const recEn = EFFORT_DISPLAY_EN_LOCAL[hostEffortInfo.recommended_lower_effort || "medium"] || "Medium";
    risks.push({
      code: "high_host_thinking_burn",
      severity: "medium",
      title: `Thinking effort của Antigravity đang cao (${hostLabel} · ${effLbl})`,
      reason:
        `${hostLabel}${supNote} đang chạy Thinking effort mức ${effLbl}, dễ đốt nhiều token suy luận khi làm Hands. ` +
        `Khuyên hạ Thinking effort ở góc dưới trái Antigravity xuống ${recEn} hoặc Low (giữ nguyên sức mạnh suy luận trên Gemini Web).`,
      meta: {
        host_raw_model: hostRawModel,
        host_label: hostLabel,
        host_effort: hostEffortInfo.effort,
        effort_label: effLbl,
        supported_efforts: hostEffortInfo.supported_efforts,
        recommended_lower_effort: hostEffortInfo.recommended_lower_effort,
      },
    });
    summaryParts.push(`Thinking AGY ${effLbl}`);
  }

  let hasWebDelegationGap = false;
  if (
    normAction === "send_agent" &&
    pillPerm === "high" &&
    session_telemetry &&
    typeof session_telemetry === "object" &&
    Boolean(session_telemetry.diagnostics?.web_delegation_gap)
  ) {
    hasWebDelegationGap = true;
    risks.push({
      code: "web_delegation_gap",
      severity: "medium",
      title: "Vòng gần nhất chưa ủy quyền cho Gemini Web (web_mcp_calls=0)",
      reason:
        "Pill đang ở cấp Cao (Web chủ trì) nhưng các bước gần đây của Agent không gọi gemini_web_ask/chat — nên chạy suy luận trên Panel Gemini Web trước.",
      meta: {
        planner_steps: session_telemetry.transcript_metrics?.planner_steps || 0,
        recent_window_web_mcp_calls:
          session_telemetry.transcript_metrics?.recent_window_web_mcp_calls || 0,
      },
    });
    summaryParts.push("web_mcp_calls=0");
  }

  const hasBlockingRisk = risks.some((r) => r.severity === "high" || r.severity === "medium");
  const bypassGate = Boolean(prefsDict.skipAdvisorGate || prefsDict.skip_advisor_gate);
  const shouldConfirm = Boolean(hasBlockingRisk && !bypassGate);

  let overallLevel = "ok";
  if (hasBlockingRisk) {
    if (
      ctxLevel === "critical" ||
      isModelDegraded ||
      (isHostDegraded && hostDegradedSev === "high") ||
      (hasLongStreamRisk && longStreamSev === "high")
    ) {
      overallLevel = "critical";
    } else {
      overallLevel = "warn";
    }
  }

  const options = [];
  let recommendedOptionId = "";
  if (shouldConfirm) {
    const canSwitchModel =
      normModel !== "auto" && (isModelDegraded || normModel === "gemini-neon" || isLockedModel);
    if (canSwitchModel) {
      options.push({
        id: "switch_model_and_run",
        label: "Chuyển sang Tự động & chạy ngay",
        description: "Đổi model sang Tự động (ổn định) rồi thực thi ngay yêu cầu.",
        kind: "secondary",
        target_model: "auto",
        target_thinking: "",
      });
    }
    const canLowerThinking =
      normAction === "direct_chat" &&
      (normThinking === "high" || normThinking === "medium") &&
      (hasLongStreamRisk || isHeavyPayload || isPanelThreadLong || hasClientConnRisk);
    if (canLowerThinking) {
      const nextThinking = normThinking === "high" ? "medium" : "low";
      const nextThinkingLbl = nextThinking === "medium" ? "Trung bình" : "Thấp";
      options.push({
        id: "lower_thinking_and_run",
        label: `Hạ Thinking xuống ${nextThinkingLbl} & chạy ngay`,
        description: `Giữ nguyên model hiện tại, hạ mức Thinking effort xuống ${nextThinkingLbl} để giảm thời gian suy luận và tránh đứt luồng.`,
        kind: "secondary",
        target_model: "",
        target_thinking: nextThinking,
      });
    }
    if (hasContextRisk && hasValidCtx) {
      options.push({
        id: "handover_new_session_and_run",
        label: "Sang phiên mới gọn & chạy tiếp",
        description: "Bàn giao ngữ cảnh gọn sang phiên 0% bloat rồi chạy tiếp.",
        kind: "secondary",
      });
    }
    if (normAction === "direct_chat" && (isPanelThreadLong || (isHeavyPayload && turnCount >= 5))) {
      options.push({
        id: "new_panel_thread_and_run",
        label: "Mở đoạn chat Web mới & chạy",
        description: "Lưu đoạn hiện tại vào Lịch sử và bắt đầu luồng Web sạch.",
        kind: "secondary",
      });
    }
    if (
      normAction === "forward_agent" &&
      (hasOutlineNotPatchReady || hasHeavyHostBurn || hasHighHostThinkingBurn)
    ) {
      options.push({
        id: "request_web_patch_first",
        label: "Yêu cầu Gemini Web xuất Patch/Diff trước",
        description:
          "Dùng quota Gemini Web chuyển nội dung này thành Unified Diff / code áp trực tiếp + lệnh kiểm chứng (0 tốn token Antigravity).",
        kind: "secondary",
      });
    }
    if (
      normAction === "send_agent" &&
      (isHostDegraded ||
        hasContextRisk ||
        hasLongStreamRisk ||
        isHeavyPayload ||
        hasHeavyHostBurn ||
        hasHighHostThinkingBurn ||
        hasWebDelegationGap)
    ) {
      options.push({
        id: "route_to_gemini_web_panel",
        label: "Chạy suy luận trên Panel Gemini Web",
        description: "Đưa yêu cầu vào Panel Gemini Web (0 tốn token Antigravity).",
        kind: "secondary",
      });
    }
    if (
      normAction === "direct_chat" &&
      (isModelDegraded || isHeavyPayload || isPanelThreadLong || hasClientConnRisk || hasLongStreamRisk) &&
      !(isHostDegraded && hostDegradedSev === "high") &&
      ctxLevel !== "critical"
    ) {
      options.push({
        id: "route_to_agent",
        label: "Chuyển sang Giao Agent thực thi",
        description: "Giao Antigravity Agent xử lý và sửa file/chạy lệnh.",
        kind: "secondary",
      });
    }
    options.push({
      id: "keep_and_run",
      label: "Giữ nguyên & chạy tiếp",
      description: "Tiếp tục với cấu hình hiện tại (tự làm mới kết nối nếu cần).",
      kind: "ghost",
    });

    const optIds = new Set(options.map((o) => o.id));
    if (isModelDegraded && optIds.has("switch_model_and_run")) {
      recommendedOptionId = "switch_model_and_run";
    } else if (hasContextRisk && optIds.has("handover_new_session_and_run")) {
      recommendedOptionId = "handover_new_session_and_run";
    } else if (normAction === "forward_agent" && optIds.has("request_web_patch_first")) {
      recommendedOptionId = "request_web_patch_first";
    } else if (normAction === "send_agent" && optIds.has("route_to_gemini_web_panel")) {
      recommendedOptionId = "route_to_gemini_web_panel";
    } else if (isPanelThreadLong && optIds.has("new_panel_thread_and_run")) {
      recommendedOptionId = "new_panel_thread_and_run";
    } else if (optIds.has("switch_model_and_run")) {
      recommendedOptionId = "switch_model_and_run";
    } else if (optIds.has("lower_thinking_and_run")) {
      recommendedOptionId = "lower_thinking_and_run";
    } else {
      const nonGhost = options.filter((o) => o.kind !== "ghost").map((o) => o.id);
      recommendedOptionId = nonGhost[0] || "keep_and_run";
    }
    for (const opt of options) {
      if (opt.id === recommendedOptionId && opt.kind !== "ghost") opt.kind = "primary";
    }
  }

  const sevRank = { high: 0, medium: 1, info: 2 };
  let primaryReason = "Hệ thống khỏe mạnh — không phát hiện rủi ro trước suy luận.";
  if (risks.length) {
    const sorted = [...risks].sort((a, b) => (sevRank[a.severity] ?? 9) - (sevRank[b.severity] ?? 9));
    primaryReason = String(sorted[0].reason || sorted[0].title || "");
  }

  let activeCodes = [...new Set(risks.filter((r) => r.severity === "high" || r.severity === "medium").map((r) => r.code))].sort();
  if (!activeCodes.length && risks.length) {
    activeCodes = [...new Set(risks.map((r) => r.code))].sort();
  }
  const codesToken = activeCodes.length ? activeCodes.join(",") : "none";
  const snoozeKey = `${normAction}|${normModel}|${ctxCpToken}|${ctxLevel}|${codesToken}`;

  let pillRiskSummary = "";
  if (hasBlockingRisk && summaryParts.length) {
    const dedupParts = [];
    for (const sp of summaryParts) {
      if (!dedupParts.includes(sp)) dedupParts.push(sp);
    }
    pillRiskSummary = dedupParts.join("; ");
    if (cpLen(pillRiskSummary) > 140) {
      pillRiskSummary = cpSlice(pillRiskSummary, 0, 139).trimEnd() + "…";
    }
  }

  return {
    should_confirm: shouldConfirm,
    overall_level: overallLevel,
    action: normAction,
    primary_reason: primaryReason,
    risks,
    recommended_option_id: recommendedOptionId,
    options,
    snooze_key: snoozeKey,
    pill_risk_summary: pillRiskSummary,
  };
}

function updateBusyIndicator() {
  const elapsed = state.busyStartedAt
    ? Math.max(0, Math.floor((Date.now() - state.busyStartedAt) / 1000))
    : 0;
  const txtEl = el("busyStatusText");
  if (txtEl) {
    const baseStage = state.busyStage || "Đang đọc ngữ cảnh & suy luận trên Gemini Web...";
    txtEl.textContent = elapsed > 0 ? `${baseStage} (${elapsed}s)` : baseStage;
  }
  const thinkLbl = el("liveThoughtLabel");
  if (thinkLbl) {
    const hasStreamText = Boolean(String(state.livePartialText || "").trim());
    const sec = hasStreamText && state.liveThinkingSec > 0 ? state.liveThinkingSec : Math.max(state.liveThinkingSec || 0, elapsed);
    thinkLbl.textContent = hasStreamText
      ? (sec > 0 ? `Thought · ${sec}s` : "Thought · Gemini Web")
      : (sec > 0 ? `Thinking ${sec}s` : "Thinking...");
  }
}

function resetLiveTurnState() {
  state.livePhase = "";
  state.livePartialText = "";
  state.livePartialThoughts = "";
  state.liveThinkingSec = 0;
  state.liveInspectedItems = [];
  state.liveSyncedTurns = 0;
  state.liveThoughtOpen = false;
}

function isChatNearBottom() {
  const list = el("chatList");
  if (!list) return true;
  return list.scrollHeight - list.scrollTop - list.clientHeight < 90;
}

function scrollChatIfNearBottom(wasNearBottom) {
  if (wasNearBottom) scrollChatToBottom();
}

function startBusyTimer() {
  stopBusyTimer();
  state.busyTimer = setInterval(() => {
    if (!state.busyChat) {
      stopBusyTimer();
      return;
    }
    updateBusyIndicator();
  }, 1000);
}

function stopBusyTimer() {
  if (state.busyTimer) {
    clearInterval(state.busyTimer);
    state.busyTimer = null;
  }
}

function execCommandCopyFallback(str) {
  try {
    const ta = document.createElement("textarea");
    ta.value = str;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.top = "-9999px";
    ta.style.left = "-9999px";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.focus?.();
    ta.select?.();
    ta.setSelectionRange?.(0, str.length);
    const ok = Boolean(document.execCommand?.("copy"));
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

async function copyTextSafe(text, triggerBtn = null, successMsg = "Đã sao chép vào clipboard") {
  const val = String(text ?? "");
  let copied = false;

  // Tier 1: Browser Clipboard API (may be blocked by iframe Permissions-Policy)
  try {
    if (typeof navigator !== "undefined" && navigator?.clipboard?.writeText) {
      await navigator.clipboard.writeText(val);
      copied = true;
    }
  } catch {}

  // Tier 2 + Tier 3: DOM execCommand fallback + native OS clipboard via MCP Server
  if (!copied) {
    const domOk = execCommandCopyFallback(val);
    try {
      const res = await callTool("app_copy_clipboard", { text: val }, 10000);
      const p = parseStructured(res);
      copied = Boolean(p?.ok) || domOk;
    } catch {
      copied = domOk;
    }
  }

  if (copied) {
    showToast(successMsg);
    if (triggerBtn) {
      const origHtml = triggerBtn.innerHTML;
      triggerBtn.innerHTML = `${ICON_CHECK}<span>Đã chép</span>`;
      setTimeout(() => {
        try {
          triggerBtn.innerHTML = origHtml;
        } catch {}
      }, 1600);
    }
  } else {
    showToast("Không thể sao chép tự động — hãy Refresh MCP gemini-web", true);
  }
  return copied;
}

async function openExternalUrl(url) {
  const target = String(url || "").trim();
  if (!target || !/^https?:\/\//i.test(target)) return false;
  if (app.getHostCapabilities?.()?.openLinks) {
    try {
      const res = await app.openLink({ url: target });
      if (!res?.isError) {
        return true;
      }
    } catch {}
  }
  await copyTextSafe(target, null, "Đã sao chép link đăng nhập Gemini Web");
  return false;
}

function buildErrorChatEntry(errText, payload = null) {
  const normText = normalizeUiErrorText(
    errText || payload?.error || "Không nhận được phản hồi từ Gemini Web."
  );
  const meta = classifyErrorMetaLocal(normText, payload);
  const entry = {
    role: "assistant",
    error: true,
    text: normText,
    error_code: meta.error_code,
    error_title: meta.error_title,
    error_reason: meta.error_reason,
    error_hint: meta.error_hint,
    auth_required: Boolean(meta.auth_required),
    login_url: meta.login_url || "",
    retryable: Boolean(meta.retryable),
  };
  if (payload?.checkpoint_id) {
    entry.checkpoint_id = payload.checkpoint_id;
    entry.partial_output = payload.partial_output || "";
    entry.cursor_offset = Number(payload.cursor_offset || 0);
    entry.can_resume = Boolean(payload.can_resume);
    entry.recommended_fallback = payload.recommended_fallback || "auto";
  }
  if (meta.auth_required) {
    state.status = "error";
    state.error = meta.error_reason || normText;
    state.errorMeta = meta;
    renderTopBar();
    renderBanners();
  }
  return entry;
}

async function cancelActiveChat() {
  const jid = state.activeJobId;
  state.activeJobId = "";
  if (jid) {
    try {
      await callTool("app_cancel_direct_chat", { job_id: jid }, 15000);
    } catch {}
    showToast("Đã dừng yêu cầu");
  }
}

function applyDirectChatPayload(payload) {
  if (payload.ok !== false && !payload.error) {
    state.error = "";
    state.errorMeta = null;
    state.status = "connected";
  }
  if (Array.isArray(payload.recent_conversations)) {
    state.hasTranscriptFeature = true;
    state.recentConversations = payload.recent_conversations;
  }
  if (payload.active_conversation?.id) {
    state.activeConversation = payload.active_conversation;
    state.pinStatus = "pinned";
  }
  const msgEntry = {
    role: "assistant",
    text: payload.reply || "",
    thoughts: payload.thoughts || null,
    thinking_sec: Number(payload.thinking_sec || 0),
    citations: Array.isArray(payload.citations) ? payload.citations : [],
    inspected_items: Array.isArray(payload.inspected_items) ? payload.inspected_items : [],
    attachments: Array.isArray(payload.attachments) ? payload.attachments : [],
    model: payload.model || state.prefs.selected_model,
    thinking: payload.thinking_level || state.prefs.thinking_level,
    elapsed: payload.elapsed_sec,
    synced_turns: payload.synced_turns || 0,
    conv_short_id: payload.active_conversation?.short_id || "",
    images: Array.isArray(payload.images) ? payload.images : [],
  };
  if (payload.fallback_from) {
    msgEntry.fallback_from = payload.fallback_from;
    showToast(
      `Model ${modelMeta(payload.fallback_from).short} đang gặp sự cố/từ chối trên Google Web, đã tự chuyển sang Tự động`
    );
  }
  if (typeof payload.active_thread_id === "string") {
    state.activeThreadId = payload.active_thread_id;
  }
  if (typeof payload.is_new_empty === "boolean") {
    state.isNewEmptyThread = payload.is_new_empty;
  }
  if (Array.isArray(payload.chat_threads)) {
    state.chatThreads = payload.chat_threads;
  }
  if (payload.context_health && typeof payload.context_health === "object") {
    state.contextHealth = payload.context_health;
  } else if (payload.active_conversation === null) {
    state.contextHealth = null;
  }
  if (payload.web_context_health && typeof payload.web_context_health === "object") {
    state.webContextHealth = payload.web_context_health;
  }
  if (payload.client_health && typeof payload.client_health === "object") {
    state.clientHealth = payload.client_health;
  }
  if ("session_telemetry" in payload) {
    state.sessionTelemetry = payload.session_telemetry || null;
  }
  if ("shared_memory_sync" in payload) {
    state.sharedMemorySync = payload.shared_memory_sync || null;
  }
  if ("host_runtime" in payload) {
    state.hostRuntime = payload.host_runtime || null;
  }
  if (payload.routing_advisory && typeof payload.routing_advisory === "object") {
    state.routingAdvisory = payload.routing_advisory;
  }
  if (Array.isArray(payload.chat_history)) {
    state.messages = payload.chat_history;
  } else {
    state.messages.push(msgEntry);
  }
  if ("shared_memory_sync" in payload && state.prefs.attach_pill && state.hostCaps?.updateModelContext) {
    syncComposerPill(true);
  }
}

async function savePrefs(partial, updatePillIfActive = true) {
  const reqSeq = ++state.savePrefsSeq;
  const prevPrefs = {
    ...state.prefs,
    command_overrides: { ...(state.prefs.command_overrides || {}) },
  };
  const prevMatrix = state.delegationMatrix;
  const rawNext = { ...state.prefs, ...partial };
  const next = {
    ...rawNext,
    pill_permission: normalizePillPermission(rawNext.pill_permission),
    command_overrides: sanitizeCommandOverrides(rawNext.command_overrides),
  };
  state.prefs = next;
  render();
  try {
    const res = await callTool(
      "app_save_prefs",
      {
        selected_model: next.selected_model,
        thinking_level: next.thinking_level,
        attach_pill: Boolean(next.attach_pill),
        pill_permission: next.pill_permission,
        command_overrides: next.command_overrides,
        sync_transcript: Boolean(state.syncTranscript),
        auto_compact_guard: Boolean(next.auto_compact_guard),
        compact_threshold_pct: Number(next.compact_threshold_pct || 75),
        patch_first_mode: Boolean(next.patch_first_mode),
        warn_heavy_host_burn: next.warn_heavy_host_burn !== false,
        mirror_mode: next.mirror_mode !== false,
      },
      20000
    );
    if (reqSeq !== state.savePrefsSeq) return;
    const payload = parseStructured(res);
    if (res?.isError || payload?.ok === false) {
      throw new Error(payload?.error || "Không thể lưu tùy chọn");
    }
    if (payload?.prefs) {
      state.prefs = {
        ...state.prefs,
        ...payload.prefs,
        pill_permission: normalizePillPermission(
          payload.prefs.pill_permission ?? state.prefs.pill_permission
        ),
        command_overrides: sanitizeCommandOverrides(
          payload.prefs.command_overrides ?? state.prefs.command_overrides
        ),
      };
      if (typeof state.prefs.mirror_mode === "boolean") {
        state.mirrorMode = state.prefs.mirror_mode;
      }
    }
    if (payload?.delegation_matrix && typeof payload.delegation_matrix === "object") {
      state.delegationMatrix = payload.delegation_matrix;
    }
    if (payload?.routing_advisory && typeof payload.routing_advisory === "object") {
      state.routingAdvisory = payload.routing_advisory;
    }
    if (state.prefs.attach_pill) {
      if (updatePillIfActive || !prevPrefs.attach_pill) {
        await syncComposerPill(true);
      }
    } else {
      state.lastPillSignature = "";
      state.lastPillRiskKey = "";
      if (prevPrefs.attach_pill || Object.prototype.hasOwnProperty.call(partial || {}, "attach_pill")) {
        await syncComposerPill(false);
      }
    }
    if (reqSeq !== state.savePrefsSeq) return;
    render();
  } catch (err) {
    if (reqSeq !== state.savePrefsSeq) return;
    state.prefs = prevPrefs;
    state.delegationMatrix = prevMatrix;
    render();
    showToast("Lỗi lưu tùy chọn: " + (err?.message || err), true);
  }
}

async function selectTabConversation(cid, pinSource = "manual", silent = false) {
  const reqSeq = ++state.selectReqSeq;
  try {
    const res = await callTool(
      "app_select_conversation",
      {
        conversation_id: cid,
        sync_transcript: Boolean(state.syncTranscript),
      },
      60000
    );
    if (reqSeq !== state.selectReqSeq) return;
    const payload = parseStructured(res);
    if (payload) {
      if (typeof payload.bridge_version === "string" && payload.bridge_version.trim()) {
        state.bridgeVersion = payload.bridge_version.trim();
      }
      recordViewedMeta(payload);
      state.hasTranscriptFeature = true;
      state.recentConversations = payload.recent_conversations || [];
      state.pinStatus = payload.pin_status || (payload.active_conversation ? "pinned" : "unpinned");
      state.ambiguousCandidates = Array.isArray(payload.ambiguous_candidates)
        ? payload.ambiguous_candidates
        : [];
      if (payload.session_context && typeof payload.session_context === "object") {
        state.sessionContext = payload.session_context;
      }

      if (state.syncTranscript && payload.active_conversation?.id) {
        if (state.pinnedConversationId !== payload.active_conversation.id) {
          state.snoozedCheckpointCount = -1;
        }
        state.pinnedConversationId = payload.active_conversation.id;
        state.pinSource = pinSource;
        if (pinSource !== "handover") {
          state.handoverFromCid = "";
          state.handoverTargetCid = "";
          state.handoverBaselineAnnNs = 0;
        }
        state.activeConversation = payload.active_conversation;
        state.messages = Array.isArray(payload.chat_history) ? payload.chat_history : [];
        state.pendingAttachments = [];
        state.editingMsgIdx = -1;
        state.editingMsgText = "";
        state.cachedFiles = [];
        state.cachedFilesCid = "";
        state.inspectorPreview = null;
        state.dirPath = ".";
        state.dirRoot = "";
        state.dirEntries = [];
        await saveViewPin();
        if (!silent) showToast(`Đã ghim phiên #${payload.active_conversation.short_id}`);
      } else if (!state.syncTranscript) {
        state.activeConversation = null;
        state.messages = Array.isArray(payload.chat_history) ? payload.chat_history : [];
        await saveViewPin();
      } else {
        state.pinnedConversationId = "";
        state.activeConversation = null;
        state.messages = [];
        if (!silent && payload.error) showToast(payload.error, true);
      }
      if (Array.isArray(payload.degraded_models)) {
        state.degradedModels = payload.degraded_models;
      }
      if (typeof payload.active_thread_id === "string") {
        state.activeThreadId = payload.active_thread_id;
      }
      if (typeof payload.is_new_empty === "boolean") {
        state.isNewEmptyThread = payload.is_new_empty;
      }
      if (Array.isArray(payload.chat_threads)) {
        state.chatThreads = payload.chat_threads;
      }
      if ("context_health" in payload) {
        state.contextHealth = payload.context_health || null;
      }
      if ("web_context_health" in payload) {
        state.webContextHealth = payload.web_context_health || null;
      }
      if (payload.client_health && typeof payload.client_health === "object") {
        state.clientHealth = payload.client_health;
      }
      if (payload.routing_advisory && typeof payload.routing_advisory === "object") {
        state.routingAdvisory = payload.routing_advisory;
      }
      render();
      if (state.prefs.attach_pill && state.hostCaps?.updateModelContext) {
        syncComposerPill(true);
      }
      scrollChatToBottom();
      if (payload.active_job?.job_id && payload.active_job.status === "running" && !state.busyChat) {
        attachToRunningJob(payload.active_job.job_id, payload.active_job.stage, payload.active_job);
      }
    }
  } catch (err) {
    showToast("Lỗi chọn phiên: " + (err?.message || err), true);
  }
}

async function syncHost({ force = false } = {}) {
  if (state.syncingHost || state.switchingConv) {
    if (force) state.pendingHostSync = true;
    return;
  }
  if (typeof document !== "undefined" && document.hidden) return;
  state.syncingHost = true;
  try {
    const res = await callTool(
      "app_sync_host",
      {
        conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
      },
      25000
    );
    const payload = parseStructured(res);
    if (!payload?.ok) return;
    if (typeof payload.bridge_version === "string" && payload.bridge_version.trim()) {
      state.bridgeVersion = payload.bridge_version.trim();
    }
    const viewedCid =
      typeof payload.viewed_conversation_id === "string"
        ? payload.viewed_conversation_id.trim()
        : "";
    const viewedSource =
      typeof payload.viewed_conversation_source === "string"
        ? payload.viewed_conversation_source.trim()
        : "";
    const annNs = Number(payload.viewed_annotation_ns || 0);
    recordViewedMeta(payload);
    if (viewedCid) {
      state.lastHostCid = viewedCid;
    }
    const prevSidebar = JSON.stringify(state.sidebar);
    const prevDegraded = state.degradedModels.join(",");
    const prevHealthKey = state.contextHealth
      ? `${state.contextHealth.usage_pct}|${state.contextHealth.checkpoint_count}|${state.contextHealth.level}`
      : "";
    const prevWebHealthKey = state.webContextHealth
      ? `${state.webContextHealth.epoch}|${state.webContextHealth.usage_pct}|${state.webContextHealth.level}`
      : "";
    const prevClientKey = state.clientHealth
      ? `${Boolean(state.clientHealth.needs_recycle)}|${Boolean(state.clientHealth.cookie_rotation_risk)}`
      : "";
    const prevAdvisoryKey = state.routingAdvisory
      ? `${state.routingAdvisory.overall_level || ""}|${state.routingAdvisory.snooze_key || ""}`
      : "";
    const prevSyncKey = formatWebSyncLineLocal(state.sharedMemorySync).syncKey;
    state.sidebar = payload.sidebar || { projects: [], conversations: [] };
    if (Array.isArray(payload.degraded_models)) {
      state.degradedModels = payload.degraded_models;
    }
    if ("context_health" in payload) {
      state.contextHealth = payload.context_health || null;
    }
    if ("web_context_health" in payload) {
      state.webContextHealth = payload.web_context_health || null;
    }
    if ("session_telemetry" in payload) {
      state.sessionTelemetry = payload.session_telemetry || null;
    }
    if ("shared_memory_sync" in payload) {
      state.sharedMemorySync = payload.shared_memory_sync || null;
    }
    if ("host_runtime" in payload) {
      state.hostRuntime = payload.host_runtime || null;
    }
    if (payload.client_health && typeof payload.client_health === "object") {
      state.clientHealth = payload.client_health;
    }
    if (payload.routing_advisory && typeof payload.routing_advisory === "object") {
      state.routingAdvisory = payload.routing_advisory;
    }
    const nextHealthKey = state.contextHealth
      ? `${state.contextHealth.usage_pct}|${state.contextHealth.checkpoint_count}|${state.contextHealth.level}`
      : "";
    const nextWebHealthKey = state.webContextHealth
      ? `${state.webContextHealth.epoch}|${state.webContextHealth.usage_pct}|${state.webContextHealth.level}`
      : "";
    const nextClientKey = state.clientHealth
      ? `${Boolean(state.clientHealth.needs_recycle)}|${Boolean(state.clientHealth.cookie_rotation_risk)}`
      : "";
    const nextAdvisoryKey = state.routingAdvisory
      ? `${state.routingAdvisory.overall_level || ""}|${state.routingAdvisory.snooze_key || ""}`
      : "";
    const nextSyncKey = formatWebSyncLineLocal(state.sharedMemorySync).syncKey;
    const hm = payload.host_mode || null;
    const degradedKey = state.degradedModels.join(",");
    const key = hm ? `${state.pinnedConversationId}|${hm.raw_model}|${hm.step_index}|${degradedKey}` : "";
    const modeChanged = key !== state.lastMirrorKey;
    state.hostMode = hm;
    state.lastMirrorKey = key;

    if (state.pinSource === "handover" && state.handoverTargetCid) {
      const hasNewAnnView =
        viewedSource === "annotation" &&
        Number.isFinite(annNs) &&
        annNs > state.handoverBaselineAnnNs;
      if (viewedCid === state.handoverTargetCid) {
        if (
          state.activeConversation?.id !== state.handoverTargetCid &&
          !state.busyChat
        ) {
          state.switchingConv = true;
          try {
            await selectTabConversation(state.handoverTargetCid, "handover", true);
          } finally {
            state.switchingConv = false;
          }
        }
        if (hasNewAnnView) {
          state.pinSource = "host";
          state.handoverFromCid = "";
          state.handoverTargetCid = "";
          state.handoverBaselineAnnNs = 0;
          await saveViewPin();
          renderTopBar();
        }
        return;
      } else if (!viewedCid || (viewedCid === state.handoverFromCid && !hasNewAnnView)) {
        if (
          state.activeConversation?.id !== state.handoverTargetCid &&
          !state.busyChat
        ) {
          state.switchingConv = true;
          try {
            await selectTabConversation(state.handoverTargetCid, "handover", true);
          } finally {
            state.switchingConv = false;
          }
        }
        return;
      } else {
        state.handoverFromCid = "";
        state.handoverTargetCid = "";
        state.handoverBaselineAnnNs = 0;
        state.pinSource = "host";
      }
    }

    if (
      state.syncTranscript &&
      viewedCid &&
      state.pinSource !== "manual" &&
      viewedCid !== state.pinnedConversationId &&
      !state.busyChat
    ) {
      state.switchingConv = true;
      try {
        await selectTabConversation(viewedCid, "host", true);
        const ac = state.activeConversation;
        if (ac?.id === viewedCid) {
          showToast(`Đã tự chuyển sang phiên #${ac.short_id} · ${ac.title}`);
        }
      } finally {
        state.switchingConv = false;
      }
      return;
    }

    if (hm && state.mirrorMode && modeChanged && !state.busyChat) {
      const isDegraded =
        Boolean(hm.upstream_degraded) || state.degradedModels.includes(hm.panel_model);
      const wantModel = isDegraded ? "auto" : hm.panel_model;
      const wantThinking = hm.panel_thinking;
      if (state.prefs.selected_model !== wantModel || state.prefs.thinking_level !== wantThinking) {
        await savePrefs({ selected_model: wantModel, thinking_level: wantThinking }, true);
      }
    }
    if (
      modeChanged ||
      prevDegraded !== degradedKey ||
      prevHealthKey !== nextHealthKey ||
      prevWebHealthKey !== nextWebHealthKey ||
      prevClientKey !== nextClientKey ||
      prevAdvisoryKey !== nextAdvisoryKey ||
      prevSyncKey !== nextSyncKey ||
      prevSidebar !== JSON.stringify(state.sidebar)
    ) {
      renderHostModeBar();
      renderComposerToolbar();
      if (state.drawerOpen) renderDrawer();
      if (state.prefs.attach_pill && state.hostCaps?.updateModelContext) {
        syncComposerPill(true);
      }
    }
  } catch {
  } finally {
    state.syncingHost = false;
    if (state.pendingHostSync) {
      state.pendingHostSync = false;
      setTimeout(() => syncHost({ force: false }), 0);
    }
  }
}

async function recycleConnectionNow() {
  if (state.busyRecycle) return;
  state.busyRecycle = true;
  renderHostModeBar();
  try {
    const res = await callTool(
      "app_recycle_connection",
      {
        conversation_id: state.pinnedConversationId || "",
        force: true,
      },
      25000
    );
    const payload = parseStructured(res);
    if (res?.isError || payload?.ok === false) {
      throw new Error(payload?.error || "Không thể làm mới kết nối Gemini Web");
    }
    if (payload?.client_health && typeof payload.client_health === "object") {
      state.clientHealth = payload.client_health;
    }
    if (Array.isArray(payload?.degraded_models)) {
      state.degradedModels = payload.degraded_models;
    }
    if (payload?.routing_advisory && typeof payload.routing_advisory === "object") {
      state.routingAdvisory = payload.routing_advisory;
    }
    renderHostModeBar();
    if (state.prefs.attach_pill && state.hostCaps?.updateModelContext) {
      syncComposerPill(true);
    }
    showToast("Đã làm mới kết nối Gemini Web");
  } catch (err) {
    showToast("Lỗi làm mới kết nối: " + (err?.message || err), true);
  } finally {
    state.busyRecycle = false;
    renderHostModeBar();
  }
}

async function followHostTracking() {
  const hostCid =
    extractHostCid(app.getHostContext?.()) ||
    state.lastObservedViewedCid ||
    state.lastHostCid ||
    "";
  state.pinSource = "";
  state.handoverFromCid = "";
  state.handoverTargetCid = "";
  state.handoverBaselineAnnNs = 0;
  if (hostCid) {
    state.pinnedConversationId = hostCid;
    state.pinSource = "host";
    await saveViewPin();
    await selectTabConversation(hostCid, "host");
    showToast("Đã bật lại theo dõi phiên từ Host");
  } else {
    state.pinnedConversationId = "";
    await saveViewPin();
    await refreshStatus(false);
    showToast("Đã bật chế độ theo dõi Host");
  }
}

async function refreshStatus(force = true) {
  if (state.busyRefresh) {
    return state._refreshPromise;
  }
  state.busyRefresh = true;
  const reqSeq = ++state.refreshReqSeq;
  const sentCid = state.pinnedConversationId || "";
  if (sentCid) state.restoredRefreshCid = sentCid;
  render();
  const run = (async () => {
    try {
      const res = await callTool(
        "app_get_status",
        {
          force_refresh: Boolean(force),
          conversation_id: sentCid,
          sync_transcript: Boolean(state.syncTranscript),
        },
        60000
      );
      if (reqSeq !== state.refreshReqSeq) return;
      const payload = parseStructured(res);
      if (payload) {
        const switchedMidFlight =
          Boolean(sentCid) &&
          Boolean(state.pinnedConversationId) &&
          sentCid !== state.pinnedConversationId;
        applyPayload(payload, {
          fromPinnedFetch: Boolean(sentCid) && !switchedMidFlight,
          accountOnly: switchedMidFlight,
        });
        if (force) {
          if (payload.status === "error") {
            showToast(payload.error_title || "Chưa kết nối lại được Gemini Web", true);
          } else {
            showToast("Đã làm mới trạng thái & quota Gemini Web");
          }
        }
      }
    } catch (err) {
      if (reqSeq !== state.refreshReqSeq) return;
      const switchedMidFlight =
        Boolean(sentCid) &&
        Boolean(state.pinnedConversationId) &&
        sentCid !== state.pinnedConversationId;
      if (!switchedMidFlight) {
        state.status = "error";
        state.error = normalizeUiErrorText(err?.message || String(err));
        state.errorMeta = classifyErrorMetaLocal(state.error, null);
      }
      showToast("Không thể làm mới trạng thái", true);
    } finally {
      if (reqSeq === state.refreshReqSeq) {
        state.busyRefresh = false;
        state._refreshPromise = null;
        render();
      }
    }
  })();
  state._refreshPromise = run;
  return run;
}

async function reconnectAndVerifyAuth() {
  if (state.busyRefresh) {
    if (state._refreshPromise) {
      try {
        await state._refreshPromise;
      } catch {}
    }
    return state.status === "connected";
  }
  await refreshStatus(true);
  return state.status === "connected";
}

function sleepWithWake(ms) {
  return new Promise((resolve) => {
    let settled = false;
    let timer = null;
    let onVis = null;
    const onWake = () => {
      if (settled) return;
      settled = true;
      if (timer !== null) {
        clearTimeout(timer);
        timer = null;
      }
      if (typeof document !== "undefined" && onVis) {
        document.removeEventListener?.("visibilitychange", onVis);
      }
      if (typeof window !== "undefined") {
        window.removeEventListener?.("focus", onWake);
      }
      resolve();
    };
    onVis = () => {
      if (typeof document === "undefined" || !document.hidden) onWake();
    };
    timer = setTimeout(onWake, ms);
    if (typeof document !== "undefined") {
      document.addEventListener?.("visibilitychange", onVis);
    }
    if (typeof window !== "undefined") {
      window.addEventListener?.("focus", onWake);
    }
  });
}

async function tryRecoverBackgroundJob() {
  const convId = state.syncTranscript ? state.pinnedConversationId || "" : "";
  const syncOn = Boolean(state.syncTranscript);

  const inspectRecoveredPayload = (payload) => {
    if (!payload || typeof payload !== "object") return null;
    if (payload.active_job?.job_id && payload.active_job.status === "running") {
      return { status: "reattached", active_job: payload.active_job, payload };
    }
    const hist = Array.isArray(payload.chat_history) ? payload.chat_history : null;
    if (hist && hist.length > 0) {
      const lastMsg = hist[hist.length - 1];
      const hasPendingMatch =
        state.pendingUserTs > 0 &&
        hist.some(
          (m, idx) =>
            m?.role === "assistant" &&
            (Number(m.ts || 0) >= state.pendingUserTs ||
              (idx > 0 &&
                hist[idx - 1]?.role === "user" &&
                Number(hist[idx - 1]?.ts || 0) >= state.pendingUserTs))
        );
      const hasCountGrowth =
        hist.length > state.preSendCount && lastMsg?.role === "assistant";
      if (hasPendingMatch || hasCountGrowth) {
        state.messages = hist;
        state.error = "";
        state.errorMeta = null;
        if (typeof payload.active_thread_id === "string") state.activeThreadId = payload.active_thread_id;
        if (typeof payload.is_new_empty === "boolean") state.isNewEmptyThread = payload.is_new_empty;
        if (Array.isArray(payload.chat_threads)) state.chatThreads = payload.chat_threads;
        if (Array.isArray(payload.degraded_models)) state.degradedModels = payload.degraded_models;
        if (payload.context_health && typeof payload.context_health === "object") {
          state.contextHealth = payload.context_health;
        }
        if (payload.web_context_health && typeof payload.web_context_health === "object") {
          state.webContextHealth = payload.web_context_health;
        }
        if (payload.client_health && typeof payload.client_health === "object") {
          state.clientHealth = payload.client_health;
        }
        if (payload.routing_advisory && typeof payload.routing_advisory === "object") {
          state.routingAdvisory = payload.routing_advisory;
        }
        return { status: "completed", payload };
      }
    }
    return null;
  };

  let payload = null;
  try {
    const res = await callTool(
      "app_get_status",
      {
        force_refresh: false,
        conversation_id: convId,
        sync_transcript: syncOn,
      },
      20000
    );
    payload = parseStructured(res);
  } catch {
    payload = null;
  }

  const fromStatus = inspectRecoveredPayload(payload);
  if (fromStatus) return fromStatus;

  if (!payload || typeof payload !== "object" || payload.status === "error" || payload.ok === false) {
    let selPayload = null;
    try {
      const selRes = await callTool(
        "app_select_conversation",
        {
          conversation_id: convId,
          sync_transcript: syncOn,
        },
        20000
      );
      selPayload = parseStructured(selRes);
    } catch {
      selPayload = null;
    }
    const fromSelect = inspectRecoveredPayload(selPayload);
    if (fromSelect) return fromSelect;
    return { status: "missing", payload: selPayload || payload };
  }
  return { status: "missing", payload };
}

async function pollDirectChatJob(jobId) {
  let currentJobId = jobId;
  let transientErrs = 0;
  let finalPayload = null;
  while (state.activeJobId === currentJobId) {
    const delayMs =
      transientErrs > 0
        ? Math.min(5000, 1000 * Math.pow(1.4, Math.min(transientErrs, 5)))
        : 900;
    await sleepWithWake(delayMs);
    if (state.activeJobId !== currentJobId) break;
    let pollRes;
    try {
      pollRes = await callTool("app_poll_direct_chat", { job_id: currentJobId }, 20000);
      transientErrs = 0;
      if (state.livePhase === "recovering") {
        state.livePhase = state.livePartialText ? "streaming" : "thinking";
      }
    } catch (pollErr) {
      transientErrs += 1;
      state.livePhase = "recovering";
      state.busyStage = `Mất kết nối tạm thời khi theo dõi — đang tự phục hồi (lần ${transientErrs})...`;
      renderChatList();
      updateBusyIndicator();
      if (transientErrs >= POLL_MAX_TRANSIENT_ERRS) {
        const recovered = await tryRecoverBackgroundJob();
        if (recovered.status === "reattached") {
          currentJobId = recovered.active_job.job_id;
          state.activeJobId = currentJobId;
          transientErrs = 0;
          state.livePhase = recovered.active_job.phase || "thinking";
          state.busyStage = recovered.active_job.stage || "Đang tiếp tục theo dõi tiến trình...";
          renderChatList();
          updateBusyIndicator();
          continue;
        }
        if (recovered.status === "completed") {
          if (state.activeJobId === currentJobId) state.activeJobId = "";
          return;
        }
        throw pollErr;
      }
      continue;
    }
    if (state.activeJobId !== currentJobId) break;
    const pollPayload = parseStructured(pollRes);
    if (!pollPayload || typeof pollPayload !== "object" || pollPayload.status === "not_found") {
      const recovered = await tryRecoverBackgroundJob();
      if (recovered.status === "reattached") {
        currentJobId = recovered.active_job.job_id;
        state.activeJobId = currentJobId;
        transientErrs = 0;
        state.livePhase = recovered.active_job.phase || "thinking";
        state.busyStage = recovered.active_job.stage || "Đang tiếp tục theo dõi tiến trình...";
        renderChatList();
        updateBusyIndicator();
        continue;
      }
      if (recovered.status === "completed") {
        if (state.activeJobId === currentJobId) state.activeJobId = "";
        return;
      }
      finalPayload = pollPayload || {
        ok: false,
        error: "Không thể đọc phản hồi trạng thái từ máy chủ MCP.",
      };
      break;
    }
    if (pollPayload?.status === "running") {
      const nextPhase = typeof pollPayload.phase === "string" ? pollPayload.phase : state.livePhase;
      const nextText = typeof pollPayload.partial_text === "string" ? pollPayload.partial_text : state.livePartialText;
      const nextThoughts =
        typeof pollPayload.partial_thoughts === "string"
          ? pollPayload.partial_thoughts
          : state.livePartialThoughts;
      const nextThinkSec =
        typeof pollPayload.thinking_sec === "number" ? pollPayload.thinking_sec : state.liveThinkingSec;
      const nextItems = Array.isArray(pollPayload.inspected_items)
        ? pollPayload.inspected_items
        : state.liveInspectedItems;
      const nextSynced =
        typeof pollPayload.synced_turns === "number" ? pollPayload.synced_turns : state.liveSyncedTurns;

      const changedLive =
        nextPhase !== state.livePhase ||
        nextText !== state.livePartialText ||
        nextThoughts !== state.livePartialThoughts ||
        nextSynced !== state.liveSyncedTurns ||
        JSON.stringify(nextItems) !== JSON.stringify(state.liveInspectedItems);

      state.busyStage = pollPayload.stage || state.busyStage;
      state.livePhase = nextPhase;
      state.livePartialText = nextText;
      state.livePartialThoughts = nextThoughts;
      state.liveThinkingSec = nextThinkSec;
      state.liveInspectedItems = nextItems;
      state.liveSyncedTurns = nextSynced;

      if (changedLive) {
        const nearBottom = isChatNearBottom();
        renderChatList();
        scrollChatIfNearBottom(nearBottom);
      } else {
        updateBusyIndicator();
      }
      continue;
    }
    finalPayload = pollPayload;
    break;
  }

  if (state.activeJobId === currentJobId) {
    state.activeJobId = "";
  }

  if (finalPayload && !finalPayload.cancelled && finalPayload.status !== "cancelled") {
    if (finalPayload.ok) {
      applyDirectChatPayload(finalPayload);
    } else {
      if (Array.isArray(finalPayload.ambiguous_candidates)) {
        state.ambiguousCandidates = finalPayload.ambiguous_candidates;
        state.pinStatus = finalPayload.pin_status || "ambiguous";
      }
      const errEntry = buildErrorChatEntry(
        finalPayload.error || "Không nhận được phản hồi từ Gemini Web.",
        finalPayload
      );
      state.messages.push(errEntry);
    }
  }
}

async function attachToRunningJob(jobId, initialStage = "", initialJob = null) {
  if (!jobId || state.busyChat) return;
  resetLiveTurnState();
  state.busyChat = true;
  state.activeJobId = jobId;
  state.busyStage = initialStage || "Đang tiếp tục theo dõi tiến trình...";
  const lastMsg = state.messages[state.messages.length - 1];
  if (lastMsg?.role === "user") {
    state.preSendCount = Math.max(0, state.messages.length - 1);
    state.pendingUserTs = Number(lastMsg.ts || initialJob?.client_ts || Date.now());
  } else {
    state.preSendCount = state.messages.length;
    state.pendingUserTs = Number(initialJob?.client_ts || Date.now());
  }
  if (initialJob && typeof initialJob === "object") {
    if (typeof initialJob.phase === "string") state.livePhase = initialJob.phase;
    if (typeof initialJob.partial_text === "string") state.livePartialText = initialJob.partial_text;
    if (typeof initialJob.partial_thoughts === "string") state.livePartialThoughts = initialJob.partial_thoughts;
    if (typeof initialJob.thinking_sec === "number") state.liveThinkingSec = initialJob.thinking_sec;
    if (Array.isArray(initialJob.inspected_items)) state.liveInspectedItems = initialJob.inspected_items;
    if (typeof initialJob.synced_turns === "number") state.liveSyncedTurns = initialJob.synced_turns;
    state.busyStartedAt =
      typeof initialJob.elapsed_sec === "number"
        ? Date.now() - Math.max(0, initialJob.elapsed_sec * 1000)
        : Date.now();
  } else {
    state.busyStartedAt = Date.now();
  }
  startBusyTimer();
  render();
  scrollChatToBottom();
  try {
    await pollDirectChatJob(jobId);
  } catch (err) {
    state.messages.push(
      buildErrorChatEntry(
        "Mất kết nối khi theo dõi tiến trình: " + (err?.message || String(err)),
        null
      )
    );
  } finally {
    stopBusyTimer();
    resetLiveTurnState();
    state.busyChat = false;
    state.busyStage = "";
    state.busyStartedAt = 0;
    state.activeJobId = "";
    state.pendingUserTs = 0;
    state.preSendCount = 0;
    render();
    scrollChatToBottom();
  }
}

async function revertToUserMessage(userIdx, { restoreToComposer = true } = {}) {
  const msg = state.messages[userIdx];
  if (!msg || msg.role !== "user" || state.busyRevert) return null;

  const savedText = String(msg.text || "");
  const savedAttachments = Array.isArray(msg.attachments)
    ? msg.attachments.map((a) => ({
        kind: a.kind,
        target: a.target,
        root: a.root || "",
        label: a.label || a.target,
      }))
    : [];

  state.busyRevert = true;
  if (state.activeJobId) {
    state.activeJobId = "";
  }
  stopBusyTimer();
  resetLiveTurnState();
  state.busyChat = false;
  state.busyStage = "";
  state.busyStartedAt = 0;
  state.editingMsgIdx = -1;
  state.editingMsgText = "";
  render();

  try {
    const res = await callTool(
      "app_revert_chat",
      {
        conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
        sync_transcript: Boolean(state.syncTranscript),
        message_index: userIdx,
        message_ts: Number(msg.ts || 0),
        message_text: savedText,
      },
      25000
    );
    const payload = parseStructured(res);
    if (payload?.ok && payload.found && Array.isArray(payload.chat_history)) {
      state.messages = payload.chat_history;
    } else {
      state.messages = state.messages.slice(0, userIdx);
    }
    if (typeof payload?.active_thread_id === "string") {
      state.activeThreadId = payload.active_thread_id;
    }
    if (typeof payload?.is_new_empty === "boolean") {
      state.isNewEmptyThread = payload.is_new_empty;
    }
    if (Array.isArray(payload?.chat_threads)) {
      state.chatThreads = payload.chat_threads;
    }
    if (payload?.web_context_health && typeof payload.web_context_health === "object") {
      state.webContextHealth = payload.web_context_health;
    }
    if ("shared_memory_sync" in (payload || {})) {
      state.sharedMemorySync = payload.shared_memory_sync || null;
      if (state.prefs.attach_pill && state.hostCaps?.updateModelContext) {
        syncComposerPill(true);
      }
    }
  } catch {
    state.messages = state.messages.slice(0, userIdx);
  } finally {
    state.busyRevert = false;
  }

  if (restoreToComposer) {
    const input = el("promptInput");
    if (input) {
      input.value = savedText;
      autoGrow(input);
    }
    state.pendingAttachments = savedAttachments;
    render();
    if (input) {
      input.focus?.();
      try {
        input.setSelectionRange?.(savedText.length, savedText.length);
      } catch {}
    }
    showToast("Đã hoàn tác tin nhắn — bạn có thể sửa lại rồi gửi");
  } else {
    render();
  }
  return { text: savedText, attachments: savedAttachments };
}

async function submitInlineEdit(userIdx, overrideOpts = null) {
  const editEl = el("inlineEditInput");
  const editedText = String(
    overrideOpts?.text != null
      ? overrideOpts.text
      : editEl
        ? editEl.value
        : state.editingMsgText || ""
  ).trim();
  if (!editedText) {
    showToast("Nội dung tin nhắn không được để trống", true);
    return;
  }
  const origAttachments = Array.isArray(overrideOpts?.attachments)
    ? overrideOpts.attachments
    : Array.isArray(state.messages[userIdx]?.attachments)
      ? state.messages[userIdx].attachments.map((a) => ({
          kind: a.kind,
          target: a.target,
          root: a.root || "",
          label: a.label || a.target,
        }))
      : [];
  if (!overrideOpts?.skipAdvisorGate) {
    const gated = await maybeGateWithAdvisor({
      kind: "inline_edit",
      userIdx,
      text: editedText,
      attachments: origAttachments.map((a) => ({ ...a })),
    });
    if (gated) return;
  }
  await revertToUserMessage(userIdx, { restoreToComposer: false });
  await sendDirectChat({
    text: editedText,
    attachments: origAttachments,
    skipAdvisorGate: true,
    skipCompactGate: Boolean(overrideOpts?.skipCompactGate),
  });
}

async function retryFromAssistantMessage(assistantIdx, overrideOpts = null) {
  if (state.busyChat || state.busyRevert) return;
  let uIdx = -1;
  for (let i = Math.min(assistantIdx, state.messages.length - 1); i >= 0; i -= 1) {
    if (state.messages[i]?.role === "user") {
      uIdx = i;
      break;
    }
  }
  if (uIdx < 0) return;
  const userMsg = state.messages[uIdx];
  const savedText = String(userMsg?.text || "");
  const savedAttachments = Array.isArray(userMsg?.attachments)
    ? userMsg.attachments.map((a) => ({
        kind: a.kind,
        target: a.target,
        root: a.root || "",
        label: a.label || a.target,
      }))
    : [];
  if (!overrideOpts?.skipAdvisorGate) {
    const gated = await maybeGateWithAdvisor({
      kind: "retry",
      assistantIdx,
      userIdx: uIdx,
      text: savedText,
      attachments: savedAttachments.map((a) => ({ ...a })),
    });
    if (gated) return;
  }
  const restored = await revertToUserMessage(uIdx, { restoreToComposer: false });
  if (restored && restored.text) {
    await sendDirectChat({
      text: restored.text,
      attachments: restored.attachments,
      skipAdvisorGate: true,
      skipCompactGate: Boolean(overrideOpts?.skipCompactGate),
    });
  }
}

function mapActionKindToAdvisorAction(kind) {
  if (kind === "send_agent") return "send_agent";
  if (kind === "forward_agent") return "forward_agent";
  return "direct_chat";
}

function filterAdvisorOptionsForCapabilities(options) {
  const canMsg = Boolean(state.hostCaps?.message);
  return (Array.isArray(options) ? options : []).filter(
    (opt) => opt && (canMsg || opt.id !== "route_to_agent")
  );
}

function buildLocalAdvisoryFallback(actionSpec) {
  const advisorAction = mapActionKindToAdvisorAction(actionSpec?.kind);
  const promptText =
    actionSpec?.kind === "forward_agent" ? actionSpec.replyText || "" : actionSpec?.text || "";
  const atts = Array.isArray(actionSpec?.attachments) ? actionSpec.attachments : [];
  const panelTurns = Array.isArray(state.messages)
    ? state.messages.filter((m) => m?.role === "user").length
    : 0;
  return evaluateRoutingRiskLocal({
    action: advisorAction,
    selected_model: state.prefs.selected_model || "auto",
    thinking_level: state.prefs.thinking_level || "high",
    prompt_text: promptText,
    attachments: atts,
    host_mode: state.hostMode ? { ...state.hostMode, mirror_mode: state.mirrorMode } : null,
    context_health: state.contextHealth || null,
    web_context_health: state.webContextHealth || null,
    session_telemetry: state.sessionTelemetry || null,
    client_health: state.clientHealth || null,
    degraded_models: state.degradedModels || [],
    sync_transcript: Boolean(state.syncTranscript),
    panel_turn_count: panelTurns,
    prefs: { ...state.prefs, mirror_mode: state.mirrorMode },
  });
}

async function runPreflightCheck(actionSpec) {
  const advisorAction = mapActionKindToAdvisorAction(actionSpec?.kind);
  const promptText =
    actionSpec?.kind === "forward_agent" ? actionSpec.replyText || "" : actionSpec?.text || "";
  const atts = Array.isArray(actionSpec?.attachments)
    ? actionSpec.attachments.map((a) => ({
        kind: a.kind,
        target: a.target,
        root: a.root || "",
      }))
    : [];
  const panelTurns = Array.isArray(state.messages)
    ? state.messages.filter((m) => m?.role === "user").length
    : 0;

  try {
    const res = await callTool(
      "app_preflight_check",
      {
        action: advisorAction,
        message: promptText,
        model: state.prefs.selected_model || "auto",
        thinking_level: state.prefs.thinking_level || "high",
        sync_transcript: Boolean(state.syncTranscript),
        conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
        attachments: atts,
        panel_turn_count: panelTurns,
      },
      10000
    );
    const p = parseStructured(res);
    if (p?.ok && p.advisory && typeof p.advisory === "object") {
      if (p.client_health && typeof p.client_health === "object") {
        state.clientHealth = p.client_health;
      }
      if ("context_health" in p) {
        state.contextHealth = p.context_health || state.contextHealth;
      }
      if ("web_context_health" in p && p.web_context_health) {
        state.webContextHealth = p.web_context_health;
      }
      if ("session_telemetry" in p && p.session_telemetry) {
        state.sessionTelemetry = p.session_telemetry;
      }
      if ("host_mode" in p && p.host_mode) {
        state.hostMode = p.host_mode;
      }
      if (Array.isArray(p.degraded_models)) {
        state.degradedModels = p.degraded_models;
      }
      return p.advisory;
    }
  } catch {}
  return buildLocalAdvisoryFallback(actionSpec);
}

function closeRoutingAdvisorModal() {
  state.advisorModal = null;
  renderRoutingAdvisorModal();
}

async function executeAdvisorOption(optionId) {
  const modal = state.advisorModal;
  if (!modal) return;
  const advisory = modal.advisory || {};
  const actionSpec = modal.actionSpec || {};
  const opt = (advisory.options || []).find((o) => o.id === optionId) || {};
  const snoozeChecked = Boolean(modal.snoozeChecked);

  closeRoutingAdvisorModal();

  const runDirectAction = async () => {
    if (actionSpec.kind === "direct_chat") {
      if (actionSpec.clearComposer) {
        const input = el("promptInput");
        if (input) {
          input.value = "";
          autoGrow(input);
        }
        state.pendingAttachments = [];
      }
      await sendDirectChat({
        text: actionSpec.text,
        attachments: actionSpec.attachments || [],
        skipAdvisorGate: true,
        skipCompactGate: true,
      });
    } else if (actionSpec.kind === "retry") {
      await retryFromAssistantMessage(actionSpec.assistantIdx, {
        skipAdvisorGate: true,
        skipCompactGate: true,
      });
    } else if (actionSpec.kind === "inline_edit") {
      await submitInlineEdit(actionSpec.userIdx, {
        text: actionSpec.text,
        attachments: actionSpec.attachments || [],
        skipAdvisorGate: true,
        skipCompactGate: true,
      });
    } else if (actionSpec.kind === "send_agent") {
      await sendTaskToAgent({
        text: actionSpec.text,
        clearComposer: Boolean(actionSpec.clearComposer),
        skipAdvisorGate: true,
        skipCompactGate: true,
      });
    } else if (actionSpec.kind === "forward_agent") {
      await forwardReplyToAgent(actionSpec.replyText, {
        skipAdvisorGate: true,
        skipCompactGate: true,
      });
    }
  };

  if (optionId === "switch_model_and_run") {
    const targetModel = opt.target_model || "auto";
    const targetThinking = opt.target_thinking || "";
    const prefUpdates = { selected_model: targetModel, mirror_mode: false };
    if (targetThinking) prefUpdates.thinking_level = targetThinking;
    state.mirrorMode = false;
    state.prefs.mirror_mode = false;
    await savePrefs(prefUpdates, true);
    await runDirectAction();
    return;
  }

  if (optionId === "lower_thinking_and_run") {
    const targetThinking = opt.target_thinking || "medium";
    state.mirrorMode = false;
    state.prefs.mirror_mode = false;
    await savePrefs({ thinking_level: targetThinking, mirror_mode: false }, true);
    await runDirectAction();
    return;
  }

  if (optionId === "handover_new_session_and_run") {
    const handoverKind =
      actionSpec.kind === "retry" || actionSpec.kind === "inline_edit"
        ? "direct_chat"
        : actionSpec.kind;
    const handoverSpec = {
      kind: handoverKind,
      text: actionSpec.text,
      attachments: actionSpec.attachments || [],
      replyText: actionSpec.replyText,
      clearComposer: Boolean(actionSpec.clearComposer),
      skipAdvisorGate: true,
      skipCompactGate: true,
    };
    state.compactModal = {
      mode: "confirm",
      actionSpec: handoverSpec,
      health: state.contextHealth,
      statusText: "",
    };
    await executeConfirmedNewSessionHandover();
    return;
  }

  if (optionId === "new_panel_thread_and_run") {
    if (actionSpec.clearComposer) {
      const input = el("promptInput");
      if (input) {
        input.value = "";
        autoGrow(input);
      }
      state.pendingAttachments = [];
    }
    await startNewChatThread();
    await sendDirectChat({
      text: actionSpec.text,
      attachments: actionSpec.attachments || [],
      skipAdvisorGate: true,
      skipCompactGate: true,
    });
    return;
  }

  if (optionId === "request_web_patch_first") {
    await requestWebPatchConversion(actionSpec.replyText || actionSpec.text || "");
    return;
  }

  if (optionId === "route_to_gemini_web_panel") {
    if (actionSpec.clearComposer) {
      const input = el("promptInput");
      if (input) {
        input.value = "";
        autoGrow(input);
      }
      state.pendingAttachments = [];
    }
    await sendDirectChat({
      text: actionSpec.text || actionSpec.replyText || "",
      attachments: actionSpec.attachments || [],
      skipAdvisorGate: true,
      skipCompactGate: true,
    });
    return;
  }

  if (optionId === "route_to_agent") {
    if (!state.hostCaps?.message) return;
    await sendTaskToAgent({
      text: actionSpec.text || "",
      clearComposer: Boolean(actionSpec.clearComposer),
      skipAdvisorGate: true,
      skipCompactGate: true,
    });
    return;
  }

  if (optionId === "keep_and_run") {
    if (snoozeChecked && advisory.snooze_key) {
      state.snoozedAdvisorKeys.add(String(advisory.snooze_key));
      const hasCtxRisk =
        Array.isArray(advisory.risks) &&
        advisory.risks.some((r) => r && r.code === "context_near_limit");
      if (hasCtxRisk && state.contextHealth) {
        state.snoozedCheckpointCount = Number(state.contextHealth.checkpoint_count ?? 0);
      }
    }
    await runDirectAction();
  }
}

function renderRoutingAdvisorModal() {
  const wrap = el("routingAdvisorModal");
  if (!wrap) return;
  const modal = state.advisorModal;
  if (!modal || !modal.advisory) {
    wrap.className = "compact-modal-backdrop";
    wrap.innerHTML = "";
    return;
  }

  const adv = modal.advisory;
  const isCrit = adv.overall_level === "critical";
  const sevBadgeText = isCrit ? "Rủi ro cao" : "Cảnh báo";
  const visibleRisks = (Array.isArray(adv.risks) ? adv.risks : []).filter(
    (r) => r && (r.severity === "high" || r.severity === "medium")
  );
  const risksToRender = visibleRisks.length ? visibleRisks : adv.risks || [];
  const options = filterAdvisorOptionsForCapabilities(adv.options);

  wrap.className = "compact-modal-backdrop open";
  wrap.innerHTML = `
    <div class="advisor-modal">
      <div class="advisor-head">
        <span class="advisor-head-left ${isCrit ? "critical" : ""}">
          ${ICON_ALERT}
          <span>Cảnh báo trước khi suy luận</span>
        </span>
        <span class="advisor-severity-badge ${isCrit ? "critical" : "warn"}">${escapeHtml(sevBadgeText)}</span>
      </div>
      <div class="advisor-risk-list">
        ${risksToRender
          .map(
            (r) => `
          <div class="advisor-risk-item ${escapeHtml(r.severity || "medium")}">
            <div class="advisor-risk-title">${escapeHtml(r.title || r.code || "Rủi ro định tuyến")}</div>
            <div class="advisor-risk-reason">${escapeHtml(r.reason || "")}</div>
          </div>
        `
          )
          .join("")}
      </div>
      <div class="advisor-options">
        ${options
          .map(
            (opt) => `
          <button type="button" class="advisor-opt-btn ${escapeHtml(opt.kind || "secondary")}" data-advisor-opt="${escapeHtml(opt.id)}">
            <span class="advisor-opt-label">${escapeHtml(opt.label || opt.id)}</span>
            ${opt.description ? `<span class="advisor-opt-desc">${escapeHtml(opt.description)}</span>` : ""}
          </button>
        `
          )
          .join("")}
      </div>
      <div class="advisor-foot">
        <label class="advisor-snooze-label">
          <input type="checkbox" id="chkAdvisorSnooze" ${modal.snoozeChecked ? "checked" : ""} />
          <span>Nhớ bỏ qua cảnh báo tương tự (snooze)</span>
        </label>
        <button type="button" id="btnCancelAdvisorModal" class="btn-compact-secondary">Hủy</button>
      </div>
    </div>
  `;

  const chkSnooze = el("chkAdvisorSnooze");
  if (chkSnooze) {
    chkSnooze.onchange = () => {
      if (state.advisorModal) state.advisorModal.snoozeChecked = Boolean(chkSnooze.checked);
    };
  }
  const btnCancel = el("btnCancelAdvisorModal");
  if (btnCancel) {
    btnCancel.onclick = () => closeRoutingAdvisorModal();
  }
  wrap.querySelectorAll("[data-advisor-opt]").forEach((btn) => {
    btn.onclick = () => executeAdvisorOption(btn.dataset.advisorOpt);
  });
}

async function maybeGateWithAdvisor(actionSpec) {
  if (actionSpec?.skipAdvisorGate) return false;
  const advisory = await runPreflightCheck(actionSpec);
  if (!advisory || typeof advisory !== "object") return false;
  state.routingAdvisory = advisory;
  renderHostModeBar();
  if (state.prefs.attach_pill && state.hostCaps?.updateModelContext) {
    syncComposerPill(true);
  }
  const hasBlockingRisk =
    Array.isArray(advisory.risks) &&
    advisory.risks.some((r) => r && (r.severity === "high" || r.severity === "medium"));
  if (!advisory.should_confirm || !hasBlockingRisk) return false;
  if (advisory.snooze_key && state.snoozedAdvisorKeys.has(String(advisory.snooze_key))) {
    return false;
  }
  state.advisorModal = {
    advisory,
    actionSpec,
    snoozeChecked: false,
  };
  renderRoutingAdvisorModal();
  return true;
}

function stopCompactPolling() {
  if (state.compactPollTimer) {
    clearTimeout(state.compactPollTimer);
    state.compactPollTimer = null;
  }
}

async function fetchFreshContextHealth() {
  if (!state.syncTranscript || !state.pinnedConversationId) return null;
  try {
    const res = await callTool(
      "app_check_context_health",
      { conversation_id: state.pinnedConversationId },
      12000
    );
    const p = parseStructured(res);
    if (p?.ok) {
      state.contextHealth = p.context_health || null;
      if (p.prefs && typeof p.prefs === "object") {
        state.prefs = { ...state.prefs, ...p.prefs };
      }
      return state.contextHealth;
    }
  } catch {}
  return null;
}

function openCompactConfirmation(actionSpec, health) {
  state.compactModal = {
    mode: "confirm",
    actionSpec: actionSpec || null,
    health: health || state.contextHealth,
    statusText: "",
  };
  renderCompactModal();
}

function closeCompactModal() {
  state.compactModal = null;
  renderCompactModal();
}

async function runQueuedCompactAction(actionSpec) {
  if (!actionSpec) return;
  if (actionSpec.kind === "direct_chat") {
    if (actionSpec.clearComposer) {
      const input = el("promptInput");
      if (input) {
        input.value = "";
        autoGrow(input);
      }
      state.pendingAttachments = [];
    }
    await sendDirectChat({
      text: actionSpec.text,
      attachments: actionSpec.attachments || [],
      skipAdvisorGate: Boolean(actionSpec.skipAdvisorGate),
      skipCompactGate: true,
    });
  } else if (actionSpec.kind === "send_agent") {
    await sendTaskToAgent({
      text: actionSpec.text,
      clearComposer: actionSpec.clearComposer,
      skipAdvisorGate: Boolean(actionSpec.skipAdvisorGate),
      skipCompactGate: true,
    });
  } else if (actionSpec.kind === "forward_agent") {
    await forwardReplyToAgent(actionSpec.replyText, {
      skipAdvisorGate: Boolean(actionSpec.skipAdvisorGate),
      skipCompactGate: true,
    });
  }
}

async function maybeGateWithCompact(actionSpec) {
  if (!state.syncTranscript || !state.pinnedConversationId) return false;
  if (state.prefs.auto_compact_guard === false) return false;
  if (actionSpec?.skipCompactGate) return false;
  const ch = await fetchFreshContextHealth();
  if (!ch || !ch.near_limit) return false;
  if (state.snoozedCheckpointCount === ch.checkpoint_count) return false;
  openCompactConfirmation(actionSpec, ch);
  return true;
}

function buildPermissionAwareDirective(cidNote = "") {
  const m = modelMeta(state.prefs.selected_model);
  const e = effortMeta(state.prefs.thinking_level);
  const perm = normalizePillPermission(state.prefs.pill_permission);
  const tier = TIER_META_LOCAL[perm];
  const cfg = `\`model="panel"\` — ${m.name}, Thinking: ${e.label}${cidNote}`;
  if (perm === "low") {
    return `[Cấp quyền ${tier.label}] AGY chủ trì thực hiện; chỉ gọi MCP tool \`gemini_web_ask\` (server \`gemini-web\`, ${cfg}) khi cần ý kiến thứ 2, nghiên cứu ngoài hoặc lệnh \`/kg4\` (\`model="gemini-4"\`).`;
  }
  if (perm === "high") {
    return `[Cấp quyền ${tier.label} · Web chủ trì suy luận] Gemini Web là Brain, AGY là Hands — không tự suy luận cục bộ cho tác vụ phức tạp; hãy gom sự thật thô còn thiếu rồi gọi MCP tool \`gemini_web_ask\` (server \`gemini-web\`, ${cfg}; riêng \`/kg4\` dùng \`model="gemini-4"\`), áp dụng đúng giải pháp trả về vào workspace và chạy build/test thật để kiểm chứng.`;
  }
  return `[Cấp quyền ${tier.label}] Dùng MCP tool \`gemini_web_ask\` (server \`gemini-web\`, ${cfg}; riêng \`/kg4\` dùng \`model="gemini-4"\`) để Gemini Web suy luận/thiết kế trước bằng quota Gemini Web, sau đó AGY tinh chỉnh theo repo và áp dụng vào workspace.`;
}

function buildHandoverPromptMessage(handoverMd, shortId, actionSpec) {
  const base = String(handoverMd || "").trim();
  if (actionSpec?.kind === "send_agent") {
    return `${base}\n\n---\n\n${buildPermissionAwareDirective("")}\n\nYêu cầu:\n${actionSpec.text}`;
  }
  if (actionSpec?.kind === "forward_agent") {
    return `${base}\n\n---\n\nDưới đây là kết quả/code do Google Gemini Web thiết kế sẵn. Hãy áp dụng trực tiếp vào workspace (chỉ đọc/sửa đúng các file mục tiêu, hạn chế quét lặp file ngoài phạm vi, chạy lệnh kiểm chứng tối thiểu và kiểm tra git status / git diff trước khi báo xong):\n\n${actionSpec.replyText}`;
  }
  if (actionSpec?.kind === "direct_chat") {
    const snippet = String(actionSpec.text || "").trim().slice(0, 140);
    return `${base}\n\n---\n\nPhiên mới này kế thừa ngữ cảnh gọn từ phiên #${shortId}. Hãy xác nhận đã nắm bàn giao và sẵn sàng hỗ trợ (bên bảng Gemini Web đang xử lý yêu cầu: "${snippet}").`;
  }
  return `${base}\n\n---\n\nPhiên mới này kế thừa ngữ cảnh gọn từ phiên #${shortId}. Hãy xác nhận đã nắm bản bàn giao trên và sẵn sàng tiếp tục công việc.`;
}

async function executeConfirmedNewSessionHandover() {
  const modal = state.compactModal;
  if (!modal) return;
  const oldCid = state.pinnedConversationId;
  const actionSpec = modal.actionSpec || null;
  if (!oldCid) {
    closeCompactModal();
    showToast("Chưa ghim phiên Antigravity để bàn giao", true);
    return;
  }

  modal.mode = "working";
  modal.statusText = "Đang đóng gói bản bàn giao ngữ cảnh gọn (đã ẩn secret)...";
  renderCompactModal();

  let handoverMd = "";
  let shortId = state.activeConversation?.short_id || oldCid.slice(0, 8);
  let wsRoots = Array.isArray(state.sessionContext?.workspace_roots)
    ? [...state.sessionContext.workspace_roots]
    : [];

  try {
    const buildRes = await callTool("app_build_session_handover", { conversation_id: oldCid }, 25000);
    const buildPayload = parseStructured(buildRes);
    if (!buildPayload?.ok || !buildPayload.handover_markdown) {
      modal.mode = "fallback";
      modal.statusText = buildPayload?.error || "Không thể đóng gói bản bàn giao từ phiên hiện tại.";
      renderCompactModal();
      return;
    }
    handoverMd = String(buildPayload.handover_markdown);
    shortId = String(buildPayload.short_id || shortId);
    if (Array.isArray(buildPayload.workspace_roots)) {
      wsRoots = buildPayload.workspace_roots;
    }
  } catch (err) {
    modal.mode = "fallback";
    modal.statusText = "Lỗi tạo bản bàn giao: " + (err?.message || String(err));
    renderCompactModal();
    return;
  }

  const newConvMessage = buildHandoverPromptMessage(handoverMd, shortId, actionSpec);

  if (!state.hostCaps?.message) {
    await copyTextSafe(newConvMessage, null, "Đã chép bản bàn giao vào Clipboard");
    modal.mode = "fallback";
    modal.statusText =
      "Host chưa cho phép tạo phiên mới tự động — đã chép sẵn bản bàn giao vào Clipboard. Hãy bấm + New Conversation ở thanh trái rồi nhấn Ctrl+V và Enter.";
    renderCompactModal();
    return;
  }

  modal.statusText = "Đang mở phiên Antigravity mới và gửi bản bàn giao...";
  renderCompactModal();

  let msgRes = null;
  try {
    msgRes = await app.sendMessage({
      role: "user",
      content: [{ type: "text", text: newConvMessage }],
      _meta: { "com.google.antigravity/message": { target: "new" } },
    });
  } catch {
    msgRes = { isError: true };
  }

  const newCid = String(
    msgRes?._meta?.["com.google.antigravity/message"]?.conversationId ||
      msgRes?.conversationId ||
      ""
  ).trim();

  if (msgRes?.isError || !newCid) {
    await copyTextSafe(newConvMessage, null, "Đã chép bản bàn giao vào Clipboard");
    modal.mode = "fallback";
    modal.statusText =
      "Không tạo được phiên mới tự động (host không trả ID phiên mới) — đã chép sẵn bản bàn giao vào Clipboard. Hãy bấm + New Conversation ở thanh trái rồi nhấn Ctrl+V và Enter.";
    renderCompactModal();
    return;
  }

  if (actionSpec?.clearComposer) {
    const input = el("promptInput");
    if (input) {
      input.value = "";
      autoGrow(input);
    }
    state.pendingAttachments = [];
  }

  state.handoverFromCid = oldCid;
  state.handoverTargetCid = newCid;
  state.handoverBaselineAnnNs = Number(state.lastObservedAnnViewNs || 0);
  state.pinnedConversationId = newCid;
  state.pinSource = "handover";
  state.snoozedCheckpointCount = -1;
  state.messages = [];
  state.pendingAttachments = [];
  state.editingMsgIdx = -1;
  state.editingMsgText = "";
  state.cachedFiles = [];
  state.cachedFilesCid = "";
  state.inspectorPreview = null;
  state.dirPath = ".";
  state.dirRoot = "";
  state.dirEntries = [];
  state.contextHealth = null;
  state.webContextHealth = null;

  modal.statusText = `Đã mở phiên mới #${newCid.slice(0, 8)} — đang đồng bộ workspace & khởi tạo...`;
  renderCompactModal();

  let finPayload = null;
  try {
    const finRes = await callTool(
      "app_finalize_new_session_handover",
      {
        old_conversation_id: oldCid,
        new_conversation_id: newCid,
        wait_sec: 5.0,
      },
      15000
    );
    finPayload = parseStructured(finRes);
  } catch {}

  if (finPayload) {
    recordViewedMeta(finPayload);
    const finAnnNs = Number(finPayload.viewed_annotation_ns || 0);
    if (
      finPayload.viewed_conversation_id === oldCid &&
      Number.isFinite(finAnnNs) &&
      finAnnNs > state.handoverBaselineAnnNs
    ) {
      state.handoverBaselineAnnNs = finAnnNs;
    }
  }

  if (finPayload?.ready && finPayload.active_conversation?.id) {
    state.hasTranscriptFeature = true;
    state.recentConversations = finPayload.recent_conversations || state.recentConversations;
    state.activeConversation = finPayload.active_conversation;
    state.pinStatus = "pinned";
    state.sessionContext = finPayload.session_context || state.sessionContext;
    state.messages = Array.isArray(finPayload.chat_history) ? finPayload.chat_history : [];
    state.activeThreadId = finPayload.active_thread_id || "";
    state.isNewEmptyThread = Boolean(finPayload.is_new_empty ?? true);
    state.chatThreads = Array.isArray(finPayload.chat_threads) ? finPayload.chat_threads : [];
    if (Array.isArray(finPayload.degraded_models)) state.degradedModels = finPayload.degraded_models;
    state.contextHealth = finPayload.context_health || null;
  } else {
    state.activeConversation = {
      id: newCid,
      short_id: newCid.slice(0, 8),
      title: "Phiên mới kế thừa",
      rel_path: `brain/${newCid.slice(0, 8)}…/transcript.jsonl`,
    };
    state.pinStatus = "pinned";
    state.sessionContext = {
      workspace_roots: Array.isArray(finPayload?.workspace_roots) ? finPayload.workspace_roots : wsRoots,
      active_document: "",
      cursor_line: null,
      artifacts: [],
      recent_steps: [],
      tasks: [],
    };
    state.activeThreadId = "";
    state.isNewEmptyThread = true;
    state.chatThreads = [];
  }

  await saveViewPin();
  closeCompactModal();
  render();
  scrollChatToBottom();
  showToast(`Đã sang phiên mới #${newCid.slice(0, 8)} kèm bàn giao ngữ cảnh!`);

  if (actionSpec?.kind === "direct_chat") {
    const isReady = Boolean(finPayload?.ready && finPayload.active_conversation?.id);
    await sendDirectChat({
      text: isReady ? actionSpec.text : `${handoverMd}\n\n---\n\n${actionSpec.text}`,
      attachments: actionSpec.attachments || [],
      skipAdvisorGate: Boolean(actionSpec.skipAdvisorGate),
      skipCompactGate: true,
      forceStandaloneOnce: !isReady,
    });
  }
}

function renderCompactModal() {
  const wrap = el("compactGuardModal");
  if (!wrap) return;
  const modal = state.compactModal;
  if (!modal) {
    wrap.className = "compact-modal-backdrop";
    wrap.innerHTML = "";
    return;
  }
  const ch = modal.health || state.contextHealth || {};
  const pct = Math.min(100, Math.max(0, Number(ch.usage_pct || 0)));
  const estK = Math.round(Number(ch.estimated_tokens || 0) / 1000);
  const ceilK = Math.round(Number(ch.ceiling_tokens || 400000) / 1000);
  const isCrit = ch.level === "critical";
  const barColor = isCrit ? "#ef4444" : "#f59e0b";
  const hasAction = Boolean(modal.actionSpec);

  wrap.className = "compact-modal-backdrop open";
  if (modal.mode === "confirm") {
    wrap.innerHTML = `
      <div class="compact-modal">
        <div class="compact-modal-head ${isCrit ? "critical" : ""}">
          ${ICON_ALERT}
          <span>Sắp đầy ngữ cảnh Antigravity (${escapeHtml(String(Math.round(pct)))}%)</span>
        </div>
        <div class="compact-meter-track">
          <div class="compact-meter-fill" style="width:${pct}%;background:${barColor}"></div>
        </div>
        <p class="compact-modal-desc">
          Phiên hiện tại đã dùng khoảng <strong>~${escapeHtml(String(estK))}k / ${escapeHtml(String(ceilK))}k tokens</strong>
          (${escapeHtml(String(ch.active_steps || 0))} bước kể từ lần nén trước), vượt ngưỡng cảnh báo <strong>${escapeHtml(String(ch.threshold_pct || state.prefs.compact_threshold_pct || 75))}%</strong>.
        </p>
        <p class="compact-modal-note">
          Tạo <strong>phiên Antigravity mới (0% bloat)</strong> cùng Project, tự động mang theo bản bàn giao gọn (đã ẩn secret) và workspace${hasAction ? " rồi <strong>chạy tiếp ngay</strong> yêu cầu vừa nhập" : ""}.
        </p>
        <div class="compact-modal-actions">
          <button type="button" id="btnCancelCompactModal" class="btn-compact-secondary">Hủy</button>
          ${hasAction ? `<button type="button" id="btnSkipCompactOnce" class="btn-compact-secondary">Bỏ qua, chạy ở phiên cũ</button>` : ""}
          <button type="button" id="btnConfirmCompactRun" class="btn-compact-primary">${hasAction ? "Sang phiên mới & chạy tiếp" : "Tạo phiên mới kế thừa"}</button>
        </div>
      </div>
    `;
    el("btnCancelCompactModal").onclick = () => closeCompactModal();
    el("btnConfirmCompactRun").onclick = () => executeConfirmedNewSessionHandover();
    const btnSkip = el("btnSkipCompactOnce");
    if (btnSkip) {
      btnSkip.onclick = async () => {
        const pendingAction = modal.actionSpec;
        state.snoozedCheckpointCount = Number(ch.checkpoint_count ?? 0);
        closeCompactModal();
        await runQueuedCompactAction(pendingAction);
      };
    }
  } else if (modal.mode === "working") {
    wrap.innerHTML = `
      <div class="compact-modal">
        <div class="compact-modal-head">
          <span class="spin-spark">${ICON_SPARK}</span>
          <span>Đang chuyển sang phiên mới gọn...</span>
        </div>
        <div class="compact-meter-track">
          <div class="compact-meter-fill" style="width:${pct}%;background:${barColor}"></div>
        </div>
        <p class="compact-modal-note">${escapeHtml(modal.statusText || "Đang đóng gói ngữ cảnh & tạo phiên mới...")}</p>
        <div class="compact-modal-actions">
          <button type="button" id="btnCancelCompactModal" class="btn-compact-secondary">Đóng</button>
        </div>
      </div>
    `;
    el("btnCancelCompactModal").onclick = () => closeCompactModal();
  } else {
    wrap.innerHTML = `
      <div class="compact-modal">
        <div class="compact-modal-head">
          ${ICON_ALERT}
          <span>Cần dán bản bàn giao thủ công</span>
        </div>
        <p class="compact-modal-note">${escapeHtml(modal.statusText || "Đã chép sẵn bản bàn giao vào Clipboard. Hãy bấm + New Conversation rồi nhấn Ctrl+V và Enter.")}</p>
        <div class="compact-modal-actions">
          <button type="button" id="btnCancelCompactModal" class="btn-compact-secondary">Đóng</button>
          ${hasAction ? `<button type="button" id="btnRunNowWithoutWait" class="btn-compact-primary">Chạy ở phiên hiện tại</button>` : ""}
        </div>
      </div>
    `;
    el("btnCancelCompactModal").onclick = () => closeCompactModal();
    const btnRunNow = el("btnRunNowWithoutWait");
    if (btnRunNow) {
      btnRunNow.onclick = async () => {
        const pendingAction = modal.actionSpec;
        state.snoozedCheckpointCount = Number(ch.checkpoint_count ?? 0);
        closeCompactModal();
        await runQueuedCompactAction(pendingAction);
      };
    }
  }
}

async function sendDirectChat(overridePayload = null) {
  const input = el("promptInput");
  if (state.busyChat) return;

  const isOverride = Boolean(overridePayload && typeof overridePayload.text === "string");
  if (!isOverride && !input) return;
  const text = isOverride ? overridePayload.text.trim() : input.value.trim();
  if (!text) return;

  const rawAttachments = isOverride
    ? (Array.isArray(overridePayload.attachments) ? overridePayload.attachments : [])
    : state.pendingAttachments;
  if (!overridePayload?.skipAdvisorGate) {
    const gatedAdv = await maybeGateWithAdvisor({
      kind: "direct_chat",
      text,
      attachments: rawAttachments.map((a) => ({ ...a })),
      clearComposer: !isOverride,
    });
    if (gatedAdv) return;
  }
  if (!overridePayload?.skipCompactGate) {
    const gated = await maybeGateWithCompact({
      kind: "direct_chat",
      text,
      attachments: rawAttachments.map((a) => ({ ...a })),
      clearComposer: !isOverride,
    });
    if (gated) return;
  }
  const attachmentsPayload = rawAttachments.map((a) => ({
    kind: a.kind,
    target: a.target,
    root: a.root || "",
    label: a.label || a.target,
    subkind: a.subkind || "",
    title: a.title || "",
    excerpt: a.excerpt || "",
    mime_type: a.mime_type || "",
    transport: a.transport || "text",
  }));

  const userTs = Date.now();
  const requestId =
    "req_" + userTs.toString(36) + "_" + Math.random().toString(36).slice(2, 8);

  if (!isOverride && input) {
    input.value = "";
    autoGrow(input);
    state.pendingAttachments = [];
  }
  state.atPickerOpen = false;
  state.editingMsgIdx = -1;
  state.editingMsgText = "";
  state.preSendCount = state.messages.length;
  state.pendingUserTs = userTs;
  state.messages.push({
    role: "user",
    text,
    ts: userTs,
    attachments: rawAttachments.map((a) => ({ ...a })),
  });
  resetLiveTurnState();
  state.busyChat = true;
  state.busyStage = "Đang chuẩn bị ngữ cảnh...";
  state.busyStartedAt = Date.now();
  state.activeJobId = "";
  startBusyTimer();
  render();
  scrollChatToBottom();

  const forceStandaloneOnce = Boolean(overridePayload?.forceStandaloneOnce);
  const effectiveSync = forceStandaloneOnce ? false : Boolean(state.syncTranscript);
  const chatArgs = {
    message: text,
    model: state.prefs.selected_model,
    thinking_level: state.prefs.thinking_level,
    sync_transcript: effectiveSync,
    conversation_id: effectiveSync ? state.pinnedConversationId || "" : "",
    attachments: attachmentsPayload,
    request_id: requestId,
    client_ts: userTs,
    output_contract: String(overridePayload?.output_contract || ""),
    resume_checkpoint_id: String(overridePayload?.resume_checkpoint_id || ""),
    fallback_to_auto: Boolean(overridePayload?.fallback_to_auto),
  };

  try {
    let startRes = null;
    let useLegacySync = false;
    for (let attempt = 0; attempt < 2; attempt += 1) {
      try {
        startRes = await callTool("app_start_direct_chat", chatArgs, 45000);
        break;
      } catch (startErr) {
        const em = String(startErr?.message || startErr || "");
        if (/not found|method not found|-32601|unknown tool/i.test(em)) {
          useLegacySync = true;
          break;
        }
        if (attempt === 0) {
          await new Promise((r) => setTimeout(r, 400));
          continue;
        }
        throw startErr;
      }
    }

    if (useLegacySync) {
      state.busyStage = "Đang suy luận trên Gemini Web...";
      updateBusyIndicator();
      const { request_id: _omitReqId, client_ts: _omitTs, ...legacyArgs } = chatArgs;
      const legacyRes = await callTool("app_direct_chat", legacyArgs, 1800000);
      const legacyPayload = parseStructured(legacyRes);
      if (legacyPayload?.ok) {
        applyDirectChatPayload(legacyPayload);
      } else {
        if (Array.isArray(legacyPayload?.ambiguous_candidates)) {
          state.ambiguousCandidates = legacyPayload.ambiguous_candidates;
          state.pinStatus = legacyPayload.pin_status || "ambiguous";
        }
        const errEntry = buildErrorChatEntry(
          legacyPayload?.error || "Không nhận được phản hồi từ Gemini Web.",
          legacyPayload
        );
        state.messages.push(errEntry);
      }
    } else {
      const startPayload = parseStructured(startRes);
      if (!startPayload?.ok || !startPayload.job_id) {
        if (Array.isArray(startPayload?.ambiguous_candidates)) {
          state.ambiguousCandidates = startPayload.ambiguous_candidates;
          state.pinStatus = startPayload.pin_status || "ambiguous";
        }
        state.messages.push(
          buildErrorChatEntry(
            startPayload?.error || "Không thể khởi chạy yêu cầu tới Gemini Web.",
            startPayload
          )
        );
      } else {
        const jobId = startPayload.job_id;
        state.activeJobId = jobId;
        state.busyStage = startPayload.stage || "Đang đọc ngữ cảnh & suy luận trên Gemini Web...";
        updateBusyIndicator();
        await pollDirectChatJob(jobId);
      }
    }
  } catch (err) {
    const rawMsg = err?.message || String(err);
    const timeoutHint = /timed out/i.test(rawMsg)
      ? "\n(Gợi ý: Mở ... → MCP Servers → Refresh gemini-web 1 lần để nạp cơ chế xử lý bất đồng bộ chống timeout mới nhất.)"
      : "";
    state.messages.push(
      buildErrorChatEntry("Lỗi kết nối MCP Server: " + rawMsg + timeoutHint, null)
    );
  } finally {
    stopBusyTimer();
    resetLiveTurnState();
    state.busyChat = false;
    state.busyStage = "";
    state.busyStartedAt = 0;
    state.activeJobId = "";
    state.pendingUserTs = 0;
    state.preSendCount = 0;
    render();
    scrollChatToBottom();
  }
}

async function sendTaskToAgent(overrideOpts = null) {
  const input = el("promptInput");
  const isOverride = Boolean(overrideOpts && typeof overrideOpts.text === "string");
  if (!isOverride && !input) return;
  const text = isOverride ? overrideOpts.text.trim() : input.value.trim();
  if (!text) {
    showToast("Nhập yêu cầu trước khi giao Agent", true);
    return;
  }
  if (!overrideOpts?.skipAdvisorGate) {
    const gatedAdv = await maybeGateWithAdvisor({
      kind: "send_agent",
      text,
      clearComposer: !isOverride,
    });
    if (gatedAdv) return;
  }
  if (!overrideOpts?.skipCompactGate) {
    const gated = await maybeGateWithCompact({
      kind: "send_agent",
      text,
      clearComposer: !isOverride,
    });
    if (gated) return;
  }
  const shouldClear = isOverride ? Boolean(overrideOpts.clearComposer) : true;
  const cidNote = state.pinnedConversationId
    ? `, \`conversation_id="${state.pinnedConversationId}"\``
    : "";
  try {
    const res = await app.sendMessage({
      role: "user",
      content: [
        {
          type: "text",
          text: `${buildPermissionAwareDirective(cidNote)}\n\nYêu cầu:\n${text}`,
        },
      ],
    });
    if (res?.isError) {
      showToast("Host từ chối gửi tin nhắn vào cuộc trò chuyện", true);
    } else {
      if (shouldClear && input) {
        input.value = "";
        autoGrow(input);
      }
      showToast("Đã gửi yêu cầu sang Agent Antigravity");
    }
  } catch (err) {
    showToast("Lỗi gửi Agent: " + (err?.message || err), true);
  }
}

async function resumeFromCheckpoint(checkpointId, fallbackToAuto = true) {
  const cpId = String(checkpointId || "").trim();
  if (!cpId) return;
  await sendDirectChat({
    text: `Tiếp tục từ checkpoint #${cpId}`,
    attachments: [],
    resume_checkpoint_id: cpId,
    fallback_to_auto: Boolean(fallbackToAuto),
    skipAdvisorGate: true,
    skipCompactGate: true,
  });
}

async function requestWebPatchConversion(sourceText) {
  const src = String(sourceText || "").trim();
  if (!src) return;
  const snippet = src.length > 6000 ? src.slice(0, 6000) + "\n...[đã rút gọn]" : src;
  const prompt =
    "Hãy chuyển nội dung thiết kế/dàn ý dưới đây thành bản patch áp trực tiếp cho Antigravity (Hands): " +
    "liệt kê rõ file đích, xuất khối ```diff (unified diff) hoặc code hoàn chỉnh không lược bỏ theo từng file, " +
    "và 1–3 lệnh kiểm chứng tối thiểu.\n\n" +
    snippet;
  await sendDirectChat({
    text: prompt,
    attachments: [],
    output_contract: "patch",
    skipAdvisorGate: true,
    skipCompactGate: true,
  });
}

async function forwardReplyToAgent(replyText, overrideOpts = null) {
  if (!state.hostCaps?.message) return;
  if (!overrideOpts?.skipAdvisorGate) {
    const gatedAdv = await maybeGateWithAdvisor({
      kind: "forward_agent",
      replyText,
    });
    if (gatedAdv) return;
  }
  if (!overrideOpts?.skipCompactGate) {
    const gated = await maybeGateWithCompact({
      kind: "forward_agent",
      replyText,
    });
    if (gated) return;
  }
  try {
    const res = await app.sendMessage({
      role: "user",
      content: [
        {
          type: "text",
          text: `Dưới đây là kết quả/code do Google Gemini Web thiết kế sẵn. Hãy áp dụng trực tiếp vào workspace (chỉ đọc/sửa đúng các file mục tiêu, hạn chế quét lặp file ngoài phạm vi, chạy lệnh kiểm chứng tối thiểu và kiểm tra git status / git diff trước khi báo xong):\n\n${replyText}`,
        },
      ],
    });
    if (res?.isError) {
      showToast("Không thể chuyển sang cuộc trò chuyện", true);
    } else {
      showToast("Đã chuyển kết quả cho Agent ghi file");
    }
  } catch (err) {
    showToast("Lỗi chuyển Agent: " + (err?.message || err), true);
  }
}

function clearConfirmTimer() {
  if (state.confirmClearTimer) {
    clearTimeout(state.confirmClearTimer);
    state.confirmClearTimer = null;
  }
}

function applyThreadState(payload) {
  if (!payload || typeof payload !== "object") return;
  if (typeof payload.active_thread_id === "string") state.activeThreadId = payload.active_thread_id;
  if (typeof payload.is_new_empty === "boolean") state.isNewEmptyThread = payload.is_new_empty;
  if (Array.isArray(payload.chat_threads)) state.chatThreads = payload.chat_threads;
  if (Array.isArray(payload.chat_history)) state.messages = payload.chat_history;
  if ("web_context_health" in payload) {
    state.webContextHealth = payload.web_context_health || null;
  }
}

async function startNewChatThread() {
  if (state.busyHistory) return;
  if (state.activeJobId) {
    await cancelActiveChat();
  }
  stopBusyTimer();
  resetLiveTurnState();
  state.busyChat = false;
  state.busyStage = "";
  state.busyStartedAt = 0;
  state.editingMsgIdx = -1;
  state.editingMsgText = "";
  state.busyHistory = true;
  render();
  try {
    const res = await callTool(
      "app_new_chat_thread",
      {
        conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
        sync_transcript: Boolean(state.syncTranscript),
      },
      25000
    );
    const payload = parseStructured(res);
    if (payload?.ok) {
      applyThreadState(payload);
      state.historyOpen = false;
      showToast("Đã mở cuộc trò chuyện mới (đoạn cũ đã lưu vào Lịch sử)");
    } else {
      showToast(payload?.error || "Không thể tạo cuộc trò chuyện mới", true);
    }
  } catch (err) {
    showToast("Lỗi tạo đoạn chat mới: " + (err?.message || err), true);
  } finally {
    state.busyHistory = false;
    render();
    el("promptInput")?.focus?.();
  }
}

async function switchChatThread(threadId) {
  if (!threadId || state.busyHistory) return;
  if (state.activeJobId) {
    await cancelActiveChat();
  }
  state.busyHistory = true;
  state.editingMsgIdx = -1;
  state.editingMsgText = "";
  renderHistoryDrawer();
  try {
    const res = await callTool(
      "app_select_chat_thread",
      {
        thread_id: threadId,
        conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
        sync_transcript: Boolean(state.syncTranscript),
      },
      25000
    );
    const payload = parseStructured(res);
    if (payload?.ok) {
      applyThreadState(payload);
      state.historyOpen = false;
      showToast("Đã mở lại cuộc trò chuyện từ Lịch sử");
      scrollChatToBottom();
    } else {
      showToast(payload?.error || "Không mở được cuộc trò chuyện", true);
    }
  } catch (err) {
    showToast("Lỗi mở lịch sử: " + (err?.message || err), true);
  } finally {
    state.busyHistory = false;
    render();
  }
}

async function deleteChatThread(threadId = "") {
  if (state.busyHistory) return;
  state.busyHistory = true;
  state.editingMsgIdx = -1;
  state.editingMsgText = "";
  render();
  try {
    const res = await callTool(
      "app_delete_chat_thread",
      {
        thread_id: threadId || state.activeThreadId || "",
        conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
        sync_transcript: Boolean(state.syncTranscript),
        delete_remote: Boolean(state.deleteRemoteSync),
      },
      30000
    );
    const payload = parseStructured(res);
    if (payload?.ok) {
      applyThreadState(payload);
      showToast("Đã xóa cuộc trò chuyện khỏi lịch sử");
    } else {
      showToast(payload?.error || "Không thể xóa cuộc trò chuyện", true);
    }
  } catch (err) {
    showToast("Lỗi xóa lịch sử: " + (err?.message || err), true);
  } finally {
    state.busyHistory = false;
    render();
  }
}

async function triggerClearHistory(scope) {
  if (state.busyHistory) return;
  if (state.confirmClearScope !== scope) {
    clearConfirmTimer();
    state.confirmClearScope = scope;
    state.confirmClearTimer = setTimeout(() => {
      state.confirmClearScope = "";
      renderHistoryDrawer();
    }, 4500);
    renderHistoryDrawer();
    return;
  }
  clearConfirmTimer();
  state.confirmClearScope = "";
  state.busyHistory = true;
  state.editingMsgIdx = -1;
  state.editingMsgText = "";
  renderHistoryDrawer();
  try {
    if (scope === "remote_all") {
      const cids = state.remoteChats.map((c) => c.cid).filter(Boolean);
      const res = await callTool("app_remote_history", { action: "delete_batch", cids }, 60000);
      const p = parseStructured(res);
      if (p?.ok) {
        const delSet = new Set(p.deleted || []);
        state.remoteChats = state.remoteChats.filter((c) => !delSet.has(c.cid));
        state.remotePreview = null;
        showToast(`Đã xóa ${delSet.size} cuộc trò chuyện trên Gemini Web`);
      } else {
        showToast(p?.error || "Không thể xóa hàng loạt trên Gemini Web", true);
      }
    } else {
      const res = await callTool(
        "app_clear_chat_history",
        {
          conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
          sync_transcript: Boolean(state.syncTranscript),
          scope,
          delete_remote: Boolean(state.deleteRemoteSync),
        },
        45000
      );
      const p = parseStructured(res);
      if (p?.ok) {
        applyThreadState(p);
        showToast(
          scope === "all"
            ? "Đã xóa toàn bộ lịch sử tất cả phiên"
            : "Đã xóa lịch sử của phiên hiện tại"
        );
      } else {
        showToast(p?.error || "Không thể xóa lịch sử", true);
      }
    }
  } catch (err) {
    showToast("Lỗi xóa lịch sử: " + (err?.message || err), true);
  } finally {
    state.busyHistory = false;
    render();
  }
}

async function loadRemoteHistory() {
  if (state.remoteLoading) return;
  state.remoteLoading = true;
  state.remoteError = "";
  renderHistoryDrawer();
  try {
    const res = await callTool("app_remote_history", { action: "list" }, 30000);
    const p = parseStructured(res);
    if (p?.ok) {
      state.remoteChats = Array.isArray(p.remote_chats) ? p.remote_chats : [];
    } else {
      state.remoteError = p?.error || "Không tải được lịch sử trên Gemini Web";
    }
  } catch (err) {
    state.remoteError = err?.message || String(err);
  } finally {
    state.remoteLoading = false;
    renderHistoryDrawer();
  }
}

async function previewRemoteChat(cid) {
  if (!cid || state.remoteLoading) return;
  state.remoteLoading = true;
  state.remoteError = "";
  renderHistoryDrawer();
  try {
    const res = await callTool("app_remote_history", { action: "read", cid }, 30000);
    const p = parseStructured(res);
    if (p?.ok) {
      const meta = state.remoteChats.find((c) => c.cid === cid);
      state.remotePreview = {
        cid,
        title: meta?.title || cid,
        turns: Array.isArray(p.turns) ? p.turns : [],
      };
    } else {
      state.remoteError = p?.error || "Không đọc được cuộc trò chuyện này";
    }
  } catch (err) {
    state.remoteError = err?.message || String(err);
  } finally {
    state.remoteLoading = false;
    renderHistoryDrawer();
  }
}

async function deleteRemoteChat(cid) {
  if (!cid || state.busyHistory) return;
  state.busyHistory = true;
  renderHistoryDrawer();
  try {
    const res = await callTool("app_remote_history", { action: "delete", cid }, 25000);
    const p = parseStructured(res);
    if (p?.ok) {
      state.remoteChats = state.remoteChats.filter((c) => c.cid !== cid);
      if (state.remotePreview?.cid === cid) state.remotePreview = null;
      showToast("Đã xóa cuộc trò chuyện trên Gemini Web");
    } else {
      showToast(p?.error || "Không xóa được trên Gemini Web", true);
    }
  } catch (err) {
    showToast("Lỗi xóa Gemini Web: " + (err?.message || err), true);
  } finally {
    state.busyHistory = false;
    renderHistoryDrawer();
  }
}

async function resetChat() {
  await deleteChatThread(state.activeThreadId || "");
}

async function bindWorkspace(wsDir) {
  if (!state.pinnedConversationId) {
    showToast("Cần ghim phiên trước khi gắn workspace", true);
    return;
  }
  state.inspectorLoading = true;
  state.inspectorError = "";
  renderDrawer();
  try {
    const res = await callTool(
      "app_bind_workspace",
      {
        conversation_id: state.pinnedConversationId,
        workspace_dir: wsDir,
      },
      45000
    );
    const payload = parseStructured(res);
    if (payload?.ok) {
      if (payload.session_context) state.sessionContext = payload.session_context;
      state.cachedFiles = [];
      state.cachedFilesCid = "";
      state.dirPath = ".";
      state.dirRoot = "";
      state.dirEntries = [];
      showToast(wsDir ? "Đã gắn workspace cho phiên" : "Đã xóa ghi đè workspace");
      if (state.drawerTab === "files") {
        await inspectSession("dir", ".", "", "");
      }
    } else {
      state.inspectorError = payload?.error || "Không thể cập nhật workspace";
      showToast(state.inspectorError, true);
    }
  } catch (err) {
    state.inspectorError = err?.message || String(err);
    showToast(state.inspectorError, true);
  } finally {
    state.inspectorLoading = false;
    renderTopBar();
    renderDrawer();
  }
}

async function inspectSession(kind, target = "", query = "", root = "") {
  if (!state.pinnedConversationId) return null;
  state.inspectorLoading = true;
  state.inspectorError = "";
  renderDrawer();
  try {
    const res = await callTool(
      "app_inspect_session_context",
      {
        conversation_id: state.pinnedConversationId,
        kind,
        target,
        query,
        root,
      },
      45000
    );
    const payload = parseStructured(res);
    if (!payload?.ok) {
      state.inspectorError = payload?.error || `Không thể đọc ${kind}`;
      return payload;
    }
    if (kind === "dir") {
      state.dirPath = payload.path || ".";
      state.dirRoot = payload.root || root || "";
      state.dirEntries = Array.isArray(payload.entries) ? payload.entries : [];
      state.searchMatches = null;
      if (target === "." && !root) {
        state.cachedFiles = state.dirEntries.filter((e) => e.type === "file");
        state.cachedFilesCid = state.pinnedConversationId;
      }
    } else if (kind === "search") {
      state.searchMatches = Array.isArray(payload.matches) ? payload.matches : [];
    } else if (["artifact", "step", "task", "file", "git_status", "git_diff"].includes(kind)) {
      state.inspectorPreview = {
        kind,
        title:
          kind === "file"
            ? `${payload.root ? payload.root + "/" : ""}${payload.path} (L${payload.start_line}-${payload.end_line}/${payload.total_lines})`
            : kind === "step"
              ? `Step #${payload.step_index} (${payload.source || "log"})`
              : kind === "git_status"
                ? `Git Status (${(payload.roots || []).join(", ")})`
                : kind === "git_diff"
                  ? `Git Diff ${payload.path || payload.root || ""}`
                  : payload.name || target,
        content: payload.content || "(trống)",
        truncated: Boolean(payload.truncated),
      };
    }
    return payload;
  } catch (err) {
    state.inspectorError = err?.message || String(err);
    return null;
  } finally {
    state.inspectorLoading = false;
    renderDrawer();
  }
}

async function ensureAtPickerFiles() {
  const cid = state.pinnedConversationId;
  if (!cid || !state.syncTranscript) return;
  if (state.cachedFilesCid === cid && state.cachedFiles.length > 0) return;
  try {
    const res = await callTool(
      "app_inspect_session_context",
      {
        conversation_id: cid,
        kind: "dir",
        target: ".",
        query: "",
        root: "",
      },
      45000
    );
    const payload = parseStructured(res);
    if (payload?.ok && Array.isArray(payload.entries)) {
      state.cachedFiles = payload.entries.filter((e) => e.type === "file");
      state.cachedFilesCid = cid;
      if (state.atPickerOpen) renderAtPicker();
    }
  } catch {}
}

async function loadContextCatalog(category = "summary", { query = "", refreshDrive = false } = {}) {
  const cat = String(category || "summary").toLowerCase();
  state.ctxLoading = true;
  state.ctxError = "";
  if (state.atPickerOpen) renderAtPicker();
  try {
    const res = await callTool(
      "app_context_catalog",
      {
        category: cat,
        conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
        sync_transcript: Boolean(state.syncTranscript),
        query: String(query || ""),
        path: ".",
        root: "",
        refresh_drive: Boolean(refreshDrive),
      },
      25000
    );
    const payload = parseStructured(res);
    if (!payload?.ok) {
      state.ctxError = payload?.error || "Không thể nạp danh mục ngữ cảnh";
      return payload;
    }
    if (payload.drive_status && typeof payload.drive_status === "object") {
      state.ctxDriveStatus = payload.drive_status;
    }
    if (Array.isArray(payload.workspace_roots)) {
      state.ctxWorkspaceRoots = payload.workspace_roots;
    }
    if (payload.counts && typeof payload.counts === "object") {
      state.ctxCounts = payload.counts;
    }
    if (cat !== "summary") {
      state.ctxItems = Array.isArray(payload.items) ? payload.items : [];
      if (payload.drive_error) state.ctxError = String(payload.drive_error);
      if (cat === "files") {
        state.cachedFiles = state.ctxItems.filter((it) => it.kind === "file");
        state.cachedFilesCid = state.syncTranscript ? state.pinnedConversationId || "" : "standalone";
      }
    }
    return payload;
  } catch (err) {
    state.ctxError = err?.message || String(err);
    return null;
  } finally {
    state.ctxLoading = false;
    if (state.atPickerOpen) renderAtPicker();
  }
}

async function handleLocalContextFiles(fileList) {
  const files = Array.from(fileList || []);
  if (!files.length) return;
  for (const file of files) {
    if (file.size > 12 * 1024 * 1024) {
      showToast(`File ${file.name} vượt quá 12 MB`, true);
      continue;
    }
    try {
      const b64 = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ""));
        reader.onerror = () => reject(reader.error || new Error("Không đọc được file"));
        reader.readAsDataURL(file);
      });
      const res = await callTool(
        "app_stage_context_upload",
        {
          filename: file.name,
          content_base64: b64,
          mime_type: file.type || "",
          conversation_id: state.syncTranscript ? state.pinnedConversationId || "" : "",
          sync_transcript: Boolean(state.syncTranscript),
        },
        45000
      );
      const payload = parseStructured(res);
      if (!payload?.ok || !payload.upload_id) {
        showToast(payload?.error || `Tải lên ${file.name} thất bại`, true);
        continue;
      }
      addPendingAttachment({
        kind: "local_upload",
        target: payload.upload_id,
        root: "",
        label: payload.label || file.name,
        mime_type: payload.mime_type || file.type || "",
        transport: payload.transport || (payload.binary ? "files" : "text"),
        size: payload.size_bytes || file.size,
      });
      showToast(`Đã đính kèm ${payload.label || file.name}`);
    } catch (err) {
      showToast(`Lỗi tải file: ${err?.message || err}`, true);
    }
  }
  state.atPickerOpen = false;
  renderAtPicker();
}

function addPendingAttachment(item) {
  if (!item || !item.kind || !item.target) return;
  const exists = state.pendingAttachments.some(
    (a) => a.kind === item.kind && a.target === item.target && (a.root || "") === (item.root || "")
  );
  if (exists) {
    showToast("Tài liệu này đã được đính kèm");
    return;
  }
  if (state.pendingAttachments.length >= 8) {
    showToast("Tối đa 8 mục đính kèm mỗi lượt", true);
    return;
  }
  state.pendingAttachments.push({
    kind: item.kind,
    target: item.target,
    root: item.root || "",
    label: item.label || item.target,
    subkind: item.subkind || "",
    title: item.title || "",
    excerpt: item.excerpt || "",
    mime_type: item.mime_type || "",
    transport: item.transport || (item.binary ? "files" : "text"),
    size: Number(item.size || 0) || undefined,
  });
  renderComposerAttachments();
}

function scrollChatToBottom() {
  requestAnimationFrame(() => {
    const list = el("chatList");
    if (list) list.scrollTop = list.scrollHeight;
  });
}

function autoGrow(textarea) {
  textarea.style.height = "auto";
  textarea.style.height = Math.min(140, Math.max(38, textarea.scrollHeight)) + "px";
}

function renderQuotaRow(title, win, resetMode) {
  const hasPct = typeof win?.left_pct === "number";
  const pctText = hasPct ? `${win.left_pct}%` : "—";
  const resetText = formatResetVi(win?.reset_at, resetMode);
  const barWidth = hasPct ? Math.max(0, Math.min(100, win.left_pct)) : 0;
  const color = ringColor(hasPct ? win.left_pct : null);
  return `
    <div class="quota-row">
      <div class="quota-meta">
        <div class="quota-title">${escapeHtml(title)}</div>
        <div class="quota-reset">${escapeHtml(resetText)}</div>
        <div class="bar-track"><div class="bar-fill" style="width:${barWidth}%;background:${color}"></div></div>
      </div>
      <div class="quota-right">
        <span class="quota-pct">${escapeHtml(pctText)}</span>
        ${renderRing(hasPct ? win.left_pct : null)}
      </div>
    </div>
  `;
}

function renderQuotaFooter() {
  const parts = [];
  if (state.authSource) {
    const src = state.authSource.toLowerCase();
    if (src.includes("firefox")) parts.push("Firefox Auto-Cookie");
    else if (src.includes("edge")) parts.push("Edge Auto-Cookie");
    else if (src.includes("chrome")) parts.push("Chrome Auto-Cookie");
    else parts.push(state.authSource);
  }
  const q = state.quotas || {};
  const bucketLabels = [];
  for (const [k, v] of Object.entries(q)) {
    if (v && typeof v.remaining === "number" && typeof v.total === "number") {
      const label = k.includes("11") ? "Flash" : k.includes("4") ? "Pro" : k;
      bucketLabels.push(`${label} ${v.remaining}/${v.total}`);
    }
  }
  if (bucketLabels.length) parts.push(`Credits: ${bucketLabels.join(" · ")}`);
  if (state.lastUpdated) parts.push(state.lastUpdated);
  return parts.map(escapeHtml).join(" · ") || "Sẵn sàng";
}

function renderTopBar() {
  const topBar = el("topBar");
  if (!topBar) return;

  const isConnected = state.status === "connected";
  const dotCls = isConnected
    ? "dot-ok"
    : state.status === "loading" || state.status === "initializing"
      ? "dot-wait"
      : "dot-err";
  const dotTitle = isConnected
    ? "Đã kết nối"
    : state.status === "initializing"
      ? "Đang khởi tạo phiên Gemini Web..."
      : state.error || "Chưa kết nối";

  const ac = state.activeConversation;
  const isPinned = Boolean(state.syncTranscript && ac && ac.id === state.pinnedConversationId);
  const wsRoots = state.sessionContext?.workspace_roots || [];
  const artifactsCount =
    (state.sessionContext?.artifacts?.length || 0) + wsRoots.length;

  let pillCls = "session-pill";
  let pillIcon = ICON_LOCK;
  let pillText = "Chọn phiên";
  let wsBadgeHtml = "";

  if (!state.syncTranscript) {
    pillIcon = ICON_TERMINAL;
    pillText = "Chat độc lập";
  } else if (isPinned) {
    pillCls += " pinned";
    pillIcon = ICON_LOCK;
    pillText = `#${ac.short_id} · ${ac.title}`;
    if (state.pinSource === "handover") {
      wsBadgeHtml = `<span class="handover-mini-badge" title="Phiên mới kế thừa ngữ cảnh gọn từ phiên cũ">Phiên mới kế thừa</span>`;
    } else if (wsRoots.length > 0) {
      wsBadgeHtml = `<span class="ws-mini-badge" title="${escapeHtml(wsRoots.join(", "))}">${escapeHtml(leafName(wsRoots[0]))}${wsRoots.length > 1 ? ` +${wsRoots.length - 1}` : ""}</span>`;
    }
  } else {
    pillCls += " warn";
    pillIcon = ICON_ALERT;
    pillText = state.pinStatus === "ambiguous" ? "Chọn phiên (trùng)" : "Chọn phiên";
  }

  const weeklyPct = state.usageSummary?.weekly?.left_pct;
  const tierShort = (state.usageSummary?.tier_label || "Gemini")
    .replace(/Google\s+AI\s+/i, "")
    .replace(/Google\s+/i, "");
  const quotaLabel =
    typeof weeklyPct === "number" ? `${tierShort} · ${weeklyPct}%` : tierShort;

  const showFollowHost = state.syncTranscript && state.pinSource === "manual";
  const pillOn = Boolean(state.prefs.attach_pill);
  const normPerm = normalizePillPermission(state.prefs.pill_permission);
  const tierMeta = TIER_META_LOCAL[normPerm];
  const pillBadgeHtml = pillOn
    ? `<span class="pill-tier-badge pill-tier-${escapeHtml(normPerm)}" title="${escapeHtml(tierMeta.label)} · ${escapeHtml(tierMeta.brain_owner)}">Pill: ${escapeHtml(tierMeta.topbar_badge)}</span>`
    : "";

  topBar.innerHTML = `
    <div class="brand">
      <span class="brand-logo">${ICON_SPARK}</span>
      <span class="brand-title">Gemini Web</span>
      <span id="statusDot" class="dot ${dotCls}" title="${escapeHtml(dotTitle)}"></span>
    </div>
    <button type="button" id="btnSessionPill" class="${pillCls}" title="Mở Context Inspector & thông tin phiên">
      ${pillIcon}
      <span class="session-pill-text">${escapeHtml(pillText)}</span>
      ${wsBadgeHtml}
    </button>
    <div class="topbar-actions">
      ${showFollowHost ? `<button type="button" id="btnFollowHost" class="top-btn top-btn-follow" title="Bật lại tự động chuyển phiên theo Host">${ICON_LINK}<span>Theo dõi Host</span></button>` : ""}
      <button type="button" id="btnNewThread" class="top-btn" title="Cuộc trò chuyện mới (lưu đoạn hiện tại vào Lịch sử — thay cho /compact)">${ICON_PLUS}<span>Mới</span></button>
      <button type="button" id="btnHistoryDrawer" class="top-btn ${state.historyOpen ? "active" : ""}" title="Lịch sử trò chuyện & Xóa lịch sử">${ICON_HISTORY}<span class="count-badge">${state.chatThreads.length}</span></button>
      <button type="button" id="btnContextDrawer" class="top-btn ${state.drawerOpen ? "active" : ""}" title="Context Inspector">
        ${ICON_FOLDER}
        <span class="count-badge">${artifactsCount}</span>
      </button>
      <button type="button" id="btnSettingsPopover" class="top-btn ${state.settingsOpen ? "active" : ""}" title="Quota & Cài đặt">
        ${pillBadgeHtml}
        <span>${escapeHtml(quotaLabel)}</span>
        ${ICON_SLIDERS}
      </button>
    </div>
  `;

  const btnSessionPill = el("btnSessionPill");
  if (btnSessionPill) {
    btnSessionPill.onclick = () => {
      state.drawerOpen = !state.drawerOpen;
      state.historyOpen = false;
      state.settingsOpen = false;
      renderDrawer();
      renderHistoryDrawer();
      renderSettingsPopover();
      renderTopBar();
    };
  }
  const btnNewThread = el("btnNewThread");
  if (btnNewThread) {
    btnNewThread.onclick = () => startNewChatThread();
  }
  const btnHistoryDrawer = el("btnHistoryDrawer");
  if (btnHistoryDrawer) {
    btnHistoryDrawer.onclick = () => {
      state.historyOpen = !state.historyOpen;
      state.drawerOpen = false;
      state.settingsOpen = false;
      state.confirmClearScope = "";
      clearConfirmTimer();
      renderDrawer();
      renderHistoryDrawer();
      renderSettingsPopover();
      renderTopBar();
      if (state.historyOpen && state.historyTab === "remote" && state.remoteChats.length === 0) {
        loadRemoteHistory();
      }
    };
  }
  const btnContextDrawer = el("btnContextDrawer");
  if (btnContextDrawer) {
    btnContextDrawer.onclick = () => {
      state.drawerOpen = !state.drawerOpen;
      state.historyOpen = false;
      state.settingsOpen = false;
      renderDrawer();
      renderHistoryDrawer();
      renderSettingsPopover();
      renderTopBar();
    };
  }
  const btnSettingsPopover = el("btnSettingsPopover");
  if (btnSettingsPopover) {
    btnSettingsPopover.onclick = (ev) => {
      ev.stopPropagation();
      state.settingsOpen = !state.settingsOpen;
      renderSettingsPopover();
      renderTopBar();
    };
  }
  const btnFollow = el("btnFollowHost");
  if (btnFollow) {
    btnFollow.onclick = () => followHostTracking();
  }
}

function renderBanners() {
  const verBox = el("versionBanner");
  if (verBox) {
    if (state.bridgeVersion && state.bridgeVersion !== UI_BUNDLE_VERSION) {
      verBox.style.display = "flex";
      verBox.innerHTML = `${ICON_ALERT}<span>Phiên bản Panel (v${escapeHtml(UI_BUNDLE_VERSION)}) lệch với MCP Server (v${escapeHtml(state.bridgeVersion)}) — mở ... → MCP Servers → Refresh gemini-web rồi mở lại tab để đồng bộ.</span>`;
    } else {
      verBox.style.display = "none";
      verBox.innerHTML = "";
    }
  }

  const errBox = el("errorBanner");
  if (errBox) {
    if (state.error) {
      const meta = state.errorMeta || classifyErrorMetaLocal(state.error, null);
      const isAuth = Boolean(meta?.auth_required);
      const loginUrl = String(meta?.login_url || GEMINI_WEB_LOGIN_URL);
      const titleText = String(
        meta?.error_title ||
          (isAuth ? "Phiên đăng nhập Gemini Web đã hết hạn" : "Lỗi kết nối Gemini Web")
      );
      const reasonText = String(state.error || meta?.error_reason || "");
      const hintText = String(meta?.error_hint || "");
      const actionsHtml = isAuth
        ? `
          <button type="button" id="btnLoginGeminiWeb" class="btn-err-primary">${ICON_LINK}<span>Mở Gemini Web để đăng nhập</span></button>
          <button type="button" id="btnReconnectAfterLogin" class="btn-err-secondary" ${state.busyRefresh ? "disabled" : ""}>${ICON_REFRESH}<span>${state.busyRefresh ? "Đang kết nối lại..." : "Đã đăng nhập · Kết nối lại"}</span></button>
          <button type="button" id="btnCopyLoginUrl" class="btn-err-secondary">${ICON_COPY}<span>Chép link</span></button>
        `
        : `
          <button type="button" id="btnReconnectNow" class="btn-err-secondary" ${state.busyRefresh ? "disabled" : ""}>${ICON_REFRESH}<span>${state.busyRefresh ? "Đang kết nối lại..." : "Thử kết nối lại"}</span></button>
        `;

      errBox.className = "error-banner structured";
      errBox.style.display = "flex";
      errBox.innerHTML = `
        <div class="error-banner-head">
          ${ICON_ALERT}
          <span>${escapeHtml(titleText)}</span>
        </div>
        <div class="error-banner-reason">${escapeHtml(reasonText)}</div>
        ${hintText ? `<div class="error-banner-hint">${escapeHtml(hintText)}</div>` : ""}
        <div class="error-banner-actions">${actionsHtml}</div>
      `;

      const btnLogin = el("btnLoginGeminiWeb");
      if (btnLogin) {
        btnLogin.onclick = () => openExternalUrl(loginUrl);
      }
      const btnReconnAuth = el("btnReconnectAfterLogin");
      if (btnReconnAuth) {
        btnReconnAuth.onclick = () => reconnectAndVerifyAuth();
      }
      const btnCopyUrl = el("btnCopyLoginUrl");
      if (btnCopyUrl) {
        btnCopyUrl.onclick = () =>
          copyTextSafe(loginUrl, btnCopyUrl, "Đã sao chép link đăng nhập Gemini Web");
      }
      const btnReconnNow = el("btnReconnectNow");
      if (btnReconnNow) {
        btnReconnNow.onclick = () => refreshStatus(true);
      }
    } else {
      errBox.className = "error-banner";
      errBox.style.display = "none";
      errBox.innerHTML = "";
    }
  }

  const ambBox = el("ambiguityBanner");
  if (!ambBox) return;
  const needPicker =
    state.syncTranscript &&
    state.hasTranscriptFeature &&
    (state.pinStatus === "ambiguous" ||
      state.pinStatus === "unpinned" ||
      !state.activeConversation);

  if (!needPicker) {
    ambBox.style.display = "none";
    ambBox.innerHTML = "";
    return;
  }

  const candidates =
    state.pinStatus === "ambiguous" && state.ambiguousCandidates.length > 0
      ? state.ambiguousCandidates
      : state.recentConversations.slice(0, 6);

  const headText =
    state.pinStatus === "ambiguous"
      ? "Phát hiện nhiều phiên đang hoạt động — chọn đúng phiên để ghim"
      : "Chưa ghim phiên Antigravity — chọn phiên để cấp quyền đọc chỉ-đọc";

  ambBox.style.display = "flex";
  ambBox.innerHTML = `
    <div class="ambiguity-head">
      <span class="ambiguity-head-left">${ICON_ALERT}<span>${escapeHtml(headText)}</span></span>
      <button type="button" id="btnStandaloneMode" class="top-btn">Chat độc lập</button>
    </div>
    <p class="ambiguity-desc">Gemini Web chỉ đọc đúng dữ liệu của phiên bạn chọn nhằm tránh rò rỉ chéo giữa các phiên.</p>
    <div class="candidate-list">
      ${
        candidates.length
          ? candidates
              .map(
                (c) => `
          <button type="button" class="candidate-item" data-pick-cid="${escapeHtml(c.id)}">
            <div class="candidate-top">
              <span class="candidate-id">#${escapeHtml(c.short_id)}</span>
              <span class="candidate-title">${escapeHtml(c.title)}</span>
              ${c.workspace_hint ? `<span class="ws-mini-badge">${escapeHtml(c.workspace_hint)}</span>` : ""}
              <span class="candidate-time">${escapeHtml(c.updated_label || "")}</span>
            </div>
            <div class="candidate-snippet">${escapeHtml(c.last_user_msg || "")}</div>
          </button>
        `
              )
              .join("")
          : `<div class="ambiguity-desc">Chưa tìm thấy phiên Antigravity nào trên máy. Bạn có thể chuyển sang Chat độc lập hoặc làm mới.</div>`
      }
    </div>
  `;

  const btnStandalone = el("btnStandaloneMode");
  if (btnStandalone) {
    btnStandalone.onclick = async () => {
      state.syncTranscript = false;
      await saveViewPin();
      await selectTabConversation("", "manual", true);
      await savePrefs({ sync_transcript: false }, false);
      showToast("Đã chuyển sang chế độ chat độc lập");
    };
  }

  ambBox.querySelectorAll?.("[data-pick-cid]")?.forEach((btn) => {
    btn.onclick = () => selectTabConversation(btn.dataset.pickCid, "auto_viewed");
  });
}

function inspectedIcon(kind) {
  if (kind === "git_status" || kind === "git_diff") return ICON_GIT;
  if (kind === "read_step" || kind === "read_task") return ICON_TERMINAL;
  if (kind === "list_dir" || kind === "search_text") return ICON_FOLDER;
  return ICON_FILE;
}

function renderChatList() {
  const chatList = el("chatList");
  if (!chatList) return;
  _codeBlockStore.length = 0;

  const canMessage = Boolean(state.hostCaps?.message);

  if (!state.messages.length && !state.busyChat) {
    const ac = state.activeConversation;
    const subtitle =
      state.syncTranscript && ac
        ? `Đang ghim phiên #${ac.short_id} (${ac.title}). Gemini Web có quyền đọc chỉ-đọc transcript, artifacts và workspace của riêng phiên này.`
        : "Chat trực tiếp bằng quota Google Gemini Web (0 tốn token Antigravity).";
    chatList.innerHTML = `
      <div class="chat-empty">
        <div class="chat-empty-icon">${ICON_SPARK}</div>
        <div class="chat-empty-title">Bộ phận chat thứ 2 của Antigravity</div>
        <div class="chat-empty-sub">${escapeHtml(subtitle)}</div>
        ${
          state.chatThreads.length > 0
            ? `<button type="button" id="btnEmptyOpenHistory" class="history-empty-btn">${ICON_HISTORY}<span>Mở Lịch sử (${state.chatThreads.length} cuộc trò chuyện đã lưu)</span></button>`
            : ""
        }
      </div>
    `;
    const btnEmptyHist = el("btnEmptyOpenHistory");
    if (btnEmptyHist) {
      btnEmptyHist.onclick = () => {
        state.historyOpen = true;
        state.historyTab = "session";
        state.drawerOpen = false;
        renderDrawer();
        renderHistoryDrawer();
        renderTopBar();
      };
    }
    return;
  }

  chatList.innerHTML =
    state.messages
      .map((msg, idx) => {
        if (msg.role === "user") {
          const attHtml =
            Array.isArray(msg.attachments) && msg.attachments.length
              ? `<div class="msg-attach-row">${msg.attachments
                  .map(
                    (a) =>
                      `<span class="attach-chip">${ICON_FILE}<span>@${escapeHtml(a.kind)}:${escapeHtml(a.target || a.label || "")}</span></span>`
                  )
                  .join("")}</div>`
              : "";
          if (state.editingMsgIdx === idx) {
            return `
              <div class="msg msg-user-wrap msg-editing-wrap">
                ${attHtml}
                <div class="msg-edit-box">
                  <textarea id="inlineEditInput" class="inline-edit-textarea" rows="2">${escapeHtml(state.editingMsgText)}</textarea>
                  <div class="inline-edit-actions">
                    <button type="button" id="btnCancelInlineEdit" class="btn-edit-cancel">Hủy</button>
                    <button type="button" id="btnSubmitInlineEdit" class="btn-edit-submit" ${state.busyChat || state.busyRevert ? "disabled" : ""}>Gửi lại</button>
                  </div>
                </div>
              </div>
            `;
          }
          return `
            <div class="msg msg-user-wrap">
              ${attHtml}
              <div class="msg msg-user">${formatMessageHtml(msg.text)}</div>
              <div class="msg-user-actions">
                <button type="button" class="user-action-btn" data-undo-user="${idx}" title="Hoàn tác từ tin nhắn này và đưa về ô nhập" ${state.busyRevert ? "disabled" : ""}>${ICON_UNDO}<span>Hoàn tác</span></button>
                <button type="button" class="user-action-btn" data-edit-user="${idx}" title="Sửa nội dung và gửi lại từ đây" ${state.busyChat || state.busyRevert ? "disabled" : ""}>${ICON_EDIT}<span>Sửa</span></button>
              </div>
            </div>
          `;
        }

        if (msg.error) {
          const errMeta = classifyErrorMetaLocal(msg.text, msg);
          const errTitleHtml = errMeta.error_title
            ? `<div class="error-meta-title">${ICON_ALERT}<span>${escapeHtml(errMeta.error_title)}</span></div>`
            : "";
          const errHintHtml = errMeta.error_hint
            ? `<div class="error-hint-box">${escapeHtml(errMeta.error_hint)}</div>`
            : "";
          const authLoginUrl = String(errMeta.login_url || GEMINI_WEB_LOGIN_URL);
          const authBtnsHtml = errMeta.auth_required
            ? `<button type="button" class="icon-btn icon-btn-outline btn-msg-login" data-open-login="${escapeHtml(authLoginUrl)}" title="Mở Gemini Web để đăng nhập lại">${ICON_LINK}<span>Đăng nhập Gemini Web</span></button><button type="button" class="icon-btn icon-btn-outline" data-reauth-retry="${idx}" title="Kiểm tra kết nối lại sau khi đăng nhập và thử lại câu hỏi" ${state.busyChat || state.busyRevert || state.busyRefresh ? "disabled" : ""}>${ICON_REFRESH}<span>Đã đăng nhập · Thử lại</span></button>`
            : "";
          const salvageHtml = msg.partial_output
            ? `<div class="checkpoint-salvage-box">
                 <div class="checkpoint-salvage-head">
                   <span>Đã cứu dữ liệu chặng trước (offset ${escapeHtml(String(msg.cursor_offset || msg.partial_output.length))})</span>
                   ${msg.checkpoint_id ? `<span>#${escapeHtml(msg.checkpoint_id)}</span>` : ""}
                 </div>
                 <pre class="checkpoint-salvage-pre">${escapeHtml(String(msg.partial_output).slice(-800))}</pre>
               </div>`
            : "";
          const resumeBtnHtml =
            msg.can_resume && msg.checkpoint_id
              ? `<button type="button" class="icon-btn icon-btn-outline" data-resume-cp="${escapeHtml(msg.checkpoint_id)}" title="Nối tiếp từ checkpoint bằng model Tự động để tránh lặp timeout" ${state.busyChat || state.busyRevert ? "disabled" : ""}><span>Tiếp tục từ checkpoint (Tự động)</span></button>`
              : "";
          return `
            <div class="msg msg-assistant msg-error">
              ${errTitleHtml}
              <div class="md-prose">${escapeHtml(msg.text).replace(/\n/g, "<br>")}</div>
              ${errHintHtml}
              ${salvageHtml}
              <div class="msg-footer">
                ${authBtnsHtml}
                ${resumeBtnHtml}
                <button type="button" class="icon-btn" data-retry="${idx}" title="Thử lại câu hỏi này" ${state.busyChat || state.busyRevert ? "disabled" : ""}>${ICON_REFRESH}<span>Thử lại</span></button>
                <span class="msg-meta">Lỗi xử lý</span>
              </div>
            </div>
          `;
        }

        const thoughtLabel =
          Number(msg.thinking_sec) > 0
            ? `Thought · ${Number(msg.thinking_sec)}s`
            : "Thought · Gemini Web";
        const thoughtHtml = msg.thoughts
          ? `
            <details class="thought-block">
              <summary class="thought-summary">
                ${ICON_BRAIN}
                <span>${escapeHtml(thoughtLabel)}</span>
                <span class="thought-chevron">${ICON_CHEVRON}</span>
              </summary>
              <div class="thought-body">${escapeHtml(msg.thoughts)}</div>
            </details>
          `
          : "";

        const inspectedChips = [];
        if (msg.synced_turns > 0) {
          inspectedChips.push(
            `<span class="inspected-card ok">${ICON_FILE}<span class="inspected-text">Read transcript.jsonl (+${Number(msg.synced_turns)} turns)</span></span>`
          );
        }
        if (Array.isArray(msg.inspected_items)) {
          for (const item of msg.inspected_items) {
            const okCls = item?.ok === false ? "fail" : "ok";
            const label = item?.summary || `${item?.kind || "read"} ${item?.target || ""}`;
            inspectedChips.push(
              `<span class="inspected-card ${okCls}">${inspectedIcon(item?.kind)}<span class="inspected-text">${escapeHtml(label)}</span></span>`
            );
          }
        }
        const inspectedHtml = inspectedChips.length
          ? `<div class="inspected-list">${inspectedChips.join("")}</div>`
          : "";

        const validCitations = Array.isArray(msg.citations)
          ? msg.citations.filter((c) => c && (c.title || c.url))
          : [];
        const citationsHtml = validCitations.length
          ? `<div class="citations-row">${validCitations
              .map((c) => {
                const url = String(c.url || "").trim();
                const label = c.title || url || `#${c.id || ""}`;
                if (/^https?:\/\//i.test(url)) {
                  return `<a href="#" class="citation-pill" data-ext-link="${escapeHtml(url)}" title="${escapeHtml(url)}">${ICON_LINK}<span>${escapeHtml(label)}</span></a>`;
                }
                return `<span class="citation-pill">${ICON_LINK}<span>${escapeHtml(label)}</span></span>`;
              })
              .join("")}</div>`
          : "";

        const modelLabel = msg.fallback_from
          ? `${modelMeta(msg.model).short} (dự phòng từ ${modelMeta(msg.fallback_from).short})`
          : modelMeta(msg.model).short;
        const metaParts = [
          modelLabel,
          effortMeta(msg.thinking).label,
          msg.elapsed ? `${msg.elapsed}s` : "",
        ].filter(Boolean);
        const pr =
          msg.patch_readiness && typeof msg.patch_readiness === "object"
            ? msg.patch_readiness
            : analyzeReplyPatchReadinessLocal(msg.text);
        const patchBadgeHtml =
          pr.readiness === "patch_ready"
            ? `<span class="patch-badge ready" title="Có diff/code áp trực tiếp">Patch sẵn sàng</span>`
            : pr.readiness === "outline_only"
              ? `<span class="patch-badge outline" title="Mới là dàn ý — nên yêu cầu xuất Patch/Diff trước khi giao Agent">Dàn ý</span><button type="button" class="icon-btn icon-btn-outline" data-convert-patch="${idx}" title="Yêu cầu Gemini Web chuyển dàn ý này thành Unified Diff / code áp trực tiếp (0 tốn token AGY)" ${state.busyChat ? "disabled" : ""}><span>Xuất Patch</span></button>`
              : "";

        const resumedBadgeHtml = msg.resumed_from_checkpoint
          ? `<span class="patch-badge ready" title="Đã nối tiếp không lặp từ checkpoint">Nối tiếp #${escapeHtml(msg.resumed_from_checkpoint)}</span>`
          : "";

        return `
          <div class="msg msg-assistant">
            ${thoughtHtml}
            ${inspectedHtml}
            <div class="md-prose">${renderMarkdown(msg.text)}</div>
            ${citationsHtml}
            <div class="msg-footer">
              <button type="button" class="icon-btn" data-copy="${idx}" title="Sao chép phản hồi">${ICON_COPY}<span>Copy</span></button>
              <button type="button" class="icon-btn" data-retry="${idx}" title="Thử lại câu hỏi này với model/thinking hiện tại" ${state.busyChat || state.busyRevert ? "disabled" : ""}>${ICON_REFRESH}<span>Thử lại</span></button>
              ${resumedBadgeHtml}
              ${patchBadgeHtml}
              ${canMessage ? `<button type="button" class="icon-btn icon-btn-outline" data-forward="${idx}" title="Chuyển kết quả cho Agent ghi file">${ICON_SEND_FILE}<span>Gửi Agent ghi file</span></button>` : ""}
              <span class="msg-meta">${escapeHtml(metaParts.join(" · "))}</span>
            </div>
          </div>
        `;
      })
      .join("") +
    (state.busyChat
      ? (() => {
          const elapsed = state.busyStartedAt
            ? Math.max(0, Math.floor((Date.now() - state.busyStartedAt) / 1000))
            : 0;
          const hasStreamText = Boolean(String(state.livePartialText || "").trim());
          const hasLiveThoughts = Boolean(String(state.livePartialThoughts || "").trim());
          const showLiveThought = hasLiveThoughts || state.livePhase === "thinking";
          const thinkSec =
            hasStreamText && state.liveThinkingSec > 0
              ? state.liveThinkingSec
              : Math.max(state.liveThinkingSec || 0, elapsed);
          const liveThoughtLabel = hasStreamText
            ? (thinkSec > 0 ? `Thought · ${thinkSec}s` : "Thought · Gemini Web")
            : (thinkSec > 0 ? `Thinking ${thinkSec}s` : "Thinking...");
          const liveThoughtHtml = showLiveThought
            ? `
              <details id="liveThoughtDetails" class="thought-block thought-live"${state.liveThoughtOpen ? " open" : ""}>
                <summary class="thought-summary">
                  ${ICON_BRAIN}
                  <span id="liveThoughtLabel">${escapeHtml(liveThoughtLabel)}</span>
                  <span class="thought-chevron">${ICON_CHEVRON}</span>
                </summary>
                <div class="thought-body">${escapeHtml(hasLiveThoughts ? state.livePartialThoughts : "Đang suy luận sâu trên Google Gemini Web...")}</div>
              </details>
            `
            : "";

          const liveChips = [];
          if (state.liveSyncedTurns > 0) {
            liveChips.push(
              `<span class="inspected-card ok">${ICON_FILE}<span class="inspected-text">Read transcript.jsonl (+${Number(state.liveSyncedTurns)} turns)</span></span>`
            );
          }
          if (Array.isArray(state.liveInspectedItems)) {
            for (const item of state.liveInspectedItems) {
              const okCls = item?.ok === false ? "fail" : "ok";
              const label = item?.summary || `${item?.kind || "read"} ${item?.target || ""}`;
              liveChips.push(
                `<span class="inspected-card ${okCls}">${inspectedIcon(item?.kind)}<span class="inspected-text">${escapeHtml(label)}</span></span>`
              );
            }
          }
          const liveInspectedHtml = liveChips.length
            ? `<div class="inspected-list">${liveChips.join("")}</div>`
            : "";

          const liveProseHtml = hasStreamText
            ? `<div class="md-prose">${renderMarkdown(state.livePartialText)}</div>`
            : "";

          return `<div class="msg msg-assistant msg-live">${liveThoughtHtml}${liveInspectedHtml}${liveProseHtml}<div class="msg-loading-row"><span class="spin-spark">${ICON_SPARK}</span><span id="busyStatusText">${escapeHtml(state.busyStage || "Đang đọc ngữ cảnh & suy luận trên Gemini Web...")}</span><button type="button" id="btnCancelChat" class="btn-stop-chat" title="Dừng câu hỏi đang xử lý">Dừng</button></div></div>`;
        })()
      : state.messages.length >= 10
        ? `<div class="new-chat-hint-bar"><span>Đoạn chat đã dài (${Math.ceil(state.messages.length / 2)} lượt) — tạo đoạn mới cho gọn (đoạn cũ vẫn lưu trong Lịch sử).</span><button type="button" id="btnHintNewThread" class="top-btn">${ICON_PLUS}<span>Đoạn chat mới</span></button></div>`
        : "");

  const btnHintNew = el("btnHintNewThread");
  if (btnHintNew) {
    btnHintNew.onclick = () => startNewChatThread();
  }

  const liveDetails = el("liveThoughtDetails");
  if (liveDetails) {
    liveDetails.ontoggle = () => {
      state.liveThoughtOpen = Boolean(liveDetails.open);
    };
  }
  const btnCancel = el("btnCancelChat");
  if (btnCancel) {
    btnCancel.onclick = () => cancelActiveChat();
  }
  if (state.busyChat) {
    updateBusyIndicator();
  }

  chatList.querySelectorAll("[data-copy]").forEach((btn) => {
    btn.onclick = async () => {
      const msg = state.messages[Number(btn.dataset.copy)];
      if (!msg) return;
      await copyTextSafe(msg.text, btn, "Đã sao chép phản hồi");
    };
  });

  chatList.querySelectorAll("[data-code-copy]").forEach((btn) => {
    btn.onclick = async () => {
      const code = _codeBlockStore[Number(btn.dataset.codeCopy)];
      if (code == null) return;
      await copyTextSafe(code, btn, "Đã sao chép đoạn code");
    };
  });

  chatList.querySelectorAll("[data-ext-link]").forEach((a) => {
    a.onclick = async (ev) => {
      ev.preventDefault();
      const url = a.dataset.extLink;
      if (!url || !/^https?:\/\//i.test(url)) return;
      await openExternalUrl(url);
    };
  });

  chatList.querySelectorAll("[data-open-login]").forEach((btn) => {
    btn.onclick = () => {
      openExternalUrl(btn.dataset.openLogin || GEMINI_WEB_LOGIN_URL);
    };
  });

  chatList.querySelectorAll("[data-reauth-retry]").forEach((btn) => {
    btn.onclick = async () => {
      const idx = Number(btn.dataset.reauthRetry);
      const ok = await reconnectAndVerifyAuth();
      if (ok) {
        await retryFromAssistantMessage(idx);
      }
    };
  });

  chatList.querySelectorAll("[data-forward]").forEach((btn) => {
    btn.onclick = () => {
      const msg = state.messages[Number(btn.dataset.forward)];
      if (msg) forwardReplyToAgent(msg.text);
    };
  });

  chatList.querySelectorAll("[data-convert-patch]").forEach((btn) => {
    btn.onclick = () => {
      const msg = state.messages[Number(btn.dataset.convertPatch)];
      if (msg) requestWebPatchConversion(msg.text);
    };
  });

  chatList.querySelectorAll("[data-resume-cp]").forEach((btn) => {
    btn.onclick = () => {
      const cpId = btn.dataset.resumeCp;
      if (cpId) resumeFromCheckpoint(cpId, true);
    };
  });

  chatList.querySelectorAll("[data-undo-user]").forEach((btn) => {
    btn.onclick = () => {
      revertToUserMessage(Number(btn.dataset.undoUser), { restoreToComposer: true });
    };
  });

  chatList.querySelectorAll("[data-edit-user]").forEach((btn) => {
    btn.onclick = () => {
      const i = Number(btn.dataset.editUser);
      const target = state.messages[i];
      if (!target || target.role !== "user") return;
      state.editingMsgIdx = i;
      state.editingMsgText = String(target.text || "");
      renderChatList();
      const editInput = el("inlineEditInput");
      if (editInput) {
        autoGrow(editInput);
        editInput.focus?.();
        try {
          editInput.setSelectionRange?.(editInput.value.length, editInput.value.length);
        } catch {}
      }
    };
  });

  chatList.querySelectorAll("[data-retry]").forEach((btn) => {
    btn.onclick = () => {
      retryFromAssistantMessage(Number(btn.dataset.retry));
    };
  });

  const inlineEditEl = el("inlineEditInput");
  if (inlineEditEl) {
    inlineEditEl.addEventListener("input", () => {
      state.editingMsgText = inlineEditEl.value;
      autoGrow(inlineEditEl);
    });
    inlineEditEl.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        e.preventDefault();
        state.editingMsgIdx = -1;
        state.editingMsgText = "";
        renderChatList();
        return;
      }
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submitInlineEdit(state.editingMsgIdx);
      }
    });
  }
  const btnCancelEdit = el("btnCancelInlineEdit");
  if (btnCancelEdit) {
    btnCancelEdit.onclick = () => {
      state.editingMsgIdx = -1;
      state.editingMsgText = "";
      renderChatList();
    };
  }
  const btnSubmitEdit = el("btnSubmitInlineEdit");
  if (btnSubmitEdit) {
    btnSubmitEdit.onclick = () => {
      submitInlineEdit(state.editingMsgIdx);
    };
  }
}

function attachmentIcon(kind) {
  if (kind === "folder") return ICON_FOLDER;
  if (kind === "action") return ICON_SLASH_BOX;
  if (kind === "browser") return ICON_BROWSER;
  if (kind === "drive") return ICON_DRIVE;
  if (kind === "mcp" || kind === "conversation") return ICON_AT;
  if (kind === "step" || kind === "task") return ICON_TERMINAL;
  return ICON_FILE;
}

function renderComposerAttachments() {
  const row = el("composerAttachments");
  if (!row) return;
  if (!state.pendingAttachments.length) {
    row.className = "composer-attachments";
    row.innerHTML = "";
    return;
  }
  row.className = "composer-attachments has-items";
  row.innerHTML = state.pendingAttachments
    .map(
      (a, idx) => `
      <span class="attach-chip" title="${escapeHtml(a.target)}">
        ${attachmentIcon(a.kind)}
        <span>${escapeHtml(a.kind)}:${escapeHtml(a.label || a.target)}</span>
        ${a.transport === "files" ? `<span class="ctx-transport-badge">FILE</span>` : ""}
        <button type="button" class="attach-chip-remove" data-rm-attach="${idx}" title="Gỡ">${ICON_CLOSE}</button>
      </span>
    `
    )
    .join("");
  row.querySelectorAll("[data-rm-attach]").forEach((btn) => {
    btn.onclick = () => {
      const i = Number(btn.dataset.rmAttach);
      state.pendingAttachments.splice(i, 1);
      renderComposerAttachments();
    };
  });
}

function renderComposerToolbar() {
  const mSel = el("composerModelSelect");
  const eSel = el("composerEffortSelect");
  if (mSel) {
    mSel.innerHTML = MODELS.map(
      (m) =>
        `<option value="${escapeHtml(m.id)}" ${state.prefs.selected_model === m.id ? "selected" : ""} ${m.locked ? "disabled" : ""}>${escapeHtml(m.name)}</option>`
    ).join("");
  }
  if (eSel) {
    eSel.innerHTML = EFFORTS.map(
      (e) =>
        `<option value="${escapeHtml(e.id)}" ${state.prefs.thinking_level === e.id ? "selected" : ""}>Thinking: ${escapeHtml(e.label)}</option>`
    ).join("");
  }

  const btnReset = el("btnResetChat");
  if (btnReset) btnReset.innerHTML = `${ICON_TRASH}`;

  const btnAgent = el("btnSendAgent");
  const canMessage = Boolean(state.hostCaps?.message);
  if (btnAgent) {
    btnAgent.style.display = canMessage ? "inline-flex" : "none";
    btnAgent.innerHTML = `${ICON_BOT}<span>Giao Agent</span>`;
  }

  const btnSend = el("btnSendDirect");
  if (btnSend) {
    btnSend.disabled = state.busyChat;
    btnSend.innerHTML = `${ICON_SEND}<span>Gửi</span>`;
  }

  const btnAt = el("btnAttachContext");
  if (btnAt) {
    btnAt.disabled = false;
    btnAt.innerHTML = `${ICON_PLUS}<span>Ngữ cảnh</span>`;
  }

  const btnPatch = el("btnTogglePatchMode");
  if (btnPatch) {
    const patchOn = Boolean(state.prefs.patch_first_mode);
    btnPatch.className = `toolbar-icon-btn btn-patch-toggle${patchOn ? " active" : ""}`;
    btnPatch.setAttribute("aria-pressed", patchOn ? "true" : "false");
    btnPatch.textContent = patchOn ? "Patch: BẬT" : "Patch";
  }
}

async function toggleContextSharedMode(reloadCat = "summary") {
  state.syncTranscript = !state.syncTranscript;
  await saveViewPin();
  await savePrefs({ sync_transcript: state.syncTranscript }, false);
  await selectTabConversation(
    state.syncTranscript ? state.pinnedConversationId || "" : "",
    state.pinSource || "manual",
    true
  );
  showToast(
    state.syncTranscript
      ? "Đã bật dùng chung ngữ cảnh Antigravity"
      : "Đã chuyển sang chế độ Tách riêng (Độc lập)"
  );
  state.ctxCounts = {};
  state.ctxItems = [];
  await loadContextCatalog(reloadCat);
}

function closeContextPicker() {
  state.atPickerOpen = false;
  state.atFilter = "";
  state.atReplaceStart = -1;
  state.ctxView = "menu";
  renderAtPicker();
}

function _applyPickedReplaceIfNeeded() {
  if (state.atReplaceStart >= 0) {
    const input = el("promptInput");
    if (input) {
      const val = input.value;
      const end = input.selectionStart ?? val.length;
      input.value = val.slice(0, state.atReplaceStart) + val.slice(end);
      autoGrow(input);
    }
  }
  closeContextPicker();
}

function renderAtPicker() {
  const pop = el("atPickerPopover");
  if (!pop) return;
  if (!state.atPickerOpen) {
    pop.className = "at-picker";
    pop.innerHTML = "";
    return;
  }

  const shared = Boolean(state.syncTranscript && state.pinnedConversationId);
  const modePillHtml = `<button type="button" id="btnToggleCtxMode" class="ctx-mode-pill ${shared ? "" : "isolated"}" title="Chuyển giữa dùng chung dữ liệu Antigravity và tách riêng độc lập">${shared ? "Dùng chung AGY" : "Tách riêng"}</button>`;
  const driveSt = state.ctxDriveStatus || {};
  const driveConnected = Boolean(driveSt.connected);
  const driveBadgeHtml = `<span class="ctx-drive-badge ${driveConnected ? "connected" : ""}">${escapeHtml(driveConnected ? "Connected" : "Log in")}</span>`;

  pop.className = "at-picker open";

  if (!state.ctxView || state.ctxView === "menu") {
    const c = state.ctxCounts || {};
    pop.innerHTML = `
      <div class="at-picker-head">
        <span>Add Context</span>
        <span style="display:inline-flex;align-items:center;gap:5px">
          ${modePillHtml}
          <button type="button" id="btnCloseAtPicker" class="attach-chip-remove" title="Đóng">${ICON_CLOSE}</button>
        </span>
      </div>
      <div class="ctx-menu-list">
        <button type="button" class="ctx-menu-row" data-ctx-open="files">
          <span class="ctx-menu-icon">${ICON_CLIP}</span>
          <span class="ctx-menu-label">Files</span>
          ${typeof c.files === "number" ? `<span class="ctx-menu-meta">${c.files}</span>` : ""}
        </button>
        <button type="button" class="ctx-menu-row" data-ctx-open="folder">
          <span class="ctx-menu-icon">${ICON_FOLDER}</span>
          <span class="ctx-menu-label">Folder</span>
          ${typeof c.folder === "number" ? `<span class="ctx-menu-meta">${c.folder}</span>` : ""}
        </button>
        <button type="button" class="ctx-menu-row" data-ctx-open="mentions">
          <span class="ctx-menu-icon">${ICON_AT}</span>
          <span class="ctx-menu-label">Mentions</span>
          ${typeof c.mentions === "number" ? `<span class="ctx-menu-meta">${c.mentions}</span>` : ""}
        </button>
        <button type="button" class="ctx-menu-row" data-ctx-open="actions">
          <span class="ctx-menu-icon">${ICON_SLASH_BOX}</span>
          <span class="ctx-menu-label">Actions</span>
          ${typeof c.actions === "number" ? `<span class="ctx-menu-meta">${c.actions}</span>` : ""}
        </button>
        <button type="button" class="ctx-menu-row" data-ctx-open="browser">
          <span class="ctx-menu-icon">${ICON_BROWSER}</span>
          <span class="ctx-menu-label">Browser</span>
          ${typeof c.browser === "number" && c.browser > 0 ? `<span class="ctx-menu-meta">${c.browser}</span>` : ""}
        </button>
        <button type="button" class="ctx-menu-row" data-ctx-open="drive">
          <span class="ctx-menu-icon">${ICON_DRIVE}</span>
          <span class="ctx-menu-label">Drive</span>
          ${driveBadgeHtml}
        </button>
      </div>
    `;
    const btnClose = el("btnCloseAtPicker");
    if (btnClose) btnClose.onclick = () => closeContextPicker();
    const btnMode = el("btnToggleCtxMode");
    if (btnMode) {
      btnMode.onclick = () => toggleContextSharedMode("summary");
    }
    pop.querySelectorAll("[data-ctx-open]").forEach((btn) => {
      btn.onclick = () => {
        const cat = btn.dataset.ctxOpen;
        state.ctxView = cat;
        state.atFilter = "";
        state.ctxItems = [];
        state.ctxError = "";
        renderAtPicker();
        loadContextCatalog(cat);
      };
    });
    return;
  }

  const view = state.ctxView;
  const viewTitles = {
    files: "Files",
    folder: "Folder",
    mentions: "Mentions (@)",
    actions: "Actions (/)",
    browser: "Browser",
    drive: "Google Drive",
  };
  const q = state.atFilter.trim().toLowerCase();
  const baseItems = Array.isArray(state.ctxItems) ? state.ctxItems : [];
  const filtered = q
    ? baseItems.filter((it) =>
        `${it.kind || ""} ${it.label || ""} ${it.target || ""} ${it.description || ""}`
          .toLowerCase()
          .includes(q)
      )
    : baseItems;

  let extraTopHtml = "";
  if (view === "files") {
    extraTopHtml = `
      <div class="ctx-inline-bar">
        <button type="button" id="btnCtxPickLocalFile" class="ctx-action-btn primary">${ICON_PLUS}<span>Chọn file từ máy</span></button>
        <input type="text" id="ctxFilterInput" class="ctx-search-input" style="flex:1" placeholder="Lọc file..." value="${escapeHtml(state.atFilter)}" />
      </div>
    `;
  } else if (view === "folder") {
    extraTopHtml = `
      <div class="ctx-form-box">
        <div class="ctx-inline-bar" style="padding:0">
          <input type="text" id="ctxFolderPathInput" class="ctx-search-input" style="flex:1" placeholder="Gắn thư mục (vd D:\\MyProject)..." />
          <button type="button" id="btnCtxBindFolder" class="ctx-action-btn primary">Gắn</button>
        </div>
        <input type="text" id="ctxFilterInput" class="ctx-search-input" placeholder="Lọc thư mục đang gắn..." value="${escapeHtml(state.atFilter)}" />
      </div>
    `;
  } else if (view === "mentions" || view === "actions") {
    extraTopHtml = `<input type="text" id="ctxFilterInput" class="ctx-search-input" placeholder="${view === "actions" ? "Lọc slash / skill / workflow..." : "Lọc @artifact, @file, @step, @mcp..."}" value="${escapeHtml(state.atFilter)}" />`;
  } else if (view === "browser") {
    extraTopHtml = `
      <div class="ctx-form-box">
        <input type="text" id="ctxBrowserUrlInput" class="ctx-search-input" placeholder="https://example.com/..." />
        <input type="text" id="ctxBrowserTitleInput" class="ctx-search-input" placeholder="Tiêu đề / ghi chú ngắn (tùy chọn)" />
        <div class="ctx-inline-bar" style="padding:0">
          <button type="button" id="btnCtxAddBrowserUrl" class="ctx-action-btn primary">Đính kèm URL</button>
          <button type="button" id="btnCtxPickBrowserImg" class="ctx-action-btn">Chọn ảnh</button>
          ${state.hostCaps?.message ? `<button type="button" id="btnCtxAskBrowserAgent" class="ctx-action-btn">Nhờ AGY /browser</button>` : ""}
        </div>
      </div>
    `;
  } else if (view === "drive") {
    if (!driveConnected) {
      extraTopHtml = `
        <div class="ctx-form-box">
          <div class="ambiguity-desc" style="margin:0">${escapeHtml(driveSt.message || "Google Drive chưa đăng nhập trong Antigravity. Mở Plugins Manager → Google Drive → Sign in để dùng chung.")}</div>
          <div class="ctx-inline-bar" style="padding:0">
            <button type="button" id="btnCtxRefreshDrive" class="ctx-action-btn warn">${ICON_REFRESH}<span>Kiểm tra lại</span></button>
            ${state.hostCaps?.message ? `<button type="button" id="btnCtxOpenDriveLogin" class="ctx-action-btn">Mở đăng nhập ở chat chính</button>` : ""}
          </div>
          <div class="ctx-inline-bar" style="padding:0">
            <input type="text" id="ctxDriveLinkInput" class="ctx-search-input" style="flex:1" placeholder="Hoặc dán link Google Drive..." />
            <button type="button" id="btnCtxAddDriveLink" class="ctx-action-btn">Đính kèm</button>
          </div>
        </div>
      `;
    } else {
      extraTopHtml = `
        <div class="ctx-inline-bar">
          <input type="text" id="ctxFilterInput" class="ctx-search-input" style="flex:1" placeholder="Tìm file trên Google Drive..." value="${escapeHtml(state.atFilter)}" />
          <button type="button" id="btnCtxSearchDrive" class="ctx-action-btn primary">Tìm</button>
          <button type="button" id="btnCtxRefreshDrive" class="ctx-action-btn" title="Làm mới">${ICON_REFRESH}</button>
        </div>
      `;
    }
  }

  const listHtml = state.ctxLoading
    ? `<div class="ambiguity-desc" style="padding:8px">Đang tải danh sách...</div>`
    : filtered.length
      ? filtered
          .slice(0, 35)
          .map(
            (it, idx) => `
          <button type="button" class="at-item" data-at-idx="${idx}">
            <span class="at-item-kind">${escapeHtml(it.subkind || it.kind)}</span>
            <span style="flex:1;min-width:0;display:flex;flex-direction:column">
              <span class="at-item-label">${escapeHtml(it.label || it.target)}</span>
              ${it.description ? `<span class="at-item-desc">${escapeHtml(it.description)}</span>` : ""}
            </span>
            ${it.transport === "files" ? `<span class="ctx-transport-badge">FILE</span>` : ""}
            ${it.mode_label ? `<span class="ctx-menu-meta">${escapeHtml(it.mode_label)}</span>` : ""}
          </button>
        `
          )
          .join("")
      : view === "drive" && !driveConnected
        ? ""
        : `<div class="ambiguity-desc" style="padding:6px">Không có mục phù hợp${shared ? "" : " ở chế độ Tách riêng"}.</div>`;

  pop.innerHTML = `
    <div class="ctx-sub-head">
      <button type="button" id="btnCtxBackMenu" class="ctx-back-btn">${ICON_BACK}<span>Menu</span></button>
      <span class="ctx-sub-title">${escapeHtml(viewTitles[view] || view)}</span>
      ${modePillHtml}
      <button type="button" id="btnCloseAtPicker" class="attach-chip-remove" title="Đóng">${ICON_CLOSE}</button>
    </div>
    ${extraTopHtml}
    ${state.ctxError ? `<div class="ambiguity-desc" style="color:var(--err);padding:2px 4px">${escapeHtml(state.ctxError)}</div>` : ""}
    <div class="ctx-menu-list">${listHtml}</div>
  `;

  el("btnCloseAtPicker").onclick = () => closeContextPicker();
  el("btnCtxBackMenu").onclick = () => {
    state.ctxView = "menu";
    state.atFilter = "";
    state.ctxError = "";
    renderAtPicker();
  };
  const btnMode = el("btnToggleCtxMode");
  if (btnMode) {
    btnMode.onclick = () => toggleContextSharedMode(view);
  }
  const fInput = el("ctxFilterInput");
  if (fInput) {
    fInput.oninput = () => {
      state.atFilter = fInput.value;
      const pos = fInput.selectionStart;
      renderAtPicker();
      const ref = el("ctxFilterInput");
      if (ref) {
        ref.focus();
        try { ref.setSelectionRange(pos, pos); } catch {}
      }
    };
    if (view === "drive") {
      fInput.onkeydown = (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          loadContextCatalog("drive", { query: fInput.value.trim() });
        }
      };
    }
  }
  const btnPickFile = el("btnCtxPickLocalFile");
  if (btnPickFile) {
    btnPickFile.onclick = () => {
      const fi = el("ctxLocalFileInput");
      if (fi) {
        fi.value = "";
        fi.accept = "";
        fi.click();
      }
    };
  }
  const btnPickImg = el("btnCtxPickBrowserImg");
  if (btnPickImg) {
    btnPickImg.onclick = () => {
      const fi = el("ctxLocalFileInput");
      if (fi) {
        fi.value = "";
        fi.accept = "image/*";
        fi.click();
      }
    };
  }
  const btnBindFolder = el("btnCtxBindFolder");
  if (btnBindFolder) {
    btnBindFolder.onclick = async () => {
      const dirVal = (el("ctxFolderPathInput")?.value || "").trim();
      if (!dirVal) return;
      const targetCid = shared ? state.pinnedConversationId : "standalone";
      try {
        const res = await callTool("app_bind_workspace", { conversation_id: targetCid, workspace_dir: dirVal }, 20000);
        const payload = parseStructured(res);
        if (payload?.ok) {
          showToast("Đã gắn thư mục workspace");
          loadContextCatalog("folder");
        } else {
          state.ctxError = payload?.error || "Không thể gắn thư mục";
          renderAtPicker();
        }
      } catch (err) {
        state.ctxError = err?.message || String(err);
        renderAtPicker();
      }
    };
  }
  const btnAddUrl = el("btnCtxAddBrowserUrl");
  if (btnAddUrl) {
    btnAddUrl.onclick = () => {
      const urlVal = (el("ctxBrowserUrlInput")?.value || "").trim();
      const titleVal = (el("ctxBrowserTitleInput")?.value || "").trim();
      if (!/^https?:\/\/\S+/i.test(urlVal)) {
        state.ctxError = "Vui lòng nhập URL hợp lệ bắt đầu bằng http:// hoặc https://";
        renderAtPicker();
        return;
      }
      addPendingAttachment({
        kind: "browser",
        target: urlVal,
        label: titleVal || urlVal.replace(/^https?:\/\//i, "").slice(0, 42),
        title: titleVal,
        transport: "text",
      });
      closeContextPicker();
    };
  }
  const btnAskBrowser = el("btnCtxAskBrowserAgent");
  if (btnAskBrowser) {
    btnAskBrowser.onclick = async () => {
      const urlVal = (el("ctxBrowserUrlInput")?.value || "").trim();
      const msg = urlVal
        ? `Hãy dùng /browser mở ${urlVal} và tóm tắt/chụp màn hình kết quả.`
        : "Hãy dùng /browser kiểm tra trang web hiện tại và chụp màn hình kết quả.";
      try {
        await app.sendMessage({ role: "user", content: [{ type: "text", text: msg }] });
        showToast("Đã nhờ Agent mở /browser");
        closeContextPicker();
      } catch (err) {
        showToast("Lỗi gửi Agent: " + (err?.message || err), true);
      }
    };
  }
  const btnRefreshDrive = el("btnCtxRefreshDrive");
  if (btnRefreshDrive) {
    btnRefreshDrive.onclick = () => loadContextCatalog("drive", { refreshDrive: true });
  }
  const btnSearchDrive = el("btnCtxSearchDrive");
  if (btnSearchDrive) {
    btnSearchDrive.onclick = () => {
      const qv = (el("ctxFilterInput")?.value || "").trim();
      loadContextCatalog("drive", { query: qv });
    };
  }
  const btnOpenDriveLogin = el("btnCtxOpenDriveLogin");
  if (btnOpenDriveLogin) {
    btnOpenDriveLogin.onclick = async () => {
      try {
        await app.sendMessage({
          role: "user",
          content: [{ type: "text", text: "Kiểm tra đăng nhập plugin Google Drive (gdrive) để dùng chung cho Antigravity và Gemini Web." }],
        });
        showToast("Đã gửi yêu cầu mở thẻ đăng nhập Drive ở chat chính");
        closeContextPicker();
      } catch (err) {
        showToast("Lỗi gửi Agent: " + (err?.message || err), true);
      }
    };
  }
  const btnAddDriveLink = el("btnCtxAddDriveLink");
  if (btnAddDriveLink) {
    btnAddDriveLink.onclick = () => {
      const lnk = (el("ctxDriveLinkInput")?.value || "").trim();
      if (!/^https?:\/\/\S+/i.test(lnk)) {
        state.ctxError = "Vui lòng dán liên kết Google Drive hợp lệ (https://...).";
        renderAtPicker();
        return;
      }
      addPendingAttachment({
        kind: "drive",
        target: lnk,
        label: "Drive Link",
        transport: "text",
      });
      closeContextPicker();
    };
  }

  const shown = filtered.slice(0, 35);
  pop.querySelectorAll("[data-at-idx]").forEach((btn) => {
    btn.onclick = () => {
      const picked = shown[Number(btn.dataset.atIdx)];
      if (!picked) return;
      if (picked.kind === "action" && picked.subkind === "slash") {
        const input = el("promptInput");
        if (input) {
          if (state.atReplaceStart >= 0) {
            const val = input.value;
            const end = input.selectionStart ?? val.length;
            input.value = val.slice(0, state.atReplaceStart) + picked.target + " " + val.slice(end);
          } else if (!input.value.trim().startsWith(picked.target)) {
            input.value = picked.target + " " + input.value;
          }
          autoGrow(input);
          input.focus();
        }
        closeContextPicker();
        return;
      }
      addPendingAttachment(picked);
      _applyPickedReplaceIfNeeded();
    };
  });
}

function renderSettingsPopover() {
  const pop = el("settingsPopover");
  if (!pop) return;
  if (!state.settingsOpen) {
    pop.className = "popover";
    pop.innerHTML = "";
    return;
  }

  const weekly = state.usageSummary?.weekly || {};
  const c5h = state.usageSummary?.current_5h || {};
  const canPill = Boolean(state.hostCaps?.updateModelContext);
  const pillOn = Boolean(state.prefs.attach_pill);
  const syncOn = Boolean(state.syncTranscript);
  const guardOn = state.prefs.auto_compact_guard !== false;
  const guardThr = Number(state.prefs.compact_threshold_pct || 75);

  const normPerm = normalizePillPermission(state.prefs.pill_permission);
  const cleanOverrides = sanitizeCommandOverrides(state.prefs.command_overrides);
  const overrideCount = Object.keys(cleanOverrides).length;
  const tierMeta = TIER_META_LOCAL[normPerm];
  const localSig = computePillSignatureLocal(state.prefs);
  const matrixCommands =
    state.delegationMatrix?.signature === localSig &&
    Array.isArray(state.delegationMatrix?.commands)
      ? state.delegationMatrix.commands
      : resolveCommandAllocationLocal(normPerm, cleanOverrides);

  const modeBadgeClass = (mode) => {
    const grp = (ALLOCATION_MODE_META_LOCAL[mode] || {}).group || "antigravity";
    if (grp === "web") return "mode-web";
    if (grp === "hybrid") return "mode-hybrid";
    return "mode-agy";
  };
  const modeBadgeText = (mode) =>
    (ALLOCATION_MODE_META_LOCAL[mode] || ALLOCATION_MODE_META_LOCAL.antigravity_only).badge_label;

  const matrixRowsHtml = matrixCommands
    .map((item) => {
      const cmd = item.command;
      const mode = item.mode;
      const allowed = Array.isArray(item.allowed_modes) ? item.allowed_modes : [mode];
      const locked = allowed.length <= 1 || Boolean(item.locked);
      const hasExplicit = Object.prototype.hasOwnProperty.call(cleanOverrides, cmd);
      const ctrlHtml = locked
        ? `<span class="slash-lock-badge" title="${escapeHtml(item.locked_reason || "Khóa theo năng lực thực tế của hệ thống")}">${ICON_LOCK}<span>Khóa theo năng lực</span></span>`
        : `<select class="slash-select" data-cmd-override="${escapeHtml(cmd)}" title="Chọn chế độ điều phối cho ${escapeHtml(cmd)}">
             <option value="default" ${!hasExplicit ? "selected" : ""}>Mặc định (theo cấp quyền · ${escapeHtml(modeBadgeText(item.default_mode || mode))})</option>
             ${allowed
               .map(
                 (m) =>
                   `<option value="${escapeHtml(m)}" ${hasExplicit && cleanOverrides[cmd] === m ? "selected" : ""}>${escapeHtml(modeBadgeText(m))}</option>`
               )
               .join("")}
           </select>`;

      return `
        <div class="slash-row">
          <div class="slash-row-head">
            <span class="slash-cmd-title">
              <span class="slash-cmd-name">${escapeHtml(cmd)}</span>
              <span class="slash-cmd-label" title="${escapeHtml(item.label || "")}">${escapeHtml(item.label || "")}</span>
            </span>
            <span class="slash-mode-badge ${modeBadgeClass(mode)}">${escapeHtml(modeBadgeText(mode))}</span>
          </div>
          <div class="slash-row-ctrl">${ctrlHtml}</div>
        </div>
      `;
    })
    .join("");

  const pillPanelHtml = canPill
    ? `
      <button type="button" id="btnTogglePillPref" class="setting-row ${pillOn ? "on" : ""}">
        <span>Gắn pill Gemini Web vào ô chat</span>
        <span class="setting-state">${pillOn ? "BẬT" : "TẮT"}</span>
      </button>
      <div class="pill-perm-panel ${pillOn ? "" : "dimmed"}">
        <div class="pill-perm-head">
          <span>Cấp quyền Pill (Brain / Hands)</span>
          <span>${pillOn ? escapeHtml(tierMeta.badge) : "Đang tắt pill"}</span>
        </div>
        <div id="pillPermissionGroup" class="pill-perm-group" role="group" aria-label="Cấp quyền Pill Gemini Web">
          ${VALID_PILL_PERMISSIONS.map((perm) => {
            const tm = TIER_META_LOCAL[perm];
            return `<button type="button" class="pill-perm-btn ${normPerm === perm ? "active" : ""}" data-pill-perm="${escapeHtml(perm)}">${escapeHtml(tm.label)}</button>`;
          }).join("")}
        </div>
        <p class="pill-perm-desc">
          <strong>${escapeHtml(tierMeta.brain_owner)}</strong> · Hands: <strong>${escapeHtml(tierMeta.hands_owner)}</strong>. ${escapeHtml(tierMeta.description)}
        </p>
        <div id="slashAllocSection" class="slash-alloc-section">
          <button type="button" id="btnToggleSlashMatrix" class="slash-toggle-btn" aria-expanded="${state.slashMatrixExpanded ? "true" : "false"}">
            <span>Phân bổ lệnh Slash (${matrixCommands.length} lệnh)</span>
            <span class="slash-toggle-meta">
              ${overrideCount > 0 ? `<span class="count-badge">${overrideCount} tùy chỉnh</span>` : ""}
              <span>${state.slashMatrixExpanded ? "Thu gọn" : "Mở rộng"}</span>
            </span>
          </button>
          ${
            state.slashMatrixExpanded
              ? `
            <div class="slash-matrix-list">${matrixRowsHtml}</div>
            ${
              overrideCount > 0
                ? `<div class="slash-matrix-foot">
                     <button type="button" id="btnResetCmdOverrides" class="slash-reset-btn">Đặt lại mặc định</button>
                   </div>`
                : ""
            }
          `
              : ""
          }
        </div>
      </div>
    `
    : `<div class="ambiguity-desc">Mở panel từ nút + ở Side Pane để gắn pill vào ô chat chính.</div>`;

  const showAuthRow = state.status === "error" && Boolean(state.errorMeta?.auth_required);
  const authLoginUrl = String(state.errorMeta?.login_url || GEMINI_WEB_LOGIN_URL);
  const authRowHtml = showAuthRow
    ? `
      <div class="pop-auth-row">
        <span class="pop-auth-label">${ICON_ALERT}<span>Phiên Gemini Web đã hết hạn đăng nhập</span></span>
        <div class="pop-auth-actions">
          <button type="button" id="btnPopLoginGeminiWeb" class="top-btn top-btn-login">${ICON_LINK}<span>Đăng nhập Gemini Web</span></button>
          <button type="button" id="btnPopReconnectAuth" class="top-btn" ${state.busyRefresh ? "disabled" : ""}>${ICON_REFRESH}<span>Kết nối lại</span></button>
        </div>
      </div>
    `
    : "";

  pop.className = "popover open";
  pop.innerHTML = `
    <div class="pop-title">
      <span>Quota · ${escapeHtml(state.usageSummary?.tier_label || "Gemini Web")}</span>
      <button type="button" id="btnPopRefresh" class="top-btn" ${state.busyRefresh ? "disabled" : ""}>
        ${ICON_REFRESH}<span>${state.busyRefresh ? "Đang tải" : "Làm mới"}</span>
      </button>
    </div>
    <div>
      ${renderQuotaRow("Weekly limit", weekly, "date")}
      ${renderQuotaRow("Current limit (5h)", c5h, "time")}
      <div class="quota-footer">${renderQuotaFooter()}</div>
    </div>
    ${authRowHtml}
    <div class="pop-title"><span>Tích hợp Antigravity</span></div>
    <button type="button" id="btnToggleSyncPref" class="setting-row ${syncOn ? "on" : ""}">
      <span>Đọc ngữ cảnh phiên hiện tại${syncOn ? "" : " (Chat độc lập)"}</span>
      <span class="setting-state">${syncOn ? "BẬT" : "TẮT"}</span>
    </button>
    <button type="button" id="btnToggleCompactGuard" class="setting-row ${guardOn ? "on" : ""}">
      <span>Tự nhắc sang phiên mới khi sắp đầy ngữ cảnh</span>
      <span class="setting-state">${guardOn ? "BẬT" : "TẮT"}</span>
    </button>
    <div class="threshold-row">
      <span>Ngưỡng cảnh báo ngữ cảnh</span>
      <select id="selectCompactThreshold" class="toolbar-select">
        <option value="45" ${guardThr === 45 ? "selected" : ""}>45%</option>
        <option value="50" ${guardThr === 50 ? "selected" : ""}>50%</option>
        <option value="60" ${guardThr === 60 ? "selected" : ""}>60%</option>
        <option value="70" ${guardThr === 70 ? "selected" : ""}>70%</option>
        <option value="75" ${guardThr === 75 ? "selected" : ""}>75% (Khuyên dùng)</option>
        <option value="85" ${guardThr === 85 ? "selected" : ""}>85%</option>
      </select>
    </div>
    <button type="button" id="btnTogglePatchFirstPref" class="setting-row ${state.prefs.patch_first_mode ? "on" : ""}">
      <span>Chế độ Patch-First: xuất Unified Diff áp trực tiếp</span>
      <span class="setting-state">${state.prefs.patch_first_mode ? "BẬT" : "TẮT"}</span>
    </button>
    <button type="button" id="btnToggleHeavyHostWarn" class="setting-row ${state.prefs.warn_heavy_host_burn !== false ? "on" : ""}">
      <span>Cảnh báo khi Host chạy model nặng / Thinking cao</span>
      <span class="setting-state">${state.prefs.warn_heavy_host_burn !== false ? "BẬT" : "TẮT"}</span>
    </button>
    ${(() => {
      const st = state.sessionTelemetry;
      if (!st || typeof st !== "object") return "";
      const tm = st.transcript_metrics || {};
      const pm = st.panel_metrics || {};
      const fmtNum = (n) => Number(n || 0).toLocaleString("en-US");
      return `
        <div id="sessionTelemetryCard" class="telemetry-card">
          <div class="pop-title" style="margin:0;padding:0;border:none"><span>Telemetry phiên (chỉ-đọc)</span></div>
          <div class="telemetry-grid">
            <div class="telemetry-row"><span>Fresh In</span><strong>${fmtNum(tm.fresh_input_tokens)}</strong></div>
            <div class="telemetry-row"><span>Cache Read</span><strong>${fmtNum(tm.cache_read_tokens)}</strong></div>
            <div class="telemetry-row"><span>Output</span><strong>${fmtNum(tm.output_tokens)}</strong></div>
            <div class="telemetry-row"><span>Bước AGY</span><strong>${fmtNum(tm.planner_steps)}</strong></div>
            <div class="telemetry-row"><span>Read/Edit/Cmd</span><strong>${fmtNum(tm.read_calls)}/${fmtNum(tm.write_calls)}/${fmtNum(tm.command_calls)}</strong></div>
            <div class="telemetry-row"><span>web_mcp</span><strong>${fmtNum(tm.web_mcp_reasoning_calls)}</strong></div>
          </div>
          <div class="telemetry-sep">
            <span>Panel Web: ${fmtNum(pm.panel_user_turns)} lượt (~${fmtNum(pm.estimated_web_tokens_offloaded)} tok)</span>
            <span>0 token AGY</span>
          </div>
        </div>
      `;
    })()}
    ${pillPanelHtml}
  `;

  pop.onclick = (ev) => ev.stopPropagation();
  const btnPopRefresh = el("btnPopRefresh");
  if (btnPopRefresh) {
    btnPopRefresh.onclick = () => refreshStatus(true);
  }
  const btnPopLogin = el("btnPopLoginGeminiWeb");
  if (btnPopLogin) {
    btnPopLogin.onclick = () => openExternalUrl(authLoginUrl);
  }
  const btnPopReconn = el("btnPopReconnectAuth");
  if (btnPopReconn) {
    btnPopReconn.onclick = () => reconnectAndVerifyAuth();
  }
  const btnToggleCompactGuard = el("btnToggleCompactGuard");
  if (btnToggleCompactGuard) {
    btnToggleCompactGuard.onclick = async () => {
      const nextOn = state.prefs.auto_compact_guard === false;
      await savePrefs({ auto_compact_guard: nextOn }, false);
      showToast(nextOn ? "Đã bật nhắc sang phiên mới khi sắp đầy ngữ cảnh" : "Đã tắt nhắc sang phiên mới");
    };
  }
  const selectCompactThreshold = el("selectCompactThreshold");
  if (selectCompactThreshold) {
    selectCompactThreshold.onchange = async (ev) => {
      const val = Number(ev.target.value) || 75;
      await savePrefs({ compact_threshold_pct: val }, false);
      await fetchFreshContextHealth();
      renderHostModeBar();
      showToast(`Đã đặt ngưỡng cảnh báo ngữ cảnh: ${val}%`);
    };
  }
  const btnPatchPref = el("btnTogglePatchFirstPref");
  if (btnPatchPref) {
    btnPatchPref.onclick = async () => {
      const nextOn = !state.prefs.patch_first_mode;
      await savePrefs({ patch_first_mode: nextOn }, false);
      showToast(
        nextOn
          ? "Đã bật Patch-First (xuất Unified Diff áp trực tiếp)"
          : "Đã tắt chế độ Patch-First"
      );
      renderSettingsPopover();
    };
  }
  const btnHeavyHostWarn = el("btnToggleHeavyHostWarn");
  if (btnHeavyHostWarn) {
    btnHeavyHostWarn.onclick = async () => {
      const nextOn = state.prefs.warn_heavy_host_burn === false;
      await savePrefs({ warn_heavy_host_burn: nextOn }, false);
      renderHostModeBar();
      showToast(
        nextOn
          ? "Đã bật cảnh báo khi Host chạy model nặng / Thinking cao"
          : "Đã tắt cảnh báo Host nặng / Thinking cao"
      );
      renderSettingsPopover();
    };
  }
  const btnToggleSyncPref = el("btnToggleSyncPref");
  if (btnToggleSyncPref) {
    btnToggleSyncPref.onclick = async () => {
      state.syncTranscript = !state.syncTranscript;
      await saveViewPin();
      await savePrefs({ sync_transcript: state.syncTranscript }, false);
      await selectTabConversation(
        state.syncTranscript ? state.pinnedConversationId || "" : "",
        state.pinSource || "manual",
        true
      );
      showToast(
        state.syncTranscript
          ? "Đã bật đọc ngữ cảnh phiên hiện tại"
          : "Đã chuyển sang chế độ Chat độc lập"
      );
      renderSettingsPopover();
    };
  }
  const btnPill = el("btnTogglePillPref");
  if (btnPill) {
    btnPill.onclick = async () => {
      const nextOn = !state.prefs.attach_pill;
      await savePrefs({ attach_pill: nextOn }, nextOn);
      showToast(nextOn ? "Đã gắn pill Gemini Web vào ô chat" : "Đã gỡ pill khỏi ô chat");
    };
  }
  pop.querySelectorAll("[data-pill-perm]").forEach((btn) => {
    btn.onclick = async () => {
      const perm = normalizePillPermission(btn.dataset.pillPerm);
      if (perm === normPerm) return;
      await savePrefs({ pill_permission: perm }, true);
      showToast(`Đã đặt quyền Pill: ${TIER_META_LOCAL[perm].label}`);
    };
  });
  const btnToggleMatrix = el("btnToggleSlashMatrix");
  if (btnToggleMatrix) {
    btnToggleMatrix.onclick = () => {
      state.slashMatrixExpanded = !state.slashMatrixExpanded;
      renderSettingsPopover();
    };
  }
  pop.querySelectorAll("[data-cmd-override]").forEach((sel) => {
    sel.onchange = async (ev) => {
      const cmd = sel.dataset.cmdOverride;
      const val = String(ev.target.value || "default").trim().toLowerCase();
      const nextOverrides = { ...(state.prefs.command_overrides || {}) };
      if (val === "default") {
        delete nextOverrides[cmd];
      } else {
        nextOverrides[cmd] = val;
      }
      await savePrefs({ command_overrides: nextOverrides }, true);
      showToast(
        val === "default"
          ? `Đã đưa ${cmd} về mặc định theo cấp quyền`
          : `Đã đặt ${cmd}: ${modeBadgeText(val)}`
      );
    };
  });
  const btnResetOverrides = el("btnResetCmdOverrides");
  if (btnResetOverrides) {
    btnResetOverrides.onclick = async () => {
      await savePrefs({ command_overrides: {} }, true);
      showToast("Đã đặt lại toàn bộ lệnh slash về mặc định");
    };
  }
}

function renderDrawer() {
  const backdrop = el("drawerBackdrop");
  const drawer = el("contextDrawer");
  if (!backdrop || !drawer) return;
  if (!state.drawerOpen) {
    if (!state.historyOpen) backdrop.className = "drawer-backdrop";
    drawer.className = "drawer";
    drawer.innerHTML = "";
    return;
  }

  backdrop.className = "drawer-backdrop open";
  drawer.className = "drawer open";

  const ac = state.activeConversation;
  const sc = state.sessionContext || {};
  const wsRoots = sc.workspace_roots || [];
  const artifacts = sc.artifacts || [];
  const steps = sc.recent_steps || [];
  const tasks = sc.tasks || [];
  const isPinned = Boolean(state.syncTranscript && ac && ac.id === state.pinnedConversationId);

  let tabContentHtml = "";
  if (!isPinned) {
    tabContentHtml = `<div class="ambiguity-desc">Chọn và ghim 1 phiên Antigravity để kiểm tra artifacts, steps, workspace files và git diff (chỉ-đọc).</div>`;
  } else if (state.drawerTab === "artifacts") {
    const itemsHtml = [
      ...artifacts.map(
        (a) => `
        <div class="inspect-row">
          ${ICON_FILE}
          <span class="inspect-row-main" data-insp-kind="artifact" data-insp-target="${escapeHtml(a.name)}">${escapeHtml(a.name)}</span>
          <span class="candidate-time">${escapeHtml(a.modified_label || "")}</span>
          <button type="button" class="top-btn" data-attach-kind="artifact" data-attach-target="${escapeHtml(a.name)}">@</button>
        </div>
      `
      ),
      ...tasks.map(
        (t) => `
        <div class="inspect-row">
          ${ICON_TERMINAL}
          <span class="inspect-row-main" data-insp-kind="task" data-insp-target="${escapeHtml(t.name)}">task: ${escapeHtml(t.name)}</span>
        </div>
      `
      ),
    ].join("");
    tabContentHtml = `<div class="inspect-list">${itemsHtml || '<div class="ambiguity-desc">Chưa có artifact hoặc task log nào trong phiên này.</div>'}</div>`;
  } else if (state.drawerTab === "steps") {
    tabContentHtml = `
      <div class="inspect-list">
        ${
          steps.length
            ? steps
                .slice()
                .reverse()
                .map((s) => {
                  const tools = (s.tool_names || []).join(", ") || "planner";
                  const exitTxt = s.exit_code != null ? ` · exit ${s.exit_code}` : "";
                  return `
                    <div class="inspect-row">
                      ${ICON_TERMINAL}
                      <span class="inspect-row-main" data-insp-kind="step" data-insp-target="${escapeHtml(String(s.step_index))}">Step #${escapeHtml(String(s.step_index))} · ${escapeHtml(tools)}${escapeHtml(exitTxt)}</span>
                      <button type="button" class="top-btn" data-attach-kind="step" data-attach-target="${escapeHtml(String(s.step_index))}">@</button>
                    </div>
                  `;
                })
                .join("")
            : '<div class="ambiguity-desc">Chưa có step nào được ghi nhận.</div>'
        }
      </div>
    `;
  } else if (state.drawerTab === "files") {
    const entriesHtml = (state.dirEntries || [])
      .map((e) => {
        if (e.type === "dir" || e.type === "root") {
          return `
            <div class="inspect-row">
              ${ICON_FOLDER}
              <span class="inspect-row-main" data-dir-target="${escapeHtml(e.rel_path)}" data-dir-root="${escapeHtml(e.root || "")}">${escapeHtml(e.name)}/</span>
            </div>
          `;
        }
        return `
          <div class="inspect-row">
            ${ICON_FILE}
            <span class="inspect-row-main" data-insp-kind="file" data-insp-target="${escapeHtml(e.rel_path)}" data-insp-root="${escapeHtml(e.root || "")}">${escapeHtml(e.name)}</span>
            <button type="button" class="top-btn" data-attach-kind="file" data-attach-target="${escapeHtml(e.rel_path)}" data-attach-root="${escapeHtml(e.root || "")}">@</button>
          </div>
        `;
      })
      .join("");

    const searchHtml = Array.isArray(state.searchMatches)
      ? `<div class="inspect-list">${
          state.searchMatches.length
            ? state.searchMatches
                .map(
                  (m) => `
              <div class="inspect-row">
                <span class="inspect-row-main" data-insp-kind="file" data-insp-target="${escapeHtml(m.path)}" data-insp-root="${escapeHtml(m.root || "")}">
                  <span class="drawer-mono">${escapeHtml(m.path)}:${escapeHtml(String(m.line))}</span> — ${escapeHtml(m.text)}
                </span>
              </div>
            `
                )
                .join("")
            : '<div class="ambiguity-desc">Không có kết quả tìm kiếm.</div>'
        }</div>`
      : "";

    tabContentHtml = `
      <div class="ws-input-row">
        <button type="button" id="btnDirUp" class="top-btn">${ICON_FOLDER}<span>Gốc (.)</span></button>
        <input type="text" id="fileSearchInput" class="ws-input" placeholder="Tìm chữ trong workspace..." value="${escapeHtml(state.searchQuery)}" />
        <button type="button" id="btnFileSearch" class="top-btn">${ICON_SEARCH}<span>Tìm</span></button>
      </div>
      ${searchHtml}
      <div class="inspect-list">${entriesHtml || '<div class="ambiguity-desc">Bấm Gốc (.) để tải danh sách file workspace.</div>'}</div>
    `;
  } else if (state.drawerTab === "git") {
    const firstRoot = wsRoots.length > 0 ? leafName(wsRoots[0]) : "";
    tabContentHtml = `
      <div class="ws-input-row">
        <button type="button" id="btnGitStatus" class="top-btn">${ICON_GIT}<span>Git Status</span></button>
        <button type="button" id="btnGitDiff" class="top-btn" data-git-root="${escapeHtml(firstRoot)}">${ICON_GIT}<span>Git Diff</span></button>
      </div>
    `;
  }

  const previewHtml = state.inspectorPreview
    ? `
      <div class="drawer-section">
        <div class="pop-title">
          <span>${escapeHtml(state.inspectorPreview.title)}</span>
          <button type="button" id="btnClearPreview" class="attach-chip-remove">${ICON_CLOSE}</button>
        </div>
        <div class="inspect-preview">${escapeHtml(state.inspectorPreview.content)}</div>
      </div>
    `
    : "";

  const recentOptions = (() => {
    const mkOpt = (c) =>
      `<option value="${escapeHtml(c.id)}" ${state.pinnedConversationId === c.id ? "selected" : ""}>#${escapeHtml(c.short_id)} · ${escapeHtml(c.title)} (${escapeHtml(c.updated_label || "")})</option>`;
    const sb = state.sidebar || { projects: [], conversations: [] };
    const hasSidebar = (sb.projects?.length || 0) + (sb.conversations?.length || 0) > 0;
    if (!hasSidebar) {
      return [
        `<option value="">-- Đổi phiên Antigravity --</option>`,
        ...state.recentConversations.map(mkOpt),
      ].join("");
    }
    return [
      `<option value="">-- Đổi phiên Antigravity --</option>`,
      ...(sb.projects || []).map(
        (p) =>
          `<optgroup label="Projects · ${escapeHtml(p.name)}">${p.conversations.map(mkOpt).join("")}</optgroup>`
      ),
      sb.conversations?.length
        ? `<optgroup label="Conversations">${sb.conversations.map(mkOpt).join("")}</optgroup>`
        : "",
    ].join("");
  })();

  drawer.innerHTML = `
    <div class="drawer-head">
      <span>Context Inspector (Chỉ-đọc)</span>
      <button type="button" id="btnCloseDrawer" class="top-btn">${ICON_CLOSE}</button>
    </div>
    <div class="drawer-body">
      <div class="drawer-section">
        <div class="pop-title">
          <span>Phiên được ghim</span>
          ${state.pinSource === "manual" ? `<button type="button" id="btnDrawerFollowHost" class="top-btn top-btn-follow">${ICON_LINK}<span>Theo dõi Host</span></button>` : ""}
        </div>
        <select id="drawerConvSelect" class="toolbar-select" style="width:100%">${recentOptions}</select>
        ${
          isPinned
            ? `
          <div class="drawer-kv"><strong>Tiêu đề:</strong> ${escapeHtml(ac.title)}</div>
          <div class="drawer-kv"><strong>Transcript:</strong> <span class="drawer-mono">${escapeHtml(ac.rel_path || `brain/${ac.short_id}/transcript.jsonl`)}</span></div>
          ${sc.active_document ? `<div class="drawer-kv"><strong>Active Document:</strong> <span class="drawer-mono">${escapeHtml(sc.active_document)}${sc.cursor_line != null ? `:${sc.cursor_line}` : ""}</span></div>` : ""}
        `
            : `<div class="ambiguity-desc">Chưa ghim phiên cụ thể.</div>`
        }
      </div>

      <div class="drawer-section">
        <div class="pop-title"><span>Workspace Roots (${wsRoots.length})</span></div>
        ${
          wsRoots.length
            ? wsRoots.map((r) => `<div class="drawer-mono">${escapeHtml(r)}</div>`).join("")
            : `<div class="ambiguity-desc">Chưa phát hiện thư mục workspace cho phiên này.</div>`
        }
        <div class="ws-input-row">
          <input type="text" id="wsBindInput" class="ws-input" placeholder="Đường dẫn thư mục dự án..." value="${escapeHtml(wsRoots[0] || "")}" ${!isPinned ? "disabled" : ""} />
          <button type="button" id="btnBindWorkspace" class="top-btn" ${!isPinned ? "disabled" : ""}>Áp dụng Workspace</button>
          <button type="button" id="btnClearWorkspace" class="top-btn" ${!isPinned ? "disabled" : ""}>Xóa Workspace</button>
        </div>
      </div>

      <div class="drawer-section">
        <div class="tabs-bar">
          <button type="button" class="tab-btn ${state.drawerTab === "artifacts" ? "active" : ""}" data-drawer-tab="artifacts">Artifacts</button>
          <button type="button" class="tab-btn ${state.drawerTab === "steps" ? "active" : ""}" data-drawer-tab="steps">Steps</button>
          <button type="button" class="tab-btn ${state.drawerTab === "files" ? "active" : ""}" data-drawer-tab="files">Workspace Files</button>
          <button type="button" class="tab-btn ${state.drawerTab === "git" ? "active" : ""}" data-drawer-tab="git">Git Status/Diff</button>
        </div>
        ${state.inspectorError ? `<div class="ambiguity-desc" style="color:var(--err)">${escapeHtml(state.inspectorError)}</div>` : ""}
        ${state.inspectorLoading ? `<div class="ambiguity-desc">Đang đọc dữ liệu chỉ-đọc...</div>` : ""}
        ${tabContentHtml}
      </div>

      ${previewHtml}
    </div>
  `;

  el("btnCloseDrawer").onclick = () => {
    state.drawerOpen = false;
    renderDrawer();
    renderTopBar();
  };

  const btnFollow = el("btnDrawerFollowHost");
  if (btnFollow) btnFollow.onclick = () => followHostTracking();

  el("drawerConvSelect").onchange = (ev) => {
    const val = ev.target.value;
    if (val) selectTabConversation(val, "manual");
  };

  el("btnBindWorkspace").onclick = () => {
    const val = (el("wsBindInput")?.value || "").trim();
    if (!val) {
      showToast("Nhập đường dẫn thư mục workspace", true);
      return;
    }
    bindWorkspace(val);
  };
  el("btnClearWorkspace").onclick = () => bindWorkspace("");

  drawer.querySelectorAll("[data-drawer-tab]").forEach((btn) => {
    btn.onclick = async () => {
      state.drawerTab = btn.dataset.drawerTab;
      state.inspectorError = "";
      renderDrawer();
      if (isPinned && state.drawerTab === "files" && state.dirEntries.length === 0) {
        await inspectSession("dir", ".", "", "");
      } else if (isPinned && state.drawerTab === "git") {
        await inspectSession("git_status", "", "", "");
      }
    };
  });

  drawer.querySelectorAll("[data-insp-kind]").forEach((row) => {
    row.onclick = () =>
      inspectSession(
        row.dataset.inspKind,
        row.dataset.inspTarget || "",
        "",
        row.dataset.inspRoot || ""
      );
  });

  drawer.querySelectorAll("[data-attach-kind]").forEach((btn) => {
    btn.onclick = () => {
      addPendingAttachment({
        kind: btn.dataset.attachKind,
        target: btn.dataset.attachTarget,
        root: btn.dataset.attachRoot || "",
      });
      showToast(`Đã đính kèm @${btn.dataset.attachKind}:${btn.dataset.attachTarget}`);
    };
  });

  drawer.querySelectorAll("[data-dir-target]").forEach((row) => {
    row.onclick = () =>
      inspectSession("dir", row.dataset.dirTarget || ".", "", row.dataset.dirRoot || "");
  });

  const btnDirUp = el("btnDirUp");
  if (btnDirUp) {
    btnDirUp.onclick = () => inspectSession("dir", ".", "", "");
  }
  const btnSearch = el("btnFileSearch");
  if (btnSearch) {
    btnSearch.onclick = () => {
      const q = (el("fileSearchInput")?.value || "").trim();
      state.searchQuery = q;
      if (q) inspectSession("search", ".", q, state.dirRoot || "");
    };
  }
  const btnGitStatus = el("btnGitStatus");
  if (btnGitStatus) btnGitStatus.onclick = () => inspectSession("git_status", "", "", "");
  const btnGitDiff = el("btnGitDiff");
  if (btnGitDiff) {
    btnGitDiff.onclick = () =>
      inspectSession("git_diff", "", "", btnGitDiff.dataset.gitRoot || "");
  }
  const btnClearPrev = el("btnClearPreview");
  if (btnClearPrev) {
    btnClearPrev.onclick = () => {
      state.inspectorPreview = null;
      renderDrawer();
    };
  }
}

function renderHostModeBar() {
  const bar = el("hostModeBar");
  if (!bar) return;
  const hm = state.hostMode;
  const ch = state.contextHealth;
  const wch = state.webContextHealth && typeof state.webContextHealth === "object" ? state.webContextHealth : null;
  const isPinned = Boolean(state.syncTranscript && state.pinnedConversationId);
  const degradedList = Array.isArray(state.degradedModels) ? state.degradedModels : [];
  const hasDegraded = degradedList.length > 0;
  const needsRecycle = Boolean(state.clientHealth?.needs_recycle);
  const cookieRisk = Boolean(state.clientHealth?.cookie_rotation_risk);
  const wchRisk = Boolean(wch && (wch.level === "warn" || wch.level === "critical"));
  const adv = state.routingAdvisory;
  const advLevel =
    adv?.overall_level && adv.overall_level !== "ok"
      ? adv.overall_level
      : hasDegraded
        ? "critical"
        : needsRecycle || cookieRisk || wchRisk
          ? "warn"
          : "ok";
  const hasRiskBadges = hasDegraded || needsRecycle || cookieRisk || wchRisk || advLevel !== "ok";

  if ((!isPinned || (!hm && !ch)) && !hasRiskBadges) {
    bar.style.display = "none";
    bar.className = "host-mode-bar";
    bar.innerHTML = "";
    return;
  }

  const leftHtml =
    isPinned && hm
      ? (() => {
          const effort = hm.effort_label ? ` · ${hm.effort_label}` : "";
          const isDegraded =
            Boolean(hm.upstream_degraded) || degradedList.includes(hm.panel_model);
          const target = !hm.mapped
            ? `Tự động · ${effortMeta(hm.panel_thinking).label} (không có model tương đương)`
            : isDegraded
              ? `Tự động · ${effortMeta(hm.panel_thinking).label} (${modelMeta(hm.panel_model).short} đang nghẽn upstream)`
              : `${modelMeta(hm.panel_model).name} · ${effortMeta(hm.panel_thinking).label}`;
          return `<span class="host-mode-text" title="${escapeHtml(hm.raw_model)}">${ICON_LINK}<span>Antigravity: <strong>${escapeHtml(hm.label)}${escapeHtml(effort)}</strong> → Gemini Web: <strong>${escapeHtml(target)}</strong></span></span>`;
        })()
      : isPinned
        ? `<span class="host-mode-text">${ICON_LINK}<span>Phiên đang ghim</span></span>`
        : `<span class="host-mode-text">${ICON_ALERT}<span>${escapeHtml(state.syncTranscript ? "Chưa ghim phiên" : "Chat độc lập")}</span></span>`;

  const riskBadges = [];
  if (hasDegraded) {
    const shortNames = degradedList.map((m) => modelMeta(m).short).join(", ");
    riskBadges.push(
      `<span class="risk-pill critical" title="Model đang lỗi upstream: ${escapeHtml(degradedList.join(", "))}">${escapeHtml(shortNames)} nghẽn</span>`
    );
  }
  if (needsRecycle) {
    riskBadges.push(
      `<button type="button" id="btnRecycleConn" class="risk-pill warn clickable" ${state.busyRecycle ? "disabled" : ""} title="Kết nối HTTP/2 chạy lâu/idle — bấm để làm mới ngay">${state.busyRecycle ? "Đang làm mới..." : "Kết nối cũ"}</button>`
    );
  }
  if (cookieRisk) {
    riskBadges.push(
      `<span class="risk-pill warn" title="Cookie phiên sắp cần làm mới">Cookie sắp xoay</span>`
    );
  }
  const heavySteps = Number(state.sessionTelemetry?.transcript_metrics?.heavy_steps || 0);
  const hasHeavyHostPressure =
    heavySteps >= 1 ||
    Boolean(state.sessionTelemetry?.diagnostics?.web_delegation_gap) ||
    Boolean(ch && Number(ch.usage_pct || 0) >= 25);
  const hostEffInfo = hm ? getHostEffortInfoLocal(hm) : null;
  const hostIsHeavy = Boolean(hm && isHeavyHostModeLocal(hm));
  const hostIsHighEffort = Boolean(hostEffInfo && hostEffInfo.is_high_effort_host);
  if (
    isPinned &&
    hm &&
    hostIsHeavy &&
    state.prefs.warn_heavy_host_burn !== false &&
    hasHeavyHostPressure
  ) {
    riskBadges.push(
      `<span class="risk-pill warn" title="Host Antigravity đang chạy model nặng (${escapeHtml(hm.raw_model || hm.label)}) — khuyên hạ model ở góc dưới trái Antigravity xuống Gemini Helium Medium hoặc Hydrogen Medium để tiết kiệm 70–90% quota Pro (giữ nguyên sức mạnh suy luận trên Gemini Web)">Host nặng · Hạ AGY → Helium/Hydrogen</span>`
    );
  }
  if (
    isPinned &&
    hm &&
    hostIsHighEffort &&
    state.prefs.warn_heavy_host_burn !== false
  ) {
    const effLbl = hostEffInfo.effort_label || "Cao";
    const supCount = hostEffInfo.supported_efforts.length;
    const supDisplay = hostEffInfo.supported_efforts_display;
    const recEn = EFFORT_DISPLAY_EN_LOCAL[hostEffInfo.recommended_lower_effort || "medium"] || "Medium";
    const lowerTarget = hostEffInfo.lower_effort_options.includes("low") && recEn !== "Low"
      ? `${recEn}/Low`
      : recEn;
    const profileDesc = supDisplay
      ? `${hm.label} hỗ trợ ${supCount} mức Thinking effort (${supDisplay}). `
      : "";
    riskBadges.push(
      `<span class="risk-pill warn" title="${escapeHtml(profileDesc)}Antigravity đang chạy mức ${escapeHtml(effLbl)} — khuyên hạ Thinking effort ở góc dưới trái Antigravity xuống ${escapeHtml(lowerTarget)} khi làm Hands để tiết kiệm quota Pro (giữ nguyên suy luận sâu trên Gemini Web)">Thinking ${escapeHtml(effLbl)} · Hạ → ${escapeHtml(lowerTarget)}</span>`
    );
  }
  const syncBadge = getActivePillSyncBadge();
  if (syncBadge && Number(syncBadge.delta_count || 0) > 0) {
    const dc = Number(syncBadge.delta_count || 0);
    const rv = Number(syncBadge.current_rev || 0);
    riskBadges.push(
      `<span class="ctx-health-pill ok" title="Có ${dc} lượt Panel mới (rev=${rv}) chưa kéo sang Antigravity — khi chuyển sang AGY, Agent sẽ tự thấy tín hiệu [WebSync] và gọi gemini_web_sync_memory để đồng bộ">WebSync: +${dc} mới</span>`
    );
  }
  if (
    isPinned &&
    state.sessionTelemetry?.diagnostics?.web_delegation_gap &&
    state.prefs.pill_permission === "high"
  ) {
    riskBadges.push(
      `<span class="risk-pill warn" title="Các bước gần nhất của Agent chưa gọi gemini_web_ask/chat (web_mcp_calls=0)">web_mcp=0</span>`
    );
  }
  if (advLevel !== "ok" && adv?.pill_risk_summary && !hasDegraded && !needsRecycle && !cookieRisk) {
    let summaryText = String(adv.pill_risk_summary);
    if (isPinned && ch) {
      summaryText = summaryText
        .split(";")
        .map((s) => s.trim())
        .filter((s) => s && !/^Ngữ cảnh AGY\b/i.test(s))
        .join("; ");
    }
    if (summaryText) {
      riskBadges.push(
        `<span class="risk-pill ${escapeHtml(advLevel)}" title="${escapeHtml(adv.primary_reason || summaryText)}">${escapeHtml(summaryText)}</span>`
      );
    }
  }
  const riskGroupHtml = riskBadges.length
    ? `<span class="risk-badge-group">${riskBadges.join("")}</span>`
    : "";

  const webPillHtml =
    wch && (Number(wch.active_chars || 0) > 0 || Number(wch.epoch || 1) > 1)
      ? (() => {
          const wLvl = wch.level === "critical" ? "critical" : wch.level === "warn" ? "warn" : "ok";
          const wPct = Math.round(Number(wch.usage_pct || 0));
          const wEpoch = Number(wch.epoch || 1);
          const wSuffix = wEpoch > 1 ? ` · E${wEpoch}` : "";
          const wActK = Math.round(Number(wch.active_chars || 0) / 1000);
          const wCeilK = Math.round(Number(wch.ceiling_chars || 120000) / 1000);
          const wThr = Number(wch.rollover_threshold_pct || 75);
          return `<span class="ctx-health-pill ${wLvl}" title="Ngữ cảnh phiên Gemini Web (Epoch ${wEpoch}, tự động tách nháp công cụ & cuộn ở ${wThr}%): ~${wActK}k / ${wCeilK}k ký tự">Web: ${wPct}%${wSuffix}</span>`;
        })()
      : "";

  const healthHtml =
    isPinned && ch
      ? (() => {
          const lvl = ch.level === "critical" ? "critical" : ch.level === "warn" ? "warn" : "ok";
          const pctRound = Math.round(Number(ch.usage_pct || 0));
          const estK = Math.round(Number(ch.estimated_tokens || 0) / 1000);
          const ceilK = Math.round(Number(ch.ceiling_tokens || 400000) / 1000);
          const pctNum = Number(ch.usage_pct || 0);
          const compactBtn =
            ch.near_limit || pctNum >= 40
              ? `<button type="button" id="btnTriggerCompactBar" class="btn-compact-mini${ch.near_limit ? "" : " subtle"}" title="Tạo phiên Antigravity mới kèm bản bàn giao ngữ cảnh gọn">Sang phiên mới gọn</button>`
              : "";
          return `<span class="ctx-health-group"><span class="ctx-health-pill ${lvl}" title="Ước lượng ngữ cảnh kể từ checkpoint gần nhất: ~${estK}k / ${ceilK}k tokens (${ch.active_steps} bước)">Ngữ cảnh AGY: ${pctRound}%</span>${webPillHtml}${compactBtn}</span>`;
        })()
      : webPillHtml
        ? `<span class="ctx-health-group">${webPillHtml}</span>`
        : "";

  const on = state.mirrorMode;
  bar.style.display = "flex";
  bar.className =
    "host-mode-bar" +
    (advLevel === "critical" ? " risk-critical" : advLevel === "warn" ? " risk-warn" : "");
  bar.innerHTML = `
    ${leftHtml}
    <div class="host-mode-actions">
      ${riskGroupHtml}
      ${healthHtml}
      ${isPinned && hm ? `<button type="button" id="btnMirrorToggle" class="top-btn ${on ? "active" : ""}" title="Tự động đổi model/thinking của Gemini Web theo Antigravity">${on ? "Đồng bộ: BẬT" : "Đồng bộ: TẮT"}</button>` : ""}
    </div>
  `;
  const btnRecycle = el("btnRecycleConn");
  if (btnRecycle) {
    btnRecycle.onclick = () => recycleConnectionNow();
  }
  const btnMirror = el("btnMirrorToggle");
  if (btnMirror) {
    btnMirror.onclick = async () => {
      const nextOn = !state.mirrorMode;
      state.mirrorMode = nextOn;
      state.prefs.mirror_mode = nextOn;
      renderHostModeBar();
      showToast(
        nextOn
          ? "Đã bật Đồng bộ model theo Antigravity"
          : "Đã tắt Đồng bộ — giữ model chọn thủ công"
      );
      if (nextOn && state.hostMode) {
        const hmCur = state.hostMode;
        const isDeg =
          Boolean(hmCur.upstream_degraded) ||
          state.degradedModels.includes(hmCur.panel_model);
        const wantModel = isDeg ? "auto" : hmCur.panel_model;
        const wantThinking = hmCur.panel_thinking;
        state.lastMirrorKey = "";
        await savePrefs(
          {
            mirror_mode: true,
            selected_model: wantModel,
            thinking_level: wantThinking,
          },
          true
        );
        syncHost({ force: true });
      } else {
        await savePrefs({ mirror_mode: nextOn }, false);
        if (nextOn) {
          state.lastMirrorKey = "";
          syncHost({ force: true });
        }
      }
    };
  }
  const btnCompact = el("btnTriggerCompactBar");
  if (btnCompact) {
    btnCompact.onclick = () => openCompactConfirmation(null, ch);
  }
}

function renderHistoryDrawer() {
  const backdrop = el("drawerBackdrop");
  const drawer = el("historyDrawer");
  if (!backdrop || !drawer) return;
  if (!state.historyOpen) {
    if (!state.drawerOpen) backdrop.className = "drawer-backdrop";
    drawer.className = "drawer";
    drawer.innerHTML = "";
    return;
  }

  backdrop.className = "drawer-backdrop open";
  drawer.className = "drawer open";

  const q = state.historySearch.trim().toLowerCase();
  const ac = state.activeConversation;
  const scopeTitle = state.syncTranscript && ac ? `#${ac.short_id} · ${ac.title}` : "Chat độc lập";

  let bodyHtml = "";
  if (state.historyTab === "session") {
    const filtered = q
      ? state.chatThreads.filter(
          (t) =>
            String(t.title || "").toLowerCase().includes(q) ||
            String(t.preview || "").toLowerCase().includes(q)
        )
      : state.chatThreads;

    const listHtml = filtered.length
      ? filtered
          .map(
            (t) => `
        <div class="history-card ${t.is_active ? "active" : ""}">
          <div class="history-card-top">
            <span class="history-card-title" data-open-thread="${escapeHtml(t.id)}" title="${escapeHtml(t.title)}">${escapeHtml(t.title)}</span>
            <button type="button" class="history-del-btn" data-del-thread="${escapeHtml(t.id)}" title="Xóa cuộc trò chuyện này" ${state.busyHistory ? "disabled" : ""}>${ICON_TRASH}</button>
          </div>
          <div class="history-card-preview" data-open-thread="${escapeHtml(t.id)}">${escapeHtml(t.preview || "")}</div>
          <div class="history-card-meta">
            ${t.is_active ? "<strong>Đang mở</strong> ·" : ""}
            <span>${escapeHtml(String(t.turn_count || 0))} lượt</span>
            <span>· ${escapeHtml(modelMeta(t.model).short)}</span>
            ${t.updated_label ? `<span>· ${escapeHtml(t.updated_label)}</span>` : ""}
          </div>
        </div>
      `
          )
          .join("")
      : `<div class="ambiguity-desc">${q ? "Không tìm thấy cuộc trò chuyện khớp từ khóa." : "Chưa có cuộc trò chuyện nào được lưu trong phiên này."}</div>`;

    const isConfirmSession = state.confirmClearScope === "session";
    const isConfirmAll = state.confirmClearScope === "all";

    bodyHtml = `
      <div class="drawer-section">
        <div class="pop-title">
          <span>Phiên: ${escapeHtml(scopeTitle)}</span>
          <button type="button" id="btnHistNewThread" class="top-btn" ${state.busyHistory ? "disabled" : ""}>${ICON_PLUS}<span>Mới</span></button>
        </div>
        <div class="ws-input-row">
          <input type="text" id="historySearchInput" class="ws-input" placeholder="Tìm trong lịch sử..." value="${escapeHtml(state.historySearch)}" />
        </div>
        <div class="inspect-list">${listHtml}</div>
      </div>

      <div class="danger-zone">
        <div class="pop-title"><span>Xóa lịch sử</span></div>
        <button type="button" id="btnToggleDeleteRemote" class="setting-row ${state.deleteRemoteSync ? "on" : ""}">
          <span>Xóa đồng bộ trên gemini.google.com/app</span>
          <span class="setting-state">${state.deleteRemoteSync ? "BẬT" : "TẮT"}</span>
        </button>
        <div class="danger-row">
          <button type="button" id="btnClearSessionHistory" class="btn-danger ${isConfirmSession ? "confirming" : ""}" ${state.busyHistory ? "disabled" : ""}>
            ${ICON_TRASH}<span>${isConfirmSession ? "Bấm lần nữa để xác nhận xóa phiên này" : "Xóa lịch sử phiên này"}</span>
          </button>
          <button type="button" id="btnClearAllHistory" class="btn-danger ${isConfirmAll ? "confirming" : ""}" ${state.busyHistory ? "disabled" : ""}>
            ${ICON_TRASH}<span>${isConfirmAll ? "Xác nhận xóa TẤT CẢ phiên" : "Xóa tất cả phiên"}</span>
          </button>
          ${
            state.confirmClearScope
              ? `<button type="button" id="btnCancelClearConfirm" class="top-btn">Hủy</button>`
              : ""
          }
        </div>
      </div>
    `;
  } else {
    const filteredRem = q
      ? state.remoteChats.filter((c) => String(c.title || "").toLowerCase().includes(q))
      : state.remoteChats;
    const remListHtml = filteredRem.length
      ? filteredRem
          .map(
            (c) => `
        <div class="history-card">
          <div class="history-card-top">
            <span class="history-card-title" data-read-remote="${escapeHtml(c.cid)}" title="${escapeHtml(c.title)}">${escapeHtml(c.title)}</span>
            <button type="button" class="history-del-btn" data-del-remote="${escapeHtml(c.cid)}" title="Xóa trên Gemini Web" ${state.busyHistory ? "disabled" : ""}>${ICON_TRASH}</button>
          </div>
          <div class="history-card-meta">
            ${c.is_pinned ? "<strong>Đã ghim</strong> ·" : ""}
            <span>${escapeHtml(c.cid.slice(0, 10))}</span>
            ${c.updated_label ? `<span>· ${escapeHtml(c.updated_label)}</span>` : ""}
          </div>
        </div>
      `
          )
          .join("")
      : `<div class="ambiguity-desc">${state.remoteLoading ? "Đang tải danh sách từ gemini.google.com/app..." : "Chưa có cuộc trò chuyện nào trên Gemini Web."}</div>`;

    const previewHtml = state.remotePreview
      ? `
        <div class="drawer-section">
          <div class="pop-title">
            <span>Xem trước: ${escapeHtml(state.remotePreview.title)}</span>
            <button type="button" id="btnCloseRemotePrev" class="attach-chip-remove">${ICON_CLOSE}</button>
          </div>
          <div class="inspect-preview">${escapeHtml(
            (state.remotePreview.turns || [])
              .map((t) => `[${t.role === "user" ? "Bạn" : "Gemini"}]\n${t.text || ""}`)
              .join("\n\n---\n\n") || "(trống)"
          )}</div>
        </div>
      `
      : "";

    const isConfirmRemAll = state.confirmClearScope === "remote_all";
    bodyHtml = `
      <div class="drawer-section">
        <div class="pop-title">
          <span>Tài khoản gemini.google.com/app</span>
          <button type="button" id="btnRefreshRemoteHist" class="top-btn" ${state.remoteLoading ? "disabled" : ""}>${ICON_REFRESH}<span>${state.remoteLoading ? "Đang tải" : "Tải lại"}</span></button>
        </div>
        <div class="ws-input-row">
          <input type="text" id="historySearchInput" class="ws-input" placeholder="Tìm trên Gemini Web..." value="${escapeHtml(state.historySearch)}" />
        </div>
        ${state.remoteError ? `<div class="ambiguity-desc" style="color:var(--err)">${escapeHtml(state.remoteError)}</div>` : ""}
        <div class="inspect-list">${remListHtml}</div>
      </div>
      ${previewHtml}
      ${
        state.remoteChats.length > 0
          ? `<div class="danger-zone">
               <div class="danger-row">
                 <button type="button" id="btnClearRemoteAll" class="btn-danger ${isConfirmRemAll ? "confirming" : ""}" ${state.busyHistory ? "disabled" : ""}>
                   ${ICON_TRASH}<span>${isConfirmRemAll ? `Xác nhận xóa ${state.remoteChats.length} mục` : "Xóa tất cả mục đang hiện"}</span>
                 </button>
                 ${isConfirmRemAll ? `<button type="button" id="btnCancelClearConfirm" class="top-btn">Hủy</button>` : ""}
               </div>
             </div>`
          : ""
      }
    `;
  }

  drawer.innerHTML = `
    <div class="drawer-head">
      <span>Lịch sử trò chuyện</span>
      <button type="button" id="btnCloseHistory" class="top-btn">${ICON_CLOSE}</button>
    </div>
    <div class="drawer-body">
      <div class="tabs-bar">
        <button type="button" class="tab-btn ${state.historyTab === "session" ? "active" : ""}" data-hist-tab="session">Phiên hiện tại (${state.chatThreads.length})</button>
        <button type="button" class="tab-btn ${state.historyTab === "remote" ? "active" : ""}" data-hist-tab="remote">Trên Gemini Web${state.remoteChats.length ? ` (${state.remoteChats.length})` : ""}</button>
      </div>
      ${bodyHtml}
    </div>
  `;

  el("btnCloseHistory").onclick = () => {
    state.historyOpen = false;
    state.confirmClearScope = "";
    clearConfirmTimer();
    renderHistoryDrawer();
    renderTopBar();
  };

  drawer.querySelectorAll("[data-hist-tab]").forEach((btn) => {
    btn.onclick = () => {
      state.historyTab = btn.dataset.histTab;
      state.confirmClearScope = "";
      clearConfirmTimer();
      renderHistoryDrawer();
      if (state.historyTab === "remote" && state.remoteChats.length === 0 && !state.remoteLoading) {
        loadRemoteHistory();
      }
    };
  });

  const searchInput = el("historySearchInput");
  if (searchInput) {
    searchInput.addEventListener("input", () => {
      state.historySearch = searchInput.value;
      renderHistoryDrawer();
      const ref = el("historySearchInput");
      if (ref) {
        ref.focus?.();
        try {
          ref.setSelectionRange?.(ref.value.length, ref.value.length);
        } catch {}
      }
    });
  }

  const btnNew = el("btnHistNewThread");
  if (btnNew) btnNew.onclick = () => startNewChatThread();

  drawer.querySelectorAll("[data-open-thread]").forEach((node) => {
    node.onclick = () => switchChatThread(node.dataset.openThread);
  });
  drawer.querySelectorAll("[data-del-thread]").forEach((node) => {
    node.onclick = (ev) => {
      ev.stopPropagation?.();
      deleteChatThread(node.dataset.delThread);
    };
  });

  const btnToggleRem = el("btnToggleDeleteRemote");
  if (btnToggleRem) {
    btnToggleRem.onclick = () => {
      state.deleteRemoteSync = !state.deleteRemoteSync;
      renderHistoryDrawer();
    };
  }
  const btnClearSess = el("btnClearSessionHistory");
  if (btnClearSess) btnClearSess.onclick = () => triggerClearHistory("session");
  const btnClearAll = el("btnClearAllHistory");
  if (btnClearAll) btnClearAll.onclick = () => triggerClearHistory("all");
  const btnClearRemAll = el("btnClearRemoteAll");
  if (btnClearRemAll) btnClearRemAll.onclick = () => triggerClearHistory("remote_all");
  const btnCancelConf = el("btnCancelClearConfirm");
  if (btnCancelConf) {
    btnCancelConf.onclick = () => {
      state.confirmClearScope = "";
      clearConfirmTimer();
      renderHistoryDrawer();
    };
  }

  const btnRefRem = el("btnRefreshRemoteHist");
  if (btnRefRem) btnRefRem.onclick = () => loadRemoteHistory();
  drawer.querySelectorAll("[data-read-remote]").forEach((node) => {
    node.onclick = () => previewRemoteChat(node.dataset.readRemote);
  });
  drawer.querySelectorAll("[data-del-remote]").forEach((node) => {
    node.onclick = (ev) => {
      ev.stopPropagation?.();
      deleteRemoteChat(node.dataset.delRemote);
    };
  });
  const btnClosePrev = el("btnCloseRemotePrev");
  if (btnClosePrev) {
    btnClosePrev.onclick = () => {
      state.remotePreview = null;
      renderHistoryDrawer();
    };
  }
}

function render() {
  renderTopBar();
  renderHostModeBar();
  renderBanners();
  renderChatList();
  renderComposerAttachments();
  renderComposerToolbar();
  renderAtPicker();
  renderSettingsPopover();
  renderDrawer();
  renderHistoryDrawer();
  renderRoutingAdvisorModal();
  renderCompactModal();
}

function bindEvents() {
  el("btnResetChat").onclick = () => resetChat();
  el("btnSendDirect").onclick = () => sendDirectChat();
  el("btnSendAgent").onclick = () => sendTaskToAgent();

  el("composerModelSelect").onchange = (ev) => {
    const val = ev.target.value;
    const hm = state.hostMode;
    const isDeg = hm
      ? Boolean(hm.upstream_degraded) || state.degradedModels.includes(hm.panel_model)
      : false;
    const hostModel = hm ? (isDeg ? "auto" : hm.panel_model) : "";
    if (state.mirrorMode && hm && val !== hostModel) {
      state.mirrorMode = false;
      state.prefs.mirror_mode = false;
      renderHostModeBar();
      savePrefs({ selected_model: val, mirror_mode: false });
      showToast("Đã tắt Đồng bộ — đang chọn model thủ công");
    } else {
      savePrefs({ selected_model: val });
    }
  };
  el("composerEffortSelect").onchange = (ev) => {
    const val = ev.target.value;
    const hm = state.hostMode;
    if (state.mirrorMode && hm && val !== hm.panel_thinking) {
      state.mirrorMode = false;
      state.prefs.mirror_mode = false;
      renderHostModeBar();
      savePrefs({ thinking_level: val, mirror_mode: false });
      showToast("Đã tắt Đồng bộ — đang chọn Thinking thủ công");
    } else {
      savePrefs({ thinking_level: val });
    }
  };

  el("btnAttachContext").onclick = () => {
    state.atPickerOpen = !state.atPickerOpen;
    state.atFilter = "";
    state.atReplaceStart = -1;
    state.ctxView = "menu";
    if (state.atPickerOpen) loadContextCatalog("summary");
    renderAtPicker();
  };

  const btnPatchToolbar = el("btnTogglePatchMode");
  if (btnPatchToolbar) {
    btnPatchToolbar.onclick = async () => {
      const nextOn = !state.prefs.patch_first_mode;
      await savePrefs({ patch_first_mode: nextOn }, false);
      showToast(
        nextOn
          ? "Đã bật Patch-First (xuất Unified Diff áp trực tiếp)"
          : "Đã tắt chế độ Patch-First"
      );
    };
  }

  const localFi = el("ctxLocalFileInput");
  if (localFi) {
    localFi.onchange = (ev) => {
      handleLocalContextFiles(ev.target.files);
    };
  }

  el("drawerBackdrop").onclick = () => {
    state.drawerOpen = false;
    state.historyOpen = false;
    state.confirmClearScope = "";
    clearConfirmTimer();
    renderDrawer();
    renderHistoryDrawer();
    renderTopBar();
  };

  document.addEventListener("click", () => {
    if (state.settingsOpen) {
      state.settingsOpen = false;
      renderSettingsPopover();
      renderTopBar();
    }
  });

  const input = el("promptInput");
  input.addEventListener("input", () => {
    autoGrow(input);
    const pos = input.selectionStart ?? input.value.length;
    const before = input.value.slice(0, pos);
    const mAt = before.match(/(?:^|\s)@([^\s@]*)$/);
    const mSlash = before.match(/(?:^|\s)\/([^\s/]*)$/);
    if (mAt) {
      const needLoad = !state.atPickerOpen || state.ctxView !== "mentions";
      state.atPickerOpen = true;
      state.ctxView = "mentions";
      state.atFilter = mAt[1] || "";
      state.atReplaceStart = before.length - mAt[1].length - 1;
      if (needLoad) loadContextCatalog("mentions");
      renderAtPicker();
    } else if (mSlash) {
      const needLoad = !state.atPickerOpen || state.ctxView !== "actions";
      state.atPickerOpen = true;
      state.ctxView = "actions";
      state.atFilter = mSlash[1] || "";
      state.atReplaceStart = before.length - mSlash[1].length - 1;
      if (needLoad) loadContextCatalog("actions");
      renderAtPicker();
    } else if (state.atPickerOpen && state.atReplaceStart >= 0) {
      closeContextPicker();
    }
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.atPickerOpen) {
      e.preventDefault();
      closeContextPicker();
      return;
    }
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendDirectChat();
    }
  });
}

// Register host lifecycle callbacks BEFORE connect()
app.ontoolinput = (params) => {
  const argCid = params?.arguments?.conversation_id;
  if (typeof argCid === "string" && /^[0-9a-fA-F-]{8,64}$/.test(argCid.trim())) {
    state.pinnedConversationId = argCid.trim();
    state.pinSource = "host";
    state.lastHostCid = state.pinnedConversationId;
    saveViewPin();
  }
  if (state.status === "loading") render();
};

app.ontoolresult = (result) => {
  const payload = parseStructured(result);
  if (payload) applyPayload(payload);
};

app.onhostcontextchanged = (ctx) => {
  if (ctx?.theme) applyDocumentTheme(ctx.theme);
  if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
  const hostCid = extractHostCid(ctx);
  if (hostCid) state.lastHostCid = hostCid;
  if (
    hostCid &&
    ["", "host", "auto_unique"].includes(state.pinSource) &&
    hostCid !== state.pinnedConversationId
  ) {
    state.pinnedConversationId = hostCid;
    state.pinSource = "host";
    state.messages = [];
    state.pendingAttachments = [];
    saveViewPin();
    selectTabConversation(hostCid, "host", true);
  }
};

async function init() {
  bindEvents();
  render();
  try {
    await app.connect();
    const ctx = app.getHostContext();
    if (ctx?.theme) applyDocumentTheme(ctx.theme);
    if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    state.hostCaps = app.getHostCapabilities() || {};
    if (state.prefs.attach_pill) {
      syncComposerPill(true);
    }
    const hostCid = extractHostCid(ctx);
    const saved = ctx?.viewState;
    let restoredFromViewState = false;
    if (
      saved &&
      typeof saved === "object" &&
      saved.pinSource === "manual" &&
      typeof saved.pinnedConversationId === "string" &&
      saved.pinnedConversationId
    ) {
      if (typeof saved.syncTranscript === "boolean") {
        state.syncTranscript = saved.syncTranscript;
      }
      state.pinnedConversationId = saved.pinnedConversationId;
      state.pinSource = "manual";
      if (hostCid) state.lastHostCid = hostCid;
      restoredFromViewState = true;
    } else if (hostCid) {
      state.pinnedConversationId = hostCid;
      state.pinSource = "host";
      state.lastHostCid = hostCid;
      saveViewPin();
    } else if (saved && typeof saved === "object") {
      if (typeof saved.syncTranscript === "boolean") {
        state.syncTranscript = saved.syncTranscript;
      }
      if (typeof saved.pinnedConversationId === "string" && saved.pinnedConversationId) {
        state.pinnedConversationId = saved.pinnedConversationId;
        state.pinSource = saved.pinSource || "viewState";
        restoredFromViewState = true;
      }
    }
    render();
    syncHost();
    setInterval(syncHost, 2500);
    window.addEventListener("focus", () => syncHost());
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden) syncHost();
    });
    if (restoredFromViewState) {
      refreshStatus(false);
    } else {
      setTimeout(() => {
        if (state.status === "loading") {
          refreshStatus(false);
        }
      }, 350);
    }
  } catch (err) {
    state.status = "error";
    state.error = "Không thể kết nối host MCP App: " + (err?.message || err);
    state.errorMeta = classifyErrorMetaLocal(state.error, null);
    render();
  }
}

init();
