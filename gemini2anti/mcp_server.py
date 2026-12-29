"""
MCP Server (Model Context Protocol) cho Google Gemini Web (gemini.google.com/app).
Tích hợp trực tiếp vào Antigravity IDE và Antigravity CLI (agy),
bao gồm giao diện MCP App Panel (Side Pane & Global Sidebar) với cơ chế
ghim cứng transcript.jsonl và ngữ cảnh chỉ-đọc theo TỪNG phiên (tuyệt đối không đọc lẫn phiên).
"""

import asyncio
from contextlib import asynccontextmanager
import ctypes
import hashlib
import inspect
import json
import logging
import os
from pathlib import Path
import re
import subprocess
import time
import uuid
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import mcp.types as mcp_types
try:
    from mcp.server.fastmcp import FastMCP, Context
except (ImportError, ModuleNotFoundError):
    from mcp.server.mcpserver import MCPServer as FastMCP, Context

from gemini2anti import __version__ as BRIDGE_VERSION
from gemini2anti.client import (
    bridge,
    GeminiTimeoutError,
    STATUS_LOCK_WAIT_TIMEOUT_SEC,
    is_transient_network_error,
    load_panel_prefs,
    save_panel_prefs,
    resolve_thinking_and_prompt,
    sanitize_chat_history_for_ui,
    async_load_panel_chat_history,
    async_append_panel_chat_exchange,
    async_revert_panel_chat_from,
    async_clear_panel_chat_history,
    async_list_panel_chat_threads,
    async_create_new_panel_thread,
    async_select_panel_thread,
    async_delete_panel_thread,
    async_clear_all_panel_chat_histories,
    async_load_session_workspaces,
    async_save_session_workspaces,
)
try:
    from gemini2anti.client import (
        GEMINI_WEB_LOGIN_URL,
        classify_gemini_error,
    )
except ImportError:
    GEMINI_WEB_LOGIN_URL = "https://gemini.google.com/app"

    def classify_gemini_error(
        exc: BaseException,
        *,
        phase: str = "",
        elapsed_sec: Optional[float] = None,
    ) -> Dict[str, Any]:
        """Fallback phân loại lỗi khi chạy unit test cô lập hoặc client chưa xuất helper."""
        from gemini2anti import client as _cmod

        msg = str(exc or "").strip()
        low = msg.lower()
        exc_name = type(exc).__name__
        auth_err_cls = getattr(_cmod, "AuthError", ())
        api_err_cls = getattr(_cmod, "APIError", ())
        gem_err_cls = getattr(_cmod, "GeminiError", ())
        tmp_blk_cls = getattr(_cmod, "TemporarilyBlockedError", ())
        usage_lim_cls = getattr(_cmod, "UsageLimitExceededError", ())
        model_inv_cls = getattr(_cmod, "ModelInvalidError", ())

        is_auth = (
            (bool(auth_err_cls) and isinstance(exc, auth_err_cls))
            or (isinstance(exc, ValueError) and "cookie đăng nhập gemini" in low)
            or (
                isinstance(exc, RuntimeError)
                and any(tok in low for tok in ("hết hạn hoặc chưa xác thực", "unauthenticated"))
            )
            or (
                bool(gem_err_cls)
                and isinstance(exc, gem_err_cls)
                and any(tok in low for tok in ("unauthenticated", "permission denied", "cookie"))
            )
            or (
                bool(api_err_cls)
                and isinstance(exc, api_err_cls)
                and bool(
                    re.search(
                        r"\b(?:401|403)\b|unauthenticated|unauthorized|permission denied",
                        msg,
                        re.IGNORECASE,
                    )
                )
            )
        )
        if is_auth:
            return {
                "code": "auth_required",
                "title": "Phiên đăng nhập Gemini Web đã hết hạn hoặc bị đăng xuất",
                "reason": msg or "Cookie / phiên xác thực Google Gemini Web không còn hợp lệ.",
                "action_hint": (
                    f"Mở {GEMINI_WEB_LOGIN_URL} trên trình duyệt (Edge/Chrome/Firefox), "
                    "đăng nhập lại tài khoản Google rồi bấm 'Kết nối lại / Làm mới'."
                ),
                "auth_required": True,
                "retryable": False,
                "login_url": GEMINI_WEB_LOGIN_URL,
            }
        if (bool(tmp_blk_cls) and isinstance(exc, tmp_blk_cls)) or (
            bool(api_err_cls) and isinstance(exc, api_err_cls) and "429" in msg
        ):
            return {
                "code": "rate_limited",
                "title": "Gemini Web tạm giới hạn tần suất (429)",
                "reason": msg or "Hệ thống Google tạm thời giới hạn tốc độ yêu cầu.",
                "action_hint": "Đợi 1–3 phút rồi thử lại hoặc chuyển sang model Tự động.",
                "auth_required": False,
                "retryable": True,
                "login_url": "",
            }
        if (bool(usage_lim_cls) and isinstance(exc, usage_lim_cls)) or (
            bool(api_err_cls) and isinstance(exc, api_err_cls) and "usage limit" in low
        ):
            return {
                "code": "usage_limit",
                "title": "Đã chạm giới hạn lượt sử dụng của model",
                "reason": msg or "Tài khoản đã hết hạn mức tạm thời cho model này.",
                "action_hint": "Chuyển sang model Tự động (auto) hoặc chờ chu kỳ reset hạn mức.",
                "auth_required": False,
                "retryable": False,
                "login_url": "",
            }
        if (bool(model_inv_cls) and isinstance(exc, model_inv_cls)) or "inconsistent" in low:
            return {
                "code": "model_inconsistent",
                "title": "Model không khả dụng hoặc không đồng nhất với phiên",
                "reason": msg or "Model đang chọn không tương thích với phiên chat hiện tại.",
                "action_hint": "Chuyển sang model Tự động hoặc tạo đoạn chat mới.",
                "auth_required": False,
                "retryable": False,
                "login_url": "",
            }
        if isinstance(exc, GeminiTimeoutError) and "khởi tạo phiên" in low:
            return {
                "code": "init_timeout",
                "title": "Hết thời gian chờ khởi tạo kết nối Gemini Web",
                "reason": msg,
                "action_hint": "Kiểm tra mạng/VPN hoặc trình duyệt rồi bấm Kết nối lại.",
                "auth_required": False,
                "retryable": True,
                "login_url": "",
            }
        watchdog_hit = any(
            tok in low for tok in ("watchdog", "recovery timed out", "silently aborted", "stream suspended")
        ) or (
            (elapsed_sec is not None and elapsed_sec >= 285.0)
            and (
                isinstance(exc, (GeminiTimeoutError, TimeoutError))
                or (bool(gem_err_cls) and isinstance(exc, gem_err_cls))
                or (bool(api_err_cls) and isinstance(exc, api_err_cls))
            )
        )
        if watchdog_hit:
            dur_str = (
                f"~{int(round(elapsed_sec))}s (ngưỡng watchdog 300s)"
                if (elapsed_sec is not None and elapsed_sec >= 285.0)
                else "ngưỡng watchdog luồng stream (300s chế độ Extended Thinking / 120s chế độ nhanh)"
            )
            return {
                "code": "stream_watchdog_timeout",
                "title": "Ngắt kết nối do quá thời gian chờ phản hồi từ Gemini Web",
                "reason": (
                    f"Luồng phản hồi bị đóng sau {dur_str} mà không nhận thêm dữ liệu mới từ máy chủ"
                    + (f" ({msg})." if msg else ".")
                ),
                "action_hint": (
                    "Chuyển sang model Tự động, mở đoạn chat mới cho gọn ngữ cảnh, chia nhỏ yêu cầu "
                    "hoặc tăng GEMINI_WEB_STREAM_WATCHDOG_SEC nếu cần."
                ),
                "auth_required": False,
                "retryable": True,
                "login_url": "",
            }
        if isinstance(exc, (TimeoutError, GeminiTimeoutError)):
            return {
                "code": "stream_timeout",
                "title": "Hết thời gian chờ phản hồi từ Gemini Web",
                "reason": _format_exc(exc, phase=phase),
                "action_hint": "Thử lại hoặc bấm Kết nối lại / Làm mới.",
                "auth_required": False,
                "retryable": True,
                "login_url": "",
            }
        if isinstance(exc, (ConnectionError, BrokenPipeError, OSError)) or any(
            tok in low for tok in ("connection", "reset", "eof", "broken pipe", "network", "unreachable")
        ):
            return {
                "code": "network_reset",
                "title": "Đứt kết nối mạng tới Gemini Web",
                "reason": msg or f"{exc_name}: Kết nối mạng bị ngắt giữa chừng.",
                "action_hint": "Kiểm tra kết nối Internet/VPN rồi bấm Kết nối lại hoặc thử lại.",
                "auth_required": False,
                "retryable": True,
                "login_url": "",
            }
        if bool(api_err_cls) and isinstance(exc, api_err_cls) and re.search(r"status:\s*5\d\d", msg, re.IGNORECASE):
            return {
                "code": "server_5xx",
                "title": "Máy chủ Google Gemini Web gặp lỗi tạm thời (5xx)",
                "reason": msg,
                "action_hint": "Đợi vài giây rồi thử lại.",
                "auth_required": False,
                "retryable": True,
                "login_url": "",
            }
        return {
            "code": "unknown",
            "title": f"Lỗi Gemini Web ({exc_name})",
            "reason": _format_exc(exc, phase=phase),
            "action_hint": "Kiểm tra kết nối và thử lại hoặc bấm Làm mới.",
            "auth_required": False,
            "retryable": bool(is_transient_network_error(exc)),
            "login_url": "",
        }
from gemini2anti.delegation_policy import (
    VALID_PILL_PERMISSIONS,
    get_delegation_matrix_payload,
    sanitize_command_overrides,
)
from gemini2anti.routing_advisor import analyze_reply_patch_readiness, evaluate_routing_risk
from gemini2anti.stream_checkpoint import (
    checkpoint_store,
    compute_input_hash,
    evaluate_neon_stream_preflight,
    build_resume_prompt,
    stitch_resumed_output,
)
from gemini2anti.transcript_reader import (
    list_recent_conversations,
    resolve_conversation_id_strict,
    extract_session_path_hints,
    redact_secrets,
    is_user_conversation,
    read_conversation_turns,
    _iter_tail_transcript_objects,
)
from gemini2anti import host_sync
from gemini2anti import context_providers
from gemini2anti.session_context import (
    SafeSessionReader,
    discover_session_workspaces,
    build_session_snapshot,
    run_with_readonly_tools,
    strip_streaming_readonly_directives,
    _canonical_valid_workspace_dir,
)
from gemini2anti.web_context_budget import (
    async_load_shared_digest,
    async_update_shared_digest,
    async_copy_shared_digest,
    async_clear_shared_digest,
    format_shared_digest_block,
    async_load_shared_memory,
    async_get_shared_memory_sync_badge,
    async_record_shared_memory_turn,
    async_update_shared_memory_runtime,
    async_pull_shared_memory_delta,
    async_get_shared_memory_full_turn,
    async_search_shared_memory,
    async_mark_shared_memory_turns_superseded,
    async_clone_shared_memory_for_handover,
    async_clear_shared_memory,
    format_shared_memory_for_web,
    get_shared_memory_sync_badge,
    load_shared_memory,
    try_auto_inherit_shared_memory,
)

# Cấu hình logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("GeminiWebMCP")

APP_URI = "ui://gemini-web/panel.html"
PANEL_HTML_PATH = Path(__file__).resolve().parent / "ui_panel.html"

PANEL_META = {
    "ui": {
        "resourceUri": APP_URI,
        "visibility": ["model", "app"],
    },
    "com.google.antigravity/ui": {
        "entrypoints": [
            {"type": "aux_pane", "title": "Gemini Web"},
            {"type": "global", "title": "Gemini Web"},
        ]
    },
}

APP_ONLY_META = {
    "ui": {
        "visibility": ["app"],
    }
}

_CID_META_KEYS = (
    "conversationId",
    "conversation_id",
    "trajectoryId",
    "cascadeId",
    "com.google.antigravity/conversationId",
)

_HANDOVER_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_COMPACT_HEADER_RE = re.compile(r"^\s*#\s*Resuming from a compaction[^\n]*\n+", re.IGNORECASE)

_EMPTY_SESSION_CONTEXT: Dict[str, Any] = {
    "workspace_roots": [],
    "active_document": "",
    "cursor_line": None,
    "artifacts": [],
    "recent_steps": [],
    "tasks": [],
}

MCP_PROGRESS_HEARTBEAT_SEC: float = 10.0
MCP_RESULT_CACHE_TTL_SEC: float = 300.0
MCP_RESULT_CACHE_MAX_ENTRIES: int = 64
_MCP_EXEC_CACHE: Dict[str, Dict[str, Any]] = {}

PATCH_FIRST_CONTRACT_APPENDIX = (
    "[HỢP ĐỒNG ĐẦU RA — PATCH ÁP TRỰC TIẾP (TIẾT KIỆM QUOTA ANTIGRAVITY)]\n"
    "Trả lời ở dạng áp được ngay cho Agent Antigravity (Hands), KHÔNG viết dàn ý chung chung:\n"
    "1. File đích: liệt kê đúng đường dẫn tương đối trong workspace.\n"
    "2. Unified Diff / Code hoàn chỉnh: xuất khối ```diff (`--- a/...`, `+++ b/...`, `@@ ... @@`) "
    "hoặc khối code thay thế đầy đủ theo từng file (không lược bỏ bằng `...`).\n"
    "3. Kiểm chứng: nêu 1–3 lệnh test/build tối thiểu và nhắc kiểm tra `git status` / `git diff` sau khi áp."
)


class _AbortedByResetError(RuntimeError):
    """Internal marker so aborted-by-reset results are formatted cleanly without caching."""


def _format_exc(exc: BaseException, phase: str = "") -> str:
    """Đảm bảo exception rỗng (như `TimeoutError()`) luôn hiển thị kèm tên pha và hướng dẫn."""
    msg = str(exc).strip()
    if msg:
        return msg
    name = type(exc).__name__
    clean_phase = " ".join((phase or "").split())[:80]
    if isinstance(exc, (TimeoutError, GeminiTimeoutError)):
        suffix = f" (pha: {clean_phase})" if clean_phase else ""
        return (
            f"TimeoutError: Thao tác kết nối Gemini Web vượt quá thời gian chờ{suffix}. "
            "Vui lòng thử lại hoặc bấm Làm mới."
        )
    suffix = f" ({clean_phase})" if clean_phase else ""
    return f"{name}: Lỗi không có thông điệp chi tiết{suffix}."


_QUOTED_COOKIE_SECRET_RE = re.compile(
    r"""(?i)(["']?(?:__Secure-[13]PSID(?:TS|CC)?|GEMINI_SECURE_1PSID(?:TS|CC)?|(?:SA|A|H)?SID(?:CC)?)["']?\s*[:=]\s*)(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s;,\]}]+)"""
)


def _scrub_error_secrets(text: str) -> str:
    """Che giấu bí mật kể cả dạng JSON-quoted cookie (`{\"__Secure-1PSID\": \"...\"}`) trong thông báo lỗi."""
    if not text:
        return ""
    scrubbed = redact_secrets(text)
    return _QUOTED_COOKIE_SECRET_RE.sub(r"\1[REDACTED]", scrubbed)


def _invalidate_bridge_cookies() -> None:
    """Xóa cache cookie trên bridge để lần kết nối lại kế tiếp đọc cookie mới từ trình duyệt."""
    inv_fn = getattr(bridge, "invalidate_cookie_cache", None)
    if callable(inv_fn):
        try:
            inv_fn()
        except Exception as exc:
            logger.debug("invalidate_cookie_cache skipped: %s", exc)


def _build_error_meta(
    exc: BaseException,
    phase: str = "",
    elapsed_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """Chuẩn hóa thông tin lỗi có cấu trúc (nguyên nhân + hướng xử lý + auth/login_url) không rò rỉ cookie."""
    raw_fallback = _scrub_error_secrets(_format_exc(exc, phase=phase))
    try:
        raw_meta = classify_gemini_error(exc, phase=phase, elapsed_sec=elapsed_sec)
        if not isinstance(raw_meta, dict):
            raw_meta = {}
    except Exception:
        raw_meta = {}

    code = str(raw_meta.get("code") or "unknown").strip() or "unknown"
    title = _scrub_error_secrets(str(raw_meta.get("title") or "").strip())
    reason = _scrub_error_secrets(str(raw_meta.get("reason") or "").strip()) or raw_fallback
    hint = _scrub_error_secrets(str(raw_meta.get("action_hint") or "").strip())
    auth_required = bool(raw_meta.get("auth_required", False))
    retryable = bool(raw_meta.get("retryable", False))
    login_url = str(raw_meta.get("login_url") or (GEMINI_WEB_LOGIN_URL if auth_required else "")).strip()
    if auth_required and not login_url:
        login_url = GEMINI_WEB_LOGIN_URL

    if isinstance(exc, TimeoutError) and not str(exc).strip() and "TimeoutError:" not in reason:
        if reason and reason != raw_fallback:
            reason = f"TimeoutError: {reason}"
        else:
            reason = raw_fallback

    if title and title not in reason:
        error_text = f"{title}: {reason}"
    else:
        error_text = reason
    if hint and hint not in error_text:
        error_text = f"{error_text}\nHướng xử lý: {hint}"

    structured_fields: Dict[str, Any] = {
        "error_code": code,
        "error_title": title,
        "error_reason": reason,
        "error_hint": hint,
        "auth_required": auth_required,
        "login_url": login_url,
        "retryable": retryable,
    }
    return {
        "error": error_text,
        **structured_fields,
        "structured_fields": structured_fields,
    }


def _format_live_retry_stage(
    exc: BaseException,
    attempt_no: int,
    max_retries: Optional[int] = None,
    *,
    phase: str = "",
    elapsed_sec: Optional[float] = None,
) -> str:
    """Định dạng trạng thái tự kết nối lại kèm nguyên nhân đứt kết nối cụ thể."""
    eff_max = CHAT_NETWORK_MAX_RETRIES if max_retries is None else max_retries
    meta = _build_error_meta(exc, phase=phase, elapsed_sec=elapsed_sec)
    title = meta["error_title"] or type(exc).__name__
    raw_reason = " ".join((meta["error_reason"] or str(exc) or "").split())
    if title and raw_reason.startswith(title):
        raw_reason = raw_reason[len(title):].lstrip(" :—-")
    short_reason = raw_reason[:110].rstrip() + ("..." if len(raw_reason) > 110 else "")
    detail = f"{title}: {short_reason}" if short_reason else title
    return (
        f"Mất kết nối tạm thời tới Gemini Web ({detail}) "
        f"— đang tự kết nối lại (lần {attempt_no}/{eff_max})..."
    )


def _format_tool_error_text(
    prefix: str,
    exc: BaseException,
    *,
    phase: str = "",
    elapsed_sec: Optional[float] = None,
) -> str:
    """Định dạng chuỗi lỗi cho các tool text (`gemini_web_ask/chat/deep_research/account_info`)."""
    meta = _build_error_meta(exc, phase=phase, elapsed_sec=elapsed_sec)
    parts = [f"{prefix}: {meta['error_title'] or meta['error_reason']}"]
    parts.append(f"Lý do: {meta['error_reason']}")
    if meta["error_hint"]:
        parts.append(f"Hướng xử lý: {meta['error_hint']}")
    if meta["auth_required"] and meta["login_url"] and meta["login_url"] not in meta["error_hint"]:
        parts.append(f"Link đăng nhập: {meta['login_url']}")
    return "\n".join(parts)


def _get_panel_web_health(
    conv_key: str,
    chat_hist: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    ck = (conv_key or "").strip()
    sid = "panel_unpinned" if (not ck or ck == "unpinned") else f"panel_{ck}"
    if ck and ck != "unpinned" and chat_hist:
        seed_fn = getattr(bridge, "seed_web_context_from_history", None)
        if callable(seed_fn):
            try:
                return seed_fn(sid, chat_hist)
            except Exception:
                pass
    health_fn = getattr(bridge, "get_web_context_health", None)
    if callable(health_fn):
        try:
            return health_fn(sid)
        except Exception:
            pass
    return {
        "session_id": sid,
        "epoch": 1,
        "active_chars": 0,
        "raw_active_chars": 0,
        "scratch_tool_chars": 0,
        "ceiling_chars": 120_000,
        "usage_pct": 0.0,
        "raw_usage_pct": 0.0,
        "rollover_threshold_pct": 75,
        "turn_count_in_epoch": 0,
        "total_turns": 0,
        "rollover_pending": False,
        "rollover_reason": "",
        "detached_chars_total": 0,
        "near_limit": False,
        "level": "ok",
    }


def _get_bridge_client_health_safe() -> Dict[str, Any]:
    fn = getattr(bridge, "get_client_health", None)
    if callable(fn):
        try:
            res = fn()
            if isinstance(res, dict):
                return res
        except Exception:
            pass
    return {
        "client_active": False,
        "client_age_sec": 0.0,
        "client_idle_sec": 0.0,
        "turns_count": 0,
        "cookie_age_sec": 0.0,
        "inflight_turns": 0,
        "needs_recycle": False,
        "cookie_rotation_risk": False,
        "degraded_models": bridge.list_degraded_models() if callable(getattr(bridge, "list_degraded_models", None)) else [],
        "circuit_breakers": bridge.get_circuit_breaker_summary() if callable(getattr(bridge, "get_circuit_breaker_summary", None)) else {},
    }


_BG_RECYCLE_INFLIGHT: bool = False
_BG_RECYCLE_LAST_TS: float = 0.0
_BG_RECYCLE_COOLDOWN_SEC: float = 60.0


def _maybe_schedule_bg_client_recycle(client_health: Dict[str, Any]) -> bool:
    """Tự kích hoạt 1 tác vụ nền ping/recycle kết nối cũ khi rảnh (inflight_turns == 0), có single-flight + cooldown."""
    global _BG_RECYCLE_INFLIGHT, _BG_RECYCLE_LAST_TS
    if not isinstance(client_health, dict):
        return False
    if not client_health.get("client_active") or not client_health.get("needs_recycle"):
        return False
    if int(client_health.get("inflight_turns") or 0) > 0:
        return False
    ensure_fn = getattr(bridge, "ensure_healthy_client", None)
    if not callable(ensure_fn):
        return False
    now = time.monotonic()
    if _BG_RECYCLE_INFLIGHT or (now - _BG_RECYCLE_LAST_TS) < _BG_RECYCLE_COOLDOWN_SEC:
        return False
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return False
    _BG_RECYCLE_INFLIGHT = True
    _BG_RECYCLE_LAST_TS = now

    async def _runner() -> None:
        global _BG_RECYCLE_INFLIGHT
        try:
            await ensure_fn(force_recycle=False, probe_idle=True)
        except Exception as exc:
            logger.debug(f"Background client keepalive/recycle skipped: {exc}")
        finally:
            _BG_RECYCLE_INFLIGHT = False

    task = loop.create_task(_runner())
    task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)
    return True


def _evaluate_baseline_advisory(
    prefs: Dict[str, Any],
    *,
    action: str = "direct_chat",
    model: str = "",
    thinking_level: str = "",
    prompt_text: str = "",
    attachments: Optional[List[Dict[str, Any]]] = None,
    host_mode: Optional[Dict[str, Any]] = None,
    context_health: Optional[Dict[str, Any]] = None,
    client_health: Optional[Dict[str, Any]] = None,
    degraded_models: Optional[List[str]] = None,
    circuit_breakers: Optional[Dict[str, Any]] = None,
    sync_transcript: bool = True,
    panel_turn_count: int = 0,
    web_context_health: Optional[Dict[str, Any]] = None,
    session_telemetry: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ch = client_health if isinstance(client_health, dict) else _get_bridge_client_health_safe()
    deg = (
        list(degraded_models)
        if isinstance(degraded_models, list)
        else (
            list(ch.get("degraded_models") or [])
            if isinstance(ch.get("degraded_models"), list)
            else (bridge.list_degraded_models() if callable(getattr(bridge, "list_degraded_models", None)) else [])
        )
    )
    cbs = (
        circuit_breakers
        if isinstance(circuit_breakers, dict)
        else (
            ch.get("circuit_breakers")
            if isinstance(ch.get("circuit_breakers"), dict)
            else (bridge.get_circuit_breaker_summary() if callable(getattr(bridge, "get_circuit_breaker_summary", None)) else {})
        )
    )
    sel_model = (model or prefs.get("selected_model") or "auto").strip()
    sel_thinking = (thinking_level or prefs.get("thinking_level") or "high").strip()
    return evaluate_routing_risk(
        action=action,
        selected_model=sel_model,
        thinking_level=sel_thinking,
        prompt_text=prompt_text,
        attachments=attachments,
        host_mode=host_mode,
        context_health=context_health,
        client_health=ch,
        degraded_models=deg,
        circuit_breakers=cbs,
        sync_transcript=sync_transcript,
        panel_turn_count=panel_turn_count,
        prefs=prefs,
        web_context_health=web_context_health,
        session_telemetry=session_telemetry,
    )

@asynccontextmanager
async def _mcp_lifespan(_server: Any):
    """Tự động chạy OpenAI-compatible 0-Token Bridge trên 127.0.0.1:8781 cùng MCP Server."""
    openai_srv = None
    if os.environ.get("GEMINI_WEB_OPENAI_BRIDGE", "1").strip() != "0":
        try:
            from gemini2anti.openai_server import OpenAIBridgeServer

            openai_srv = OpenAIBridgeServer(bridge_instance=bridge, strict=False)
            await openai_srv.start()
        except Exception as exc:
            logger.warning("Không thể khởi động OpenAI bridge (bỏ qua): %s", exc)
            openai_srv = None
    try:
        yield {}
    finally:
        if openai_srv is not None:
            await openai_srv.stop()


mcp = FastMCP(
    name="gemini-web",
    instructions=(
        "Cầu nối tích hợp Google Gemini Web (gemini.google.com/app) vào Antigravity / agy. "
        "Quyền Pill Gemini Web gồm 3 cấp: `low` (AGY chủ trì, Web tư vấn khi được gọi), "
        "`medium` (đồng dẫn: Web xử lý kiến trúc/kế hoạch/gỡ lỗi khó với `model=\"panel\"`, AGY gom ngữ cảnh, sửa file & kiểm chứng), "
        "`high` (Web chủ trì toàn bộ suy luận như Brain; AGY chỉ gom dữ liệu thô, thực thi patch và chạy build/test kiểm chứng). "
        "Ưu tiên lệnh: `/kg4` (`/g4`, `kg4:`, `g4:`) luôn dùng `model=\"gemini-4\", extended_thinking=True`; "
        "các tác vụ Pill thông thường dùng `model=\"panel\"` kèm `conversation_id` và `workspace_dir`. "
        "Ranh giới phân bổ slash: Gemini Web chỉ suy luận/nghiên cứu và đọc chỉ-đọc ngữ cảnh phiên; "
        "Antigravity độc quyền ghi file workspace, chạy shell/test, `/browser`, `/schedule`, `/compact` và điều phối subagent `/teamwork`."
    ),
    lifespan=_mcp_lifespan,
)


def _get_request_context(ctx: Optional[Context]) -> Any:
    if ctx is None:
        return None
    try:
        rc = ctx.request_context
        if rc is not None:
            return rc
    except Exception:
        pass
    return getattr(ctx, "_request_context", None)


def _as_dict(obj: Any) -> Dict[str, Any]:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        try:
            dumped = obj.model_dump(exclude_none=True)
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            pass
    return {}


def _extract_cid_from_ctx(ctx: Optional[Context]) -> str:
    """Đọc conversationId từ request_context (MCP 2.x) hoặc _request_context nếu host có đính kèm."""
    rc = _get_request_context(ctx)
    if rc is None:
        return ""
    try:
        candidate_dicts: List[Dict[str, Any]] = []
        meta_dict = _as_dict(getattr(rc, "meta", None))
        if meta_dict:
            candidate_dicts.append(meta_dict)

        req_obj = getattr(rc, "request", None)
        params_obj = getattr(req_obj, "params", None) if req_obj is not None else getattr(rc, "params", None)
        params_dict = _as_dict(params_obj)
        if params_dict:
            p_meta = _as_dict(params_dict.get("_meta"))
            if p_meta:
                candidate_dicts.append(p_meta)
            candidate_dicts.append(params_dict)

        for md in candidate_dicts:
            for key in _CID_META_KEYS:
                val = md.get(key)
                if isinstance(val, str) and val.strip():
                    strict_res = resolve_conversation_id_strict(val.strip())
                    if strict_res["status"] == "pinned" and strict_res["conversation_id"]:
                        return strict_res["conversation_id"]
    except Exception:
        pass
    return ""


async def _extract_roots_from_ctx(ctx: Optional[Context]) -> List[str]:
    """Đọc MCP roots từ client nếu host hỗ trợ `list_roots()` với timeout ngắn an toàn."""
    rc = _get_request_context(ctx)
    if rc is None:
        return []
    session = getattr(rc, "session", None)
    if session is None:
        return []
    list_roots_fn = getattr(session, "list_roots", None)
    if not callable(list_roots_fn):
        return []

    try:
        # Nếu session cung cấp client_params/capabilities và không có `roots`, bỏ qua nhanh
        caps = getattr(ctx, "client_capabilities", None)
        if caps is not None and getattr(caps, "roots", None) is None:
            return []
    except Exception:
        pass

    try:
        res = await asyncio.wait_for(list_roots_fn(), timeout=1.0)
        roots = getattr(res, "roots", None) or []
        out: List[str] = []
        for r in roots:
            uri = getattr(r, "uri", None)
            if uri is not None:
                uri_str = str(uri).strip()
                if uri_str:
                    out.append(uri_str)
        return out
    except Exception:
        return []


def _resolve_model_and_thinking(
    model: str,
    extended_thinking: bool,
    prompt: str,
) -> Tuple[str, bool, str]:
    """Khi model='panel', đọc cấu hình từ bảng UI Gemini Web đã lưu."""
    if (model or "").strip().lower() == "panel":
        prefs = load_panel_prefs()
        sel_model = prefs.get("selected_model", "auto")
        ext, final_prompt = resolve_thinking_and_prompt(
            prompt, prefs.get("thinking_level", "high")
        )
        return sel_model, ext, final_prompt
    return model, extended_thinking, prompt


def _build_session_context_payload(
    conversation_id: str,
    workspace_roots: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if not conversation_id:
        return dict(_EMPTY_SESSION_CONTEXT)
    reader = SafeSessionReader(conversation_id, workspace_roots=workspace_roots)
    if not reader.valid:
        return dict(_EMPTY_SESSION_CONTEXT)
    ov = reader.overview()
    hints = extract_session_path_hints(conversation_id)
    return {
        "workspace_roots": ov.get("workspace_roots") or [],
        "active_document": hints.get("active_document") or "",
        "cursor_line": hints.get("cursor_line"),
        "artifacts": ov.get("artifacts") or [],
        "recent_steps": ov.get("recent_steps") or [],
        "tasks": ov.get("tasks") or [],
    }


async def _resolve_workspaces_for_cid(
    conversation_id: str,
    explicit_workspace_dir: str = "",
    ctx: Optional[Context] = None,
    persist_explicit: bool = False,
) -> List[str]:
    ws_dir = (explicit_workspace_dir or "").strip()
    if ws_dir:
        valid_dir = _canonical_valid_workspace_dir(ws_dir)
        if valid_dir is not None:
            roots_list = [str(valid_dir)]
            if persist_explicit:
                await async_save_session_workspaces(conversation_id, roots_list)
            return discover_session_workspaces(conversation_id, explicit_dirs=roots_list)

    saved = await async_load_session_workspaces(conversation_id)
    if saved:
        return discover_session_workspaces(conversation_id, explicit_dirs=saved)

    mcp_roots = await _extract_roots_from_ctx(ctx)
    return discover_session_workspaces(conversation_id, mcp_roots=mcp_roots)


async def _context_state_strict(
    conversation_id: str = "",
    sync_transcript: bool = True,
    workspace_dir: str = "",
    ctx: Optional[Context] = None,
    persist_workspace: bool = False,
    include_host_sync: bool = False,
    threshold_pct: int = 75,
    include_viewed: bool = False,
) -> Dict[str, Any]:
    """
    Giải quyết ngữ cảnh CHẶT CHẼ cho 1 request:
    - Không fallback sang phiên khác khi ID sai/thiếu/subagent.
    - Khi có >= 2 phiên vừa hoạt động trong 180s mà không có ID rõ ràng -> `pin_status="ambiguous"`.
    """
    recent = await asyncio.to_thread(list_recent_conversations, 12)
    if not sync_transcript:
        if include_viewed:
            tstate, raw_hist, viewed_info = await asyncio.gather(
                async_list_panel_chat_threads("standalone"),
                async_load_panel_chat_history("standalone"),
                asyncio.to_thread(host_sync.detect_viewed_conversation_info),
            )
        else:
            tstate, raw_hist = await asyncio.gather(
                async_list_panel_chat_threads("standalone"),
                async_load_panel_chat_history("standalone"),
            )
            viewed_info = None
        out: Dict[str, Any] = {
            "recent_conversations": recent,
            "active_conversation": None,
            "pin_status": "unpinned",
            "pin_source": "",
            "ambiguous_candidates": [],
            "conv_key": "standalone",
            "session_context": dict(_EMPTY_SESSION_CONTEXT),
            "chat_history": sanitize_chat_history_for_ui(raw_hist),
            "thread_state": tstate,
            "error": None,
        }
        if include_host_sync or include_viewed:
            out["context_health"] = None
            out["host_mode"] = None
            out["viewed_info"] = viewed_info
        return out

    cid_arg = (conversation_id or "").strip()
    res = await asyncio.to_thread(resolve_conversation_id_strict, cid_arg, 180)
    if res["status"] == "pinned" and res["active_conversation"] is not None:
        active_conv = res["active_conversation"]
        conv_id = active_conv["id"]
        ws_roots = await _resolve_workspaces_for_cid(
            conv_id,
            explicit_workspace_dir=workspace_dir,
            ctx=ctx,
            persist_explicit=persist_workspace,
        )
        if include_host_sync:
            def _gather_pinned_sync():
                sc_payload = _build_session_context_payload(conv_id, ws_roots)
                hs_bundle = _read_host_sync_bundle(
                    conv_id,
                    threshold_pct,
                    include_viewed=include_viewed,
                )
                return sc_payload, hs_bundle

            (
                (session_context, (context_health, host_mode, viewed_info)),
                raw_hist,
                tstate,
            ) = await asyncio.gather(
                asyncio.to_thread(_gather_pinned_sync),
                async_load_panel_chat_history(conv_id),
                async_list_panel_chat_threads(conv_id),
            )
        else:
            session_context, raw_hist, tstate = await asyncio.gather(
                asyncio.to_thread(_build_session_context_payload, conv_id, ws_roots),
                async_load_panel_chat_history(conv_id),
                async_list_panel_chat_threads(conv_id),
            )
            context_health, host_mode = None, None
            viewed_info = (
                await asyncio.to_thread(host_sync.detect_viewed_conversation_info)
                if include_viewed
                else None
            )
        out = {
            "recent_conversations": recent,
            "active_conversation": active_conv,
            "pin_status": "pinned",
            "pin_source": res["pin_source"],
            "ambiguous_candidates": [],
            "conv_key": conv_id,
            "session_context": session_context,
            "chat_history": sanitize_chat_history_for_ui(raw_hist),
            "thread_state": tstate,
            "error": None,
        }
        if include_host_sync or include_viewed:
            out["context_health"] = context_health
            out["host_mode"] = host_mode
            out["viewed_info"] = viewed_info
        return out

    viewed_info = (
        await asyncio.to_thread(host_sync.detect_viewed_conversation_info)
        if include_viewed
        else None
    )
    out = {
        "recent_conversations": recent,
        "active_conversation": None,
        "pin_status": res["status"],
        "pin_source": "",
        "ambiguous_candidates": res["ambiguous_candidates"],
        "conv_key": "unpinned",
        "session_context": dict(_EMPTY_SESSION_CONTEXT),
        "chat_history": [],
        "thread_state": {"active_thread_id": "", "is_new_empty": True, "threads": []},
        "error": res.get("error"),
    }
    if include_host_sync or include_viewed:
        out["context_health"] = None
        out["host_mode"] = None
        out["viewed_info"] = viewed_info
    return out


def _safe_status_payload_from_ctx_state(
    status: Dict[str, Any],
    ctx_state: Dict[str, Any],
    prefs: Dict[str, Any],
    host_conversation_id: str = "",
    context_health: Optional[Dict[str, Any]] = None,
    viewed_info: Optional[Dict[str, Any]] = None,
    client_health: Optional[Dict[str, Any]] = None,
    host_mode: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    usage_summary = status.get("usage_summary") or {}
    ch = client_health if isinstance(client_health, dict) else _get_bridge_client_health_safe()
    degraded = (
        status.get("degraded_models")
        if isinstance(status.get("degraded_models"), list)
        else bridge.list_degraded_models()
    )
    cbs = (
        status.get("circuit_breakers")
        if isinstance(status.get("circuit_breakers"), dict)
        else (ch.get("circuit_breakers") if isinstance(ch.get("circuit_breakers"), dict) else None)
    )
    ac = ctx_state.get("active_conversation")
    if context_health is None and isinstance(ac, dict) and ac.get("id"):
        context_health = host_sync.read_context_health(
            ac["id"],
            threshold_pct=int(prefs.get("compact_threshold_pct", 75)),
        )
    chat_hist = ctx_state.get("chat_history") or []
    conv_key = str(ctx_state.get("conv_key") or "")
    web_context_health = _get_panel_web_health(conv_key, chat_hist)
    session_telemetry = (
        host_sync.read_session_telemetry(ac["id"], panel_chats=chat_hist)
        if isinstance(ac, dict) and ac.get("id")
        else None
    )
    panel_turn_count = sum(
        1 for m in chat_hist if isinstance(m, dict) and m.get("role") == "user"
    )
    sync_on = ctx_state.get("pin_status") != "unpinned"
    sync_badge = (
        get_shared_memory_sync_badge(conv_key)
        if (sync_on and conv_key and conv_key not in ("standalone", "unpinned"))
        else None
    )
    routing_advisory = _evaluate_baseline_advisory(
        prefs,
        action="direct_chat",
        host_mode=host_mode,
        context_health=context_health,
        client_health=ch,
        degraded_models=degraded,
        circuit_breakers=cbs,
        sync_transcript=sync_on,
        panel_turn_count=panel_turn_count,
        web_context_health=web_context_health,
        session_telemetry=session_telemetry,
    )
    v_info = viewed_info if isinstance(viewed_info, dict) else {}
    v_cid = str(v_info.get("cid") or host_conversation_id or "")
    v_source = str(v_info.get("source") or "")
    v_ann_ns = int(v_info.get("ann_view_ns") or 0)
    payload: Dict[str, Any] = {
        "bridge_version": BRIDGE_VERSION,
        "status": status.get("status", "connected"),
        "auth_source": status.get("auth_source", ""),
        "abuse_status": status.get("abuse_status", "clean"),
        "quotas": status.get("quotas") or {},
        "available_models": status.get("available_models") or [],
        "default_model": status.get("default_model", "gemini-4"),
        "usage_summary": usage_summary,
        "prefs": prefs,
        "delegation_matrix": get_delegation_matrix_payload(
            prefs,
            risk_context=routing_advisory,
            sync_badge=sync_badge,
        ),
        "shared_memory_sync": sync_badge,
        "recent_conversations": ctx_state["recent_conversations"],
        "active_conversation": ac,
        "pin_status": ctx_state["pin_status"],
        "pin_source": ctx_state["pin_source"],
        "ambiguous_candidates": ctx_state["ambiguous_candidates"],
        "session_context": ctx_state["session_context"],
        "chat_history": chat_hist,
        "active_thread_id": (ctx_state.get("thread_state") or {}).get("active_thread_id", ""),
        "is_new_empty": bool((ctx_state.get("thread_state") or {}).get("is_new_empty", True)),
        "chat_threads": (ctx_state.get("thread_state") or {}).get("threads") or [],
        "host_conversation_id": host_conversation_id,
        "viewed_conversation_id": v_cid,
        "viewed_conversation_source": v_source,
        "viewed_annotation_ns": v_ann_ns,
        "degraded_models": degraded,
        "context_health": context_health,
        "web_context_health": web_context_health,
        "session_telemetry": session_telemetry,
        "client_health": ch,
        "routing_advisory": routing_advisory,
        "active_job": _get_active_job_for_conv(conv_key),
        "updated_at": "Vừa cập nhật",
    }
    if isinstance(status.get("circuit_breakers"), dict):
        payload["circuit_breakers"] = status["circuit_breakers"]
    if "initializing" in status:
        payload["initializing"] = bool(status.get("initializing"))
    if "degraded_rpc" in status:
        payload["degraded_rpc"] = bool(status.get("degraded_rpc"))
    if ctx_state.get("error"):
        payload["error"] = ctx_state["error"]
    return payload


def _read_host_sync_bundle(
    conv_id: str,
    threshold_pct: int,
    *,
    include_viewed: bool = False,
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Đọc gộp context_health, host_mode và (tuỳ chọn) viewed_info trong một lần dispatch thread."""
    ctx_health = (
        host_sync.read_context_health(conv_id, threshold_pct)
        if conv_id
        else None
    )
    h_mode = host_sync.read_host_mode(conv_id) if conv_id else None
    v_info = host_sync.detect_viewed_conversation_info() if include_viewed else None
    return ctx_health, h_mode, v_info


async def _build_panel_payload(
    force_refresh: bool = False,
    conversation_id: str = "",
    sync_transcript: Optional[bool] = None,
    host_conversation_id: str = "",
    workspace_dir: str = "",
    ctx: Optional[Context] = None,
    persist_workspace: bool = False,
    viewed_info: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Thu thập trạng thái Gemini Web + prefs + ngữ cảnh phiên được ghim cho cả tool response và UI."""
    prefs = load_panel_prefs()
    sync_on = (
        bool(sync_transcript)
        if sync_transcript is not None
        else bool(prefs.get("sync_transcript", True))
    )
    threshold_pct = int(prefs.get("compact_threshold_pct", 75))
    ctx_state = await _context_state_strict(
        conversation_id=conversation_id,
        sync_transcript=sync_on,
        workspace_dir=workspace_dir,
        ctx=ctx,
        persist_workspace=persist_workspace,
        include_host_sync=True,
        threshold_pct=threshold_pct,
    )
    ac = ctx_state.get("active_conversation")
    context_health = ctx_state.get("context_health")
    host_mode = ctx_state.get("host_mode")
    try:
        if force_refresh:
            _invalidate_bridge_cookies()
        if _accepts_kwarg(bridge.get_status, "wait_timeout"):
            status = await bridge.get_status(
                force_refresh=force_refresh,
                wait_timeout=None if force_refresh else STATUS_LOCK_WAIT_TIMEOUT_SEC,
            )
        else:
            status = await bridge.get_status(force_refresh=force_refresh)
        ch = _get_bridge_client_health_safe()
        payload = _safe_status_payload_from_ctx_state(
            status,
            ctx_state=ctx_state,
            prefs=prefs,
            host_conversation_id=host_conversation_id,
            context_health=context_health,
            viewed_info=viewed_info,
            client_health=ch,
            host_mode=host_mode,
        )
        us = payload["usage_summary"]
        tier = us.get("tier_label") or "Google Gemini Web"
        weekly_pct = (us.get("weekly") or {}).get("left_pct")
        c5h_pct = (us.get("current_5h") or {}).get("left_pct")
        ac = payload.get("active_conversation")
        ac_label = f" | Ghim cứng phiên: #{ac['short_id']}" if ac else ""
        summary = (
            f"Đã mở bảng Gemini Web ({tier}). "
            f"Weekly: {weekly_pct if weekly_pct is not None else '—'}% left | "
            f"5h: {c5h_pct if c5h_pct is not None else '—'}% left | "
            f"Model đang chọn: {prefs.get('selected_model')} ({prefs.get('thinking_level')}){ac_label}."
        )
        return summary, payload
    except Exception as e:
        meta = _build_error_meta(e, phase="tải trạng thái Panel")
        err_txt = meta["error"]
        logger.error(f"Lỗi khi tải trạng thái Gemini Web panel: {err_txt}")
        ch = _get_bridge_client_health_safe()
        chat_hist = ctx_state.get("chat_history") or []
        conv_key = str(ctx_state.get("conv_key") or "")
        web_context_health = _get_panel_web_health(conv_key, chat_hist)
        session_telemetry = (
            host_sync.read_session_telemetry(ac["id"], panel_chats=chat_hist)
            if isinstance(ac, dict) and ac.get("id")
            else None
        )
        panel_turn_count = sum(
            1 for m in chat_hist if isinstance(m, dict) and m.get("role") == "user"
        )
        routing_advisory = _evaluate_baseline_advisory(
            prefs,
            action="direct_chat",
            host_mode=host_mode,
            context_health=context_health,
            client_health=ch,
            sync_transcript=sync_on,
            panel_turn_count=panel_turn_count,
            web_context_health=web_context_health,
            session_telemetry=session_telemetry,
        )
        sync_badge_err = (
            get_shared_memory_sync_badge(conv_key)
            if (sync_on and conv_key and conv_key not in ("standalone", "unpinned"))
            else None
        )
        payload = {
            "bridge_version": BRIDGE_VERSION,
            "status": "error",
            "auth_source": "",
            "error": err_txt,
            **meta["structured_fields"],
            "usage_summary": {
                "tier_label": "Google Gemini Web",
                "current_5h": {},
                "weekly": {},
                "ai_credits_remaining": None,
            },
            "quotas": {},
            "available_models": [],
            "default_model": "gemini-4",
            "prefs": prefs,
            "delegation_matrix": get_delegation_matrix_payload(
                prefs,
                risk_context=routing_advisory,
                sync_badge=sync_badge_err,
            ),
            "shared_memory_sync": sync_badge_err,
            "recent_conversations": ctx_state["recent_conversations"],
            "active_conversation": ctx_state["active_conversation"],
            "pin_status": ctx_state["pin_status"],
            "pin_source": ctx_state["pin_source"],
            "ambiguous_candidates": ctx_state["ambiguous_candidates"],
            "session_context": ctx_state["session_context"],
            "chat_history": chat_hist,
            "host_conversation_id": host_conversation_id,
            "context_health": context_health,
            "web_context_health": web_context_health,
            "session_telemetry": session_telemetry,
            "client_health": ch,
            "routing_advisory": routing_advisory,
            "degraded_models": ch.get("degraded_models") or bridge.list_degraded_models(),
            "active_job": _get_active_job_for_conv(conv_key),
            "updated_at": "Lỗi cập nhật",
        }
        summary_err = (
            f"Không thể kết nối Gemini Web — {meta['error_title']}: {meta['error_reason']}"
            if meta["error_title"] and meta["error_title"] not in meta["error_reason"]
            else f"Không thể kết nối Gemini Web: {meta['error_reason']}"
        )
        if meta["error_hint"]:
            summary_err += f" | Hướng xử lý: {meta['error_hint']}"
        return summary_err, payload


@mcp.resource(
    APP_URI,
    name="Gemini Web Panel",
    mime_type="text/html;profile=mcp-app",
    meta={"ui": {"prefersBorder": False}},
)
def gemini_web_panel_html() -> str:
    """Trả về giao diện HTML single-file của MCP App Gemini Web Panel."""
    return PANEL_HTML_PATH.read_text(encoding="utf-8")


@mcp.tool(name="gemini_web_panel", title="Gemini Web", meta=PANEL_META)
async def gemini_web_panel(
    refresh: bool = False,
    conversation_id: str = "",
    workspace_dir: str = "",
    ctx: Context = None,
) -> mcp_types.CallToolResult:
    """
    Mở bảng điều khiển Gemini Web (MCP App UI): xem % Weekly / 5h limit,
    chọn model & mức Thinking effort, đọc ngữ cảnh phiên Antigravity và chat trực tiếp 0 tốn token Antigravity.
    Khi gọi tool này từ cuộc trò chuyện, hãy truyền `conversation_id` của phiên hiện tại
    (từ `<user_information>`) và `workspace_dir` (nếu có) để ghim cứng bảng vào đúng phiên đó.
    """
    host_cid = _extract_cid_from_ctx(ctx)
    viewed_info = await asyncio.to_thread(host_sync.detect_viewed_conversation_info)
    viewed_cid = str(viewed_info.get("cid") or "")
    effective_host_cid = host_cid or viewed_cid
    cid_arg = (conversation_id or "").strip()
    pinned_cid = cid_arg if cid_arg else effective_host_cid
    summary, payload = await _build_panel_payload(
        force_refresh=bool(refresh),
        conversation_id=pinned_cid,
        host_conversation_id=effective_host_cid,
        workspace_dir=workspace_dir,
        ctx=ctx,
        persist_workspace=bool(workspace_dir.strip()),
        viewed_info=viewed_info,
    )
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=summary)],
        structured_content=payload,
    )


@mcp.tool(name="app_get_status", meta=APP_ONLY_META)
async def app_get_status(
    force_refresh: bool = False,
    conversation_id: str = "",
    sync_transcript: bool = True,
    ctx: Context = None,
) -> mcp_types.CallToolResult:
    """App-only: lấy hoặc làm mới trạng thái & quota Gemini Web theo đúng `conversation_id` của tab."""
    cid = (conversation_id or "").strip()
    host_cid = _extract_cid_from_ctx(ctx)
    viewed_info = await asyncio.to_thread(host_sync.detect_viewed_conversation_info)
    viewed_cid = str(viewed_info.get("cid") or "")
    effective_host_cid = host_cid or viewed_cid
    effective_cid = cid if cid else effective_host_cid
    summary, payload = await _build_panel_payload(
        force_refresh=bool(force_refresh),
        conversation_id=effective_cid,
        sync_transcript=bool(sync_transcript),
        host_conversation_id=effective_host_cid,
        ctx=ctx,
        viewed_info=viewed_info,
    )
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=summary)],
        structured_content=payload,
    )


@mcp.tool(name="app_select_conversation", meta=APP_ONLY_META)
async def app_select_conversation(
    conversation_id: str = "",
    sync_transcript: bool = True,
    ctx: Context = None,
) -> mcp_types.CallToolResult:
    """App-only: nạp metadata + session_context + lịch sử chat của đúng 1 phiên cho riêng tab hiện tại."""
    prefs = load_panel_prefs()
    ctx_state = await _context_state_strict(
        conversation_id=conversation_id,
        sync_transcript=bool(sync_transcript),
        ctx=ctx,
        include_host_sync=True,
        threshold_pct=int(prefs.get("compact_threshold_pct", 75)),
        include_viewed=True,
    )
    has_err = bool(ctx_state.get("error"))
    ac = ctx_state.get("active_conversation")
    context_health = ctx_state.get("context_health")
    host_mode = ctx_state.get("host_mode")
    viewed_info = ctx_state.get("viewed_info")
    viewed_info = viewed_info if isinstance(viewed_info, dict) else {}
    viewed_cid = str(viewed_info.get("cid") or "")
    ch = _get_bridge_client_health_safe()
    degraded = bridge.list_degraded_models()
    chat_hist = ctx_state["chat_history"] or []
    conv_key = str(ctx_state.get("conv_key") or "")
    web_context_health = _get_panel_web_health(conv_key, chat_hist)
    session_telemetry = (
        await asyncio.to_thread(host_sync.read_session_telemetry, ac["id"], chat_hist)
        if isinstance(ac, dict) and ac.get("id")
        else None
    )
    panel_turn_count = sum(
        1 for m in chat_hist if isinstance(m, dict) and m.get("role") == "user"
    )
    routing_advisory = _evaluate_baseline_advisory(
        prefs,
        action="direct_chat",
        host_mode=host_mode,
        context_health=context_health,
        client_health=ch,
        degraded_models=degraded,
        sync_transcript=bool(sync_transcript),
        panel_turn_count=panel_turn_count,
        web_context_health=web_context_health,
        session_telemetry=session_telemetry,
    )
    payload: Dict[str, Any] = {
        "bridge_version": BRIDGE_VERSION,
        "ok": not has_err,
        "pin_status": ctx_state["pin_status"],
        "pin_source": ctx_state["pin_source"],
        "ambiguous_candidates": ctx_state["ambiguous_candidates"],
        "recent_conversations": ctx_state["recent_conversations"],
        "active_conversation": ac,
        "session_context": ctx_state["session_context"],
        "chat_history": chat_hist,
        "active_thread_id": (ctx_state.get("thread_state") or {}).get("active_thread_id", ""),
        "is_new_empty": bool((ctx_state.get("thread_state") or {}).get("is_new_empty", True)),
        "chat_threads": (ctx_state.get("thread_state") or {}).get("threads") or [],
        "degraded_models": degraded,
        "context_health": context_health,
        "web_context_health": web_context_health,
        "session_telemetry": session_telemetry,
        "client_health": ch,
        "routing_advisory": routing_advisory,
        "viewed_conversation_id": viewed_cid,
        "viewed_conversation_source": str(viewed_info.get("source") or ""),
        "viewed_annotation_ns": int(viewed_info.get("ann_view_ns") or 0),
        "active_job": _get_active_job_for_conv(conv_key),
    }
    if has_err:
        payload["error"] = ctx_state["error"]
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=ctx_state.get("error") or "Selected conversation")],
        structured_content=payload,
        is_error=has_err,
    )


@mcp.tool(name="app_sync_host", meta=APP_ONLY_META)
async def app_sync_host(conversation_id: str = "") -> mcp_types.CallToolResult:
    """App-only: đọc chế độ (model/thinking) Antigravity đang dùng ở đúng phiên + cây Projects/Conversations (chỉ-đọc)."""
    cid = (conversation_id or "").strip()
    prefs = load_panel_prefs()
    host_mode = None
    context_health = None
    session_telemetry = None
    host_runtime = None
    sync_badge = None
    pinned_id = ""
    if cid and cid.lower() not in ("auto", "unpinned", "none", "off"):
        res = await asyncio.to_thread(resolve_conversation_id_strict, cid)
        if res["status"] == "pinned" and res["conversation_id"]:
            pinned_id = res["conversation_id"]
            host_mode = await asyncio.to_thread(host_sync.read_host_mode, pinned_id)
            context_health = await asyncio.to_thread(
                host_sync.read_context_health,
                pinned_id,
                int(prefs.get("compact_threshold_pct", 75)),
            )
            panel_hist = await async_load_panel_chat_history(pinned_id)
            session_telemetry = await asyncio.to_thread(
                host_sync.read_session_telemetry, pinned_id, panel_hist
            )
            host_runtime = await asyncio.to_thread(
                host_sync.read_host_runtime_state,
                pinned_id,
                panel_chats=panel_hist,
                threshold_pct=int(prefs.get("compact_threshold_pct", 75)),
            )
            sync_badge = await async_get_shared_memory_sync_badge(pinned_id)
    ch = _get_bridge_client_health_safe()
    _maybe_schedule_bg_client_recycle(ch)
    degraded = bridge.list_degraded_models()
    web_context_health = _get_panel_web_health(pinned_id or "standalone")
    if isinstance(host_mode, dict):
        pm = host_mode.get("panel_model") or "auto"
        is_deg = pm in degraded
        host_mode["upstream_degraded"] = is_deg
        host_mode["effective_panel_model"] = "auto" if is_deg else pm
    routing_advisory = _evaluate_baseline_advisory(
        prefs,
        action="direct_chat",
        host_mode=host_mode,
        context_health=context_health,
        client_health=ch,
        degraded_models=degraded,
        sync_transcript=bool(pinned_id),
        web_context_health=web_context_health,
        session_telemetry=session_telemetry,
    )
    sidebar = await asyncio.to_thread(host_sync.build_sidebar)
    viewed_info = await asyncio.to_thread(host_sync.detect_viewed_conversation_info)
    viewed_cid = str(viewed_info.get("cid") or "")
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Host synced")],
        structured_content={
            "bridge_version": BRIDGE_VERSION,
            "ok": True,
            "host_mode": host_mode,
            "host_runtime": host_runtime,
            "shared_memory_sync": sync_badge,
            "context_health": context_health,
            "web_context_health": web_context_health,
            "session_telemetry": session_telemetry,
            "client_health": ch,
            "routing_advisory": routing_advisory,
            "sidebar": sidebar,
            "degraded_models": degraded,
            "viewed_conversation_id": viewed_cid,
            "viewed_conversation_source": str(viewed_info.get("source") or ""),
            "viewed_annotation_ns": int(viewed_info.get("ann_view_ns") or 0),
        },
    )


def _stat_attachments_for_preflight(
    reader: Optional[SafeSessionReader],
    attachments: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """Ước lượng nhanh dung lượng tệp đính kèm (có cap) để đánh giá rủi ro payload nặng."""
    if not attachments or not isinstance(attachments, list):
        return []
    out: List[Dict[str, Any]] = []
    for idx, item in enumerate(attachments[:20]):
        if not isinstance(item, dict):
            continue
        entry = dict(item)
        if idx < 5 and reader is not None and reader.valid and entry.get("bytes") is None and entry.get("chars") is None:
            k = str(entry.get("kind") or "").strip().lower()
            target = str(entry.get("target") or "").strip()
            root = str(entry.get("root") or "").strip()
            if target:
                if k == "file":
                    resolved, _, err = reader._resolve_workspace_target(target, root=root, expect_dir=False)
                    if not err and resolved is not None:
                        try:
                            st_size = int(resolved.stat().st_size)
                            entry["bytes"] = st_size
                            entry["chars"] = min(st_size, 6000)
                        except OSError:
                            pass
                elif k == "artifact":
                    res = reader.read_artifact(target)
                    if res.get("ok"):
                        content = str(res.get("content") or "")
                        entry["bytes"] = len(content.encode("utf-8", errors="replace"))
                        entry["chars"] = min(len(content), 6000)
                elif k == "step":
                    try:
                        res = reader.read_step(int(target))
                        if res.get("ok"):
                            content = str(res.get("content") or "")
                            entry["bytes"] = len(content.encode("utf-8", errors="replace"))
                            entry["chars"] = min(len(content), 6000)
                    except (TypeError, ValueError):
                        pass
        out.append(entry)
    return out


@mcp.tool(name="app_preflight_check", meta=APP_ONLY_META)
async def app_preflight_check(
    action: str = "direct_chat",
    message: str = "",
    model: str = "",
    thinking_level: str = "",
    sync_transcript: bool = True,
    conversation_id: str = "",
    attachments: Optional[List[Dict[str, str]]] = None,
    panel_turn_count: int = 0,
) -> mcp_types.CallToolResult:
    """App-only: đánh giá rủi ro định tuyến trước khi bước vào suy luận (model, host mode, context health, payload, client health)."""
    prefs = load_panel_prefs()
    client_health = _get_bridge_client_health_safe()
    degraded_models = bridge.list_degraded_models()
    circuit_breakers = (
        bridge.get_circuit_breaker_summary()
        if callable(getattr(bridge, "get_circuit_breaker_summary", None))
        else (client_health.get("circuit_breakers") or {})
    )

    host_mode: Optional[Dict[str, Any]] = None
    context_health: Optional[Dict[str, Any]] = None
    session_telemetry: Optional[Dict[str, Any]] = None
    stat_attachments: Optional[List[Dict[str, Any]]] = (
        [dict(a) for a in attachments if isinstance(a, dict)]
        if isinstance(attachments, list)
        else None
    )

    cid_arg = (conversation_id or "").strip()
    if sync_transcript and cid_arg and cid_arg.lower() not in ("auto", "unpinned", "none", "off"):
        res_conv = await asyncio.to_thread(resolve_conversation_id_strict, cid_arg)
        if res_conv["status"] == "pinned" and res_conv["conversation_id"]:
            pinned_id = res_conv["conversation_id"]
            host_mode = await asyncio.to_thread(host_sync.read_host_mode, pinned_id)
            if isinstance(host_mode, dict):
                pm = host_mode.get("panel_model") or "auto"
                is_deg = pm in degraded_models
                host_mode["upstream_degraded"] = is_deg
                host_mode["effective_panel_model"] = "auto" if is_deg else pm
            context_health = await asyncio.to_thread(
                host_sync.read_context_health,
                pinned_id,
                int(prefs.get("compact_threshold_pct", 75)),
            )
            panel_hist_pf = await async_load_panel_chat_history(pinned_id)
            session_telemetry = await asyncio.to_thread(
                host_sync.read_session_telemetry, pinned_id, panel_hist_pf
            )
            if attachments and isinstance(attachments, list):
                ws_roots = await _resolve_workspaces_for_cid(pinned_id)

                def _stat_sync() -> List[Dict[str, Any]]:
                    r = SafeSessionReader(pinned_id, workspace_roots=ws_roots)
                    return _stat_attachments_for_preflight(r, attachments)

                stat_attachments = await asyncio.to_thread(_stat_sync)

    sel_model = (model or prefs.get("selected_model") or "auto").strip()
    sel_thinking = (thinking_level or prefs.get("thinking_level") or "high").strip()
    web_conv_key = (
        cid_arg
        if (sync_transcript and cid_arg and cid_arg.lower() not in ("auto", "unpinned", "none", "off"))
        else ("standalone" if not sync_transcript else "unpinned")
    )
    web_context_health = _get_panel_web_health(web_conv_key)
    advisory = evaluate_routing_risk(
        action=action,
        selected_model=sel_model,
        thinking_level=sel_thinking,
        prompt_text=message,
        attachments=stat_attachments,
        host_mode=host_mode,
        context_health=context_health,
        client_health=client_health,
        degraded_models=degraded_models,
        circuit_breakers=circuit_breakers,
        sync_transcript=bool(sync_transcript),
        panel_turn_count=panel_turn_count,
        prefs=prefs,
        web_context_health=web_context_health,
        session_telemetry=session_telemetry,
    )
    summary_txt = str(advisory.get("primary_reason") or "Preflight checked")
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=summary_txt)],
        structured_content={
            "bridge_version": BRIDGE_VERSION,
            "ok": True,
            "advisory": advisory,
            "client_health": client_health,
            "context_health": context_health,
            "web_context_health": web_context_health,
            "session_telemetry": session_telemetry,
            "host_mode": host_mode,
            "degraded_models": degraded_models,
        },
    )


@mcp.tool(name="app_check_context_health", meta=APP_ONLY_META)
async def app_check_context_health(conversation_id: str = "") -> mcp_types.CallToolResult:
    """App-only: đo mức sử dụng ngữ cảnh kể từ CHECKPOINT gần nhất của đúng phiên `conversation_id`."""
    prefs = load_panel_prefs()
    cid = (conversation_id or "").strip()
    if not cid or cid.lower() in ("auto", "unpinned", "none", "off"):
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="Unpinned conversation")],
            structured_content={"ok": False, "error": "Chưa ghim phiên Antigravity.", "context_health": None},
            is_error=True,
        )
    res = await asyncio.to_thread(resolve_conversation_id_strict, cid)
    if res["status"] != "pinned" or not res["conversation_id"]:
        err = res.get("error") or "Phiên hội thoại không tồn tại hoặc mơ hồ."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "error": err, "context_health": None},
            is_error=True,
        )
    health = await asyncio.to_thread(
        host_sync.read_context_health,
        res["conversation_id"],
        int(prefs.get("compact_threshold_pct", 75)),
    )
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Context health checked")],
        structured_content={"ok": True, "context_health": health, "prefs": prefs},
    )


@mcp.tool(name="app_session_telemetry", meta=APP_ONLY_META)
async def app_session_telemetry(conversation_id: str = "") -> mcp_types.CallToolResult:
    """App-only: đọc thống kê token/tool của Antigravity (transcript.jsonl) tách biệt với lượt chat Gemini Web (panel_chats.json)."""
    cid = (conversation_id or "").strip()
    if not cid or cid.lower() in ("auto", "unpinned", "none", "off"):
        err = "Chưa ghim phiên Antigravity để đọc telemetry."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "error": err, "session_telemetry": None},
            is_error=True,
        )
    res = await asyncio.to_thread(resolve_conversation_id_strict, cid)
    if res["status"] != "pinned" or not res["conversation_id"]:
        err = res.get("error") or "Phiên hội thoại không tồn tại hoặc mơ hồ."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "error": err, "session_telemetry": None},
            is_error=True,
        )
    pinned_id = res["conversation_id"]
    panel_hist = await async_load_panel_chat_history(pinned_id)
    telemetry = await asyncio.to_thread(host_sync.read_session_telemetry, pinned_id, panel_hist)
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Session telemetry loaded")],
        structured_content={"ok": True, "session_telemetry": telemetry},
    )


def _collect_git_handover_snapshot(ws_roots: List[str], timeout_sec: float = 2.0) -> str:
    """Đọc nhanh `git status --short` và `git diff --stat` (chỉ-đọc, ẩn secret, <= 850 ký tự)."""
    repo_dir: Optional[Path] = None
    for raw in ws_roots or []:
        try:
            p = Path(raw).resolve(strict=False)
        except OSError:
            continue
        if not p.is_dir():
            continue
        for cand in (p, *p.parents):
            if (cand / ".git").exists():
                repo_dir = cand
                break
            if cand == cand.parent:
                break
        if repo_dir is not None:
            break
    if repo_dir is None:
        return ""

    blocks: List[str] = []
    for args in (("git", "status", "--short"), ("git", "diff", "--stat")):
        try:
            proc = subprocess.run(
                list(args),
                cwd=str(repo_dir),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_sec,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                blocks.append(proc.stdout.strip())
        except Exception:
            continue
    if not blocks:
        return ""
    combined = redact_secrets("\n".join(blocks)).strip()
    if len(combined) > 850:
        combined = combined[:835].rstrip() + "\n...[đã rút gọn]"
    return combined


def _extract_latest_checkpoint_summary(conversation_id: str, max_chars: int = 2200) -> str:
    """Lấy tóm tắt `SYSTEM:CHECKPOINT` gần nhất ở đuôi transcript (ẩn secret, bỏ header boilerplate)."""
    latest_text = ""
    for use_full in (False, True):
        for obj in _iter_tail_transcript_objects(conversation_id, full=use_full, tail_bytes=2_097_152):
            if obj.get("source") == "SYSTEM" and obj.get("type") == "CHECKPOINT":
                raw = str(obj.get("content") or "").strip()
                if raw:
                    latest_text = raw
        if latest_text:
            break
    if not latest_text:
        return ""
    cleaned = _COMPACT_HEADER_RE.sub("", latest_text).strip()
    cleaned = redact_secrets(cleaned)
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "\n...[đã rút gọn]"
    return cleaned


async def _build_session_handover_payload(conv_id: str) -> Dict[str, Any]:
    """Đóng gói bản bàn giao ngữ cảnh gọn, đã che bí mật, sẵn sàng chuyển sang phiên mới 0% bloat."""
    res = await asyncio.to_thread(resolve_conversation_id_strict, conv_id)
    active_conv = res.get("active_conversation") if res.get("status") == "pinned" else None
    if not active_conv:
        return {
            "ok": False,
            "error": res.get("error") or "Phiên hội thoại không tồn tại hoặc mơ hồ.",
        }

    pinned_id = active_conv["id"]
    short_id = active_conv.get("short_id") or pinned_id[:8]
    title = active_conv.get("title") or short_id
    ws_roots = await _resolve_workspaces_for_cid(pinned_id)

    def _gather_sync() -> Tuple[List[str], str, List[Dict[str, Any]], str]:
        reader = SafeSessionReader(pinned_id, workspace_roots=ws_roots)
        art_names: List[str] = []
        if reader.valid:
            ov = reader.overview()
            for a in (ov.get("artifacts") or [])[:8]:
                name = str(a.get("name") or "").strip() if isinstance(a, dict) else str(a or "").strip()
                if name:
                    art_names.append(name)
        cp_summary = _extract_latest_checkpoint_summary(pinned_id, max_chars=2200)
        turns, _ = read_conversation_turns(pinned_id, -1, 8, 3000, False, suppress_web_echo=True)
        git_snap = _collect_git_handover_snapshot(ws_roots)
        return art_names, cp_summary, turns, git_snap

    artifact_names, cp_summary, recent_turns, git_snapshot = await asyncio.to_thread(_gather_sync)
    panel_hist = await async_load_panel_chat_history(pinned_id)
    telemetry = await asyncio.to_thread(host_sync.read_session_telemetry, pinned_id, panel_hist)
    panel_block = _format_prior_panel_history(panel_hist, max_messages=6, max_chars=1200)
    shared_digest_block = await asyncio.to_thread(format_shared_memory_for_web, pinned_id, 1200)

    sections: List[str] = [
        f"### Bàn giao ngữ cảnh gọn từ phiên #{short_id} ({title})",
        f"Tham chiếu phiên cũ: [Phiên #{short_id}](conversation://{pinned_id})",
    ]
    if ws_roots:
        ws_lines = "\n".join(f"- `{r}`" for r in ws_roots[:6])
        sections.append(f"**Workspace:**\n{ws_lines}")
    if artifact_names:
        art_line = ", ".join(f"`{n}`" for n in artifact_names[:8])
        sections.append(f"**Artifacts chính (tối đa 8):** {art_line}")
    if git_snapshot:
        sections.append(f"**Trạng thái Git hiện tại (chỉ-đọc):**\n```text\n{git_snapshot}\n```")
    if telemetry and (telemetry.get("transcript_metrics") or {}).get("planner_steps", 0) > 0:
        tm = telemetry["transcript_metrics"]
        pm = telemetry.get("panel_metrics") or {}
        sections.append(
            f"**Telemetry phiên cũ:** AGY {tm['planner_steps']} bước | "
            f"Fresh In {tm['fresh_input_tokens']:,} | Cache Read {tm['cache_read_tokens']:,} | "
            f"Output {tm['output_tokens']:,} | web_mcp={tm['web_mcp_reasoning_calls']} | "
            f"Panel {pm.get('panel_user_turns', 0)} lượt (0 token AGY)."
        )
    if cp_summary:
        sections.append(f"**Tóm tắt Checkpoint gần nhất:**\n{cp_summary}")
    if shared_digest_block:
        sections.append(shared_digest_block)
    if recent_turns:
        turn_lines: List[str] = []
        for t in recent_turns:
            role = str(t.get("role") or "")
            if role.upper() == "SYSTEM":
                continue
            txt = redact_secrets(str(t.get("text") or "").strip())
            if not txt:
                continue
            if len(txt) > 520:
                txt = txt[:520].rstrip() + "..."
            turn_lines.append(f"- **{role}:** {txt}")
        if turn_lines:
            sections.append("**Trao đổi gần nhất (8 lượt cuối):**\n" + "\n".join(turn_lines))
    if panel_block:
        sections.append(panel_block)

    handover_md = redact_secrets("\n\n".join(sections)).strip()
    if len(handover_md) > 6000:
        handover_md = handover_md[:5980].rstrip() + "\n...[đã rút gọn]"

    return {
        "ok": True,
        "old_conversation_id": pinned_id,
        "short_id": short_id,
        "title": title,
        "workspace_roots": ws_roots,
        "handover_markdown": handover_md,
    }


@mcp.tool(name="app_build_session_handover", meta=APP_ONLY_META)
async def app_build_session_handover(conversation_id: str = "") -> mcp_types.CallToolResult:
    """App-only: tạo bản tóm tắt bàn giao gọn (đã ẩn secret) để chuyển sang phiên Antigravity mới."""
    cid = (conversation_id or "").strip()
    if not cid or cid.lower() in ("auto", "unpinned", "none", "off"):
        err = "Chưa ghim phiên Antigravity để tạo bản bàn giao."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "error": err},
            is_error=True,
        )
    res = await asyncio.to_thread(resolve_conversation_id_strict, cid)
    if res["status"] != "pinned" or not res["conversation_id"]:
        err = res.get("error") or "Phiên hội thoại không tồn tại hoặc mơ hồ."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "error": err},
            is_error=True,
        )
    payload = await _build_session_handover_payload(res["conversation_id"])
    ok = bool(payload.get("ok"))
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Built session handover" if ok else str(payload.get("error")))],
        structured_content=payload,
        is_error=not ok,
    )


@mcp.tool(name="app_finalize_new_session_handover", meta=APP_ONLY_META)
async def app_finalize_new_session_handover(
    old_conversation_id: str = "",
    new_conversation_id: str = "",
    wait_sec: float = 5.0,
    ctx: Context = None,
) -> mcp_types.CallToolResult:
    """App-only: sao chép workspace sang phiên mới, chờ transcript sẵn sàng và trả trạng thái phiên mới."""
    old_raw = (old_conversation_id or "").strip()
    new_raw = (new_conversation_id or "").strip()

    old_res = await asyncio.to_thread(resolve_conversation_id_strict, old_raw)
    if old_res["status"] != "pinned" or not old_res["conversation_id"]:
        err = old_res.get("error") or "Phiên cũ không hợp lệ hoặc mơ hồ."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "ready": False, "error": err},
            is_error=True,
        )
    if not _HANDOVER_UUID_RE.fullmatch(new_raw):
        err = f"new_conversation_id không đúng định dạng UUID: '{new_raw}'"
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "ready": False, "error": err},
            is_error=True,
        )

    old_cid = old_res["conversation_id"]
    new_cid = new_raw
    if new_cid.lower() == old_cid.lower():
        err = "Phiên mới không được trùng với phiên cũ."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "ready": False, "error": err},
            is_error=True,
        )

    ws_roots = await _resolve_workspaces_for_cid(old_cid)
    if ws_roots:
        await async_save_session_workspaces(new_cid, ws_roots)
    await async_copy_shared_digest(old_cid, new_cid)
    await async_clone_shared_memory_for_handover(old_cid, new_cid)

    max_wait = min(max(0.0, float(wait_sec)), 8.0)
    deadline = time.monotonic() + max_wait
    ready = await asyncio.to_thread(is_user_conversation, new_cid)
    while not ready and time.monotonic() < deadline:
        await asyncio.sleep(0.35)
        ready = await asyncio.to_thread(is_user_conversation, new_cid)

    if not ready:
        viewed_info = await asyncio.to_thread(host_sync.detect_viewed_conversation_info)
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="New session initializing")],
            structured_content={
                "ok": True,
                "ready": False,
                "old_conversation_id": old_cid,
                "new_conversation_id": new_cid,
                "workspace_roots": ws_roots,
                "viewed_conversation_id": str(viewed_info.get("cid") or ""),
                "viewed_conversation_source": str(viewed_info.get("source") or ""),
                "viewed_annotation_ns": int(viewed_info.get("ann_view_ns") or 0),
            },
        )

    prefs = load_panel_prefs()
    ctx_state = await _context_state_strict(
        conversation_id=new_cid,
        sync_transcript=True,
        ctx=ctx,
    )
    ac = ctx_state.get("active_conversation")
    context_health = (
        await asyncio.to_thread(
            host_sync.read_context_health,
            ac["id"],
            int(prefs.get("compact_threshold_pct", 75)),
        )
        if isinstance(ac, dict) and ac.get("id")
        else None
    )
    viewed_info = await asyncio.to_thread(host_sync.detect_viewed_conversation_info)
    viewed_cid = str(viewed_info.get("cid") or "")
    payload: Dict[str, Any] = {
        "ok": True,
        "ready": True,
        "old_conversation_id": old_cid,
        "new_conversation_id": new_cid,
        "workspace_roots": ws_roots,
        "pin_status": ctx_state["pin_status"],
        "pin_source": "handover",
        "ambiguous_candidates": ctx_state["ambiguous_candidates"],
        "recent_conversations": ctx_state["recent_conversations"],
        "active_conversation": ac,
        "session_context": ctx_state["session_context"],
        "chat_history": ctx_state["chat_history"],
        "active_thread_id": (ctx_state.get("thread_state") or {}).get("active_thread_id", ""),
        "is_new_empty": bool((ctx_state.get("thread_state") or {}).get("is_new_empty", True)),
        "chat_threads": (ctx_state.get("thread_state") or {}).get("threads") or [],
        "degraded_models": bridge.list_degraded_models(),
        "context_health": context_health,
        "shared_memory_sync": await async_get_shared_memory_sync_badge(new_cid),
        "viewed_conversation_id": viewed_cid,
        "viewed_conversation_source": str(viewed_info.get("source") or ""),
        "viewed_annotation_ns": int(viewed_info.get("ann_view_ns") or 0),
        "active_job": _get_active_job_for_conv(ctx_state.get("conv_key") or ""),
    }
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="New session handover ready")],
        structured_content=payload,
    )


def _copy_text_to_os_clipboard(text: str) -> Tuple[bool, str]:
    """Ghi văn bản Unicode vào clipboard hệ điều hành (Win32 ctypes 64-bit safe / pbcopy / wl-copy / xclip)."""
    val = str(text if text is not None else "")
    if not val:
        return True, "empty"
    if len(val) > 2_000_000:
        return False, "Nội dung quá lớn (>2M ký tự) để sao chép tự động."

    if os.name == "nt":
        CF_UNICODETEXT = 13
        GMEM_MOVEABLE = 0x0002
        normalized = val.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")
        data = (normalized + "\x00").encode("utf-16-le")
        size = len(data)

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.OpenClipboard.argtypes = [ctypes.c_void_p]
        user32.OpenClipboard.restype = ctypes.c_int
        user32.EmptyClipboard.argtypes = []
        user32.EmptyClipboard.restype = ctypes.c_int
        user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
        user32.SetClipboardData.restype = ctypes.c_void_p
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = ctypes.c_int

        kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
        kernel32.GlobalAlloc.restype = ctypes.c_void_p
        kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalLock.restype = ctypes.c_void_p
        kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
        kernel32.GlobalUnlock.restype = ctypes.c_int
        kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
        kernel32.GlobalFree.restype = ctypes.c_void_p

        opened = False
        for _ in range(5):
            if user32.OpenClipboard(None):
                opened = True
                break
            time.sleep(0.015)
        if not opened:
            return False, "Không thể mở Windows Clipboard (đang bị ứng dụng khác khóa)."

        h_mem = None
        transferred = False
        try:
            if not user32.EmptyClipboard():
                return False, "Không thể xóa nội dung Windows Clipboard cũ."
            h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
            if not h_mem:
                return False, "GlobalAlloc thất bại khi sao chép."
            ptr = kernel32.GlobalLock(h_mem)
            if not ptr:
                return False, "GlobalLock thất bại khi sao chép."
            try:
                ctypes.memmove(ptr, data, size)
            finally:
                kernel32.GlobalUnlock(h_mem)
            if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
                return False, "SetClipboardData thất bại."
            transferred = True
            return True, ""
        finally:
            if h_mem and not transferred:
                kernel32.GlobalFree(h_mem)
            user32.CloseClipboard()

    # macOS / Linux fallback
    for cmd in (["pbcopy"], ["wl-copy"], ["xclip", "-selection", "clipboard"]):
        try:
            proc = subprocess.run(
                cmd,
                input=val.encode("utf-8"),
                capture_output=True,
                timeout=3,
                check=False,
            )
            if proc.returncode == 0:
                return True, ""
        except Exception:
            continue
    return False, "Không tìm thấy công cụ clipboard hệ điều hành (pbcopy/wl-copy/xclip)."


@mcp.tool(name="app_copy_clipboard", meta=APP_ONLY_META)
async def app_copy_clipboard(text: str = "") -> mcp_types.CallToolResult:
    """App-only: sao chép trực tiếp văn bản vào OS clipboard (vượt chặn Permissions-Policy của iframe)."""
    ok, err = await asyncio.to_thread(_copy_text_to_os_clipboard, text)
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Copied" if ok else err)],
        structured_content={"ok": ok, "length": len(text or ""), "error": "" if ok else err},
        is_error=not ok,
    )


@mcp.tool(name="app_bind_workspace", meta=APP_ONLY_META)
async def app_bind_workspace(
    conversation_id: str,
    workspace_dir: str = "",
) -> mcp_types.CallToolResult:
    """App-only: gắn hoặc xóa thư mục workspace riêng cho `conversation_id` hoặc `'standalone'` (lưu trong panel_workspaces.json)."""
    cid_arg = (conversation_id or "").strip()
    is_standalone = cid_arg.lower() == "standalone"
    if not cid_arg or (not is_standalone and cid_arg.lower() in ("auto", "unpinned", "none", "off")):
        err = "Cần cung cấp conversation_id hợp lệ để gắn workspace."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "error": err},
            is_error=True,
        )

    ws_raw = (workspace_dir or "").strip()
    if is_standalone:
        if not ws_raw:
            await async_save_session_workspaces("standalone", [])
            empty_ctx = dict(_EMPTY_SESSION_CONTEXT)
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text="Đã xóa workspace riêng của chế độ độc lập.")],
                structured_content={
                    "ok": True,
                    "conversation_id": "standalone",
                    "cleared": True,
                    "workspace_roots": [],
                    "session_context": empty_ctx,
                },
            )
        valid_dir = _canonical_valid_workspace_dir(ws_raw)
        if valid_dir is None:
            err = f"Đường dẫn workspace không hợp lệ hoặc bị từ chối bởi hộp cát bảo mật: '{ws_raw}'"
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=err)],
                structured_content={"ok": False, "error": err},
                is_error=True,
            )
        saved = await async_save_session_workspaces("standalone", [str(valid_dir)])
        std_ctx = dict(_EMPTY_SESSION_CONTEXT)
        std_ctx["workspace_roots"] = list(saved)
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=f"Đã gắn workspace độc lập: {valid_dir}")],
            structured_content={
                "ok": True,
                "conversation_id": "standalone",
                "cleared": False,
                "workspace_roots": saved,
                "session_context": std_ctx,
            },
        )

    res_conv = await asyncio.to_thread(resolve_conversation_id_strict, cid_arg)
    if res_conv["status"] != "pinned" or not res_conv["conversation_id"]:
        err = res_conv.get("error") or "Phiên hội thoại không tồn tại hoặc mơ hồ."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "error": err},
            is_error=True,
        )

    conv_id = res_conv["conversation_id"]
    if not ws_raw:
        await async_save_session_workspaces(conv_id, [])
        ws_roots = discover_session_workspaces(conv_id)
        session_context = _build_session_context_payload(conv_id, workspace_roots=ws_roots)
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="Đã xóa ghi đè workspace thủ công.")],
            structured_content={
                "ok": True,
                "conversation_id": conv_id,
                "cleared": True,
                "workspace_roots": session_context["workspace_roots"],
                "session_context": session_context,
            },
        )

    valid_dir = _canonical_valid_workspace_dir(ws_raw)
    if valid_dir is None:
        err = f"Đường dẫn workspace không hợp lệ hoặc bị từ chối bởi hộp cát bảo mật: '{ws_raw}'"
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "error": err},
            is_error=True,
        )

    saved = await async_save_session_workspaces(conv_id, [str(valid_dir)])
    ws_roots = discover_session_workspaces(conv_id, explicit_dirs=saved)
    session_context = _build_session_context_payload(conv_id, workspace_roots=ws_roots)
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=f"Đã gắn workspace: {valid_dir}")],
        structured_content={
            "ok": True,
            "conversation_id": conv_id,
            "cleared": False,
            "workspace_roots": session_context["workspace_roots"],
            "session_context": session_context,
        },
    )


@mcp.tool(name="app_context_catalog", meta=APP_ONLY_META)
async def app_context_catalog(
    category: str = "summary",
    conversation_id: str = "",
    sync_transcript: bool = True,
    query: str = "",
    path: str = ".",
    root: str = "",
    refresh_drive: bool = False,
) -> mcp_types.CallToolResult:
    """App-only: trả danh mục Add Context hợp nhất 6 chức năng (Files, Folder, Mentions, Actions, Browser, Drive)."""
    prefs = load_panel_prefs()
    cid_arg = (conversation_id or "").strip()
    want_shared = bool(sync_transcript) and bool(cid_arg) and cid_arg.lower() not in (
        "auto",
        "unpinned",
        "none",
        "off",
        "standalone",
    )

    conv_id = ""
    scope_key = "standalone"
    reader: Any = None
    if want_shared:
        res_conv = await asyncio.to_thread(resolve_conversation_id_strict, cid_arg)
        if res_conv["status"] == "pinned" and res_conv["conversation_id"]:
            conv_id = res_conv["conversation_id"]
            scope_key = conv_id
            saved_ws = await async_load_session_workspaces(conv_id)
            ws_roots = await asyncio.to_thread(
                discover_session_workspaces, conv_id, saved_ws or None
            )
            reader = SafeSessionReader(conv_id, workspace_roots=ws_roots)
        else:
            want_shared = False

    if not want_shared:
        std_ws = await async_load_session_workspaces("standalone")
        reader = context_providers.StandaloneWorkspaceReader(workspace_roots=std_ws)

    payload = await asyncio.to_thread(
        context_providers.build_context_catalog,
        category,
        reader,
        shared_mode=want_shared,
        conversation_id=conv_id,
        scope_key=scope_key,
        prefs=prefs,
        query=query,
        path=path,
        root=root,
        refresh_drive=refresh_drive,
    )
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=f"Context catalog ({category})")],
        structured_content=payload,
    )


@mcp.tool(name="app_stage_context_upload", meta=APP_ONLY_META)
async def app_stage_context_upload(
    filename: str,
    content_base64: str,
    mime_type: str = "",
    conversation_id: str = "",
    sync_transcript: bool = True,
) -> mcp_types.CallToolResult:
    """App-only: lưu tạm file người dùng chọn từ máy để đính kèm vào lượt gửi kế tiếp."""
    cid_arg = (conversation_id or "").strip()
    scope_key = (
        cid_arg
        if (sync_transcript and cid_arg and cid_arg.lower() not in ("auto", "unpinned", "none", "off", "standalone"))
        else "standalone"
    )
    res = await asyncio.to_thread(
        context_providers.stage_local_upload,
        filename=filename,
        content_base64=content_base64,
        mime_type=mime_type,
        scope_key=scope_key,
    )
    ok = bool(res.get("ok"))
    txt = f"Đã tải lên {res.get('label', filename)}" if ok else str(res.get("error") or "Upload lỗi")
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=txt)],
        structured_content=res,
        is_error=not ok,
    )


@mcp.tool(name="app_inspect_session_context", meta=APP_ONLY_META)
async def app_inspect_session_context(
    conversation_id: str,
    kind: str = "overview",
    target: str = "",
    query: str = "",
    root: str = "",
) -> mcp_types.CallToolResult:
    """App-only: đọc chỉ-đọc tài nguyên của đúng phiên `conversation_id` qua SafeSessionReader."""
    cid_arg = (conversation_id or "").strip()
    if not cid_arg or cid_arg.lower() in ("auto", "unpinned", "none", "off"):
        err = "Cần cung cấp conversation_id hợp lệ để kiểm tra ngữ cảnh phiên."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "kind": kind, "error": err},
            is_error=True,
        )

    res_conv = await asyncio.to_thread(resolve_conversation_id_strict, cid_arg)
    if res_conv["status"] != "pinned" or not res_conv["conversation_id"]:
        err = res_conv.get("error") or "Phiên hội thoại không tồn tại hoặc mơ hồ."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err)],
            structured_content={"ok": False, "kind": kind, "error": err},
            is_error=True,
        )

    conv_id = res_conv["conversation_id"]
    saved_ws = await async_load_session_workspaces(conv_id)
    ws_roots = discover_session_workspaces(conv_id, explicit_dirs=saved_ws or None)
    reader = SafeSessionReader(conv_id, workspace_roots=ws_roots)

    k = (kind or "overview").strip().lower()
    if k == "overview":
        result = reader.overview()
    elif k == "artifact":
        result = reader.read_artifact(target)
    elif k == "step":
        try:
            step_idx = int(target)
            result = reader.read_step(step_idx)
        except (TypeError, ValueError):
            result = {"ok": False, "error": f"Invalid step index: '{target}'"}
    elif k == "task":
        result = reader.read_task(target)
    elif k == "dir":
        result = reader.list_dir(path=target or ".", root=root)
    elif k == "file":
        result = reader.read_file(path=target, root=root)
    elif k == "search":
        q_val = (query or "").strip() or target
        p_val = target if (query or "").strip() else "."
        result = reader.search_text(query=q_val, path=p_val or ".", root=root)
    elif k == "git_status":
        result = reader.git_status(root=root)
    elif k == "git_diff":
        result = reader.git_diff(path=target, root=root)
    else:
        result = {"ok": False, "error": f"Unsupported inspect kind: '{kind}'"}

    ok = bool(result.get("ok"))
    payload = {
        "ok": ok,
        "kind": k,
        "conversation_id": conv_id,
        **result,
    }
    summary_txt = result.get("error") if not ok else f"Inspected {k} for {conv_id[:8]}"
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=str(summary_txt))],
        structured_content=payload,
        is_error=not ok,
    )


@mcp.tool(name="app_recycle_connection", meta=APP_ONLY_META)
async def app_recycle_connection(
    conversation_id: str = "",
    force: bool = True,
) -> mcp_types.CallToolResult:
    """App-only: chủ động làm mới/ping kết nối HTTP/2 Gemini Web khi rảnh (không cắt lượt đang chạy)."""
    ch_before = _get_bridge_client_health_safe()
    if int(ch_before.get("inflight_turns") or 0) > 0:
        err_payload = {
            "ok": False,
            "busy": True,
            "error": "Đang có lượt chat chạy — đợi hoàn tất rồi làm mới kết nối.",
            "client_health": ch_before,
        }
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err_payload["error"])],
            structured_content=err_payload,
            is_error=True,
        )
    ensure_fn = getattr(bridge, "ensure_healthy_client", None)
    if not callable(ensure_fn):
        err_payload = {
            "ok": False,
            "error": "Bridge không hỗ trợ ensure_healthy_client.",
            "client_health": ch_before,
        }
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err_payload["error"])],
            structured_content=err_payload,
            is_error=True,
        )
    try:
        _invalidate_bridge_cookies()
        await ensure_fn(force_recycle=bool(force), probe_idle=True)
    except Exception as exc:
        meta = _build_error_meta(exc, phase="làm mới kết nối Gemini Web")
        err_txt = meta["error"]
        err_payload = {
            "ok": False,
            "error": err_txt,
            **meta["structured_fields"],
            "client_health": _get_bridge_client_health_safe(),
        }
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err_txt)],
            structured_content=err_payload,
            is_error=True,
        )
    prefs = load_panel_prefs()
    ch_after = _get_bridge_client_health_safe()
    degraded = bridge.list_degraded_models()
    routing_advisory = _evaluate_baseline_advisory(
        prefs,
        action="direct_chat",
        client_health=ch_after,
        degraded_models=degraded,
        sync_transcript=bool(prefs.get("sync_transcript", True)),
    )
    res_payload = {
        "ok": True,
        "client_health": ch_after,
        "degraded_models": degraded,
        "routing_advisory": routing_advisory,
    }
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Đã làm mới kết nối Gemini Web")],
        structured_content=res_payload,
    )


@mcp.tool(name="app_save_prefs", meta=APP_ONLY_META)
async def app_save_prefs(
    selected_model: Optional[str] = None,
    thinking_level: Optional[str] = None,
    attach_pill: Optional[bool] = None,
    pill_permission: Optional[str] = None,
    command_overrides: Optional[Dict[str, str]] = None,
    sync_transcript: Optional[bool] = None,
    auto_compact_guard: Optional[bool] = None,
    compact_threshold_pct: Optional[int] = None,
    patch_first_mode: Optional[bool] = None,
    warn_heavy_host_burn: Optional[bool] = None,
    mirror_mode: Optional[bool] = None,
) -> mcp_types.CallToolResult:
    """App-only: lưu từng phần tùy chọn model, thinking effort, pill/phân quyền slash, patch-first và auto-compact guard (không ghi đè field bỏ trống)."""
    updates: Dict[str, Any] = {}
    if selected_model is not None:
        updates["selected_model"] = selected_model
    if thinking_level is not None:
        updates["thinking_level"] = thinking_level
    if attach_pill is not None:
        updates["attach_pill"] = bool(attach_pill)
    if pill_permission is not None:
        norm_perm = str(pill_permission).strip().lower()
        if norm_perm not in VALID_PILL_PERMISSIONS:
            err_payload = {
                "ok": False,
                "error": (
                    f"pill_permission không hợp lệ: '{pill_permission}'. "
                    f"Giá trị hợp lệ: {', '.join(VALID_PILL_PERMISSIONS)}."
                ),
            }
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=json.dumps(err_payload, ensure_ascii=False))],
                structured_content=err_payload,
                is_error=True,
            )
        updates["pill_permission"] = norm_perm
    if command_overrides is not None:
        if not isinstance(command_overrides, dict):
            err_payload = {
                "ok": False,
                "error": "command_overrides phải là dict ánh xạ lệnh slash sang chế độ phân bổ.",
            }
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=json.dumps(err_payload, ensure_ascii=False))],
                structured_content=err_payload,
                is_error=True,
            )
        updates["command_overrides"] = sanitize_command_overrides(command_overrides)
    if sync_transcript is not None:
        updates["sync_transcript"] = bool(sync_transcript)
    if auto_compact_guard is not None:
        updates["auto_compact_guard"] = bool(auto_compact_guard)
    if patch_first_mode is not None:
        updates["patch_first_mode"] = bool(patch_first_mode)
    if warn_heavy_host_burn is not None:
        updates["warn_heavy_host_burn"] = bool(warn_heavy_host_burn)
    if mirror_mode is not None:
        updates["mirror_mode"] = bool(mirror_mode)
    if compact_threshold_pct is not None:
        updates["compact_threshold_pct"] = int(compact_threshold_pct)
    prefs = save_panel_prefs(updates)
    ch = _get_bridge_client_health_safe()
    routing_advisory = _evaluate_baseline_advisory(
        prefs,
        action="direct_chat",
        client_health=ch,
        sync_transcript=bool(prefs.get("sync_transcript", True)),
    )
    res_payload = {
        "ok": True,
        "prefs": prefs,
        "delegation_matrix": get_delegation_matrix_payload(prefs, risk_context=routing_advisory),
        "routing_advisory": routing_advisory,
    }
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=json.dumps(res_payload, ensure_ascii=False))],
        structured_content=res_payload,
    )


def _read_user_attachments(
    reader: Any,
    attachments: Optional[List[Dict[str, Any]]],
    *,
    shared_mode: bool = True,
    scope_key: str = "standalone",
    prefs: Optional[Dict[str, Any]] = None,
) -> Tuple[str, List[Dict[str, Any]]]:
    txt, _bins, meta_list = context_providers.resolve_attachments_bundle(
        reader,
        attachments,
        shared_mode=shared_mode,
        scope_key=scope_key,
        prefs=prefs,
    )
    return txt, meta_list


def _accepts_kwarg(fn: Any, kw: str) -> bool:
    try:
        sig = inspect.signature(fn)
        if kw in sig.parameters:
            return True
        return any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()
        )
    except Exception:
        return False


CHAT_NETWORK_MAX_RETRIES = 2
CHAT_NETWORK_RETRY_BACKOFF_SEC = 1.5


async def _call_bridge_chat(
    *,
    on_retry: Optional[Callable[[int, BaseException], None]] = None,
    max_retries: int = CHAT_NETWORK_MAX_RETRIES,
    **kwargs: Any,
) -> Dict[str, Any]:
    """Gọi bridge.chat có tự thử lại khi đứt kết nối tạm thời (phiên chỉ commit khi thành công nên không trùng lượt)."""
    attempt = 0
    while True:
        try:
            return await _call_bridge_chat_once(**kwargs)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            ev = kwargs.get("cancel_event")
            try:
                is_auth = bool((classify_gemini_error(exc) or {}).get("auth_required"))
            except Exception:
                is_auth = False
            if is_auth:
                _invalidate_bridge_cookies()
                raise
            if (
                attempt >= max_retries
                or not is_transient_network_error(exc)
                or (ev is not None and ev.is_set())
            ):
                raise
            attempt += 1
            logger.warning("Đứt kết nối Gemini Web (%s), tự thử lại lần %d/%d", exc, attempt, max_retries)
            if on_retry is not None:
                try:
                    on_retry(attempt, exc)
                except Exception:
                    pass
            _invalidate_bridge_cookies()
            ensure_fn = getattr(bridge, "ensure_healthy_client", None)
            if callable(ensure_fn):
                try:
                    await ensure_fn(force_recycle=True)
                except Exception:
                    pass
            await asyncio.sleep(CHAT_NETWORK_RETRY_BACKOFF_SEC * attempt)


async def _call_bridge_chat_once(
    *,
    message: str,
    session_id: str,
    model: str,
    extended_thinking: bool,
    expected_generation: int,
    cancel_event: Optional[asyncio.Event] = None,
    stream_progress_cb: Optional[Callable[[int, bool], None]] = None,
    stream_chunk_cb: Optional[Callable[[str, Optional[str]], None]] = None,
    fallback_message: Optional[str] = None,
    files: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if bridge.get_session_generation(session_id) != expected_generation:
        return {
            "aborted_by_reset": True,
            "text": "",
            "session_id": session_id,
            "model": model,
            "images": [],
            "thoughts": None,
            "citations": [],
        }
    kwargs: Dict[str, Any] = {
        "message": message,
        "session_id": session_id,
        "model": model,
        "extended_thinking": extended_thinking,
    }
    if _accepts_kwarg(bridge.chat, "expected_generation"):
        kwargs["expected_generation"] = expected_generation
    if cancel_event is not None and _accepts_kwarg(bridge.chat, "cancel_event"):
        kwargs["cancel_event"] = cancel_event
    if stream_progress_cb is not None and _accepts_kwarg(bridge.chat, "stream_progress_cb"):
        kwargs["stream_progress_cb"] = stream_progress_cb
    if stream_chunk_cb is not None and _accepts_kwarg(bridge.chat, "stream_chunk_cb"):
        kwargs["stream_chunk_cb"] = stream_chunk_cb
    if fallback_message is not None and _accepts_kwarg(bridge.chat, "fallback_message"):
        kwargs["fallback_message"] = fallback_message
    if files and _accepts_kwarg(bridge.chat, "files"):
        kwargs["files"] = files
    return await bridge.chat(**kwargs)


async def _call_readonly_tools(
    send_fn: Any,
    reader: SafeSessionReader,
    initial_prompt: str,
    check_cancelled: Any,
    on_round_tools: Optional[Callable[[List[Dict[str, Any]]], None]] = None,
) -> Dict[str, Any]:
    kwargs: Dict[str, Any] = {}
    if _accepts_kwarg(run_with_readonly_tools, "check_cancelled"):
        kwargs["check_cancelled"] = check_cancelled
    if on_round_tools is not None and _accepts_kwarg(run_with_readonly_tools, "on_round_tools"):
        kwargs["on_round_tools"] = on_round_tools
    return await run_with_readonly_tools(send_fn, reader, initial_prompt, **kwargs)


_DIRECT_CHAT_JOBS: Dict[str, Dict[str, Any]] = {}
_CHAT_IDEMPOTENCY_MAP: Dict[Tuple[str, str], str] = {}
_MAX_FINISHED_CHAT_JOBS = 40
_FINISHED_JOB_TTL_SEC = 1800.0


def _prune_chat_jobs() -> None:
    now = time.time()
    finished: List[Tuple[float, str]] = []
    for jid, job in list(_DIRECT_CHAT_JOBS.items()):
        if job.get("status") != "running":
            fin_at = float(job.get("finished_at") or job.get("started_at") or now)
            if (now - fin_at) > _FINISHED_JOB_TTL_SEC:
                _DIRECT_CHAT_JOBS.pop(jid, None)
            else:
                finished.append((fin_at, jid))
    if len(finished) > _MAX_FINISHED_CHAT_JOBS:
        finished.sort()
        for _, jid in finished[: len(finished) - _MAX_FINISHED_CHAT_JOBS]:
            _DIRECT_CHAT_JOBS.pop(jid, None)
    for k, jid in list(_CHAT_IDEMPOTENCY_MAP.items()):
        if jid not in _DIRECT_CHAT_JOBS:
            _CHAT_IDEMPOTENCY_MAP.pop(k, None)


def _get_active_job_for_conv(conv_key: str) -> Optional[Dict[str, Any]]:
    if not conv_key:
        return None
    for job in list(_DIRECT_CHAT_JOBS.values()):
        task = job.get("task")
        if (
            job.get("conv_key") == conv_key
            and job.get("status") == "running"
            and task is not None
            and not task.done()
        ):
            live = job.get("live") if isinstance(job.get("live"), dict) else {}
            return {
                "job_id": job["job_id"],
                "status": "running",
                "stage": job.get("stage") or "Đang xử lý...",
                "elapsed_sec": round(time.time() - float(job.get("started_at") or time.time()), 1),
                "phase": live.get("phase") or "thinking",
                "partial_text": live.get("partial_text") or "",
                "partial_thoughts": live.get("partial_thoughts") or "",
                "thinking_sec": int(live.get("thinking_sec") or 0),
                "inspected_items": list(live.get("inspected_items") or []),
                "synced_turns": int(live.get("synced_turns") or 0),
            }
    return None


def _validate_direct_chat_session(
    sync_transcript: bool,
    conversation_id: str,
) -> Tuple[str, str, Optional[Dict[str, Any]], Optional[mcp_types.CallToolResult]]:
    cid_arg = (conversation_id or "").strip()
    if not sync_transcript:
        return "standalone", "panel_standalone", None, None

    if not cid_arg or cid_arg.lower() in ("auto", "unpinned", "none", "off"):
        err_res = mcp_types.CallToolResult(
            content=[
                mcp_types.TextContent(
                    type="text",
                    text="Chưa ghim phiên chat cần liên kết.",
                )
            ],
            structured_content={
                "ok": False,
                "error": "Vui lòng chọn đúng phiên chat cần liên kết ở thanh phía trên (hoặc tắt 'Đọc khung chat trái' để chat độc lập) nhằm tránh đọc nhầm phiên khác.",
            },
            is_error=True,
        )
        return "", "", None, err_res

    res_conv = resolve_conversation_id_strict(cid_arg, max_auto_age_sec=180)
    if res_conv["status"] != "pinned" or res_conv["active_conversation"] is None:
        err_msg = (
            res_conv.get("error")
            or f"Không tìm thấy hoặc chưa ghim được phiên {cid_arg}. Đã dừng để tránh đọc nhầm phiên khác."
        )
        err_res = mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=err_msg)],
            structured_content={
                "ok": False,
                "error": err_msg,
                "pin_status": res_conv["status"],
                "ambiguous_candidates": res_conv["ambiguous_candidates"],
            },
            is_error=True,
        )
        return "", "", None, err_res

    active_conv = res_conv["active_conversation"]
    conv_key = active_conv["id"]
    return conv_key, f"panel_{conv_key}", active_conv, None


def _format_prior_panel_history(
    history: List[Dict[str, Any]],
    max_messages: int = 12,
    max_chars: int = 4500,
) -> str:
    """Chuyển các lượt còn sống trong `panel_chats.json` thành khối ngữ cảnh gọn khi tái tạo session."""
    if not history:
        return ""
    tail = history[-max_messages:]
    lines: List[str] = []
    total_len = 0
    for item in tail:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        if role not in ("user", "assistant"):
            continue
        raw_txt = redact_secrets(str(item.get("text") or "").strip())
        if not raw_txt:
            continue
        if len(raw_txt) > 900:
            raw_txt = raw_txt[:900] + "..."
        label = "Người dùng" if role == "user" else "Gemini Web"
        entry = f"- {label}: {raw_txt}"
        if total_len + len(entry) > max_chars and lines:
            break
        lines.append(entry)
        total_len += len(entry) + 1
    if not lines:
        return ""
    return (
        "[LỊCH SỬ TRAO ĐỔI TRƯỚC ĐÓ TRÊN BẢNG GEMINI WEB (CHỈ GIỮ CÁC LƯỢT CHƯA HOÀN TÁC)]\n"
        + "\n".join(lines)
    )


async def _cancel_active_jobs_for_conv(conv_key: str) -> int:
    """Hủy mọi tiến trình chat đang chạy của `conv_key` (dùng trước khi hoàn tác/xóa phiên)."""
    if not conv_key:
        return 0
    matched: List[Dict[str, Any]] = []
    for job in list(_DIRECT_CHAT_JOBS.values()):
        task = job.get("task")
        if (
            job.get("conv_key") == conv_key
            and job.get("status") == "running"
            and task is not None
            and not task.done()
        ):
            ev: Optional[asyncio.Event] = job.get("cancel_event")
            if ev is not None:
                ev.set()
            job["status"] = "cancelled"
            matched.append(job)
    if matched:
        await bridge.abort_inflight_client()
        tasks = {j.get("task") for j in matched if j.get("task") is not None and not j["task"].done()}
        if tasks:
            await asyncio.wait(tasks, timeout=2.0)
        now_ts = time.time()
        for j in matched:
            j["finished_at"] = j.get("finished_at") or now_ts
    return len(matched)


async def _execute_direct_chat_core(
    *,
    message: str,
    model: str = "",
    thinking_level: str = "",
    sync_transcript: bool = True,
    conversation_id: str = "",
    attachments: Optional[List[Dict[str, Any]]] = None,
    client_ts: int = 0,
    output_contract: str = "",
    resume_checkpoint_id: str = "",
    fallback_to_auto: bool = False,
    progress_cb: Optional[Callable[[str], None]] = None,
    live_state_cb: Optional[Callable[[Dict[str, Any]], None]] = None,
    cancel_event: Optional[asyncio.Event] = None,
) -> mcp_types.CallToolResult:
    def _set_stage(stage: str) -> None:
        if progress_cb is not None:
            try:
                progress_cb(stage)
            except Exception:
                pass

    def _cancelled_result() -> mcp_types.CallToolResult:
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="Đã dừng yêu cầu theo lệnh người dùng.")],
            structured_content={
                "ok": False,
                "cancelled": True,
                "status": "cancelled",
                "error": "Đã dừng yêu cầu theo lệnh người dùng.",
            },
            is_error=True,
        )

    prefs = load_panel_prefs()
    sel_model = (model or prefs.get("selected_model") or "auto").strip()
    sel_thinking = (thinking_level or prefs.get("thinking_level") or "high").strip()
    contract_norm = str(output_contract or "").strip().lower()
    use_patch_contract = (contract_norm == "patch") or (
        contract_norm != "normal" and bool(prefs.get("patch_first_mode"))
    )

    conv_key, eff_session_id, active_conv, err_res = _validate_direct_chat_session(
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
    )
    if err_res is not None:
        return err_res

    resumed_cp: Optional[Dict[str, Any]] = None
    resumed_fallback_from = ""
    effective_message = message
    resume_id_clean = str(resume_checkpoint_id or "").strip()
    if resume_id_clean:
        resumed_cp = checkpoint_store.get_checkpoint(resume_id_clean, conv_key=conv_key)
        if resumed_cp is None:
            err_msg = "Không tìm thấy checkpoint hợp lệ cho phiên hiện tại."
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=err_msg)],
                structured_content={"ok": False, "error": err_msg},
                is_error=True,
            )
        if not effective_message.strip():
            effective_message = str(resumed_cp.get("original_message") or "")
        if not contract_norm and resumed_cp.get("output_contract"):
            contract_norm = str(resumed_cp.get("output_contract") or "").strip().lower()
            use_patch_contract = (contract_norm == "patch") or (
                contract_norm != "normal" and bool(prefs.get("patch_first_mode"))
            )
        if fallback_to_auto or str(resumed_cp.get("model") or "").strip().lower() in ("neon", "gemini-neon"):
            resumed_fallback_from = str(resumed_cp.get("model") or sel_model)
            sel_model = "auto"
        effective_message = build_resume_prompt(
            str(resumed_cp.get("original_message") or effective_message),
            str(resumed_cp.get("partial_output") or ""),
            int(resumed_cp.get("cursor_offset") or 0),
            str(resumed_cp["checkpoint_id"]),
            resumed_cp.get("completed_chunks"),
        )

    input_hash = (
        str(resumed_cp.get("input_hash") or "")
        if resumed_cp is not None
        else compute_input_hash(conv_key, sel_model, message, contract_norm)
    )
    degraded_now = (
        bridge.list_degraded_models()
        if callable(getattr(bridge, "list_degraded_models", None))
        else []
    )
    cbs_now = (
        bridge.get_circuit_breaker_summary()
        if callable(getattr(bridge, "get_circuit_breaker_summary", None))
        else {}
    )
    ctx_health_guard = (
        await asyncio.to_thread(
            host_sync.read_context_health,
            active_conv["id"],
            int(prefs.get("compact_threshold_pct", 75)),
        )
        if active_conv
        else None
    )
    neon_guard = evaluate_neon_stream_preflight(
        selected_model=sel_model,
        context_health=ctx_health_guard,
        degraded_models=degraded_now,
        circuit_breakers=cbs_now,
        prompt_text=effective_message,
    )

    recent = await asyncio.to_thread(list_recent_conversations, 12)
    prior_history_raw = await async_load_panel_chat_history(conv_key)
    if not bridge.has_session(eff_session_id) and prior_history_raw:
        last_item = prior_history_raw[-1]
        last_cp = last_item.get("_cp_after") if isinstance(last_item, dict) else None
        if (
            isinstance(last_cp, dict)
            and isinstance(last_cp.get("session_metadata"), list)
            and last_cp["session_metadata"]
            and last_cp["session_metadata"][0]
        ):
            await bridge.restore_session_checkpoint(eff_session_id, last_cp)

    will_epoch_rollover = (
        bridge.will_rollover_web_epoch(eff_session_id)
        if callable(getattr(bridge, "will_rollover_web_epoch", None))
        else False
    )
    will_reset_remote = (
        bridge.will_start_fresh_remote_session(eff_session_id, sel_model)
        if hasattr(bridge, "will_start_fresh_remote_session")
        else (not bridge.has_session(eff_session_id))
    )
    need_panel_rehydrate = will_reset_remote and (not will_epoch_rollover) and bool(prior_history_raw)
    rehydrated_panel_block = (
        _format_prior_panel_history(prior_history_raw) if need_panel_rehydrate else ""
    )
    fallback_panel_block = (
        _format_prior_panel_history(prior_history_raw)
        if (not need_panel_rehydrate and not will_epoch_rollover and bool(prior_history_raw))
        else rehydrated_panel_block
    )
    cp_before = bridge.get_session_checkpoint(eff_session_id)
    gen_before = bridge.get_session_generation(eff_session_id)
    user_ts = (
        int(client_ts)
        if (isinstance(client_ts, (int, float)) and client_ts > 0)
        else int(time.time() * 1000)
    )

    synced_turns = 0
    latest_step: Optional[int] = None
    prompt_to_send = effective_message
    reader: Optional[SafeSessionReader] = None
    attached_items: List[Dict[str, Any]] = []
    binary_files: List[str] = []

    completed_thoughts: List[str] = []
    live_box: Dict[str, Any] = {
        "current_round_thoughts": "",
        "current_partial_text": "",
        "best_partial_text": "",
        "live_inspected": [],
        "thinking_acc_sec": 0.0,
        "round_think_start": None,
        "round_text_started": False,
        "phase": "preparing",
        "stage": "Đang chuẩn bị ngữ cảnh...",
    }

    def _current_thinking_sec() -> int:
        acc = float(live_box["thinking_acc_sec"])
        r_start = live_box["round_think_start"]
        if r_start is not None and not live_box["round_text_started"]:
            acc += max(0.0, time.time() - float(r_start))
        return max(0, round(acc))

    def _joined_live_thoughts() -> str:
        parts_th = list(completed_thoughts)
        cur_th = str(live_box["current_round_thoughts"] or "").strip()
        if cur_th and (not parts_th or parts_th[-1] != cur_th):
            parts_th.append(cur_th)
        return "\n\n".join(parts_th)

    def _emit_live(phase: str, stage: str) -> None:
        live_box["phase"] = phase
        live_box["stage"] = stage
        _set_stage(stage)
        if live_state_cb is not None:
            try:
                live_state_cb(
                    {
                        "phase": phase,
                        "stage": stage,
                        "partial_text": str(live_box["current_partial_text"] or ""),
                        "partial_thoughts": _joined_live_thoughts(),
                        "thinking_sec": _current_thinking_sec(),
                        "inspected_items": list(live_box["live_inspected"]),
                        "synced_turns": synced_turns,
                    }
                )
            except Exception:
                pass

    snap_meta: Dict[str, Any] = {}
    runtime_state: Optional[Dict[str, Any]] = None
    if active_conv:
        _emit_live("preparing", f"Đang đọc ngữ cảnh phiên #{active_conv['short_id']}...")
        saved_ws = await async_load_session_workspaces(conv_key)
        prev_step = bridge.get_synced_step(eff_session_id)
        use_compact_rollover_delta = bool(will_epoch_rollover and not will_reset_remote and prev_step is not None)
        is_initial = False if use_compact_rollover_delta else (will_reset_remote or (prev_step is None))

        def _prep_second_brain_and_memory() -> Tuple[str, str, Optional[Dict[str, Any]]]:
            mem_rec = load_shared_memory(conv_key)
            if not mem_rec or int(mem_rec.get("rev") or 0) == 0:
                first_turns, _ = read_conversation_turns(
                    conv_key,
                    min_step_index=-1,
                    max_turns=2,
                    max_chars=1200,
                    include_tools=False,
                    suppress_web_echo=True,
                )
                first_u = next(
                    (str(t.get("text") or "") for t in first_turns if t.get("role") == "Người dùng"),
                    "",
                )
                if first_u:
                    inherited = try_auto_inherit_shared_memory(conv_key, first_u)
                    if inherited:
                        mem_rec = inherited
            rt_state = host_sync.read_host_runtime_state(
                conv_key,
                threshold_pct=int(prefs.get("compact_threshold_pct", 75)),
            )
            prev_hash = str(((mem_rec or {}).get("host_snapshot") or {}).get("state_hash") or "")
            new_hash = str((rt_state or {}).get("state_hash") or "")
            want_rt_block = bool(
                rt_state and (is_initial or use_compact_rollover_delta or not prev_hash or new_hash != prev_hash)
            )
            rt_block = host_sync.format_host_runtime_block(rt_state) if want_rt_block else ""
            sd_txt = format_shared_memory_for_web(conv_key)
            return sd_txt, rt_block, rt_state

        shared_digest_txt, host_runtime_block, runtime_state = await asyncio.to_thread(
            _prep_second_brain_and_memory
        )

        def _prep_session_context() -> Tuple[SafeSessionReader, str, List[str], List[Dict[str, Any]], Dict[str, Any]]:
            ws_roots = discover_session_workspaces(conv_key, explicit_dirs=saved_ws or None)
            r = SafeSessionReader(conv_key, workspace_roots=ws_roots)
            att_txt, att_bins, att_items = context_providers.resolve_attachments_bundle(
                r,
                attachments,
                shared_mode=True,
                scope_key=conv_key,
                prefs=prefs,
            )
            sn = build_session_snapshot(
                conv_key,
                workspace_roots=ws_roots,
                min_step_index=-1 if is_initial else prev_step,
                is_initial=is_initial,
                suppress_web_echo=True,
                shared_digest_block=shared_digest_txt if (is_initial or use_compact_rollover_delta) else "",
                host_runtime_block=host_runtime_block,
                include_readonly_appendix=use_compact_rollover_delta,
            )
            return r, att_txt, att_bins, att_items, sn

        reader, attach_text, binary_files, attached_items, snap = await asyncio.to_thread(_prep_session_context)
        snap_meta = snap.get("meta") or {}
        latest_step = snap_meta.get("latest_step_index")
        synced_turns = int(snap_meta.get("synced_turns") or 0)

        parts: List[str] = []
        if snap.get("context_text"):
            parts.append(snap["context_text"])
        if rehydrated_panel_block:
            parts.append(rehydrated_panel_block)
        if attach_text:
            parts.append(attach_text)
        if use_patch_contract:
            parts.append(PATCH_FIRST_CONTRACT_APPENDIX)
        parts.append(f"Câu hỏi / yêu cầu hiện tại của người dùng:\n{effective_message}")
        prompt_to_send = "\n\n".join(parts)
    else:
        attach_text = ""
        if attachments:
            std_ws = await async_load_session_workspaces("standalone")

            def _prep_standalone_attachments() -> Tuple[str, List[str], List[Dict[str, Any]]]:
                std_reader = context_providers.StandaloneWorkspaceReader(workspace_roots=std_ws)
                return context_providers.resolve_attachments_bundle(
                    std_reader,
                    attachments,
                    shared_mode=False,
                    scope_key="standalone",
                    prefs=prefs,
                )

            attach_text, binary_files, attached_items = await asyncio.to_thread(
                _prep_standalone_attachments
            )
        std_parts: List[str] = []
        if rehydrated_panel_block:
            std_parts.append(rehydrated_panel_block)
        if attach_text:
            std_parts.append(attach_text)
        if use_patch_contract:
            std_parts.append(PATCH_FIRST_CONTRACT_APPENDIX)
        if std_parts:
            std_parts.append(f"Câu hỏi / yêu cầu hiện tại của người dùng:\n{effective_message}")
            prompt_to_send = "\n\n".join(std_parts)

    if cancel_event is not None and cancel_event.is_set():
        return _cancelled_result()

    ext, final_prompt = resolve_thinking_and_prompt(prompt_to_send, sel_thinking)
    fallback_prompt_raw = (
        f"{fallback_panel_block}\n\n{prompt_to_send}"
        if (fallback_panel_block and not need_panel_rehydrate)
        else prompt_to_send
    )
    _, fallback_final_prompt = resolve_thinking_and_prompt(fallback_prompt_raw, sel_thinking)

    t0 = time.time()
    round_counter = {"n": 0}
    try:
        def _is_cancelled() -> bool:
            return (
                bridge.get_session_generation(eff_session_id) != gen_before
                or bool(cancel_event is not None and cancel_event.is_set())
            )

        def _begin_round() -> None:
            round_counter["n"] += 1
            live_box["round_think_start"] = time.time()
            live_box["round_text_started"] = False
            live_box["current_partial_text"] = ""
            live_box["current_round_thoughts"] = ""
            if round_counter["n"] == 1:
                _emit_live("thinking", f"Đang suy luận trên Gemini Web ({sel_model} · {sel_thinking})...")
            else:
                _emit_live("thinking", f"Đang phân tích dữ liệu chỉ-đọc & tổng hợp (vòng {round_counter['n']})...")

        def _finish_round_state() -> None:
            r_start = live_box["round_think_start"]
            if not live_box["round_text_started"] and r_start is not None:
                live_box["thinking_acc_sec"] += max(0.0, time.time() - float(r_start))
            live_box["round_think_start"] = None
            cur_th = str(live_box["current_round_thoughts"] or "").strip()
            if cur_th and (not completed_thoughts or completed_thoughts[-1] != cur_th):
                completed_thoughts.append(cur_th)
            live_box["current_round_thoughts"] = ""

        def _on_stream_progress(char_count: int, has_thoughts: bool) -> None:
            if char_count > 0:
                stage_txt = f"Đang nhận phản hồi từ Gemini Web ({char_count} ký tự)..."
                _emit_live("streaming", stage_txt)
            elif has_thoughts:
                _emit_live("thinking", f"Đang suy luận sâu trên Gemini Web ({sel_model} · {sel_thinking})...")

        def _on_stream_chunk(raw_txt: str, raw_thoughts: Optional[str]) -> None:
            if isinstance(raw_thoughts, str) and raw_thoughts.strip():
                live_box["current_round_thoughts"] = raw_thoughts.strip()
            clean_partial = strip_streaming_readonly_directives(raw_txt or "")
            if clean_partial.strip() and not live_box["round_text_started"]:
                r_start = live_box["round_think_start"]
                if r_start is not None:
                    live_box["thinking_acc_sec"] += max(0.0, time.time() - float(r_start))
                live_box["round_text_started"] = True
            live_box["current_partial_text"] = clean_partial
            if len(clean_partial) > len(str(live_box.get("best_partial_text") or "")):
                live_box["best_partial_text"] = clean_partial
            phase = "streaming" if clean_partial.strip() else "thinking"
            stage_txt = (
                f"Đang nhận phản hồi từ Gemini Web ({len(clean_partial)} ký tự)..."
                if clean_partial.strip()
                else f"Đang suy luận sâu trên Gemini Web ({sel_model} · {sel_thinking})..."
            )
            _emit_live(phase, stage_txt)

        def _on_net_retry(attempt_no: int, exc: BaseException) -> None:
            live_box["current_partial_text"] = ""
            elapsed_now = round(max(0.0, time.time() - t0), 1)
            stage_msg = _format_live_retry_stage(
                exc,
                attempt_no,
                CHAT_NETWORK_MAX_RETRIES,
                phase=str(live_box.get("phase") or "direct_chat"),
                elapsed_sec=elapsed_now,
            )
            _emit_live("thinking", stage_msg)

        def _on_round_tools(items: List[Dict[str, Any]]) -> None:
            live_box["live_inspected"] = list(items)
            live_box["current_partial_text"] = ""
            _emit_live("tool", f"Đã đọc {len(items)} nguồn ngữ cảnh chỉ-đọc...")

        if reader is not None:
            async def _send_panel(p: str) -> Dict[str, Any]:
                _begin_round()
                use_fallback = fallback_final_prompt if round_counter["n"] == 1 else None
                round_files = binary_files if (round_counter["n"] == 1 and binary_files) else None
                try:
                    round_res = await _call_bridge_chat(
                        message=p,
                        session_id=eff_session_id,
                        model=sel_model,
                        extended_thinking=ext,
                        expected_generation=gen_before,
                        cancel_event=cancel_event,
                        stream_progress_cb=_on_stream_progress,
                        stream_chunk_cb=_on_stream_chunk,
                        fallback_message=use_fallback,
                        on_retry=_on_net_retry,
                        files=round_files,
                    )
                finally:
                    _finish_round_state()
                return round_res

            res = await _call_readonly_tools(
                _send_panel,
                reader,
                final_prompt,
                check_cancelled=_is_cancelled,
                on_round_tools=_on_round_tools,
            )
        else:
            _begin_round()
            try:
                res = await _call_bridge_chat(
                    message=final_prompt,
                    session_id=eff_session_id,
                    model=sel_model,
                    extended_thinking=ext,
                    expected_generation=gen_before,
                    cancel_event=cancel_event,
                    stream_progress_cb=_on_stream_progress,
                    stream_chunk_cb=_on_stream_chunk,
                    fallback_message=fallback_final_prompt,
                    on_retry=_on_net_retry,
                    files=binary_files if binary_files else None,
                )
            finally:
                _finish_round_state()
            res["inspected_items"] = []

        if cancel_event is not None and cancel_event.is_set():
            return _cancelled_result()

        if res.get("aborted_by_reset") or _is_cancelled():
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text="Phiên chat đã được đặt lại.")],
                structured_content={
                    "ok": False,
                    "aborted_by_reset": True,
                    "error": "Phiên chat đã được đặt lại trong khi đang xử lý.",
                },
                is_error=True,
            )

        elapsed = round(time.time() - t0, 1)
        total_thinking_sec = _current_thinking_sec()
        if active_conv and latest_step is not None:
            bridge.set_synced_step(eff_session_id, latest_step)
        cp_after = bridge.get_session_checkpoint(eff_session_id)

        reply_text = res.get("text", "")
        if resumed_cp is not None:
            reply_text = stitch_resumed_output(
                str(resumed_cp.get("partial_output") or ""),
                reply_text,
            )
            checkpoint_store.mark_resumed(
                str(resumed_cp["checkpoint_id"]),
                reply_text,
                fallback_model=sel_model,
                conv_key=conv_key,
            )
        patch_readiness = analyze_reply_patch_readiness(reply_text)
        thoughts = res.get("thoughts")
        citations = res.get("citations") or []
        inspected_items = res.get("inspected_items") or []
        images = res.get("images") or []
        fallback_from = res.get("fallback_from")
        if resumed_fallback_from and not fallback_from:
            fallback_from = resumed_fallback_from
        effective_model = (res.get("model") or sel_model) if fallback_from else sel_model

        user_entry: Dict[str, Any] = {
            "role": "user",
            "text": (
                f"Tiếp tục từ checkpoint #{resumed_cp['checkpoint_id']}"
                if (resumed_cp is not None and not message.strip())
                else message
            ),
            "ts": user_ts,
            "_cp_before": cp_before,
        }
        if attached_items:
            user_entry["attachments"] = attached_items

        assistant_entry: Dict[str, Any] = {
            "role": "assistant",
            "text": reply_text,
            "thoughts": thoughts,
            "thinking_sec": total_thinking_sec,
            "citations": citations,
            "inspected_items": inspected_items,
            "attachments": attached_items,
            "model": effective_model,
            "thinking": sel_thinking,
            "elapsed": elapsed,
            "synced_turns": synced_turns,
            "conv_short_id": active_conv["short_id"] if active_conv else "",
            "images": images,
            "patch_readiness": patch_readiness,
            "ts": int(time.time() * 1000),
            "_cp_after": cp_after,
        }
        if fallback_from:
            assistant_entry["fallback_from"] = fallback_from
        if resumed_cp is not None:
            assistant_entry["resumed_from_checkpoint"] = str(resumed_cp["checkpoint_id"])
            assistant_entry["cursor_offset_before"] = int(resumed_cp.get("cursor_offset") or 0)
            assistant_entry["input_hash"] = input_hash
        saved_chats = await async_append_panel_chat_exchange(conv_key, user_entry, assistant_entry)
        tstate = await async_list_panel_chat_threads(conv_key)
        sync_badge_after = None
        if active_conv:
            await async_update_shared_digest(
                conv_key,
                source="Panel",
                question=message,
                answer=reply_text,
                inspected_items=inspected_items,
                last_step_index=latest_step,
                workspace_roots=snap_meta.get("workspace_roots") or [],
            )
            await async_record_shared_memory_turn(
                conv_key,
                source="panel",
                question=message,
                answer=reply_text,
                inspected_items=inspected_items,
                last_step_index=latest_step,
                workspace_roots=snap_meta.get("workspace_roots") or [],
                thread_id=str(tstate.get("active_thread_id") or ""),
                msg_ts=int(assistant_entry.get("ts") or 0),
                model=effective_model,
                patch_readiness=str((patch_readiness or {}).get("readiness") or ""),
                target_files=list((patch_readiness or {}).get("target_files") or []),
                host_snapshot=runtime_state,
            )
            sync_badge_after = await async_get_shared_memory_sync_badge(conv_key)
        web_context_health = res.get("web_context_health") or _get_panel_web_health(conv_key, saved_chats)

        payload: Dict[str, Any] = {
            "ok": True,
            "reply": reply_text,
            "thoughts": thoughts,
            "thinking_sec": total_thinking_sec,
            "citations": citations,
            "inspected_items": inspected_items,
            "attachments": attached_items,
            "model": effective_model,
            "thinking_level": sel_thinking,
            "elapsed_sec": elapsed,
            "synced_turns": synced_turns,
            "active_conversation": active_conv,
            "recent_conversations": recent,
            "images": images,
            "session_id": eff_session_id,
            "chat_history": sanitize_chat_history_for_ui(saved_chats),
            "active_thread_id": tstate["active_thread_id"],
            "is_new_empty": tstate["is_new_empty"],
            "chat_threads": tstate["threads"],
            "web_context_health": web_context_health,
            "shared_memory_sync": sync_badge_after,
            "epoch_rolled_over": bool(res.get("epoch_rolled_over")),
            "patch_readiness": patch_readiness,
        }
        if fallback_from:
            payload["fallback_from"] = fallback_from
        if resumed_cp is not None:
            payload["resumed_from_checkpoint"] = str(resumed_cp["checkpoint_id"])
            payload["cursor_offset_before"] = int(resumed_cp.get("cursor_offset") or 0)
            payload["input_hash"] = input_hash
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=reply_text)],
            structured_content=payload,
        )
    except asyncio.CancelledError:
        return _cancelled_result()
    except Exception as e:
        elapsed_err = round(max(0.0, time.time() - t0), 1)
        meta = _build_error_meta(
            e,
            phase=str(live_box.get("stage") or "direct_chat"),
            elapsed_sec=elapsed_err,
        )
        err_txt = meta["error"]
        logger.error(f"Lỗi app_direct_chat: {err_txt}")
        best_partial = str(live_box.get("best_partial_text") or "")
        should_checkpoint = bool(
            best_partial
            or sel_model == "gemini-neon"
            or is_transient_network_error(e)
            or resumed_cp is not None
        )
        err_sc: Dict[str, Any] = {
            "ok": False,
            "error": err_txt,
            **meta["structured_fields"],
        }
        if meta["auth_required"]:
            err_sc["can_resume"] = False
        if should_checkpoint:
            salvaged = (
                stitch_resumed_output(str(resumed_cp.get("partial_output") or ""), best_partial)
                if resumed_cp is not None
                else best_partial
            )
            saved_cp = checkpoint_store.save_interrupted(
                conv_key=conv_key,
                input_hash=input_hash,
                model=str(resumed_cp.get("model") or sel_model) if resumed_cp is not None else sel_model,
                original_message=(
                    str(resumed_cp.get("original_message") or message)
                    if resumed_cp is not None
                    else message
                ),
                partial_output=salvaged,
                error=err_txt,
                output_contract=contract_norm,
                preflight_flags=neon_guard["preflight_flags"],
                completed_chunks=(resumed_cp.get("completed_chunks") if resumed_cp is not None else None),
                checkpoint_id=(str(resumed_cp["checkpoint_id"]) if resumed_cp is not None else ""),
            )
            err_sc.update(
                {
                    "checkpoint_id": saved_cp["checkpoint_id"],
                    "input_hash": saved_cp["input_hash"],
                    "partial_output": saved_cp["partial_output"],
                    "cursor_offset": saved_cp["cursor_offset"],
                    "can_resume": not meta["auth_required"],
                    "recommended_fallback": "auto",
                    "preflight_flags": neon_guard["preflight_flags"],
                }
            )
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=f"Lỗi Gemini Web: {err_txt}")],
            structured_content=err_sc,
            is_error=True,
        )


@mcp.tool(name="app_direct_chat", meta=APP_ONLY_META)
async def app_direct_chat(
    message: str,
    model: str = "",
    thinking_level: str = "",
    sync_transcript: bool = True,
    conversation_id: str = "",
    attachments: Optional[List[Dict[str, Any]]] = None,
    client_ts: int = 0,
    output_contract: str = "",
    resume_checkpoint_id: str = "",
    fallback_to_auto: bool = False,
) -> mcp_types.CallToolResult:
    """App-only: gửi tin nhắn trực tiếp từ Panel tới Gemini Web, chỉ đọc đúng ngữ cảnh của `conversation_id` được ghim."""
    return await _execute_direct_chat_core(
        message=message,
        model=model,
        thinking_level=thinking_level,
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
        attachments=attachments,
        client_ts=client_ts,
        output_contract=output_contract,
        resume_checkpoint_id=resume_checkpoint_id,
        fallback_to_auto=fallback_to_auto,
    )


@mcp.tool(name="app_stream_checkpoints", meta=APP_ONLY_META)
async def app_stream_checkpoints(
    conversation_id: str = "",
    sync_transcript: bool = True,
) -> mcp_types.CallToolResult:
    """App-only: liệt kê các checkpoint stream của đúng phiên hiện tại (không lộ chéo phiên)."""
    conv_key, _, _, err_res = _validate_direct_chat_session(
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
    )
    if err_res is not None:
        return err_res
    cps = checkpoint_store.list_checkpoints(conv_key)
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=f"Loaded {len(cps)} checkpoints")],
        structured_content={"ok": True, "checkpoints": cps},
    )


@mcp.tool(name="app_resume_stream_checkpoint", meta=APP_ONLY_META)
async def app_resume_stream_checkpoint(
    checkpoint_id: str,
    conversation_id: str = "",
    sync_transcript: bool = True,
    fallback_to_auto: bool = True,
    thinking_level: str = "",
) -> mcp_types.CallToolResult:
    """App-only: nối tiếp luồng stream bị đứt từ `checkpoint_id` (mặc định hạ về `auto` để tránh lặp timeout)."""
    return await _execute_direct_chat_core(
        message="",
        thinking_level=thinking_level,
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
        resume_checkpoint_id=checkpoint_id,
        fallback_to_auto=fallback_to_auto,
    )


@mcp.tool(name="app_start_direct_chat", meta=APP_ONLY_META)
async def app_start_direct_chat(
    message: str,
    model: str = "",
    thinking_level: str = "",
    sync_transcript: bool = True,
    conversation_id: str = "",
    attachments: Optional[List[Dict[str, str]]] = None,
    request_id: str = "",
    client_ts: int = 0,
    output_contract: str = "",
    resume_checkpoint_id: str = "",
    fallback_to_auto: bool = False,
) -> mcp_types.CallToolResult:
    """App-only: khởi chạy câu hỏi Gemini Web ở nền (có hỗ trợ idempotency qua `request_id`) và trả `job_id` ngay lập tức."""
    _prune_chat_jobs()
    conv_key, eff_session_id, _, err_res = _validate_direct_chat_session(
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
    )
    if err_res is not None:
        return err_res

    req_key = (request_id or "").strip()[:80]
    if req_key:
        existing_jid = _CHAT_IDEMPOTENCY_MAP.get((conv_key, req_key))
        existing_job = _DIRECT_CHAT_JOBS.get(existing_jid) if existing_jid else None
        if existing_job is not None and existing_job.get("status") in ("running", "done"):
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=f"Deduplicated job {existing_jid}")],
                structured_content={
                    "ok": True,
                    "job_id": existing_jid,
                    "status": existing_job["status"],
                    "stage": existing_job.get("stage") or "Đang xử lý...",
                    "deduplicated": True,
                },
            )

    job_id = uuid.uuid4().hex[:16]
    cancel_event = asyncio.Event()
    initial_stage = "Đang chuẩn bị ngữ cảnh..."
    job: Dict[str, Any] = {
        "job_id": job_id,
        "request_id": req_key,
        "status": "running",
        "stage": initial_stage,
        "live": {
            "phase": "preparing",
            "stage": initial_stage,
            "partial_text": "",
            "partial_thoughts": "",
            "thinking_sec": 0,
            "inspected_items": [],
            "synced_turns": 0,
        },
        "started_at": time.time(),
        "finished_at": None,
        "conv_key": conv_key,
        "session_id": eff_session_id,
        "cancel_event": cancel_event,
        "result": None,
        "task": None,
    }

    def _on_progress(stage: str) -> None:
        if job.get("status") == "running":
            job["stage"] = stage
            if isinstance(job.get("live"), dict):
                job["live"]["stage"] = stage

    def _on_live_state(live_snap: Dict[str, Any]) -> None:
        if job.get("status") == "running":
            job["live"] = dict(live_snap)
            if live_snap.get("stage"):
                job["stage"] = live_snap["stage"]

    async def _runner() -> None:
        try:
            res = await _execute_direct_chat_core(
                message=message,
                model=model,
                thinking_level=thinking_level,
                sync_transcript=sync_transcript,
                conversation_id=conversation_id,
                attachments=attachments,
                client_ts=client_ts,
                output_contract=output_contract,
                resume_checkpoint_id=resume_checkpoint_id,
                fallback_to_auto=fallback_to_auto,
                progress_cb=_on_progress,
                live_state_cb=_on_live_state,
                cancel_event=cancel_event,
            )
            sc = dict(res.structured_content or {}) if isinstance(res.structured_content, dict) else {}
            if cancel_event.is_set() or sc.get("cancelled"):
                job["status"] = "cancelled"
            elif res.is_error or not sc.get("ok"):
                job["status"] = "error"
            else:
                job["status"] = "done"
            job["result"] = res
        except asyncio.CancelledError:
            job["status"] = "cancelled"
            job["result"] = mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text="Đã dừng yêu cầu theo lệnh người dùng.")],
                structured_content={
                    "ok": False,
                    "cancelled": True,
                    "status": "cancelled",
                    "error": "Đã dừng yêu cầu theo lệnh người dùng.",
                },
                is_error=True,
            )
        except Exception as e:
            elapsed_job = round(max(0.0, time.time() - float(job.get("started_at") or time.time())), 1)
            meta = _build_error_meta(
                e,
                phase=str(job.get("stage") or "app_start_direct_chat"),
                elapsed_sec=elapsed_job,
            )
            err_txt = meta["error"]
            logger.error(f"Lỗi background job {job_id}: {err_txt}")
            job["status"] = "error"
            job["result"] = mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=f"Lỗi Gemini Web: {err_txt}")],
                structured_content={"ok": False, "error": err_txt, **meta["structured_fields"]},
                is_error=True,
            )
        finally:
            job["finished_at"] = time.time()

    _DIRECT_CHAT_JOBS[job_id] = job
    if req_key:
        _CHAT_IDEMPOTENCY_MAP[(conv_key, req_key)] = job_id
    job["task"] = asyncio.create_task(_runner())
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=f"Started job {job_id}")],
        structured_content={
            "ok": True,
            "job_id": job_id,
            "status": "running",
            "stage": initial_stage,
        },
    )


@mcp.tool(name="app_poll_direct_chat", meta=APP_ONLY_META)
async def app_poll_direct_chat(job_id: str) -> mcp_types.CallToolResult:
    """App-only: kiểm tra tiến độ hoặc lấy kết quả cuối cùng của tiến trình `job_id`."""
    _prune_chat_jobs()
    jid = (job_id or "").strip()
    job = _DIRECT_CHAT_JOBS.get(jid)
    if job is None:
        msg = "Không tìm thấy tiến trình chat (MCP Server có thể vừa làm mới)."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=msg)],
            structured_content={"ok": False, "status": "not_found", "error": msg},
            is_error=True,
        )

    task = job.get("task")
    if job.get("status") == "running" and task is not None and not task.done():
        live = job.get("live") if isinstance(job.get("live"), dict) else {}
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=str(job.get("stage") or "Đang xử lý..."))],
            structured_content={
                "ok": True,
                "job_id": jid,
                "status": "running",
                "stage": job.get("stage") or "Đang xử lý...",
                "elapsed_sec": round(time.time() - float(job.get("started_at") or time.time()), 1),
                "phase": live.get("phase") or "thinking",
                "partial_text": live.get("partial_text") or "",
                "partial_thoughts": live.get("partial_thoughts") or "",
                "thinking_sec": int(live.get("thinking_sec") or 0),
                "inspected_items": list(live.get("inspected_items") or []),
                "synced_turns": int(live.get("synced_turns") or 0),
            },
        )

    if task is not None and task.done() and job.get("result") is None:
        await asyncio.gather(task, return_exceptions=True)

    res: Optional[mcp_types.CallToolResult] = job.get("result")
    if res is None:
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="Tiến trình đang hoàn tất...")],
            structured_content={
                "ok": True,
                "job_id": jid,
                "status": "running",
                "stage": job.get("stage") or "Đang hoàn tất...",
                "elapsed_sec": round(time.time() - float(job.get("started_at") or time.time()), 1),
            },
        )

    sc = dict(res.structured_content or {}) if isinstance(res.structured_content, dict) else {}
    sc["job_id"] = jid
    sc["status"] = job.get("status") or ("done" if not res.is_error else "error")
    return mcp_types.CallToolResult(
        content=list(res.content),
        structured_content=sc,
        is_error=res.is_error,
    )


@mcp.tool(name="app_cancel_direct_chat", meta=APP_ONLY_META)
async def app_cancel_direct_chat(job_id: str) -> mcp_types.CallToolResult:
    """App-only: hủy ngay tiến trình chat `job_id` đang chạy (đóng kết nối HTTP an toàn)."""
    jid = (job_id or "").strip()
    job = _DIRECT_CHAT_JOBS.get(jid)
    if job is None:
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="Job not found")],
            structured_content={"ok": True, "job_id": jid, "status": "not_found"},
        )
    if job.get("status") == "running":
        ev: Optional[asyncio.Event] = job.get("cancel_event")
        if ev is not None:
            ev.set()
        job["status"] = "cancelled"
        await bridge.abort_inflight_client()
        task = job.get("task")
        if task is not None and not task.done():
            await asyncio.wait({task}, timeout=2.0)
        job["finished_at"] = job.get("finished_at") or time.time()
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=f"Cancelled job {jid}")],
        structured_content={"ok": True, "job_id": jid, "status": "cancelled"},
    )


@mcp.tool(name="app_revert_chat", meta=APP_ONLY_META)
async def app_revert_chat(
    conversation_id: str = "",
    sync_transcript: bool = True,
    message_index: int = -1,
    message_ts: int = 0,
    message_text: str = "",
) -> mcp_types.CallToolResult:
    """App-only: hoàn tác từ 1 tin nhắn người dùng (cắt lịch sử & khôi phục checkpoint `ChatSession` đúng phiên)."""
    conv_key, eff_session_id, _, err_res = _validate_direct_chat_session(
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
    )
    if err_res is not None:
        return err_res

    await _cancel_active_jobs_for_conv(conv_key)
    rev = await async_revert_panel_chat_from(
        conv_key,
        message_index=int(message_index),
        message_ts=int(message_ts or 0),
        message_text=str(message_text or ""),
    )
    if rev["found"]:
        await bridge.restore_session_checkpoint(eff_session_id, rev["restore_checkpoint"])
        if hasattr(bridge, "_web_budget"):
            bridge._web_budget.reset(eff_session_id)
    web_context_health = _get_panel_web_health(conv_key, rev["kept"])
    tstate = await async_list_panel_chat_threads(conv_key)
    target_user = rev.get("target_user") or {}
    sync_badge_rev = None
    if rev["found"] and conv_key and conv_key not in ("standalone", "unpinned"):
        await async_mark_shared_memory_turns_superseded(
            conv_key,
            from_msg_ts=int(target_user.get("ts") or 0),
            thread_id=str(tstate.get("active_thread_id") or ""),
        )
        sync_badge_rev = await async_get_shared_memory_sync_badge(conv_key)
    return mcp_types.CallToolResult(
        content=[
            mcp_types.TextContent(
                type="text",
                text=(
                    f"Reverted {len(rev['removed'])} message(s)"
                    if rev["found"]
                    else "Message not persisted; local revert only"
                ),
            )
        ],
        structured_content={
            "ok": True,
            "found": bool(rev["found"]),
            "removed_count": len(rev["removed"]),
            "restored_text": target_user.get("text", str(message_text or "")),
            "restored_attachments": target_user.get("attachments") or [],
            "chat_history": sanitize_chat_history_for_ui(rev["kept"]),
            "active_thread_id": tstate["active_thread_id"],
            "is_new_empty": tstate["is_new_empty"],
            "chat_threads": tstate["threads"],
            "web_context_health": web_context_health,
            "shared_memory_sync": sync_badge_rev,
            "conv_key": conv_key,
        },
    )


@mcp.tool(name="app_new_chat_thread", meta=APP_ONLY_META)
async def app_new_chat_thread(
    conversation_id: str = "",
    sync_transcript: bool = True,
) -> mcp_types.CallToolResult:
    """App-only: lưu đoạn chat hiện tại vào Lịch sử và tạo cuộc trò chuyện trống mới (thay cho /compact)."""
    conv_key, eff_session_id, _, err_res = _validate_direct_chat_session(
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
    )
    if err_res is not None:
        return err_res

    await _cancel_active_jobs_for_conv(conv_key)
    cp = bridge.get_session_checkpoint(eff_session_id)
    tstate = await async_create_new_panel_thread(conv_key, current_checkpoint=cp)
    await bridge.reset_session(session_id=eff_session_id)
    web_context_health = _get_panel_web_health(conv_key)
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Created new chat thread")],
        structured_content={
            "ok": True,
            "chat_history": [],
            "active_thread_id": tstate["active_thread_id"],
            "is_new_empty": True,
            "chat_threads": tstate["threads"],
            "web_context_health": web_context_health,
            "conv_key": conv_key,
        },
    )


@mcp.tool(name="app_select_chat_thread", meta=APP_ONLY_META)
async def app_select_chat_thread(
    thread_id: str,
    conversation_id: str = "",
    sync_transcript: bool = True,
) -> mcp_types.CallToolResult:
    """App-only: mở lại 1 cuộc trò chuyện đã lưu trong Lịch sử và khôi phục checkpoint `ChatSession`."""
    conv_key, eff_session_id, _, err_res = _validate_direct_chat_session(
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
    )
    if err_res is not None:
        return err_res

    await _cancel_active_jobs_for_conv(conv_key)
    cp = bridge.get_session_checkpoint(eff_session_id)
    sel = await async_select_panel_thread(conv_key, thread_id, current_checkpoint=cp)
    if not sel.get("found"):
        msg = f"Không tìm thấy cuộc trò chuyện '{thread_id}' trong lịch sử phiên này."
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=msg)],
            structured_content={"ok": False, "error": msg},
            is_error=True,
        )

    await bridge.restore_session_checkpoint(eff_session_id, sel.get("restore_checkpoint"))
    if hasattr(bridge, "_web_budget"):
        bridge._web_budget.reset(eff_session_id)
    web_context_health = _get_panel_web_health(conv_key, sel["messages"])
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=f"Selected thread {thread_id}")],
        structured_content={
            "ok": True,
            "active_thread_id": sel["active_thread_id"],
            "is_new_empty": sel["is_new_empty"],
            "chat_threads": sel["threads"],
            "chat_history": sanitize_chat_history_for_ui(sel["messages"]),
            "web_context_health": web_context_health,
            "conv_key": conv_key,
        },
    )


@mcp.tool(name="app_delete_chat_thread", meta=APP_ONLY_META)
async def app_delete_chat_thread(
    thread_id: str = "",
    conversation_id: str = "",
    sync_transcript: bool = True,
    delete_remote: bool = True,
) -> mcp_types.CallToolResult:
    """App-only: xóa 1 cuộc trò chuyện khỏi Lịch sử (và tùy chọn xóa đồng bộ trên gemini.google.com/app)."""
    conv_key, eff_session_id, _, err_res = _validate_direct_chat_session(
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
    )
    if err_res is not None:
        return err_res

    if not (thread_id or "").strip():
        await _cancel_active_jobs_for_conv(conv_key)
    else:
        tstate_before = await async_list_panel_chat_threads(conv_key)
        if tstate_before.get("active_thread_id") == thread_id.strip():
            await _cancel_active_jobs_for_conv(conv_key)

    res = await async_delete_panel_thread(conv_key, thread_id=thread_id)
    if res.get("deleted_was_active"):
        if res.get("restore_checkpoint"):
            await bridge.restore_session_checkpoint(eff_session_id, res["restore_checkpoint"])
        else:
            await bridge.reset_session(session_id=eff_session_id)
        if hasattr(bridge, "_web_budget"):
            bridge._web_budget.reset(eff_session_id)
    web_context_health = _get_panel_web_health(conv_key, res.get("messages") or [])

    remote_deleted: List[str] = []
    if delete_remote and res.get("remote_cids"):
        rem = await bridge.delete_remote_chats(res["remote_cids"])
        remote_deleted = rem.get("deleted") or []

    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Deleted chat thread")],
        structured_content={
            "ok": True,
            "found": bool(res.get("found")),
            "deleted_was_active": bool(res.get("deleted_was_active")),
            "remote_deleted": remote_deleted,
            "active_thread_id": res.get("active_thread_id", ""),
            "is_new_empty": bool(res.get("is_new_empty", True)),
            "chat_threads": res.get("threads") or [],
            "chat_history": sanitize_chat_history_for_ui(res.get("messages") or []),
            "web_context_health": web_context_health,
            "conv_key": conv_key,
        },
    )


@mcp.tool(name="app_clear_chat_history", meta=APP_ONLY_META)
async def app_clear_chat_history(
    conversation_id: str = "",
    sync_transcript: bool = True,
    scope: str = "session",
    delete_remote: bool = True,
) -> mcp_types.CallToolResult:
    """App-only: xóa toàn bộ lịch sử trò chuyện theo phiên (`scope='session'`) hoặc toàn cục (`scope='all'`)."""
    sc_val = (scope or "session").strip().lower()
    if sc_val == "all":
        running_keys = {
            str(j.get("conv_key") or "")
            for j in list(_DIRECT_CHAT_JOBS.values())
            if j.get("status") == "running"
        }
        for ck in running_keys:
            if ck:
                await _cancel_active_jobs_for_conv(ck)
        cleared = await async_clear_all_panel_chat_histories()
        await async_clear_shared_digest(clear_all=True)
        await async_clear_shared_memory(clear_all=True)
        for sid in list(bridge._sessions.keys()):
            if sid.startswith("panel_"):
                await bridge.reset_session(session_id=sid)
        remote_deleted: List[str] = []
        if delete_remote and cleared.get("remote_cids"):
            rem = await bridge.delete_remote_chats(cleared["remote_cids"])
            remote_deleted = rem.get("deleted") or []
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="Cleared all chat history")],
            structured_content={
                "ok": True,
                "scope": "all",
                "remote_deleted": remote_deleted,
                "chat_history": [],
                "active_thread_id": "",
                "is_new_empty": True,
                "chat_threads": [],
                "web_context_health": _get_panel_web_health("standalone"),
            },
        )

    conv_key, eff_session_id, _, err_res = _validate_direct_chat_session(
        sync_transcript=sync_transcript,
        conversation_id=conversation_id,
    )
    if err_res is not None:
        return err_res

    await _cancel_active_jobs_for_conv(conv_key)
    remote_cids = await async_clear_panel_chat_history(conv_key)
    if conv_key and conv_key not in ("standalone", "unpinned"):
        await async_clear_shared_digest(cid=conv_key)
        await async_clear_shared_memory(cid=conv_key)
    await bridge.reset_session(session_id=eff_session_id)
    remote_deleted = []
    if delete_remote and remote_cids:
        rem = await bridge.delete_remote_chats(remote_cids)
        remote_deleted = rem.get("deleted") or []
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Cleared session chat history")],
        structured_content={
            "ok": True,
            "scope": "session",
            "remote_deleted": remote_deleted,
            "chat_history": [],
            "active_thread_id": "",
            "is_new_empty": True,
            "chat_threads": [],
            "web_context_health": _get_panel_web_health(conv_key),
            "conv_key": conv_key,
        },
    )


@mcp.tool(name="app_remote_history", meta=APP_ONLY_META)
async def app_remote_history(
    action: str = "list",
    cid: str = "",
    cids: Optional[List[str]] = None,
) -> mcp_types.CallToolResult:
    """App-only: xem, đọc trước hoặc xóa lịch sử trực tiếp trên tài khoản gemini.google.com/app."""
    act = (action or "list").strip().lower()
    if act == "list":
        try:
            items = await bridge.list_remote_chats(limit=25)
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=f"{len(items)} remote chats")],
                structured_content={"ok": True, "remote_chats": items},
            )
        except Exception as e:
            return mcp_types.CallToolResult(
                content=[mcp_types.TextContent(type="text", text=str(e))],
                structured_content={"ok": False, "error": str(e), "remote_chats": []},
                is_error=True,
            )
    if act == "read":
        r = await bridge.read_remote_chat(cid, limit=15)
        if r.get("ok"):
            for t in r.get("turns") or []:
                t["text"] = redact_secrets(str(t.get("text") or ""))
                if t.get("thoughts"):
                    t["thoughts"] = redact_secrets(str(t["thoughts"]))
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="Read remote chat" if r.get("ok") else str(r.get("error")))],
            structured_content=r,
            is_error=not bool(r.get("ok")),
        )
    if act == "delete":
        d = await bridge.delete_remote_chats([cid])
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text="Deleted remote chat")],
            structured_content={"ok": True, **d},
        )
    if act == "delete_batch":
        d = await bridge.delete_remote_chats(list(cids or []))
        return mcp_types.CallToolResult(
            content=[mcp_types.TextContent(type="text", text=f"Deleted {len(d.get('deleted') or [])} remote chats")],
            structured_content={"ok": True, **d},
        )
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text=f"Unsupported action: {act}")],
        structured_content={"ok": False, "error": f"Hành động không hỗ trợ: {act}"},
        is_error=True,
    )


@mcp.tool(name="app_reset_chat", meta=APP_ONLY_META)
async def app_reset_chat(
    conversation_id: str = "",
    sync_transcript: bool = True,
) -> mcp_types.CallToolResult:
    """App-only: xóa phiên chat trực tiếp theo đúng `conversation_id` của tab hiện tại."""
    cid_arg = (conversation_id or "").strip()
    if sync_transcript and cid_arg and cid_arg.lower() not in ("auto", "unpinned", "none", "off"):
        res_conv = resolve_conversation_id_strict(cid_arg, max_auto_age_sec=180)
        conv_key = res_conv["conversation_id"] if res_conv["status"] == "pinned" and res_conv["conversation_id"] else cid_arg
    else:
        conv_key = "standalone"
    eff_session_id = f"panel_{conv_key}"
    await _cancel_active_jobs_for_conv(conv_key)
    await async_clear_panel_chat_history(conv_key)
    if conv_key and conv_key not in ("standalone", "unpinned"):
        await async_clear_shared_digest(cid=conv_key)
        await async_clear_shared_memory(cid=conv_key)
    success = await bridge.reset_session(session_id=eff_session_id)
    return mcp_types.CallToolResult(
        content=[mcp_types.TextContent(type="text", text="Reset done")],
        structured_content={"ok": True, "deleted": success, "conv_key": conv_key},
    )


async def _resolve_model_tool_session(
    conversation_id: str,
    include_session_context: bool,
    ctx: Optional[Context],
) -> Tuple[str, Optional[str]]:
    """
    Phân giải `conversation_id` chặt chẽ cho `gemini_web_ask` / `gemini_web_chat`:
    - Nếu `conversation_id` được truyền tường minh (khác rỗng và khác 'auto'/'unpinned'/'none'/'off'):
      bắt buộc phải hợp lệ & duy nhất; nếu sai/thiếu/subagent/mơ hồ -> trả lỗi ngay, KHÔNG fallback.
    - Nếu bỏ trống / 'auto' / 'unpinned':
      khi `include_session_context=False` -> bỏ qua hoàn toàn mọi thao tác đọc đĩa.
      khi `include_session_context=True` -> CHỈ gắn nếu `ctx` cung cấp `conversationId` hợp lệ (không quét đĩa 'auto').
    """
    cid_arg = (conversation_id or "").strip()
    if cid_arg and cid_arg.lower() not in ("auto", "unpinned", "none", "off"):
        res_conv = resolve_conversation_id_strict(cid_arg)
        if res_conv["status"] != "pinned" or not res_conv["conversation_id"]:
            return "", (
                res_conv.get("error")
                or f"Không tìm thấy hoặc mơ hồ conversation_id '{cid_arg}'."
            )
        return res_conv["conversation_id"], None

    if not include_session_context:
        return "", None

    host_cid = _extract_cid_from_ctx(ctx)
    return host_cid, None


def _ctx_has_progress_token(ctx: Optional[Context]) -> bool:
    """Kiểm tra an toàn xem host MCP có đính kèm progressToken/progress_token cho request hiện tại hay không."""
    if ctx is None:
        return False
    try:
        direct_tok = getattr(ctx, "progress_token", None)
        if direct_tok is not None and direct_tok != "":
            return True
    except Exception:
        pass

    rc = _get_request_context(ctx)
    if rc is None:
        return False
    try:
        meta_obj = getattr(rc, "meta", None)
        if meta_obj is not None:
            for attr in ("progress_token", "progressToken"):
                val = getattr(meta_obj, attr, None)
                if val is not None and val != "":
                    return True
            meta_dict = _as_dict(meta_obj)
            for key in ("progress_token", "progressToken"):
                val = meta_dict.get(key)
                if val is not None and val != "":
                    return True

        req_obj = getattr(rc, "request", None)
        params_obj = getattr(req_obj, "params", None) if req_obj is not None else getattr(rc, "params", None)
        if params_obj is not None:
            raw_pmeta = getattr(params_obj, "_meta", None)
            if raw_pmeta is not None:
                for attr in ("progress_token", "progressToken"):
                    val = getattr(raw_pmeta, attr, None)
                    if val is not None and val != "":
                        return True
            params_dict = _as_dict(params_obj)
            p_meta = _as_dict(params_dict.get("_meta"))
            for key in ("progress_token", "progressToken"):
                val = p_meta.get(key)
                if val is not None and val != "":
                    return True
    except Exception:
        return False
    return False


class _McpProgressHeartbeat:
    """Gửi heartbeat `ctx.report_progress` định kỳ trong lúc suy luận dài (chỉ bật khi host cấp progressToken)."""

    def __init__(
        self,
        ctx: Optional[Context],
        initial_message: str = "Đang suy luận trên Gemini Web...",
    ) -> None:
        self.ctx = ctx
        self._stage = str(initial_message or "Đang suy luận trên Gemini Web...")
        self._stop_event = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self._started_at: float = 0.0

    def set_stage(self, message: str) -> None:
        if message:
            self._stage = str(message)

    async def _emit(self) -> None:
        if self.ctx is None:
            return
        report_fn = getattr(self.ctx, "report_progress", None)
        if not callable(report_fn):
            return
        elapsed = round(max(0.0, time.monotonic() - self._started_at), 1)
        try:
            await report_fn(progress=elapsed, total=None, message=self._stage)
        except Exception:
            pass

    async def _loop(self) -> None:
        await self._emit()
        while not self._stop_event.is_set():
            interval = max(0.01, float(MCP_PROGRESS_HEARTBEAT_SEC))
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval)
                break
            except asyncio.TimeoutError:
                await self._emit()

    async def __aenter__(self) -> "_McpProgressHeartbeat":
        if (
            self.ctx is not None
            and callable(getattr(self.ctx, "report_progress", None))
            and _ctx_has_progress_token(self.ctx)
        ):
            self._started_at = time.monotonic()
            self._task = asyncio.create_task(self._loop())
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self._stop_event.set()
        if self._task is not None and not self._task.done():
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        self._task = None


def _make_mcp_exec_cache_key(*parts: Any) -> str:
    raw = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _prune_mcp_exec_cache(now: Optional[float] = None) -> None:
    cur_now = time.monotonic() if now is None else now
    ttl = max(0.0, float(MCP_RESULT_CACHE_TTL_SEC))
    max_entries = max(1, int(MCP_RESULT_CACHE_MAX_ENTRIES))

    done_by_entry: Dict[int, Tuple[float, Dict[str, Any]]] = {}
    for k, entry in list(_MCP_EXEC_CACHE.items()):
        status = entry.get("status")
        if status == "done":
            fin_at = float(entry.get("finished_at") or 0.0)
            if (cur_now - fin_at) > ttl:
                _MCP_EXEC_CACHE.pop(k, None)
            else:
                done_by_entry.setdefault(id(entry), (fin_at, entry))
        else:
            task = entry.get("task")
            if task is not None and task.done():
                _MCP_EXEC_CACHE.pop(k, None)

    if len(done_by_entry) > max_entries:
        sorted_entries = sorted(done_by_entry.values(), key=lambda item: item[0])
        evict_ids = {
            id(entry) for _, entry in sorted_entries[: len(sorted_entries) - max_entries]
        }
        for k, entry in list(_MCP_EXEC_CACHE.items()):
            if id(entry) in evict_ids:
                _MCP_EXEC_CACHE.pop(k, None)


def _invalidate_mcp_chat_cache(
    session_id: str,
    keep_key: str = "",
    keep_entry: Optional[Dict[str, Any]] = None,
) -> None:
    for k, entry in list(_MCP_EXEC_CACHE.items()):
        if k == keep_key or (keep_entry is not None and entry is keep_entry):
            continue
        if (
            entry.get("kind") == "chat"
            and entry.get("session_id") == session_id
            and entry.get("status") == "done"
        ):
            _MCP_EXEC_CACHE.pop(k, None)


def _purge_mcp_exec_cache_for_sessions(
    session_ids: List[str],
    bound_cids: Optional[List[str]] = None,
) -> None:
    sid_set = {s for s in session_ids if s}
    cid_set = {c for c in (bound_cids or []) if c}
    for k, entry in list(_MCP_EXEC_CACHE.items()):
        e_sid = str(entry.get("session_id") or "")
        e_cid = str(entry.get("bound_cid") or "")
        if e_sid and e_sid in sid_set:
            _MCP_EXEC_CACHE.pop(k, None)
        elif not sid_set and e_cid and e_cid in cid_set:
            _MCP_EXEC_CACHE.pop(k, None)


async def _run_with_mcp_exec_cache(
    *,
    cache_key: str,
    kind: str,
    bound_cid: str,
    session_id: str,
    hb: _McpProgressHeartbeat,
    coro_factory: Callable[[Callable[[str], None]], Awaitable[str]],
    on_done: Optional[Callable[[Dict[str, Any]], None]] = None,
    alias_keys_fn: Optional[Callable[[], List[str]]] = None,
) -> str:
    """
    Hợp nhất các lượt gọi trùng khóa nội dung đang chạy (`asyncio.shield`) và dùng lại
    kết quả vừa hoàn tất trong TTL (`MCP_RESULT_CACHE_TTL_SEC`), tuyệt đối không cache lỗi.
    """
    _prune_mcp_exec_cache()
    existing = _MCP_EXEC_CACHE.get(cache_key)
    if existing is not None:
        status = existing.get("status")
        if status == "done":
            fin_at = float(existing.get("finished_at") or 0.0)
            if (time.monotonic() - fin_at) <= float(MCP_RESULT_CACHE_TTL_SEC):
                return str(existing.get("result_text") or "")
            _MCP_EXEC_CACHE.pop(cache_key, None)
        else:
            task = existing.get("task")
            if task is not None and not task.done():
                cur_stage = str(existing.get("stage") or "")
                if cur_stage:
                    hb.set_stage(cur_stage)
                hbs = existing.setdefault("heartbeats", [])
                hbs.append(hb)
                try:
                    async with hb:
                        return await asyncio.shield(task)
                finally:
                    try:
                        hbs.remove(hb)
                    except ValueError:
                        pass
            elif task is not None and task.done():
                if not task.cancelled() and task.exception() is None and existing.get("status") == "done":
                    return str(existing.get("result_text") or "")
                _MCP_EXEC_CACHE.pop(cache_key, None)

    entry: Dict[str, Any] = {
        "kind": kind,
        "key": cache_key,
        "bound_cid": bound_cid,
        "session_id": session_id,
        "status": "running",
        "stage": hb._stage,
        "heartbeats": [hb],
        "task": None,
        "result_text": "",
        "finished_at": 0.0,
        "created_at": time.monotonic(),
    }

    def _broadcast_stage(msg: str) -> None:
        if not msg:
            return
        entry["stage"] = msg
        for active_hb in list(entry.get("heartbeats") or ()):
            try:
                active_hb.set_stage(msg)
            except Exception:
                pass

    async def _bg_runner() -> str:
        try:
            result_text = await coro_factory(_broadcast_stage)
            entry["result_text"] = result_text
            entry["finished_at"] = time.monotonic()
            entry["status"] = "done"
            if alias_keys_fn is not None:
                for ak in alias_keys_fn():
                    if ak and ak != cache_key:
                        _MCP_EXEC_CACHE[ak] = entry
            if on_done is not None:
                on_done(entry)
            _prune_mcp_exec_cache()
            return result_text
        except BaseException:
            if _MCP_EXEC_CACHE.get(cache_key) is entry:
                _MCP_EXEC_CACHE.pop(cache_key, None)
            raise

    task = asyncio.create_task(_bg_runner())

    def _consume_bg_exc(t: asyncio.Task) -> None:
        if not t.cancelled():
            try:
                t.exception()
            except BaseException:
                pass

    task.add_done_callback(_consume_bg_exc)
    entry["task"] = task
    _MCP_EXEC_CACHE[cache_key] = entry

    try:
        async with hb:
            return await asyncio.shield(task)
    finally:
        try:
            entry["heartbeats"].remove(hb)
        except ValueError:
            pass


@mcp.tool()
async def gemini_web_ask(
    prompt: str,
    model: str = "gemini-4",
    extended_thinking: bool = True,
    conversation_id: str = "",
    workspace_dir: str = "",
    include_session_context: bool = True,
    ctx: Context = None,
) -> str:
    """
    Gửi câu hỏi hoặc yêu cầu trực tiếp đến Google Gemini Web (gemini.google.com/app).
    Mặc định sử dụng model Gemini 4 High (Gemini 4 Argon kèm Extended Thinking suy luận sâu cao nhất, giữ nguyên cho `/kg4`).
    Khi tuân thủ Pill Gemini Web ở cấp quyền (`low` / `medium` / `high`), hãy truyền `model='panel'`
    cùng `conversation_id` và `workspace_dir` để dùng đúng model/thinking của Panel và đọc hiểu chỉ-đọc đúng phiên.

    Args:
        prompt: Nội dung câu hỏi, prompt hoặc tài liệu cần phân tích.
        model: Tên model Gemini Web ('gemini-4', 'auto', 'gemini-neon', 'gemini-helium', 'panel').
        extended_thinking: Bật chế độ suy nghĩ mở rộng (Gemini Extended Thinking). Mặc định luôn là True.
        conversation_id: ID phiên Antigravity hiện tại cần cấp quyền đọc hiểu chỉ-đọc.
        workspace_dir: Đường dẫn thư mục workspace hiện tại của phiên (nếu có).
        include_session_context: Có đính kèm ngữ cảnh phiên & công cụ chỉ-đọc hay không (mặc định True).

    Returns:
        Câu trả lời hoàn chỉnh từ Gemini Web kèm danh sách ảnh (nếu có).
    """
    ask_outer_t0 = time.time()
    try:
        bound_cid, err = await _resolve_model_tool_session(
            conversation_id=conversation_id,
            include_session_context=bool(include_session_context),
            ctx=ctx,
        )
        if err:
            return f"Lỗi phiên Antigravity: {err}"

        use_model, use_ext, use_prompt = _resolve_model_and_thinking(
            model, extended_thinking, prompt
        )
        norm_ws = (workspace_dir or "").strip()
        prompt_hash = hashlib.sha256((use_prompt or "").strip().encode("utf-8")).hexdigest()
        cache_key = _make_mcp_exec_cache_key(
            "ask",
            bound_cid,
            norm_ws,
            str(use_model),
            bool(use_ext),
            bool(include_session_context),
            prompt_hash,
        )
        hb = _McpProgressHeartbeat(
            ctx,
            f"Đang suy luận trên Gemini Web ({use_model})...",
        )

        async def _ask_impl(set_stage: Callable[[str], None]) -> str:
            ask_t0 = time.time()

            def _on_progress(char_count: int, has_thoughts: bool) -> None:
                if char_count > 0:
                    set_stage(f"Đang nhận phản hồi từ Gemini Web ({char_count} ký tự)...")
                elif has_thoughts:
                    set_stage(f"Đang suy luận sâu trên Gemini Web ({use_model})...")

            if not include_session_context or not bound_cid:
                res = await bridge.generate(
                    prompt=use_prompt,
                    model=use_model,
                    extended_thinking=use_ext,
                )
            else:
                set_stage(f"Đang đọc ngữ cảnh phiên #{bound_cid[:8]}...")
                ws_roots = await _resolve_workspaces_for_cid(
                    bound_cid,
                    explicit_workspace_dir=workspace_dir,
                    ctx=ctx,
                    persist_explicit=False,
                )
                reader = SafeSessionReader(bound_cid, workspace_roots=ws_roots)
                digest = await async_load_shared_digest(bound_cid)
                mem_ask = await async_load_shared_memory(bound_cid)
                digest_txt = await asyncio.to_thread(format_shared_memory_for_web, bound_cid)
                ask_rt_state = await asyncio.to_thread(host_sync.read_host_runtime_state, bound_cid)
                ask_rt_block = host_sync.format_host_runtime_block(ask_rt_state) if ask_rt_state else ""
                digest_step = digest.get("last_step_index") if isinstance(digest, dict) else None
                mem_step = ((mem_ask.get("cursors") or {}).get("web_last_step_index")) if isinstance(mem_ask, dict) else None
                eff_digest_step = max(
                    digest_step if isinstance(digest_step, int) else -1,
                    mem_step if isinstance(mem_step, int) else -1,
                )
                has_mem_entries = bool(
                    (isinstance(digest, dict) and isinstance(digest.get("entries"), list) and len(digest["entries"]) > 0)
                    or (isinstance(mem_ask, dict) and int(mem_ask.get("rev") or 0) > 0)
                )
                use_digest_delta = bool(eff_digest_step >= 0 and has_mem_entries)
                snap = build_session_snapshot(
                    bound_cid,
                    workspace_roots=ws_roots,
                    min_step_index=eff_digest_step if use_digest_delta else -1,
                    is_initial=not use_digest_delta,
                    suppress_web_echo=True,
                    shared_digest_block=digest_txt,
                    host_runtime_block=ask_rt_block,
                    include_readonly_appendix=use_digest_delta,
                )
                latest_step = (snap.get("meta") or {}).get("latest_step_index")
                ctx_txt = snap.get("context_text") or ""
                full_prompt = (
                    f"{ctx_txt}\n\nCâu hỏi / yêu cầu hiện tại của người dùng:\n{use_prompt}"
                    if ctx_txt
                    else use_prompt
                )
                set_stage(f"Đang suy luận trên Gemini Web ({use_model})...")
                ephem = await bridge.create_ephemeral_chat(model=use_model)

                async def _send_ephem(p: str) -> Dict[str, Any]:
                    send_kwargs: Dict[str, Any] = {
                        "prompt": p,
                        "extended_thinking": use_ext,
                    }
                    if _accepts_kwarg(ephem.send_message, "stream_progress_cb"):
                        send_kwargs["stream_progress_cb"] = _on_progress
                    for attempt_no in range(CHAT_NETWORK_MAX_RETRIES + 1):
                        try:
                            return await ephem.send_message(**send_kwargs)
                        except asyncio.CancelledError:
                            raise
                        except Exception as exc:
                            try:
                                is_auth = bool((classify_gemini_error(exc) or {}).get("auth_required"))
                            except Exception:
                                is_auth = False
                            if is_auth:
                                _invalidate_bridge_cookies()
                                raise
                            if attempt_no >= CHAT_NETWORK_MAX_RETRIES or not is_transient_network_error(exc):
                                raise
                            elapsed_now = round(max(0.0, time.time() - ask_t0), 1)
                            set_stage(
                                _format_live_retry_stage(
                                    exc,
                                    attempt_no + 1,
                                    CHAT_NETWORK_MAX_RETRIES,
                                    phase="gemini_web_ask",
                                    elapsed_sec=elapsed_now,
                                )
                            )
                            _invalidate_bridge_cookies()
                            ensure_fn = getattr(bridge, "ensure_healthy_client", None)
                            if callable(ensure_fn):
                                try:
                                    await ensure_fn(force_recycle=True)
                                except Exception:
                                    pass
                            await asyncio.sleep(CHAT_NETWORK_RETRY_BACKOFF_SEC * (attempt_no + 1))
                    raise RuntimeError("unreachable")

                res = await run_with_readonly_tools(_send_ephem, reader, full_prompt)
                await async_update_shared_digest(
                    bound_cid,
                    source="MCP",
                    question=use_prompt,
                    answer=res.get("text", ""),
                    inspected_items=res.get("inspected_items"),
                    last_step_index=latest_step,
                    workspace_roots=ws_roots,
                )
                ask_patch_info = analyze_reply_patch_readiness(res.get("text", ""))
                await async_record_shared_memory_turn(
                    bound_cid,
                    source="mcp",
                    question=use_prompt,
                    answer=res.get("text", ""),
                    inspected_items=res.get("inspected_items"),
                    last_step_index=latest_step,
                    workspace_roots=ws_roots,
                    model=use_model,
                    patch_readiness=str(ask_patch_info.get("readiness") or ""),
                    target_files=list(ask_patch_info.get("target_files") or []),
                    host_snapshot=ask_rt_state,
                )

            text = res.get("text", "")
            images = res.get("images", [])
            if images:
                text += "\n\n**Ảnh đính kèm từ Gemini:**\n" + "\n".join([f"- {url}" for url in images])
            return text

        return await _run_with_mcp_exec_cache(
            cache_key=cache_key,
            kind="ask",
            bound_cid=bound_cid,
            session_id="",
            hb=hb,
            coro_factory=_ask_impl,
        )
    except Exception as e:
        elapsed_outer = round(max(0.0, time.time() - ask_outer_t0), 1)
        err_txt = _format_tool_error_text(
            "Lỗi kết nối Gemini Web",
            e,
            phase="gemini_web_ask",
            elapsed_sec=elapsed_outer,
        )
        logger.error(f"Lỗi khi gọi gemini_web_ask: {err_txt}")
        return err_txt


@mcp.tool()
async def gemini_web_chat(
    message: str,
    session_id: str = "default",
    model: str = "gemini-4",
    extended_thinking: bool = True,
    conversation_id: str = "",
    workspace_dir: str = "",
    include_session_context: bool = True,
    ctx: Context = None,
) -> str:
    """
    Trò chuyện nhiều lượt liên tục (Multi-turn Conversation) với Gemini Web.
    Mặc định sử dụng model Gemini 4 High (Gemini 4 Argon kèm Extended Thinking, giữ nguyên cho `/kg4`).
    Khi tuân thủ Pill Gemini Web ở cấp quyền (`low` / `medium` / `high`), truyền `model='panel'` kèm `conversation_id`
    (và `workspace_dir` nếu có) để dùng cấu hình Panel, cô lập theo `mcp_<conversation_id>:<session_id>`
    và đồng bộ delta ngữ cảnh chỉ-đọc của đúng phiên Antigravity đó.

    Args:
        message: Tin nhắn mới gửi cho Gemini Web.
        session_id: Định danh phiên trò chuyện (ví dụ: 'debug_task_1', 'review_code'). Mặc định là 'default'.
        model: Tên model Gemini Web ('gemini-4', 'auto', 'gemini-neon', 'gemini-helium', 'panel').
        extended_thinking: Bật chế độ suy nghĩ mở rộng (Extended Thinking). Mặc định luôn là True.
        conversation_id: ID phiên Antigravity hiện tại cần cấp quyền đọc hiểu chỉ-đọc.
        workspace_dir: Đường dẫn thư mục workspace hiện tại của phiên (nếu có).
        include_session_context: Có đính kèm ngữ cảnh phiên & công cụ chỉ-đọc hay không (mặc định True).

    Returns:
        Câu trả lời của Gemini Web trong phiên hội thoại.
    """
    chat_outer_t0 = time.time()
    try:
        bound_cid, err = await _resolve_model_tool_session(
            conversation_id=conversation_id,
            include_session_context=bool(include_session_context),
            ctx=ctx,
        )
        if err:
            return f"Lỗi phiên Antigravity: {err}"

        use_model, use_ext, use_msg = _resolve_model_and_thinking(
            model, extended_thinking, message
        )
        eff_session_id = f"mcp_{bound_cid}:{session_id}" if bound_cid else f"mcp_raw:{session_id}"
        gen_before = bridge.get_session_generation(eff_session_id)
        synced_step_before = bridge.get_synced_step(eff_session_id)
        norm_ws = (workspace_dir or "").strip()
        msg_hash = hashlib.sha256((use_msg or "").strip().encode("utf-8")).hexdigest()

        def _build_chat_cache_key(step_val: Optional[int]) -> str:
            return _make_mcp_exec_cache_key(
                "chat",
                bound_cid,
                norm_ws,
                eff_session_id,
                str(use_model),
                bool(use_ext),
                bool(include_session_context),
                gen_before,
                step_val,
                msg_hash,
            )

        cache_key = _build_chat_cache_key(synced_step_before)
        hb = _McpProgressHeartbeat(
            ctx,
            f"Đang suy luận trên Gemini Web ({use_model})...",
        )

        async def _chat_impl(set_stage: Callable[[str], None]) -> str:
            chat_t0 = time.time()

            def _is_cancelled() -> bool:
                return bridge.get_session_generation(eff_session_id) != gen_before

            def _on_progress(char_count: int, has_thoughts: bool) -> None:
                if char_count > 0:
                    set_stage(f"Đang nhận phản hồi từ Gemini Web ({char_count} ký tự)...")
                elif has_thoughts:
                    set_stage(f"Đang suy luận sâu trên Gemini Web ({use_model})...")

            def _on_retry(attempt_no: int, exc: BaseException) -> None:
                elapsed_now = round(max(0.0, time.time() - chat_t0), 1)
                set_stage(
                    _format_live_retry_stage(
                        exc,
                        attempt_no,
                        CHAT_NETWORK_MAX_RETRIES,
                        phase="gemini_web_chat",
                        elapsed_sec=elapsed_now,
                    )
                )

            if not include_session_context or not bound_cid:
                res = await _call_bridge_chat(
                    message=use_msg,
                    session_id=eff_session_id,
                    model=use_model,
                    extended_thinking=use_ext,
                    expected_generation=gen_before,
                    stream_progress_cb=_on_progress,
                    on_retry=_on_retry,
                )
                if res.get("aborted_by_reset") or _is_cancelled():
                    raise _AbortedByResetError(
                        "Phiên chat đã được đặt lại trong khi đang xử lý (aborted_by_reset)."
                    )
            else:
                set_stage(f"Đang đọc ngữ cảnh phiên #{bound_cid[:8]}...")
                ws_roots = await _resolve_workspaces_for_cid(
                    bound_cid,
                    explicit_workspace_dir=workspace_dir,
                    ctx=ctx,
                    persist_explicit=False,
                )
                reader = SafeSessionReader(bound_cid, workspace_roots=ws_roots)
                prev_step = bridge.get_synced_step(eff_session_id)
                will_epoch_rollover = (
                    bridge.will_rollover_web_epoch(eff_session_id)
                    if callable(getattr(bridge, "will_rollover_web_epoch", None))
                    else False
                )
                use_compact_rollover_delta = bool(will_epoch_rollover and prev_step is not None)
                is_initial = False if use_compact_rollover_delta else ((not bridge.has_session(eff_session_id)) or (prev_step is None))
                digest_txt = (
                    await asyncio.to_thread(format_shared_memory_for_web, bound_cid)
                    if (is_initial or will_epoch_rollover)
                    else ""
                )
                chat_rt_state = await asyncio.to_thread(host_sync.read_host_runtime_state, bound_cid)
                chat_mem = await async_load_shared_memory(bound_cid)
                chat_prev_hash = str(((chat_mem or {}).get("host_snapshot") or {}).get("state_hash") or "")
                chat_rt_block = (
                    host_sync.format_host_runtime_block(chat_rt_state)
                    if (chat_rt_state and (is_initial or will_epoch_rollover or chat_rt_state.get("state_hash") != chat_prev_hash))
                    else ""
                )
                snap = build_session_snapshot(
                    bound_cid,
                    workspace_roots=ws_roots,
                    min_step_index=-1 if is_initial else prev_step,
                    is_initial=is_initial,
                    suppress_web_echo=True,
                    shared_digest_block=digest_txt,
                    host_runtime_block=chat_rt_block,
                    include_readonly_appendix=bool(will_epoch_rollover and not is_initial),
                )
                latest_step = (snap.get("meta") or {}).get("latest_step_index")
                ctx_txt = snap.get("context_text") or ""
                full_msg = (
                    f"{ctx_txt}\n\nCâu hỏi / yêu cầu hiện tại của người dùng:\n{use_msg}"
                    if ctx_txt
                    else use_msg
                )
                set_stage(f"Đang suy luận trên Gemini Web ({use_model})...")

                async def _send_mcp_chat(p: str) -> Dict[str, Any]:
                    return await _call_bridge_chat(
                        message=p,
                        session_id=eff_session_id,
                        model=use_model,
                        extended_thinking=use_ext,
                        expected_generation=gen_before,
                        stream_progress_cb=_on_progress,
                        on_retry=_on_retry,
                    )

                res = await _call_readonly_tools(
                    _send_mcp_chat,
                    reader,
                    full_msg,
                    check_cancelled=_is_cancelled,
                )
                if res.get("aborted_by_reset") or _is_cancelled():
                    raise _AbortedByResetError(
                        "Phiên chat đã được đặt lại trong khi đang xử lý (aborted_by_reset)."
                    )
                if latest_step is not None:
                    bridge.set_synced_step(eff_session_id, latest_step)
                await async_update_shared_digest(
                    bound_cid,
                    source="MCP",
                    question=use_msg,
                    answer=res.get("text", ""),
                    inspected_items=res.get("inspected_items"),
                    last_step_index=latest_step,
                    workspace_roots=ws_roots,
                )
                chat_patch_info = analyze_reply_patch_readiness(res.get("text", ""))
                await async_record_shared_memory_turn(
                    bound_cid,
                    source="mcp",
                    question=use_msg,
                    answer=res.get("text", ""),
                    inspected_items=res.get("inspected_items"),
                    last_step_index=latest_step,
                    workspace_roots=ws_roots,
                    model=use_model,
                    patch_readiness=str(chat_patch_info.get("readiness") or ""),
                    target_files=list(chat_patch_info.get("target_files") or []),
                    host_snapshot=chat_rt_state,
                )

            text = res.get("text", "")
            images = res.get("images", [])
            if images:
                text += "\n\n**Ảnh đính kèm:**\n" + "\n".join([f"- {url}" for url in images])
            return text

        return await _run_with_mcp_exec_cache(
            cache_key=cache_key,
            kind="chat",
            bound_cid=bound_cid,
            session_id=eff_session_id,
            hb=hb,
            coro_factory=_chat_impl,
            alias_keys_fn=lambda: [_build_chat_cache_key(bridge.get_synced_step(eff_session_id))],
            on_done=lambda ent: _invalidate_mcp_chat_cache(
                eff_session_id,
                keep_key=cache_key,
                keep_entry=ent,
            ),
        )
    except _AbortedByResetError as e:
        return f"Lỗi phiên chat Gemini Web: {_format_exc(e)}"
    except Exception as e:
        elapsed_outer = round(max(0.0, time.time() - chat_outer_t0), 1)
        err_txt = _format_tool_error_text(
            "Lỗi phiên chat Gemini Web",
            e,
            phase="gemini_web_chat",
            elapsed_sec=elapsed_outer,
        )
        logger.error(f"Lỗi khi gọi gemini_web_chat: {err_txt}")
        return err_txt


@mcp.tool()
async def gemini_web_sync_memory(
    conversation_id: str = "",
    mode: str = "delta",
    turn_id: str = "",
    query: str = "",
    since_rev: Optional[int] = None,
    max_turns: int = 6,
    max_chars: int = 6000,
    ctx: Context = None,
) -> str:
    """
    Kéo bộ nhớ chung theo nhu cầu (Lazy Delta Pull) từ Gemini Web Panel sang Antigravity cho ĐÚNG phiên `conversation_id`.
    Tiết kiệm tối đa token Antigravity bằng cách chỉ lấy các lượt Panel mới (`rev > agy_last_rev`) thay vì đọc lại cả phiên.

    Args:
        conversation_id: ID phiên Antigravity hiện tại (bắt buộc để cách ly tuyệt đối theo phiên).
        mode: Chế độ đọc:
            - "delta" (mặc định): kéo các lượt Panel chưa đọc kể từ `agy_last_rev` (hoặc `since_rev`), kèm `summary_state`, rồi cập nhật `agy_last_rev`.
            - "full_turn": kéo nguyên văn 1 lượt cụ thể theo `turn_id` (tối đa 16,000 ký tự).
            - "search": tìm kiếm theo từ khóa `query` trong quyết định & lịch sử Panel của duy nhất phiên này.
        turn_id: Mã lượt (ví dụ "t_0004"), bắt buộc khi `mode="full_turn"`.
        query: Từ khóa tìm kiếm, bắt buộc khi `mode="search"`.
        since_rev: (Tùy chọn) mốc `rev` thủ công khi `mode="delta"` (không ghi đè `agy_last_rev`).
        max_turns: Số lượt / kết quả tối đa trả về (1–24, mặc định 6).
        max_chars: Ngân sách ký tự tối đa (mặc định 6000, tối đa 16000).
    """
    bound_cid, bind_err = await _resolve_model_tool_session(
        conversation_id=conversation_id,
        include_session_context=True,
        ctx=ctx,
    )
    if bind_err:
        return f"Lỗi đồng bộ bộ nhớ chung (WebSync): {bind_err}"

    norm_mode = (mode or "delta").strip().lower()
    if norm_mode == "delta":
        res = await async_pull_shared_memory_delta(
            bound_cid,
            since_rev=since_rev,
            max_turns=max_turns,
            max_chars=max_chars,
        )
    elif norm_mode == "full_turn":
        res = await async_get_shared_memory_full_turn(
            bound_cid,
            turn_id=turn_id,
            max_chars=max_chars,
        )
    elif norm_mode == "search":
        res = await async_search_shared_memory(
            bound_cid,
            query=query,
            max_results=max_turns,
            max_chars=max_chars,
        )
    else:
        return (
            f"Lỗi đồng bộ bộ nhớ chung (WebSync): mode='{mode}' không hợp lệ. "
            "Chỉ hỗ trợ: 'delta', 'full_turn', 'search'."
        )

    if not res.get("ok"):
        return f"Lỗi đồng bộ bộ nhớ chung (WebSync): {res.get('error') or 'Không rõ nguyên nhân'}"
    return str(res.get("text") or "")


@mcp.tool()
async def gemini_web_deep_research(topic: str) -> str:
    """
    Kích hoạt tính năng Deep Research từ tài khoản Google Gemini Web để nghiên cứu chuyên sâu về một đề tài phức tạp.

    Args:
        topic: Chủ đề hoặc bài toán cần Gemini Web nghiên cứu đa nguồn.

    Returns:
        Báo cáo kết quả nghiên cứu chi tiết từ Google Gemini.
    """
    dr_t0 = time.time()
    try:
        res = await bridge.deep_research(topic=topic)
        return res.get("result", "")
    except Exception as e:
        elapsed_dr = round(max(0.0, time.time() - dr_t0), 1)
        err_txt = _format_tool_error_text(
            "Lỗi Deep Research",
            e,
            phase="deep_research",
            elapsed_sec=elapsed_dr,
        )
        logger.error(f"Lỗi khi chạy deep_research: {err_txt}")
        return err_txt


@mcp.tool()
async def gemini_web_account_info() -> str:
    """
    Kiểm tra trạng thái tài khoản Gemini Web: quota còn lại, thời gian reset, danh sách model khả dụng, nguồn cookie.

    Returns:
        Bản tóm tắt JSON định dạng đẹp về tình trạng tài khoản và model.
    """
    acct_t0 = time.time()
    try:
        status = await bridge.get_status()
        prefs = load_panel_prefs()
        ctx_state = await _context_state_strict(conversation_id="", sync_transcript=False)
        return json.dumps(
            _safe_status_payload_from_ctx_state(status, ctx_state=ctx_state, prefs=prefs),
            ensure_ascii=False,
            indent=2,
        )
    except Exception as e:
        elapsed_acct = round(max(0.0, time.time() - acct_t0), 1)
        return _format_tool_error_text(
            "Lỗi kiểm tra thông tin tài khoản",
            e,
            phase="account_info",
            elapsed_sec=elapsed_acct,
        )


@mcp.tool()
async def gemini_web_reset_session(
    session_id: str = "default",
    conversation_id: str = "",
) -> str:
    """
    Xóa lịch sử một phiên chat với Gemini Web để bắt đầu lại ngữ cảnh mới.

    Args:
        session_id: Tên phiên chat cần xóa.
        conversation_id: ID phiên Antigravity gắn kèm (UUID hoặc prefix duy nhất) để xóa đúng scope `mcp_<cid>:<session_id>`.
    """
    cid_arg = (conversation_id or "").strip()
    if cid_arg:
        if cid_arg.lower() in ("auto", "unpinned", "none", "off"):
            return (
                "Lỗi phiên Antigravity: Cần truyền conversation_id cụ thể "
                "(UUID hoặc prefix duy nhất), không dùng 'auto'/'unpinned'."
            )
        res_conv = resolve_conversation_id_strict(cid_arg)
        if res_conv["status"] != "pinned" or not res_conv["conversation_id"]:
            err_msg = (
                res_conv.get("error")
                or f"Không tìm thấy hoặc mơ hồ conversation_id '{cid_arg}'."
            )
            return f"Lỗi phiên Antigravity: {err_msg}"

        full_cid = res_conv["conversation_id"]
        scoped_id = f"mcp_{full_cid}:{session_id}"
        alt_id = f"mcp_{cid_arg}:{session_id}" if cid_arg != full_cid else ""
        _purge_mcp_exec_cache_for_sessions(
            [scoped_id, alt_id],
            bound_cids=[full_cid, cid_arg],
        )
        success = await bridge.reset_session(session_id=scoped_id)
        if alt_id and await bridge.reset_session(session_id=alt_id):
            success = True
        label = scoped_id
    else:
        _purge_mcp_exec_cache_for_sessions([f"mcp_raw:{session_id}", session_id])
        s_raw = await bridge.reset_session(session_id=f"mcp_raw:{session_id}")
        s_leg = await bridge.reset_session(session_id=session_id)
        success = s_raw or s_leg
        label = session_id

    if success:
        return f"Đã xóa thành công phiên chat '{label}'."
    return f"Không tìm thấy phiên chat '{label}' hoặc phiên đã trống."


def main():
    """Hàm khởi chạy MCP Server qua stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
