"""
Module lõi quản lý kết nối và phiên làm việc với Google Gemini Web (gemini.google.com/app).
"""

import asyncio
import contextvars
import copy
from datetime import datetime
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from typing import AsyncGenerator, Callable, Dict, List, Optional, Any, Tuple
import uuid
import weakref
from curl_cffi.requests import Cookies
from gemini_webapi import GeminiClient
try:
    from gemini_webapi.exceptions import (
        APIError,
        AuthError,
        GeminiError,
        ModelInvalidError,
        TemporarilyBlockedError,
        TimeoutError as GeminiTimeoutError,
        UsageLimitExceededError,
    )
except Exception:
    class AuthError(Exception):
        pass

    class APIError(Exception):
        pass

    class GeminiError(Exception):
        pass

    class GeminiTimeoutError(GeminiError):
        pass

    class UsageLimitExceededError(GeminiError):
        pass

    class ModelInvalidError(GeminiError):
        pass

    class TemporarilyBlockedError(GeminiError):
        pass


class _UpstreamRefusalError(APIError):
    """Raised internally when a specific model returns a canned refusal instead of answering."""
    pass
from gemini2anti.config import (
    extract_psid_credentials_from_cookie_list,
    filter_google_auth_cookies,
    get_browser_cookie_list,
    get_gemini_credentials,
    get_default_model,
    get_default_extended_thinking,
    get_proxy,
)
from gemini2anti.delegation_policy import (
    DEFAULT_PILL_PERMISSION,
    VALID_PILL_PERMISSIONS,
    normalize_pill_permission,
    sanitize_command_overrides,
)

_PANEL_STATE_FILE = Path(__file__).resolve().parent.parent / "panel_state.json"
_PANEL_CHATS_FILE = Path(__file__).resolve().parent.parent / "panel_chats.json"
_PANEL_WORKSPACES_FILE = Path(__file__).resolve().parent.parent / "panel_workspaces.json"

_FILE_THREAD_LOCK = threading.RLock()
_PERSIST_LOCKS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()


def get_persist_lock() -> asyncio.Lock:
    """Trả về asyncio.Lock gắn với event loop hiện tại cho các thao tác I/O file cấu hình/lịch sử."""
    loop = asyncio.get_running_loop()
    lock = _PERSIST_LOCKS.get(loop)
    if lock is None:
        lock = asyncio.Lock()
        _PERSIST_LOCKS[loop] = lock
    return lock


class _ReentrantAsyncLock:
    """Khóa async cho phép cùng một asyncio.Task tái nhập (ngăn deadlock khi gemini_webapi retry init())."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._owner: Optional[asyncio.Task] = None
        self._depth: int = 0

    def locked(self) -> bool:
        return self._depth > 0 or self._lock.locked()

    async def acquire(self) -> bool:
        cur = asyncio.current_task()
        if cur is not None and self._owner is cur:
            self._depth += 1
            return True
        await self._lock.acquire()
        self._owner = cur
        self._depth = 1
        return True

    def release(self) -> None:
        if self._depth <= 0:
            raise RuntimeError("Lock is not acquired.")
        self._depth -= 1
        if self._depth == 0:
            self._owner = None
            self._lock.release()

    async def __aenter__(self) -> "_ReentrantAsyncLock":
        await self.acquire()
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()

def _env_float(name: str, default: float, min_val: float = 1.0) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(min_val, float(raw))
    except ValueError:
        return default


VALID_MODELS = ("auto", "gemini-neon", "gemini-helium")
VALID_THINKING_LEVELS = ("low", "medium", "high")

GEMINI_WEB_LOGIN_URL: str = "https://gemini.google.com/app"

MODEL_SPECIFIC_TIMEOUT_SEC: float = 25.0
HELIUM_TTFT_TIMEOUT_SEC: Optional[float] = None
HELIUM_TIMEOUT_SEC: Optional[float] = HELIUM_TTFT_TIMEOUT_SEC
AUTO_TTFT_TIMEOUT_SEC: Optional[float] = None
STREAM_CHUNK_IDLE_TIMEOUT_SEC: Optional[float] = None
TOTAL_TURN_TIMEOUT_SEC: Optional[float] = None
HARD_SAFETY_TURN_TIMEOUT_SEC: float = 1800.0
AUTO_TURN_TIMEOUT_SEC: float = 1800.0
CLIENT_GENERATION_TIMEOUT_SEC: float = 1800.0
WEB_STREAM_WATCHDOG_SEC: float = _env_float("GEMINI_WEB_STREAM_WATCHDOG_SEC", 300.0, min_val=30.0)
WEB_STREAM_FAST_WATCHDOG_SEC: float = _env_float("GEMINI_WEB_STREAM_FAST_WATCHDOG_SEC", 120.0, min_val=15.0)
CLIENT_MAX_AGE_SEC: float = 1500.0
CLIENT_IDLE_RECYCLE_SEC: float = 300.0
CLIENT_COOKIE_REFRESH_AGE_SEC: float = 900.0
CLIENT_PING_TIMEOUT_SEC: float = 5.0
MIDSTREAM_SALVAGE_POLL_ATTEMPTS: int = 3
MIDSTREAM_SALVAGE_POLL_DELAY_SEC: float = 1.5


MODEL_DEGRADED_COOLDOWN_SEC: float = 180.0
CLIENT_INIT_TIMEOUT_SEC: float = _env_float("GEMINI_WEB_INIT_TIMEOUT_SEC", 35.0, min_val=10.0)
CLIENT_INIT_RPC_TIMEOUT_SEC: float = _env_float("GEMINI_WEB_INIT_RPC_TIMEOUT_SEC", 15.0, min_val=5.0)
STATUS_LOCK_WAIT_TIMEOUT_SEC: float = _env_float("GEMINI_WEB_STATUS_WAIT_SEC", 8.0, min_val=1.0)
REMOTE_CHAT_READ_TIMEOUT_SEC: float = _env_float("GEMINI_WEB_READ_CHAT_TIMEOUT_SEC", 25.0, min_val=5.0)
STATUS_CACHE_TTL_SEC: float = 45.0
COOKIE_MEM_CACHE_TTL_SEC: float = 60.0

_SKIP_UPSTREAM_SYNC_BROWSER_SCAN: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "_SKIP_UPSTREAM_SYNC_BROWSER_SCAN", default=False
)


def _install_upstream_cookie_scan_guard() -> bool:
    """
    Chặn quét SQLite trình duyệt đồng bộ lặp lại bên trong `gemini_webapi.utils.get_access_token`
    khi `gemini2anti` đã đọc cookie ở background thread (`to_thread`). Không sửa file trong `.venv`.
    """
    try:
        _gat = importlib.import_module("gemini_webapi.utils.get_access_token")

        orig = getattr(_gat, "load_browser_cookies", None)
        if not callable(orig):
            return False
        if getattr(orig, "_gemini2anti_guarded", False):
            return True

        def _guarded_load_browser_cookies(*args: Any, **kwargs: Any) -> Any:
            if _SKIP_UPSTREAM_SYNC_BROWSER_SCAN.get():
                return {}
            return orig(*args, **kwargs)

        _guarded_load_browser_cookies._gemini2anti_guarded = True  # type: ignore[attr-defined]
        _guarded_load_browser_cookies._orig_loader = orig  # type: ignore[attr-defined]
        _gat.load_browser_cookies = _guarded_load_browser_cookies
        return True
    except Exception:
        return False


_FAST_INIT_RPC_METHODS = (
    "_init_rpc",
    "_fetch_user_status",
    "_fetch_preferences",
    "_sync_activity",
    "_fetch_recent_chats",
    "_fetch_usage_info",
    "_fetch_quota",
    "_fetch_extra_quota",
    "_fetch_abuse_status",
)


def _attach_fast_init_rpc(
    cand_client: Any,
    phase_box: Dict[str, str],
    rpc_timeout_sec: float,
) -> None:
    """Song song hóa các RPC hậu-init không phụ thuộc nhau và giới hạn timeout riêng."""
    if not all(callable(getattr(cand_client, m, None)) for m in _FAST_INIT_RPC_METHODS):
        return

    async def _fast_init_rpc() -> None:
        phase_box["phase"] = "init_rpc"
        await cand_client._fetch_user_status()
        acc_name = getattr(getattr(cand_client, "account_status", None), "name", "")
        if acc_name == "UNAUTHENTICATED":
            return

        async def _quota_chain() -> None:
            await cand_client._fetch_usage_info()
            await cand_client._fetch_quota()
            await cand_client._fetch_extra_quota()

        secondary_tasks = [
            asyncio.create_task(_quota_chain()),
            asyncio.create_task(cand_client._fetch_preferences()),
            asyncio.create_task(cand_client._sync_activity()),
            asyncio.create_task(cand_client._fetch_recent_chats()),
            asyncio.create_task(cand_client._fetch_abuse_status()),
        ]
        done, pending = await asyncio.wait(
            secondary_tasks, timeout=max(1.0, float(rpc_timeout_sec))
        )
        if pending:
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            cand_client._degraded_rpc = True
        for t in done:
            if not t.cancelled() and t.exception() is not None:
                cand_client._degraded_rpc = True

    cand_client._init_rpc = _fast_init_rpc

_AUTO_MODEL_ALIASES = frozenset({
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
})


def _is_specific_model(model_name: Optional[str]) -> bool:
    return (model_name or "").strip().lower() not in _AUTO_MODEL_ALIASES


def _model_ttft_timeout(model_name: Optional[str]) -> Optional[float]:
    low = (model_name or "").strip().lower()
    if "neon" in low:
        return MODEL_SPECIFIC_TIMEOUT_SEC
    if "helium" in low:
        return HELIUM_TTFT_TIMEOUT_SEC
    return AUTO_TTFT_TIMEOUT_SEC


def _model_turn_timeout(model_name: Optional[str]) -> Optional[float]:
    return _model_ttft_timeout(model_name)


def _has_valid_output(chunk: Any) -> bool:
    if chunk is None:
        return False
    return bool(
        (getattr(chunk, "text", None) or "").strip()
        or (getattr(chunk, "thoughts", None) or "").strip()
        or getattr(chunk, "images", None)
        or getattr(chunk, "videos", None)
        or getattr(chunk, "media", None)
    )


def _is_model_inconsistent_error(exc: Exception) -> bool:
    if isinstance(exc, ModelInvalidError):
        return True
    if isinstance(exc, APIError) and "inconsistent" in str(exc).lower():
        return True
    return "model_inconsistent" in str(exc).lower() or "inconsistent with the conversation history" in str(exc).lower()


_ELICITATIONS_BLOCK_RE = re.compile(
    r"<ElicitationsGroup\b[^>]*>[\s\S]*?</ElicitationsGroup>",
    re.IGNORECASE,
)
_ELICITATIONS_OPEN_TAIL_RE = re.compile(
    r"<ElicitationsGroup\b[\s\S]*$",
    re.IGNORECASE,
)
_UPSTREAM_REFUSAL_PATTERNS = (
    # Vietnamese canned refusals
    re.compile(r"(?:tôi\s+)?không được lập trình để\s+(?:làm|thực hiện|giúp|trợ giúp|trả lời)", re.IGNORECASE),
    re.compile(r"nằm ngoài khả năng\s+(?:tôi|mà tôi)\s+được lập trình", re.IGNORECASE),
    re.compile(
        r"(?:tôi\s+)?(?:không thể|chưa thể)\s+(?:giúp|trợ giúp)(?:\s+bạn)?\s+(?:về\s+)?(?:điều|việc)\s+đó.{0,80}(?:mô hình ngôn ngữ|trí tuệ nhân tạo|\bai\b)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:tôi là|tôi chỉ là|là)\s+một\s+(?:mô hình ngôn ngữ|công nghệ trí tuệ nhân tạo|trí tuệ nhân tạo).{0,80}(?:không được thiết kế|nằm ngoài mục đích|không có khả năng|không thể giúp|không thể trợ giúp|không thể hiểu)",
        re.IGNORECASE,
    ),
    re.compile(r"yêu cầu của bạn nằm ngoài khả năng.{0,80}(?:chỉ có thể tạo văn bản|mô hình ngôn ngữ|trí tuệ nhân tạo)", re.IGNORECASE),
    re.compile(r"nằm ngoài mục đích.{0,60}được tạo ra", re.IGNORECASE),
    # English canned refusals
    re.compile(r"i(?:'m| am) not programmed to (?:do|assist with|help with) that", re.IGNORECASE),
    re.compile(r"(?:that|your request) is (?:beyond|outside) (?:my programming|what i(?:'m| am) programmed)", re.IGNORECASE),
    re.compile(
        r"(?:as|i(?:'m| am)(?: just)?) a (?:large )?language model.{0,80}(?:not able|cannot|can't|not designed|unable to (?:help|assist)|outside)",
        re.IGNORECASE,
    ),
    re.compile(
        r"i(?:'m| am) a text-based ai.{0,80}(?:cannot|can't|unable to) (?:help|assist)",
        re.IGNORECASE,
    ),
)


def _clean_model_response_text(text: Any) -> str:
    """Loại bỏ thẻ XML nội bộ `<ElicitationsGroup ...>...</ElicitationsGroup>` (kể cả khi stream dở)."""
    raw = str(text or "")
    if not raw:
        return ""
    cleaned = _ELICITATIONS_BLOCK_RE.sub("", raw)
    cleaned = _ELICITATIONS_OPEN_TAIL_RE.sub("", cleaned)
    return cleaned.strip()


try:
    from curl_cffi.requests.exceptions import RequestException as _CurlRequestException
except Exception:  # pragma: no cover
    _CurlRequestException = None  # type: ignore[assignment]

_TRANSIENT_API_ERROR_RE = re.compile(
    r"status:\s*(?:5\d\d|429|408)|temporar|connection|reset by peer|disconnect|incomplete|"
    r"eof|broken pipe|network|unreachable|stream (?:ended|closed)|"
    r"silently aborted|stream suspended|recovery timed out|failed to parse response body",
    re.IGNORECASE,
)

_STREAM_OR_RECOVERY_GEMINI_RE = re.compile(
    r"connection to gemini was lost|recovery timed out|stream suspended|"
    r"silently aborted|timed out while waiting|failed to parse response body",
    re.IGNORECASE,
)


_AUTH_API_ERROR_RE = re.compile(
    r"\b(?:401|403)\b|unauthenticated|unauthorized|permission denied",
    re.IGNORECASE,
)

_COOKIE_SECRET_SCRUB_RE = re.compile(
    r'(["\']?__Secure-1PSID(?:TS|CC)?["\']?\s*[=:]\s*)(?:"[^"]*"|\'[^\']*\'|[^\s;,\}\]\'\"]+)',
    re.IGNORECASE,
)


def _scrub_cookie_secrets(text: str) -> str:
    def _repl(m: re.Match[str]) -> str:
        prefix = m.group(1)
        val = m.group(0)[len(prefix):]
        if val.startswith('"') and val.endswith('"'):
            return f'{prefix}"[REDACTED]"'
        if val.startswith("'") and val.endswith("'"):
            return f"{prefix}'[REDACTED]'"
        return f"{prefix}[REDACTED]"

    return _COOKIE_SECRET_SCRUB_RE.sub(_repl, text)


def _is_auth_failure_exception(exc: BaseException) -> bool:
    """Nhận diện lỗi hết hạn phiên / từ chối xác thực (401/403/UNAUTHENTICATED/thiếu cookie)."""
    if isinstance(exc, AuthError):
        return True
    if isinstance(
        exc,
        (
            GeminiTimeoutError,
            TimeoutError,
            TemporarilyBlockedError,
            UsageLimitExceededError,
            ModelInvalidError,
            _UpstreamRefusalError,
        ),
    ):
        return False
    msg_str = str(exc or "")
    msg_low = msg_str.lower()
    if isinstance(exc, ValueError):
        return "cookie đăng nhập gemini" in msg_low
    if isinstance(exc, RuntimeError):
        return any(tok in msg_low for tok in ("hết hạn hoặc chưa xác thực", "unauthenticated"))
    if isinstance(exc, GeminiError):
        return any(
            tok in msg_low
            for tok in (
                "unauthenticated",
                "permission denied",
                "expired",
                "hết hạn",
                "chưa đăng nhập",
                "cookie đăng nhập",
            )
        )
    if isinstance(exc, APIError):
        return bool(_AUTH_API_ERROR_RE.search(msg_str))
    return False


def classify_gemini_error(
    exc: BaseException,
    *,
    phase: str = "",
    elapsed_sec: Optional[float] = None,
) -> Dict[str, Any]:
    """Phân loại lỗi Gemini Web thành mã, lý do, hướng xử lý và cờ auth_required/retryable."""
    raw_msg = _scrub_cookie_secrets(str(exc or ""))
    msg_low = raw_msg.lower()

    if _is_auth_failure_exception(exc):
        if isinstance(exc, ValueError):
            reason = (
                "Không tìm thấy Cookie đăng nhập Google Gemini Web hợp lệ trên trình duyệt "
                "(Edge/Chrome/Firefox) hoặc cấu hình .env."
            )
        else:
            reason = (
                "Cookie hoặc phiên đăng nhập Google Gemini Web trên trình duyệt đã hết hạn "
                "hoặc bị từ chối xác thực (401/403/UNAUTHENTICATED)."
            )
        return {
            "code": "auth_required",
            "title": "Phiên đăng nhập Gemini Web đã hết hạn hoặc chưa xác thực",
            "reason": reason,
            "action_hint": (
                f"Mở {GEMINI_WEB_LOGIN_URL} trên trình duyệt (Edge/Chrome/Firefox), "
                "đăng nhập lại tài khoản Google rồi bấm 'Đã đăng nhập · Kết nối lại' hoặc 'Làm mới'."
            ),
            "auth_required": True,
            "retryable": False,
            "login_url": GEMINI_WEB_LOGIN_URL,
        }

    if isinstance(exc, TemporarilyBlockedError) or (
        isinstance(exc, APIError) and bool(re.search(r"\b429\b", raw_msg))
    ):
        return {
            "code": "rate_limited",
            "title": "Gemini Web đang giới hạn tần suất tạm thời (429)",
            "reason": "Tài khoản hoặc IP vừa gửi nhiều yêu cầu liên tiếp nên Gemini Web tạm thời giới hạn.",
            "action_hint": "Chờ khoảng 30–60 giây rồi thử lại hoặc giảm tần suất gửi yêu cầu liên tiếp.",
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    if isinstance(exc, UsageLimitExceededError) or (
        isinstance(exc, APIError) and "usage limit" in msg_low
    ):
        return {
            "code": "usage_limit",
            "title": "Đã chạm hạn mức sử dụng Gemini Web",
            "reason": "Tài khoản Google Gemini Web đã hết hạn mức cho model hoặc gói hiện tại.",
            "action_hint": "Chuyển sang model Tự động (Auto) hoặc đợi tới thời điểm đặt lại hạn mức.",
            "auth_required": False,
            "retryable": False,
            "login_url": "",
        }

    if isinstance(exc, Exception) and _is_model_inconsistent_error(exc):
        return {
            "code": "model_inconsistent",
            "title": "Model không khớp với lịch sử hội thoại",
            "reason": "Phiên hội thoại trước đó đang gắn với họ model khác nên máy chủ từ chối trên metadata cũ.",
            "action_hint": "Mở đoạn chat mới hoặc chuyển lại đúng model đang dùng cho cuộc trò chuyện này.",
            "auth_required": False,
            "retryable": False,
            "login_url": "",
        }

    if isinstance(exc, GeminiTimeoutError) and "khởi tạo phiên" in msg_low:
        return {
            "code": "init_timeout",
            "title": "Khởi tạo kết nối Gemini Web quá thời gian chờ",
            "reason": f"Không thể hoàn tất khởi tạo phiên Gemini Web trong {int(round(CLIENT_INIT_TIMEOUT_SEC))}s.",
            "action_hint": (
                f"Kiểm tra kết nối mạng/VPN/proxy, mở {GEMINI_WEB_LOGIN_URL} kiểm tra tài khoản rồi bấm Làm mới."
            ),
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    is_watchdog = isinstance(exc, (GeminiError, APIError, GeminiTimeoutError, TimeoutError)) and (
        any(tok in msg_low for tok in ("watchdog", "recovery timed out", "silently aborted", "stream suspended"))
        or (
            elapsed_sec is not None
            and elapsed_sec >= 285.0
            and (
                isinstance(exc, (GeminiTimeoutError, TimeoutError))
                or any(
                    tok in msg_low
                    for tok in ("timed out", "timeout", "connection to gemini was lost", "recovery", "aborted")
                )
            )
        )
    )
    if is_watchdog:
        if elapsed_sec is not None and elapsed_sec >= 285.0:
            duration_str = f"~{int(round(elapsed_sec))}s (ngưỡng watchdog {int(round(WEB_STREAM_WATCHDOG_SEC))}s)"
        else:
            duration_str = "ngưỡng watchdog luồng stream (300s chế độ Extended Thinking / 120s chế độ nhanh)"
        return {
            "code": "stream_watchdog_timeout",
            "title": "Ngắt luồng suy luận do vượt ngưỡng chờ watchdog",
            "reason": (
                f"Gemini Web không gửi thêm dữ liệu phản hồi mới trong {duration_str} "
                "(ví dụ khi suy luận Extended Thinking im lặng kéo dài) và chưa khôi phục được lượt hoàn chỉnh."
            ),
            "action_hint": (
                "Chuyển sang model Tự động (Auto), mở đoạn chat mới cho gọn ngữ cảnh, chia nhỏ yêu cầu, "
                "hoặc tăng biến môi trường GEMINI_WEB_STREAM_WATCHDOG_SEC nếu cần suy luận lâu hơn."
            ),
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    if "ttft" in msg_low:
        return {
            "code": "ttft_timeout",
            "title": "Quá thời gian chờ phản hồi đầu tiên (TTFT)",
            "reason": "Model được chọn không trả về dữ liệu đầu tiên trong ngưỡng thời gian chờ.",
            "action_hint": "Chuyển sang model Tự động (Auto) hoặc thử gửi lại yêu cầu.",
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    if "stream ended without valid output" in msg_low:
        return {
            "code": "empty_stream",
            "title": "Luồng phản hồi kết thúc trống",
            "reason": "Gemini Web đóng luồng trước khi trả về nội dung văn bản hoặc suy luận hợp lệ.",
            "action_hint": "Thử gửi lại hoặc mở đoạn chat mới; nếu lặp lại nhiều lần, kiểm tra lại phiên đăng nhập Gemini Web.",
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    if "total turn timed out" in msg_low or "turn timed out" in msg_low:
        return {
            "code": "turn_timeout",
            "title": "Lượt xử lý vượt quá tổng thời gian tối đa",
            "reason": "Tổng thời gian xử lý của lượt hiện tại đã vượt giới hạn an toàn.",
            "action_hint": "Chia nhỏ yêu cầu thành nhiều bước ngắn hơn hoặc mở đoạn chat mới.",
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    if isinstance(exc, (TimeoutError, GeminiTimeoutError)) or "timed out" in msg_low or "timeout" in msg_low:
        return {
            "code": "stream_timeout",
            "title": "Hết thời gian chờ phản hồi từ Gemini Web",
            "reason": "Kết nối hoặc luồng xử lý tới Gemini Web bị quá hạn trước khi hoàn tất phản hồi.",
            "action_hint": "Thử gửi lại yêu cầu, kiểm tra kết nối mạng/VPN hoặc mở đoạn chat mới.",
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    if (
        isinstance(exc, (ConnectionError, BrokenPipeError, OSError))
        or (_CurlRequestException is not None and isinstance(exc, _CurlRequestException))
        or (
            isinstance(exc, APIError)
            and bool(
                re.search(
                    r"connection|reset|eof|broken pipe|network|unreachable|incomplete|disconnect|stream (?:ended|closed)",
                    msg_low,
                )
            )
        )
        or (
            isinstance(exc, GeminiError)
            and any(
                tok in msg_low
                for tok in ("connection to gemini was lost", "failed to parse response body", "connection", "disconnect")
            )
        )
    ):
        return {
            "code": "network_reset",
            "title": "Kết nối mạng tới Gemini Web bị gián đoạn",
            "reason": "Kết nối HTTP/2 bị đóng đột ngột hoặc đặt lại giữa chừng khi đang trao đổi với máy chủ Google.",
            "action_hint": "Kiểm tra kết nối mạng/VPN/proxy rồi bấm Thử lại hoặc Kết nối lại.",
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    if isinstance(exc, APIError) and bool(re.search(r"status:\s*5\d\d", msg_low)):
        return {
            "code": "server_5xx",
            "title": "Máy chủ Gemini Web gặp lỗi tạm thời (5xx)",
            "reason": "Máy chủ Google trả về mã lỗi 5xx khi xử lý yêu cầu.",
            "action_hint": "Chờ vài giây rồi bấm Thử lại.",
            "auth_required": False,
            "retryable": True,
            "login_url": "",
        }

    err_name = type(exc).__name__
    concise_msg = " ".join(raw_msg.split())[:240]
    return {
        "code": "unknown",
        "title": f"Lỗi Gemini Web ({err_name})",
        "reason": f"{err_name}: {concise_msg}" if concise_msg else err_name,
        "action_hint": (
            f"Thử bấm Làm mới / Kết nối lại; nếu lỗi vẫn lặp lại, kiểm tra phiên đăng nhập trên {GEMINI_WEB_LOGIN_URL}."
        ),
        "auth_required": False,
        "retryable": False,
        "login_url": "",
    }


def _is_stream_or_recovery_gemini_error(exc: BaseException) -> bool:
    """Phân loại lỗi đứt stream / recovery timeout từ `gemini_webapi.exceptions` (không gồm builtins.TimeoutError)."""
    if isinstance(exc, TimeoutError):
        return False
    if _is_auth_failure_exception(exc):
        return False
    if isinstance(
        exc,
        (
            ModelInvalidError,
            UsageLimitExceededError,
            AuthError,
            TemporarilyBlockedError,
            _UpstreamRefusalError,
        ),
    ):
        return False
    if isinstance(exc, GeminiTimeoutError):
        return True
    if isinstance(exc, GeminiError):
        return bool(_STREAM_OR_RECOVERY_GEMINI_RE.search(str(exc)))
    return False


def is_transient_network_error(exc: BaseException) -> bool:
    """Lỗi mạng/kết nối tạm thời (đứt stream, reset, 5xx, GeminiTimeoutError...) — an toàn để tự thử lại vì phiên chỉ commit khi thành công."""
    if _is_auth_failure_exception(exc):
        return False
    if isinstance(
        exc,
        (
            asyncio.CancelledError,
            _UpstreamRefusalError,
            ModelInvalidError,
            UsageLimitExceededError,
            AuthError,
            TemporarilyBlockedError,
        ),
    ):
        return False
    if isinstance(exc, TimeoutError):
        return False
    if isinstance(exc, (ConnectionError, BrokenPipeError)):
        return True
    if _CurlRequestException is not None and isinstance(exc, _CurlRequestException):
        return True
    if _is_stream_or_recovery_gemini_error(exc):
        return True
    if isinstance(exc, APIError):
        msg = str(exc).lower()
        if "inconsistent" in msg or "usage limit" in msg or "permission denied" in msg:
            return False
        return bool(_TRANSIENT_API_ERROR_RE.search(msg))
    if isinstance(exc, OSError):
        return True
    return False


_TURN_EXCEPTION_TYPES = (
    (
        TimeoutError,
        GeminiTimeoutError,
        GeminiError,
        ModelInvalidError,
        APIError,
        ConnectionError,
        OSError,
    )
    + ((_CurlRequestException,) if _CurlRequestException is not None else ())
)


def _apply_turn_watchdog(client_obj: Any, extended_thinking: bool) -> None:
    """Cấu hình watchdog_timeout theo lượt (300s cho Extended Thinking, 120s cho Fast)."""
    if client_obj is None:
        return
    target = WEB_STREAM_WATCHDOG_SEC if extended_thinking else WEB_STREAM_FAST_WATCHDOG_SEC
    if hasattr(client_obj, "watchdog_timeout") or isinstance(getattr(client_obj, "__dict__", None), dict):
        try:
            client_obj.watchdog_timeout = target
        except Exception:
            pass


def _is_upstream_canned_refusal(response: Any) -> bool:
    """Nhận diện phản hồi từ chối rập khuôn ngắn của upstream Gemini Web (không bắt nhầm câu trả lời thật)."""
    if response is None:
        return False
    clean = _clean_model_response_text(getattr(response, "text", None) or "")
    if not clean or len(clean) > 280:
        return False
    if "```" in clean or "[[SESSION_TOOL:" in clean:
        return False
    if getattr(response, "images", None) or getattr(response, "citations", None):
        return False
    normalized = " ".join(clean.split())
    return any(pat.search(normalized) for pat in _UPSTREAM_REFUSAL_PATTERNS)

DEFAULT_PANEL_PREFS: Dict[str, Any] = {
    "selected_model": "auto",
    "thinking_level": "high",
    "attach_pill": False,
    "pill_permission": DEFAULT_PILL_PERMISSION,
    "command_overrides": {},
    "sync_transcript": True,
    "auto_compact_guard": True,
    "compact_threshold_pct": 75,
    "patch_first_mode": False,
    "warn_heavy_host_burn": True,
    "mirror_mode": True,
}


def _atomic_write_json(path: Path, data: Any) -> None:
    """Ghi JSON nguyên tử (NamedTemporaryFile + os.replace) dưới khóa thread."""
    with _FILE_THREAD_LOCK:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(path.parent),
                prefix=f".{path.stem}_",
                suffix=".tmp",
                delete=False,
            ) as tf:
                tmp_path = tf.name
                json.dump(data, tf, ensure_ascii=False, indent=2)
                tf.flush()
                os.fsync(tf.fileno())
            os.replace(tmp_path, str(path))
            tmp_path = None
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass


def _read_json_dict(path: Path) -> Dict[str, Any]:
    with _FILE_THREAD_LOCK:
        if not path.exists():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}


def load_panel_prefs() -> Dict[str, Any]:
    """Đọc tùy chọn model/thinking/pill/transcript toàn cục đã lưu (bỏ qua target_conversation cũ)."""
    prefs = copy.deepcopy(DEFAULT_PANEL_PREFS)
    data = _read_json_dict(_PANEL_STATE_FILE)
    if data:
        if data.get("selected_model") in VALID_MODELS:
            prefs["selected_model"] = data["selected_model"]
        if data.get("thinking_level") in VALID_THINKING_LEVELS:
            prefs["thinking_level"] = data["thinking_level"]
        if isinstance(data.get("attach_pill"), bool):
            prefs["attach_pill"] = data["attach_pill"]
        raw_perm = data.get("pill_permission")
        if isinstance(raw_perm, str) and raw_perm.strip().lower() in VALID_PILL_PERMISSIONS:
            prefs["pill_permission"] = normalize_pill_permission(raw_perm)
        if isinstance(data.get("command_overrides"), dict):
            prefs["command_overrides"] = sanitize_command_overrides(data.get("command_overrides"))
        if isinstance(data.get("sync_transcript"), bool):
            prefs["sync_transcript"] = data["sync_transcript"]
        if isinstance(data.get("auto_compact_guard"), bool):
            prefs["auto_compact_guard"] = data["auto_compact_guard"]
        if isinstance(data.get("patch_first_mode"), bool):
            prefs["patch_first_mode"] = data["patch_first_mode"]
        if isinstance(data.get("warn_heavy_host_burn"), bool):
            prefs["warn_heavy_host_burn"] = data["warn_heavy_host_burn"]
        if isinstance(data.get("mirror_mode"), bool):
            prefs["mirror_mode"] = data["mirror_mode"]
        raw_thr = data.get("compact_threshold_pct")
        if isinstance(raw_thr, int) and not isinstance(raw_thr, bool) and 40 <= raw_thr <= 95:
            prefs["compact_threshold_pct"] = raw_thr
    return prefs


def save_panel_prefs(updates: Dict[str, Any]) -> Dict[str, Any]:
    """Lưu tùy chọn model/thinking/pill/transcript toàn cục cho bảng UI Gemini Web."""
    with _FILE_THREAD_LOCK:
        prefs = load_panel_prefs()
        if updates.get("selected_model") in VALID_MODELS:
            prefs["selected_model"] = updates["selected_model"]
        if updates.get("thinking_level") in VALID_THINKING_LEVELS:
            prefs["thinking_level"] = updates["thinking_level"]
        if isinstance(updates.get("attach_pill"), bool):
            prefs["attach_pill"] = updates["attach_pill"]
        raw_perm = updates.get("pill_permission")
        if isinstance(raw_perm, str) and raw_perm.strip().lower() in VALID_PILL_PERMISSIONS:
            prefs["pill_permission"] = normalize_pill_permission(raw_perm)
        if "command_overrides" in updates and isinstance(updates["command_overrides"], dict):
            prefs["command_overrides"] = sanitize_command_overrides(updates["command_overrides"])
        if isinstance(updates.get("sync_transcript"), bool):
            prefs["sync_transcript"] = updates["sync_transcript"]
        if isinstance(updates.get("auto_compact_guard"), bool):
            prefs["auto_compact_guard"] = updates["auto_compact_guard"]
        if isinstance(updates.get("patch_first_mode"), bool):
            prefs["patch_first_mode"] = updates["patch_first_mode"]
        if isinstance(updates.get("warn_heavy_host_burn"), bool):
            prefs["warn_heavy_host_burn"] = updates["warn_heavy_host_burn"]
        if isinstance(updates.get("mirror_mode"), bool):
            prefs["mirror_mode"] = updates["mirror_mode"]
        raw_thr = updates.get("compact_threshold_pct")
        if isinstance(raw_thr, int) and not isinstance(raw_thr, bool):
            prefs["compact_threshold_pct"] = max(40, min(95, raw_thr))
        try:
            _atomic_write_json(_PANEL_STATE_FILE, prefs)
        except Exception:
            pass
        return prefs


def _read_all_panel_chats() -> Dict[str, List[Dict[str, Any]]]:
    data = _read_json_dict(_PANEL_CHATS_FILE)
    return {k: v for k, v in data.items() if isinstance(v, list)}


def _write_all_panel_chats(data: Dict[str, List[Dict[str, Any]]]) -> None:
    try:
        _atomic_write_json(_PANEL_CHATS_FILE, data)
    except Exception:
        pass


class _DeferredChatCheckpoint:
    """Stub giữ metadata checkpoint sau revert/refresh trước khi init_client() chạy."""

    __slots__ = ("metadata", "model")

    def __init__(self, metadata: List[Any], model: Any = None):
        self.metadata = list(metadata or [])
        self.model = model


def sanitize_chat_history_for_ui(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Loại bỏ các khóa nội bộ bắt đầu bằng '_' (vd `_cp_before`, `_cp_after`) trước khi gửi xuống UI."""
    out: List[Dict[str, Any]] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        out.append({k: v for k, v in item.items() if not (isinstance(k, str) and k.startswith("_"))})
    return out


def _get_panel_history_file() -> Path:
    return _PANEL_CHATS_FILE.with_name(f"{_PANEL_CHATS_FILE.stem}_history.json")


def _derive_thread_title(messages: List[Dict[str, Any]]) -> str:
    for m in messages or []:
        if isinstance(m, dict) and m.get("role") == "user":
            txt = " ".join(str(m.get("text") or "").split())
            if txt:
                return txt[:56] + ("..." if len(txt) > 56 else "")
    return "Cuộc trò chuyện Gemini Web"


def _extract_remote_cids_from_messages(messages: List[Dict[str, Any]]) -> List[str]:
    out: List[str] = []
    seen = set()
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        for key in ("_cp_after", "_cp_before"):
            cp = m.get(key)
            if isinstance(cp, dict):
                meta = cp.get("session_metadata")
                if isinstance(meta, list) and meta and isinstance(meta[0], str):
                    cid = meta[0].strip()
                    if cid.startswith("c_") and cid not in seen:
                        seen.add(cid)
                        out.append(cid)
    return out


def _format_rel_time_vi(ts_val: float) -> str:
    try:
        v = float(ts_val or 0.0)
    except (TypeError, ValueError):
        return ""
    if v <= 0:
        return ""
    sec = v / 1000.0 if v > 1e12 else v
    diff = time.time() - sec
    if diff < 60:
        return "Vừa xong"
    if diff < 3600:
        return f"{int(diff // 60)} phút trước"
    if diff < 86400:
        return f"{int(diff // 3600)} giờ trước"
    try:
        return datetime.fromtimestamp(sec).strftime("%d/%m %H:%M")
    except (OSError, OverflowError, ValueError):
        return ""


def _read_all_panel_histories() -> Dict[str, Any]:
    data = _read_json_dict(_get_panel_history_file())
    return {k: v for k, v in data.items() if isinstance(v, dict)}


def _load_conv_history_record_unlocked(
    conv_key: str,
) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, List[Dict[str, Any]]]]:
    all_hist = _read_all_panel_histories()
    all_chats = _read_all_panel_chats()
    rec = all_hist.get(conv_key)
    if isinstance(rec, dict) and isinstance(rec.get("threads"), list):
        return copy.deepcopy(rec), all_hist, all_chats

    legacy_msgs = all_chats.get(conv_key)
    if isinstance(legacy_msgs, list) and legacy_msgs:
        now_ms = int(time.time() * 1000)
        first_ts = int(legacy_msgs[0].get("ts") or now_ms) if isinstance(legacy_msgs[0], dict) else now_ms
        last_ts = int(legacy_msgs[-1].get("ts") or first_ts) if isinstance(legacy_msgs[-1], dict) else first_ts
        last_model = "auto"
        for m in reversed(legacy_msgs):
            if isinstance(m, dict) and m.get("role") == "assistant" and m.get("model"):
                last_model = str(m["model"])
                break
        cids = _extract_remote_cids_from_messages(legacy_msgs)
        last_cp = (
            legacy_msgs[-1].get("_cp_after")
            if isinstance(legacy_msgs[-1], dict) and isinstance(legacy_msgs[-1].get("_cp_after"), dict)
            else None
        )
        tid = "th_default"
        thread_obj: Dict[str, Any] = {
            "id": tid,
            "title": _derive_thread_title(legacy_msgs),
            "created_at": first_ts,
            "updated_at": last_ts,
            "model": last_model,
            "remote_cid": cids[-1] if cids else "",
            "messages": list(legacy_msgs),
        }
        if last_cp:
            thread_obj["_checkpoint"] = last_cp
        return {"active_thread_id": tid, "threads": [thread_obj]}, all_hist, all_chats

    return {"active_thread_id": "", "threads": []}, all_hist, all_chats


def _find_thread_by_id(rec: Dict[str, Any], tid: str) -> Optional[Dict[str, Any]]:
    for t in rec.get("threads") or []:
        if isinstance(t, dict) and t.get("id") == tid:
            return t
    return None


def _persist_conv_history_record_unlocked(
    conv_key: str,
    rec: Dict[str, Any],
    all_hist: Dict[str, Any],
    all_chats: Dict[str, List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    threads = [t for t in (rec.get("threads") or []) if isinstance(t, dict)]
    rec["threads"] = threads
    active_tid = str(rec.get("active_thread_id") or "")
    active_thread = _find_thread_by_id(rec, active_tid) if active_tid else None
    if active_thread is None and threads:
        non_empty = [t for t in threads if t.get("messages")]
        if non_empty:
            active_thread = max(non_empty, key=lambda x: int(x.get("updated_at") or 0))
            rec["active_thread_id"] = active_thread.get("id", "")
        else:
            rec["active_thread_id"] = threads[0].get("id", "")
            active_thread = threads[0]

    active_msgs = list(active_thread.get("messages") or []) if active_thread is not None else []
    if threads:
        all_hist[conv_key] = rec
    else:
        all_hist.pop(conv_key, None)

    hist_file = _get_panel_history_file()
    if all_hist or hist_file.exists():
        try:
            _atomic_write_json(hist_file, all_hist)
        except Exception:
            pass

    if active_msgs:
        all_chats[conv_key] = active_msgs
    else:
        all_chats.pop(conv_key, None)

    if all_chats or _PANEL_CHATS_FILE.exists():
        _write_all_panel_chats(all_chats)
    return active_msgs


def _build_thread_list_payload(rec: Dict[str, Any]) -> Dict[str, Any]:
    active_tid = str(rec.get("active_thread_id") or "")
    active_thread = _find_thread_by_id(rec, active_tid) if active_tid else None
    active_msgs = list(active_thread.get("messages") or []) if active_thread is not None else []

    out_threads: List[Dict[str, Any]] = []
    for t in rec.get("threads") or []:
        if not isinstance(t, dict):
            continue
        msgs = t.get("messages") or []
        if not msgs:
            continue
        preview = ""
        for m in reversed(msgs):
            if isinstance(m, dict) and m.get("role") == "assistant" and m.get("text"):
                preview = " ".join(str(m.get("text") or "").split())[:96]
                break
        if not preview:
            preview = " ".join(str(msgs[-1].get("text") or "").split())[:96]
        updated_at = int(t.get("updated_at") or t.get("created_at") or 0)
        tid = str(t.get("id") or "")
        out_threads.append(
            {
                "id": tid,
                "title": str(t.get("title") or _derive_thread_title(msgs)),
                "created_at": int(t.get("created_at") or updated_at),
                "updated_at": updated_at,
                "updated_label": _format_rel_time_vi(updated_at),
                "message_count": len(msgs),
                "turn_count": sum(1 for m in msgs if isinstance(m, dict) and m.get("role") == "user"),
                "preview": preview,
                "model": str(t.get("model") or "auto"),
                "remote_cid": str(t.get("remote_cid") or ""),
                "is_active": tid == active_tid,
            }
        )
    out_threads.sort(key=lambda x: x["updated_at"], reverse=True)
    return {
        "active_thread_id": active_tid,
        "is_new_empty": len(active_msgs) == 0,
        "threads": out_threads,
    }


def _thread_restore_checkpoint(thread_obj: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not isinstance(thread_obj, dict):
        return None
    cp = thread_obj.get("_checkpoint")
    if isinstance(cp, dict) and isinstance(cp.get("session_metadata"), list) and cp["session_metadata"]:
        return cp
    msgs = thread_obj.get("messages") or []
    if msgs and isinstance(msgs[-1], dict):
        last_cp = msgs[-1].get("_cp_after")
        if isinstance(last_cp, dict) and isinstance(last_cp.get("session_metadata"), list) and last_cp["session_metadata"]:
            return last_cp
    if msgs:
        return {"session_metadata": [], "session_model_tag": "", "synced_step": None}
    return None


def load_panel_chat_history(conv_key: str) -> List[Dict[str, Any]]:
    """Đọc lịch sử chat của thread đang mở thuộc phiên `conv_key` (chỉ-đọc, không ghi đĩa)."""
    with _FILE_THREAD_LOCK:
        rec, _, _ = _load_conv_history_record_unlocked(conv_key)
        active_tid = str(rec.get("active_thread_id") or "")
        active_thread = _find_thread_by_id(rec, active_tid) if active_tid else None
        if active_thread is None:
            return []
        return list(active_thread.get("messages") or [])


def list_panel_chat_threads(conv_key: str) -> Dict[str, Any]:
    """Liệt kê toàn bộ thread lịch sử đã lưu của phiên `conv_key` (chỉ-đọc)."""
    with _FILE_THREAD_LOCK:
        rec, _, _ = _load_conv_history_record_unlocked(conv_key)
        return _build_thread_list_payload(rec)


def append_panel_chat_exchange(
    conv_key: str,
    user_msg: Dict[str, Any],
    assistant_msg: Dict[str, Any],
    max_messages: int = 60,
) -> List[Dict[str, Any]]:
    """Lưu thêm 1 cặp hỏi/đáp vào thread đang mở của phiên (tự tạo thread mới nếu chưa có)."""
    with _FILE_THREAD_LOCK:
        rec, all_hist, all_chats = _load_conv_history_record_unlocked(conv_key)
        active_tid = str(rec.get("active_thread_id") or "")
        active_thread = _find_thread_by_id(rec, active_tid) if active_tid else None
        now_ms = int(assistant_msg.get("ts") or time.time() * 1000)

        if active_thread is None:
            new_tid = "th_" + uuid.uuid4().hex[:10]
            active_thread = {
                "id": new_tid,
                "title": _derive_thread_title([user_msg]),
                "created_at": int(user_msg.get("ts") or now_ms),
                "updated_at": now_ms,
                "model": str(assistant_msg.get("model") or "auto"),
                "remote_cid": "",
                "messages": [],
            }
            rec["threads"].append(active_thread)
            rec["active_thread_id"] = new_tid

        cur = list(active_thread.get("messages") or [])
        cur.append(user_msg)
        cur.append(assistant_msg)
        if len(cur) > max_messages:
            cur = cur[-max_messages:]
        active_thread["messages"] = cur
        if not active_thread.get("title") or active_thread.get("title") == "Cuộc trò chuyện Gemini Web":
            active_thread["title"] = _derive_thread_title(cur)
        active_thread["updated_at"] = now_ms
        if assistant_msg.get("model"):
            active_thread["model"] = str(assistant_msg["model"])

        cp_after = assistant_msg.get("_cp_after")
        if isinstance(cp_after, dict):
            active_thread["_checkpoint"] = cp_after
            meta = cp_after.get("session_metadata")
            if isinstance(meta, list) and meta and isinstance(meta[0], str) and meta[0].startswith("c_"):
                active_thread["remote_cid"] = meta[0]

        # Giới hạn tối đa 50 thread có nội dung cho mỗi phiên
        non_empty = [t for t in rec["threads"] if t.get("messages")]
        if len(non_empty) > 50:
            non_empty.sort(key=lambda x: int(x.get("updated_at") or 0), reverse=True)
            keep_ids = {active_thread["id"]}
            for t in non_empty:
                if len(keep_ids) >= 50:
                    break
                keep_ids.add(t["id"])
            rec["threads"] = [t for t in rec["threads"] if t.get("id") in keep_ids or not t.get("messages")]

        return _persist_conv_history_record_unlocked(conv_key, rec, all_hist, all_chats)


def create_new_panel_thread(
    conv_key: str,
    current_checkpoint: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Lưu lại thread hiện tại vào Lịch sử và mở một thread trống mới (thay thế /compact)."""
    with _FILE_THREAD_LOCK:
        rec, all_hist, all_chats = _load_conv_history_record_unlocked(conv_key)
        active_tid = str(rec.get("active_thread_id") or "")
        active_thread = _find_thread_by_id(rec, active_tid) if active_tid else None

        if active_thread is not None:
            if not (active_thread.get("messages") or []):
                return _build_thread_list_payload(rec)
            if (
                isinstance(current_checkpoint, dict)
                and isinstance(current_checkpoint.get("session_metadata"), list)
                and current_checkpoint["session_metadata"]
                and current_checkpoint["session_metadata"][0]
            ):
                active_thread["_checkpoint"] = current_checkpoint

        now_ms = int(time.time() * 1000)
        new_tid = "th_" + uuid.uuid4().hex[:10]
        rec["threads"].append(
            {
                "id": new_tid,
                "title": "Cuộc trò chuyện mới",
                "created_at": now_ms,
                "updated_at": now_ms,
                "model": "auto",
                "remote_cid": "",
                "messages": [],
            }
        )
        rec["active_thread_id"] = new_tid
        _persist_conv_history_record_unlocked(conv_key, rec, all_hist, all_chats)
        return _build_thread_list_payload(rec)


def select_panel_thread(
    conv_key: str,
    thread_id: str,
    current_checkpoint: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Chuyển sang 1 thread đã lưu trong Lịch sử và trả về checkpoint để khôi phục `ChatSession`."""
    target_tid = (thread_id or "").strip()
    if not target_tid:
        return {"found": False}
    with _FILE_THREAD_LOCK:
        rec, all_hist, all_chats = _load_conv_history_record_unlocked(conv_key)
        target = _find_thread_by_id(rec, target_tid)
        if target is None:
            return {"found": False}

        active_tid = str(rec.get("active_thread_id") or "")
        active_thread = _find_thread_by_id(rec, active_tid) if active_tid else None
        if (
            active_thread is not None
            and active_thread.get("id") != target_tid
            and active_thread.get("messages")
            and isinstance(current_checkpoint, dict)
            and isinstance(current_checkpoint.get("session_metadata"), list)
            and current_checkpoint["session_metadata"]
            and current_checkpoint["session_metadata"][0]
        ):
            active_thread["_checkpoint"] = current_checkpoint

        # Dọn các thread nháp rỗng khác
        rec["threads"] = [
            t for t in rec["threads"] if t.get("id") == target_tid or (t.get("messages") or [])
        ]
        rec["active_thread_id"] = target_tid
        msgs = _persist_conv_history_record_unlocked(conv_key, rec, all_hist, all_chats)
        payload = _build_thread_list_payload(rec)
        return {
            "found": True,
            "messages": msgs,
            "restore_checkpoint": _thread_restore_checkpoint(target),
            **payload,
        }


def delete_panel_thread(conv_key: str, thread_id: str = "") -> Dict[str, Any]:
    """Xóa 1 thread khỏi Lịch sử của phiên; trả về danh sách `remote_cid` cần xóa trên Google Web."""
    with _FILE_THREAD_LOCK:
        rec, all_hist, all_chats = _load_conv_history_record_unlocked(conv_key)
        cur_active_tid = str(rec.get("active_thread_id") or "")
        target_tid = (thread_id or "").strip() or cur_active_tid
        target = _find_thread_by_id(rec, target_tid) if target_tid else None

        if target is None:
            return {
                "found": False,
                "deleted_thread_id": target_tid,
                "deleted_was_active": target_tid == cur_active_tid or not target_tid,
                "remote_cids": [],
                "messages": [],
                "restore_checkpoint": None,
                **_build_thread_list_payload(rec),
            }

        deleted_was_active = target.get("id") == cur_active_tid
        remote_cids: List[str] = []
        rcid = str(target.get("remote_cid") or "").strip()
        if rcid.startswith("c_"):
            remote_cids.append(rcid)
        for c in _extract_remote_cids_from_messages(target.get("messages") or []):
            if c not in remote_cids:
                remote_cids.append(c)

        rec["threads"] = [
            t
            for t in rec["threads"]
            if t.get("id") != target.get("id") and (t.get("messages") or [])
        ]

        new_active_obj: Optional[Dict[str, Any]] = None
        if deleted_was_active:
            if rec["threads"]:
                new_active_obj = max(rec["threads"], key=lambda x: int(x.get("updated_at") or 0))
                rec["active_thread_id"] = str(new_active_obj.get("id") or "")
            else:
                rec["active_thread_id"] = ""
        else:
            new_active_obj = _find_thread_by_id(rec, cur_active_tid)

        active_msgs = _persist_conv_history_record_unlocked(conv_key, rec, all_hist, all_chats)
        return {
            "found": True,
            "deleted_thread_id": str(target.get("id") or ""),
            "deleted_was_active": deleted_was_active,
            "remote_cids": remote_cids,
            "messages": active_msgs,
            "restore_checkpoint": _thread_restore_checkpoint(new_active_obj) if deleted_was_active else None,
            **_build_thread_list_payload(rec),
        }


def revert_panel_chat_from(
    conv_key: str,
    message_index: int = -1,
    message_ts: int = 0,
    message_text: str = "",
) -> Dict[str, Any]:
    """
    Cắt bỏ tin nhắn `user` mục tiêu cùng toàn bộ các lượt phía sau trong thread đang mở.
    Giữ nguyên các thread khác đã lưu trong Lịch sử.
    """
    with _FILE_THREAD_LOCK:
        rec, all_hist, all_chats = _load_conv_history_record_unlocked(conv_key)
        active_tid = str(rec.get("active_thread_id") or "")
        active_thread = _find_thread_by_id(rec, active_tid) if active_tid else None
        cur = list(active_thread.get("messages") or []) if active_thread is not None else []
        cut_idx = -1

        if message_ts and message_ts > 0:
            for i in range(len(cur) - 1, -1, -1):
                if cur[i].get("role") == "user" and cur[i].get("ts") == message_ts:
                    cut_idx = i
                    break

        if (
            cut_idx < 0
            and 0 <= message_index < len(cur)
            and cur[message_index].get("role") == "user"
            and (not message_text or cur[message_index].get("text") == message_text)
        ):
            cut_idx = message_index

        if cut_idx < 0 and message_text:
            for i in range(len(cur) - 1, -1, -1):
                if cur[i].get("role") == "user" and cur[i].get("text") == message_text:
                    cut_idx = i
                    break

        if cut_idx < 0 or active_thread is None:
            return {
                "found": False,
                "cut_idx": -1,
                "kept": cur,
                "removed": [],
                "target_user": None,
                "restore_checkpoint": None,
            }

        target_user = cur[cut_idx]
        removed = cur[cut_idx:]
        kept = cur[:cut_idx]

        if not kept:
            restore_checkpoint: Optional[Dict[str, Any]] = None
            rec["threads"] = [t for t in rec["threads"] if t.get("id") != active_thread.get("id")]
            rec["active_thread_id"] = ""
        else:
            cp_b = target_user.get("_cp_before")
            cp_a = kept[-1].get("_cp_after") if isinstance(kept[-1], dict) else None
            if isinstance(cp_b, dict) and isinstance(cp_b.get("session_metadata"), list) and cp_b["session_metadata"]:
                restore_checkpoint = cp_b
            elif isinstance(cp_a, dict) and isinstance(cp_a.get("session_metadata"), list) and cp_a["session_metadata"]:
                restore_checkpoint = cp_a
            else:
                restore_checkpoint = {
                    "session_metadata": [],
                    "session_model_tag": "",
                    "synced_step": None,
                }
            active_thread["messages"] = kept
            active_thread["updated_at"] = int(kept[-1].get("ts") or time.time() * 1000)
            active_thread["title"] = _derive_thread_title(kept)
            if restore_checkpoint and restore_checkpoint.get("session_metadata"):
                active_thread["_checkpoint"] = restore_checkpoint
            else:
                active_thread.pop("_checkpoint", None)

        _persist_conv_history_record_unlocked(conv_key, rec, all_hist, all_chats)

        return {
            "found": True,
            "cut_idx": cut_idx,
            "kept": kept,
            "removed": removed,
            "target_user": target_user,
            "restore_checkpoint": restore_checkpoint,
        }


def clear_panel_chat_history(conv_key: str) -> List[str]:
    """Xóa toàn bộ lịch sử (mọi thread) của 1 phiên và trả danh sách `remote_cid` để đồng bộ xóa."""
    with _FILE_THREAD_LOCK:
        rec, all_hist, all_chats = _load_conv_history_record_unlocked(conv_key)
        remote_cids: List[str] = []
        seen = set()
        for t in rec.get("threads") or []:
            if not isinstance(t, dict):
                continue
            rcid = str(t.get("remote_cid") or "").strip()
            if rcid.startswith("c_") and rcid not in seen:
                seen.add(rcid)
                remote_cids.append(rcid)
            for c in _extract_remote_cids_from_messages(t.get("messages") or []):
                if c not in seen:
                    seen.add(c)
                    remote_cids.append(c)
        all_hist.pop(conv_key, None)
        all_chats.pop(conv_key, None)
        hist_file = _get_panel_history_file()
        if hist_file.exists() or all_hist:
            try:
                _atomic_write_json(hist_file, all_hist)
            except Exception:
                pass
        if _PANEL_CHATS_FILE.exists() or all_chats:
            _write_all_panel_chats(all_chats)
        return remote_cids


def clear_all_panel_chat_histories() -> Dict[str, Any]:
    """Xóa toàn bộ lịch sử chat của TẤT CẢ phiên cục bộ; trả về `conv_keys` và `remote_cids`."""
    with _FILE_THREAD_LOCK:
        all_hist = _read_all_panel_histories()
        all_chats = _read_all_panel_chats()
        conv_keys = sorted(set(all_hist.keys()) | set(all_chats.keys()))
        remote_cids: List[str] = []
        seen = set()
        for ck in conv_keys:
            rec = all_hist.get(ck)
            if isinstance(rec, dict) and isinstance(rec.get("threads"), list):
                for t in rec["threads"]:
                    if not isinstance(t, dict):
                        continue
                    rcid = str(t.get("remote_cid") or "").strip()
                    if rcid.startswith("c_") and rcid not in seen:
                        seen.add(rcid)
                        remote_cids.append(rcid)
                    for c in _extract_remote_cids_from_messages(t.get("messages") or []):
                        if c not in seen:
                            seen.add(c)
                            remote_cids.append(c)
            legacy_msgs = all_chats.get(ck)
            if isinstance(legacy_msgs, list):
                for c in _extract_remote_cids_from_messages(legacy_msgs):
                    if c not in seen:
                        seen.add(c)
                        remote_cids.append(c)

        hist_file = _get_panel_history_file()
        if hist_file.exists():
            try:
                _atomic_write_json(hist_file, {})
            except Exception:
                pass
        if _PANEL_CHATS_FILE.exists():
            _write_all_panel_chats({})
        return {"conv_keys": conv_keys, "remote_cids": remote_cids}


def load_session_workspaces(cid: str) -> List[str]:
    """Đọc danh sách workspace roots đã gắn riêng cho `cid` trong panel_workspaces.json."""
    key = (cid or "").strip()
    if not key:
        return []
    with _FILE_THREAD_LOCK:
        data = _read_json_dict(_PANEL_WORKSPACES_FILE)
        entry = data.get(key)
        if isinstance(entry, dict) and isinstance(entry.get("roots"), list):
            return [str(r) for r in entry["roots"] if isinstance(r, str) and r.strip()]
    return []


def save_session_workspaces(cid: str, roots: List[str]) -> List[str]:
    """Lưu hoặc xóa ghi đè workspace roots riêng cho `cid` (atomic write)."""
    key = (cid or "").strip()
    if not key:
        return []
    cleaned = [str(r).strip() for r in (roots or []) if isinstance(r, str) and r.strip()]
    with _FILE_THREAD_LOCK:
        data = _read_json_dict(_PANEL_WORKSPACES_FILE)
        if cleaned:
            data[key] = {
                "roots": cleaned,
                "updated_at": int(time.time()),
            }
        else:
            data.pop(key, None)
        try:
            _atomic_write_json(_PANEL_WORKSPACES_FILE, data)
        except Exception:
            pass
    return cleaned


async def async_load_panel_prefs() -> Dict[str, Any]:
    async with get_persist_lock():
        return load_panel_prefs()


async def async_save_panel_prefs(updates: Dict[str, Any]) -> Dict[str, Any]:
    async with get_persist_lock():
        return save_panel_prefs(updates)


async def async_load_panel_chat_history(conv_key: str) -> List[Dict[str, Any]]:
    async with get_persist_lock():
        return load_panel_chat_history(conv_key)


async def async_append_panel_chat_exchange(
    conv_key: str,
    user_msg: Dict[str, Any],
    assistant_msg: Dict[str, Any],
    max_messages: int = 60,
) -> List[Dict[str, Any]]:
    async with get_persist_lock():
        return append_panel_chat_exchange(
            conv_key, user_msg, assistant_msg, max_messages=max_messages
        )


async def async_revert_panel_chat_from(
    conv_key: str,
    message_index: int = -1,
    message_ts: int = 0,
    message_text: str = "",
) -> Dict[str, Any]:
    async with get_persist_lock():
        return revert_panel_chat_from(
            conv_key,
            message_index=message_index,
            message_ts=message_ts,
            message_text=message_text,
        )


async def async_clear_panel_chat_history(conv_key: str) -> List[str]:
    async with get_persist_lock():
        return clear_panel_chat_history(conv_key)


async def async_list_panel_chat_threads(conv_key: str) -> Dict[str, Any]:
    async with get_persist_lock():
        return list_panel_chat_threads(conv_key)


async def async_create_new_panel_thread(
    conv_key: str,
    current_checkpoint: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    async with get_persist_lock():
        return create_new_panel_thread(conv_key, current_checkpoint=current_checkpoint)


async def async_select_panel_thread(
    conv_key: str,
    thread_id: str,
    current_checkpoint: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    async with get_persist_lock():
        return select_panel_thread(
            conv_key, thread_id, current_checkpoint=current_checkpoint
        )


async def async_delete_panel_thread(conv_key: str, thread_id: str = "") -> Dict[str, Any]:
    async with get_persist_lock():
        return delete_panel_thread(conv_key, thread_id=thread_id)


async def async_clear_all_panel_chat_histories() -> Dict[str, Any]:
    async with get_persist_lock():
        return clear_all_panel_chat_histories()


async def async_load_session_workspaces(cid: str) -> List[str]:
    async with get_persist_lock():
        return load_session_workspaces(cid)


async def async_save_session_workspaces(cid: str, roots: List[str]) -> List[str]:
    async with get_persist_lock():
        return save_session_workspaces(cid, roots)


def resolve_thinking_and_prompt(prompt: str, thinking_level: str) -> Tuple[bool, str]:
    """Chuyển mức thinking_level ('low'|'medium'|'high') thành (extended_thinking, prompt)."""
    level = (thinking_level or "high").lower().strip()
    if level == "low":
        return False, prompt
    if level == "medium":
        return True, prompt
    return True, prompt


def _serialize_citations(response: Any) -> List[Dict[str, Any]]:
    raw = getattr(response, "citations", None) or []
    out: List[Dict[str, Any]] = []
    for c in raw:
        if isinstance(c, dict):
            out.append(
                {
                    "id": c.get("id"),
                    "title": c.get("title"),
                    "url": c.get("url"),
                }
            )
        else:
            out.append(
                {
                    "id": getattr(c, "id", None),
                    "title": getattr(c, "title", None),
                    "url": getattr(c, "url", None),
                }
            )
    return out


class EphemeralChatHandle:
    """Phiên chat tạm thời cho một lần gọi gemini_web_ask (không đăng ký vào _sessions)."""

    def __init__(
        self,
        chat_session: Any,
        model_label: str,
        bridge_ref: Optional["GeminiWebBridge"] = None,
        client_obj: Any = None,
        requested_model: Optional[str] = None,
    ):
        self.chat_session = chat_session
        self.model_label = model_label
        self._bridge = bridge_ref
        self._client = client_obj
        self._requested_model = requested_model if requested_model is not None else model_label
        self.lock = asyncio.Lock()

    async def send_message(
        self,
        prompt: str,
        extended_thinking: Optional[bool] = None,
        cancel_event: Optional[asyncio.Event] = None,
        stream_progress_cb: Optional[Callable[[int, bool], None]] = None,
        stream_chunk_cb: Optional[Callable[[str, Optional[str]], None]] = None,
        files: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        if extended_thinking is None:
            extended_thinking = get_default_extended_thinking()
        effective_label = self.model_label
        fallback_from: Optional[str] = None
        async with self.lock:
            if self._bridge is None:
                direct_kwargs: Dict[str, Any] = {
                    "prompt": prompt,
                    "extended_thinking": extended_thinking,
                }
                if files:
                    direct_kwargs["files"] = files
                response = await self.chat_session.send_message(**direct_kwargs)
            else:
                req_model = self._requested_model
                is_specific = _is_specific_model(req_model)
                client_obj = await self._bridge.ensure_healthy_client()
                self._client = client_obj
                _apply_turn_watchdog(client_obj, bool(extended_thinking))
                if is_specific:
                    allowed, _ = self._bridge.acquire_model_slot(req_model)
                else:
                    allowed = True

                def _make_factories(sess_obj: Any):
                    call_kwargs: Dict[str, Any] = {
                        "prompt": prompt,
                        "extended_thinking": extended_thinking,
                    }
                    if files:
                        call_kwargs["files"] = files
                    stream_fn = getattr(sess_obj, "send_message_stream", None)
                    s_factory = (
                        (lambda: stream_fn(**call_kwargs))
                        if callable(stream_fn)
                        else None
                    )
                    c_factory = lambda: sess_obj.send_message(**call_kwargs)
                    return s_factory, c_factory

                if is_specific and not allowed:
                    fallback_from = req_model
                    effective_label = "auto"
                    client_obj = await self._bridge.ensure_healthy_client()
                    self._client = client_obj
                    _apply_turn_watchdog(client_obj, bool(extended_thinking))
                    auto_model = self._bridge._resolve_model(client_obj, "auto")
                    self.chat_session = client_obj.start_chat(metadata=None, model=auto_model)
                    self.chat_session.model = auto_model
                    sf, cf = _make_factories(self.chat_session)
                    response = await self._bridge._run_streaming_or_bounded(
                        client_obj,
                        stream_factory=sf,
                        coro_factory=cf,
                        ttft_sec=AUTO_TTFT_TIMEOUT_SEC,
                        total_sec=TOTAL_TURN_TIMEOUT_SEC,
                        cancel_event=cancel_event,
                        stream_progress_cb=stream_progress_cb,
                        stream_chunk_cb=stream_chunk_cb,
                        session_obj=self.chat_session,
                    )
                else:
                    prior_meta = copy.deepcopy(list(getattr(self.chat_session, "metadata", None) or []))
                    use_meta = prior_meta if (prior_meta and prior_meta[0]) else None
                    eff_resolved = self._bridge._resolve_model(client_obj, req_model)
                    attempt_session = client_obj.start_chat(metadata=use_meta, model=eff_resolved)
                    if eff_resolved is not None:
                        attempt_session.model = eff_resolved
                    sf, cf = _make_factories(attempt_session)
                    salvage_cid = str(use_meta[0]).strip() if (use_meta and use_meta[0]) else ""
                    prev_rcid = str(use_meta[2]).strip() if (use_meta and len(use_meta) > 2 and use_meta[2]) else ""
                    try:
                        try:
                            response = await self._bridge._run_streaming_or_bounded(
                                client_obj,
                                stream_factory=sf,
                                coro_factory=cf,
                                ttft_sec=_model_ttft_timeout(req_model),
                                total_sec=TOTAL_TURN_TIMEOUT_SEC,
                                cancel_event=cancel_event,
                                stream_progress_cb=stream_progress_cb,
                                stream_chunk_cb=stream_chunk_cb,
                                salvage_cid=salvage_cid,
                                prev_rcid=prev_rcid,
                                session_obj=attempt_session,
                                reject_canned_refusal=is_specific,
                            )
                        except Exception as exc:
                            if use_meta and _is_model_inconsistent_error(exc):
                                use_meta = None
                                attempt_session = client_obj.start_chat(metadata=None, model=eff_resolved)
                                if eff_resolved is not None:
                                    attempt_session.model = eff_resolved
                                sf, cf = _make_factories(attempt_session)
                                response = await self._bridge._run_streaming_or_bounded(
                                    client_obj,
                                    stream_factory=sf,
                                    coro_factory=cf,
                                    ttft_sec=_model_ttft_timeout(req_model),
                                    total_sec=TOTAL_TURN_TIMEOUT_SEC,
                                    cancel_event=cancel_event,
                                    stream_progress_cb=stream_progress_cb,
                                    stream_chunk_cb=stream_chunk_cb,
                                    session_obj=attempt_session,
                                    reject_canned_refusal=is_specific,
                                )
                            elif (
                                sf is not None
                                and is_transient_network_error(exc)
                                and callable(getattr(attempt_session, "send_message", None))
                            ):
                                if cancel_event is not None and cancel_event.is_set():
                                    raise asyncio.CancelledError("Chat cancelled")
                                client_obj = await self._bridge.init_client(
                                    force_refresh=True, refresh_cookies=False
                                )
                                self._client = client_obj
                                _apply_turn_watchdog(client_obj, bool(extended_thinking))
                                eff_resolved = self._bridge._resolve_model(client_obj, req_model)
                                attempt_session = client_obj.start_chat(
                                    metadata=use_meta, model=eff_resolved
                                )
                                if eff_resolved is not None:
                                    attempt_session.model = eff_resolved
                                _, cf_ns = _make_factories(attempt_session)
                                response = await self._bridge._run_streaming_or_bounded(
                                    client_obj,
                                    stream_factory=None,
                                    coro_factory=cf_ns,
                                    ttft_sec=None,
                                    total_sec=TOTAL_TURN_TIMEOUT_SEC,
                                    cancel_event=cancel_event,
                                    stream_progress_cb=stream_progress_cb,
                                    stream_chunk_cb=stream_chunk_cb,
                                    session_obj=attempt_session,
                                    reject_canned_refusal=is_specific,
                                )
                            else:
                                raise
                        if is_specific and _is_upstream_canned_refusal(response):
                            raise _UpstreamRefusalError(
                                f"Model {req_model} returned upstream canned refusal"
                            )
                        self.chat_session = attempt_session
                        if is_specific:
                            self._bridge.record_model_success(req_model)
                    except _TURN_EXCEPTION_TYPES as exc:
                        if cancel_event is not None and cancel_event.is_set():
                            raise asyncio.CancelledError("Chat cancelled")
                        if isinstance(exc, (AuthError, TemporarilyBlockedError)) or _is_auth_failure_exception(exc):
                            if _is_auth_failure_exception(exc) and self._bridge is not None:
                                self._bridge.invalidate_cookie_cache()
                            raise
                        if not is_specific:
                            if is_transient_network_error(exc) and sf is None:
                                raise
                            if isinstance(exc, APIError) and is_transient_network_error(exc):
                                client_obj = await self._bridge.init_client(
                                    force_refresh=True, refresh_cookies=False
                                )
                                self._client = client_obj
                                _apply_turn_watchdog(client_obj, bool(extended_thinking))
                                auto_model = self._bridge._resolve_model(client_obj, "auto")
                                attempt_session = client_obj.start_chat(metadata=use_meta, model=auto_model)
                                attempt_session.model = auto_model
                                _, cf_ns = _make_factories(attempt_session)
                                response = await self._bridge._run_streaming_or_bounded(
                                    client_obj,
                                    stream_factory=None,
                                    coro_factory=cf_ns,
                                    ttft_sec=None,
                                    total_sec=TOTAL_TURN_TIMEOUT_SEC,
                                    cancel_event=cancel_event,
                                    stream_progress_cb=stream_progress_cb,
                                    stream_chunk_cb=stream_chunk_cb,
                                    session_obj=attempt_session,
                                )
                                self.chat_session = attempt_session
                            else:
                                raise
                        else:
                            if (
                                sf is None
                                and is_transient_network_error(exc)
                                and not isinstance(exc, (GeminiTimeoutError, TimeoutError))
                            ):
                                raise
                            reason = (
                                "upstream_refusal"
                                if isinstance(exc, _UpstreamRefusalError)
                                else (
                                    "ttft_timeout"
                                    if isinstance(exc, (TimeoutError, GeminiTimeoutError))
                                    else type(exc).__name__.lower()
                                )
                            )
                            self._bridge.mark_model_degraded(req_model, reason=reason)
                            fallback_from = req_model
                            effective_label = "auto"
                            client_obj = await self._bridge.init_client(force_refresh=True, refresh_cookies=False)
                            self._client = client_obj
                            _apply_turn_watchdog(client_obj, bool(extended_thinking))
                            auto_model = self._bridge._resolve_model(client_obj, "auto")
                            self.chat_session = client_obj.start_chat(metadata=None, model=auto_model)
                            self.chat_session.model = auto_model
                            sf_fb, cf_fb = _make_factories(self.chat_session)
                            response = await self._bridge._run_streaming_or_bounded(
                                client_obj,
                                stream_factory=sf_fb,
                                coro_factory=cf_fb,
                                ttft_sec=AUTO_TTFT_TIMEOUT_SEC,
                                total_sec=TOTAL_TURN_TIMEOUT_SEC,
                                cancel_event=cancel_event,
                                stream_progress_cb=stream_progress_cb,
                                stream_chunk_cb=stream_chunk_cb,
                                session_obj=self.chat_session,
                            )
        result: Dict[str, Any] = {
            "text": _clean_model_response_text(response.text),
            "model": effective_label,
            "images": [getattr(img, "url", "") for img in (getattr(response, "images", None) or [])],
            "thoughts": getattr(response, "thoughts", None),
            "citations": _serialize_citations(response),
        }
        if fallback_from:
            result["fallback_from"] = fallback_from
        if self._bridge is not None and self._client is not None and getattr(self._client, "_running", False) and getattr(self._client, "usage_info", None):
            self._bridge._snapshot_status_from_client(self._client)
        return result


class GeminiWebBridge:
    """
    Quản lý phiên kết nối, xác thực và các tác vụ sinh nội dung với Gemini Web.
    """
    def __init__(self):
        self._client: Optional[GeminiClient] = None
        self._lock = asyncio.Lock()
        self._sessions: Dict[str, Any] = {}
        self._session_model_tags: Dict[str, str] = {}
        self._synced_steps: Dict[str, int] = {}
        self._session_locks: Dict[str, asyncio.Lock] = {}
        self._session_generations: Dict[str, int] = {}
        self._account_hash: str = "default"
        self._account_locks: Dict[str, asyncio.Lock] = {}
        self._circuit_breakers: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._status_cache: Optional[Dict[str, Any]] = None
        self._status_cache_ts: float = 0.0
        self._status_cache_acct: str = ""
        self._cookie_mem_cache: Optional[Tuple[float, list, str]] = None
        self._cookie_cache_dirty: bool = False
        self._auth_source: str = ""
        self._available_models: List[str] = ["gemini-pro", "gemini-flash", "gemini-flash-lite", "gemini-argon"]
        self._client_created_at: float = 0.0
        self._client_last_used_at: float = 0.0
        self._client_cookie_checked_at: float = 0.0
        self._client_turns_count: int = 0
        self._inflight_turns: int = 0
        self._init_in_progress: int = 0
        self._ensure_locks: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock]" = weakref.WeakKeyDictionary()
        from gemini2anti.web_context_budget import WebSessionBudgetTracker

        self._web_budget = WebSessionBudgetTracker()

    def _get_ensure_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        lock = self._ensure_locks.get(loop)
        if lock is None:
            lock = asyncio.Lock()
            self._ensure_locks[loop] = lock
        return lock

    def get_client_health(self) -> Dict[str, Any]:
        """Trả về thông tin sức khỏe kết nối HTTP/2, tuổi client, thời gian idle, cookie và số lượt in-flight."""
        now = time.monotonic()
        cl = self._client
        acc_name = getattr(getattr(cl, "account_status", None), "name", "") if cl is not None else ""
        active = bool(cl is not None and getattr(cl, "_running", False) and acc_name != "UNAUTHENTICATED")
        age = round(max(0.0, now - self._client_created_at), 1) if (active and self._client_created_at > 0) else 0.0
        idle = round(max(0.0, now - self._client_last_used_at), 1) if (active and self._client_last_used_at > 0) else 0.0
        cookie_age = (
            round(max(0.0, now - self._client_cookie_checked_at), 1)
            if self._client_cookie_checked_at > 0
            else 0.0
        )
        needs_recycle = bool(active and (age >= CLIENT_MAX_AGE_SEC or idle >= CLIENT_IDLE_RECYCLE_SEC))
        cookie_rotation_risk = bool(active and cookie_age >= CLIENT_COOKIE_REFRESH_AGE_SEC)
        return {
            "client_active": active,
            "client_age_sec": age,
            "client_idle_sec": idle,
            "turns_count": int(self._client_turns_count),
            "cookie_age_sec": cookie_age,
            "inflight_turns": int(self._inflight_turns),
            "needs_recycle": needs_recycle,
            "cookie_rotation_risk": cookie_rotation_risk,
            "degraded_models": self.list_degraded_models(),
            "circuit_breakers": self.get_circuit_breaker_summary(),
        }

    def invalidate_cookie_cache(self) -> None:
        """Xóa cache cookie RAM/status (và disk cache best-effort) để ép nạp lại cookie mới khi kết nối lại."""
        self._cookie_mem_cache = None
        self._client_cookie_checked_at = 0.0
        self._status_cache = None
        self._cookie_cache_dirty = True
        cl = self._client
        cookies_obj = getattr(cl, "cookies", None) if cl is not None else None
        if cookies_obj is not None:
            try:
                from gemini_webapi.utils.rotate_1psidts import clear_cookies_cache

                clear_cookies_cache(cookies_obj)
            except Exception:
                pass

    async def ensure_healthy_client(
        self,
        *,
        force_recycle: bool = False,
        probe_idle: bool = True,
        refresh_cookies: Optional[bool] = None,
    ) -> GeminiClient:
        """
        Đảm bảo `GeminiClient` đang hoạt động khỏe mạnh trước khi chạy lượt mới:
        - Bảo toàn `_sessions`, `_session_model_tags`, `_synced_steps`, `_session_generations`.
        - TUYỆT ĐỐI không đóng/recycle client khi `_inflight_turns > 0` và `force_recycle=False`.
        - Tuần tự hóa kiểm tra/recycle qua `_ensure_locks` để tránh TOCTOU giữa các caller đồng thời.
        - Tự recycle khi client quá tuổi (`CLIENT_MAX_AGE_SEC`), hoặc khi idle quá `CLIENT_IDLE_RECYCLE_SEC`
          và ping `_sync_activity()` thất bại/timeout.
        """
        async with self._get_ensure_lock():
            cl = self._client
            acc_name = getattr(getattr(cl, "account_status", None), "name", "") if cl is not None else ""
            is_active = bool(cl is not None and getattr(cl, "_running", False) and acc_name != "UNAUTHENTICATED")

            if not is_active:
                need_refresh = (
                    bool(refresh_cookies)
                    if refresh_cookies is not None
                    else (
                        self._cookie_cache_dirty
                        or (self._client is not None and self._client_cookie_checked_at <= 0.0)
                    )
                )
                cl = await self.init_client(force_refresh=need_refresh, refresh_cookies=need_refresh)
                self._client_last_used_at = time.monotonic()
                return cl

            if not force_recycle and self._inflight_turns > 0:
                self._client_last_used_at = time.monotonic()
                return cl

            now = time.monotonic()
            client_age = (now - self._client_created_at) if self._client_created_at > 0 else 0.0
            client_idle = (now - self._client_last_used_at) if self._client_last_used_at > 0 else 0.0
            cookie_age = (now - self._client_cookie_checked_at) if self._client_cookie_checked_at > 0 else 0.0

            if (
                not force_recycle
                and not self._cookie_cache_dirty
                and refresh_cookies is not True
                and client_age < CLIENT_MAX_AGE_SEC
                and client_idle < CLIENT_IDLE_RECYCLE_SEC
            ):
                self._client_last_used_at = time.monotonic()
                return cl

            if force_recycle or (
                self._inflight_turns == 0
                and (
                    client_age >= CLIENT_MAX_AGE_SEC
                    or self._cookie_cache_dirty
                    or refresh_cookies is True
                )
            ):
                need_refresh = (
                    bool(refresh_cookies)
                    if refresh_cookies is not None
                    else (
                        self._cookie_cache_dirty
                        or self._client_cookie_checked_at <= 0.0
                        or cookie_age >= CLIENT_COOKIE_REFRESH_AGE_SEC
                    )
                )
                cl = await self.init_client(force_refresh=True, refresh_cookies=need_refresh)
                self._client_last_used_at = time.monotonic()
                return cl

            if self._inflight_turns == 0 and client_idle >= CLIENT_IDLE_RECYCLE_SEC:
                sync_fn = getattr(cl, "_sync_activity", None)
                if probe_idle and callable(sync_fn):
                    try:
                        await asyncio.wait_for(sync_fn(), timeout=CLIENT_PING_TIMEOUT_SEC)
                    except Exception:
                        if not force_recycle and self._inflight_turns > 0:
                            self._client_last_used_at = time.monotonic()
                            return self._client if self._client is not None else cl
                        if self._inflight_turns == 0:
                            cl = await self.init_client(force_refresh=True, refresh_cookies=True)
                            self._client_last_used_at = time.monotonic()
                            return cl
                if refresh_cookies is True or self._cookie_cache_dirty:
                    cl = await self.init_client(force_refresh=True, refresh_cookies=True)
                    self._client_last_used_at = time.monotonic()
                    return cl

            self._client_last_used_at = time.monotonic()
            return cl

    def _get_account_lock(self, acct_hash: str) -> asyncio.Lock:
        lock = self._account_locks.get(acct_hash)
        if lock is None:
            lock = asyncio.Lock()
            self._account_locks[acct_hash] = lock
        return lock

    def _cb_key(self, model_name: Optional[str]) -> Tuple[str, str]:
        return (self._account_hash or "default", (model_name or "").strip().lower())

    def acquire_model_slot(self, model_name: Optional[str]) -> Tuple[bool, bool]:
        """Kiểm tra Circuit Breaker theo (account_hash, model). Trả về (allowed, is_half_open_probe)."""
        if not _is_specific_model(model_name):
            return True, False
        key = self._cb_key(model_name)
        entry = self._circuit_breakers.get(key)
        if entry is None or entry.get("state") == "closed":
            return True, False
        now = time.monotonic()
        state = entry.get("state")
        if state == "open":
            if now < float(entry.get("opened_until") or 0.0):
                return False, False
            entry["state"] = "half_open"
            entry["probe_in_flight"] = True
            return True, True
        if state == "half_open":
            if not entry.get("probe_in_flight"):
                entry["probe_in_flight"] = True
                return True, True
            return False, False
        return True, False

    def record_model_success(self, model_name: Optional[str]) -> None:
        if not _is_specific_model(model_name):
            return
        self._circuit_breakers.pop(self._cb_key(model_name), None)

    def is_model_degraded(self, model_name: Optional[str]) -> bool:
        if not _is_specific_model(model_name):
            return False
        entry = self._circuit_breakers.get(self._cb_key(model_name))
        if not entry:
            return False
        state = entry.get("state")
        if state == "open":
            return time.monotonic() < float(entry.get("opened_until") or 0.0)
        if state == "half_open":
            return bool(entry.get("probe_in_flight"))
        return False

    def mark_model_degraded(self, model_name: Optional[str], reason: str = "timeout") -> None:
        if not _is_specific_model(model_name):
            return
        key = self._cb_key(model_name)
        prev = self._circuit_breakers.get(key) or {}
        failures = int(prev.get("failures") or 0) + 1
        cooldown = MODEL_DEGRADED_COOLDOWN_SEC * min(4, 2 ** max(0, failures - 1))
        self._circuit_breakers[key] = {
            "state": "open",
            "failures": failures,
            "opened_until": time.monotonic() + cooldown,
            "probe_in_flight": False,
            "last_error": str(reason or "timeout"),
        }

    def list_degraded_models(self) -> List[str]:
        acct = self._account_hash or "default"
        out: List[str] = []
        for (k_acct, k_model) in list(self._circuit_breakers.keys()):
            if k_acct == acct and self.is_model_degraded(k_model):
                out.append(k_model)
        return sorted(out)

    def get_circuit_breaker_summary(self) -> Dict[str, Any]:
        acct = self._account_hash or "default"
        now = time.monotonic()
        summary: Dict[str, Any] = {}
        for (k_acct, k_model), entry in list(self._circuit_breakers.items()):
            if k_acct != acct:
                continue
            rem = max(0.0, float(entry.get("opened_until") or 0.0) - now)
            summary[k_model] = {
                "state": entry.get("state", "closed"),
                "failures": int(entry.get("failures") or 0),
                "remaining_sec": round(rem, 1),
                "probe_in_flight": bool(entry.get("probe_in_flight")),
                "last_error": entry.get("last_error", ""),
            }
        return summary

    async def abort_inflight_client(self) -> None:
        """Đóng client HTTP đang treo trong giới hạn 3s, giữ nguyên self._sessions để lần gọi sau rebind."""
        async with self._lock:
            cl = self._client
            self._client = None
        if cl is not None:
            try:
                await asyncio.wait_for(cl.close(), timeout=3.0)
            except Exception:
                pass

    async def _await_turn_bounded(
        self,
        client_obj: Any,
        coro: Any,
        timeout_sec: float,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> Any:
        task = asyncio.create_task(coro)
        cancel_waiter: Optional[asyncio.Task] = None
        try:
            wait_set = {task}
            if cancel_event is not None:
                if cancel_event.is_set():
                    await self.abort_inflight_client()
                    if client_obj is not None and client_obj is not self._client:
                        try:
                            await asyncio.wait_for(client_obj.close(), timeout=3.0)
                        except Exception:
                            pass
                    task.cancel()
                    await asyncio.wait({task}, timeout=2.0)
                    raise asyncio.CancelledError("Chat cancelled")
                cancel_waiter = asyncio.create_task(cancel_event.wait())
                wait_set.add(cancel_waiter)

            done, _ = await asyncio.wait(
                wait_set,
                timeout=timeout_sec,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if task in done:
                return task.result()

            cancelled = bool(cancel_event is not None and cancel_event.is_set())
            # CRITICAL: đóng curl_cffi client TRƯỚC khi cancel task để tránh deadlock __aexit__()
            await self.abort_inflight_client()
            if client_obj is not None:
                try:
                    await asyncio.wait_for(client_obj.close(), timeout=3.0)
                except Exception:
                    pass
            task.cancel()
            await asyncio.wait({task}, timeout=2.0)
            if cancelled:
                raise asyncio.CancelledError("Chat cancelled")
            raise TimeoutError(f"Gemini Web model timed out after {timeout_sec}s")
        finally:
            if cancel_waiter is not None and not cancel_waiter.done():
                cancel_waiter.cancel()
                await asyncio.gather(cancel_waiter, return_exceptions=True)

    async def _try_salvage_remote_response(
        self,
        client_obj: Any,
        cid: str,
        *,
        prev_rcid: str = "",
        min_partial_len: int = 1,
        session_obj: Any = None,
        reject_canned_refusal: bool = False,
        stream_progress_cb: Optional[Callable[[int, bool], None]] = None,
        stream_chunk_cb: Optional[Callable[[str, Optional[str]], None]] = None,
        cancel_event: Optional[asyncio.Event] = None,
    ) -> Optional[Any]:
        """
        Khi stream bị đứt giữa chừng nhưng đã có `cid` (`c_...`), thăm dò lịch sử remote via `read_chat`
        để khôi phục câu trả lời hoàn chỉnh và dựng lại metadata 3 phần tử `[cid, rid, rcid]`.
        """
        clean_cid = (cid or "").strip()
        if not clean_cid.startswith("c_"):
            return None
        read_fn = getattr(client_obj, "read_chat", None)
        if not callable(read_fn):
            return None

        attempts = max(1, int(MIDSTREAM_SALVAGE_POLL_ATTEMPTS))
        for attempt in range(attempts):
            if cancel_event is not None and cancel_event.is_set():
                return None
            if attempt > 0:
                await asyncio.sleep(MIDSTREAM_SALVAGE_POLL_DELAY_SEC)
                if cancel_event is not None and cancel_event.is_set():
                    return None
            try:
                hist = await asyncio.wait_for(read_fn(clean_cid, limit=5), timeout=15.0)
            except Exception:
                hist = None
            if hist is None:
                continue
            turns = list(getattr(hist, "turns", None) or [])
            if not turns:
                continue

            # `read_chat` trả từ mới nhất -> cũ nhất; tìm lượt model mới nhất chưa trùng `prev_rcid`
            target_mo = None
            for idx, turn in enumerate(turns):
                role = str(getattr(turn, "role", "") or "").lower()
                if idx == 0 and role == "user":
                    # Lượt mới nhất trên server vẫn chỉ có user prompt -> model chưa xong
                    target_mo = None
                    break
                if role == "model" or getattr(turn, "model_output", None) is not None:
                    mo = getattr(turn, "model_output", None) or turn
                    target_mo = mo
                    break
            if target_mo is None or not _has_valid_output(target_mo):
                continue

            rec_rcid = str(getattr(target_mo, "rcid", None) or "").strip()
            if not rec_rcid:
                cands = getattr(target_mo, "candidates", None) or []
                if cands:
                    rec_rcid = str(getattr(cands[0], "rcid", None) or "").strip()
            if prev_rcid and rec_rcid == prev_rcid:
                continue

            if reject_canned_refusal and _is_upstream_canned_refusal(target_mo):
                return None

            clean_text = _clean_model_response_text(getattr(target_mo, "text", None) or "")
            has_media = bool(
                getattr(target_mo, "images", None)
                or getattr(target_mo, "videos", None)
                or getattr(target_mo, "media", None)
            )
            if min_partial_len > 1 and not has_media and len(clean_text) < min_partial_len:
                continue

            raw_meta = list(getattr(target_mo, "metadata", None) or [])
            rid = str(raw_meta[1]) if len(raw_meta) > 1 and raw_meta[1] is not None else ""
            full_meta = [clean_cid, rid, rec_rcid]
            try:
                target_mo.metadata = list(full_meta)
            except Exception:
                pass
            if session_obj is not None:
                try:
                    session_obj.metadata = list(full_meta)
                except Exception:
                    pass
                for attr_name, attr_val in (("cid", clean_cid), ("rid", rid), ("rcid", rec_rcid)):
                    if hasattr(session_obj, attr_name):
                        try:
                            setattr(session_obj, attr_name, attr_val)
                        except Exception:
                            pass

            thoughts_val = getattr(target_mo, "thoughts", None)
            if stream_progress_cb is not None:
                try:
                    stream_progress_cb(len(clean_text), bool(thoughts_val))
                except Exception:
                    pass
            if stream_chunk_cb is not None:
                try:
                    stream_chunk_cb(clean_text, thoughts_val)
                except Exception:
                    pass
            return target_mo
        return None

    async def _run_streaming_or_bounded(
        self,
        client_obj: Any,
        *,
        stream_factory: Optional[Callable[[], Any]],
        coro_factory: Callable[[], Any],
        ttft_sec: Optional[float],
        total_sec: Optional[float],
        cancel_event: Optional[asyncio.Event] = None,
        stream_progress_cb: Optional[Callable[[int, bool], None]] = None,
        stream_chunk_cb: Optional[Callable[[str, Optional[str]], None]] = None,
        salvage_cid: str = "",
        prev_rcid: str = "",
        session_obj: Any = None,
        reject_canned_refusal: bool = False,
    ) -> Any:
        effective_total = (
            float(total_sec)
            if (total_sec is not None and total_sec > 0)
            else HARD_SAFETY_TURN_TIMEOUT_SEC
        )
        self._inflight_turns += 1
        self._client_last_used_at = time.monotonic()
        try:
            if stream_factory is None:
                bounded_timeout = (
                    float(ttft_sec)
                    if (ttft_sec is not None and ttft_sec > 0)
                    else effective_total
                )
                return await self._await_turn_bounded(
                    client_obj,
                    coro_factory(),
                    timeout_sec=bounded_timeout,
                    cancel_event=cancel_event,
                )

            started = time.monotonic()
            state: Dict[str, Any] = {
                "got_first": False,
                "last_output": None,
                "last_chunk": None,
                "partial_text": "",
                "partial_thoughts": "",
                "captured_cid": (salvage_cid or "").strip(),
                "ended_empty": False,
            }

            def _capture_meta(obj: Any) -> None:
                meta = getattr(obj, "metadata", None)
                if isinstance(meta, (list, tuple)) and meta:
                    c0 = str(meta[0] or "").strip()
                    if c0.startswith("c_"):
                        state["captured_cid"] = c0

            async def _consume_stream() -> Any:
                agen = stream_factory()
                it = agen.__aiter__()
                try:
                    while True:
                        if cancel_event is not None and cancel_event.is_set():
                            raise asyncio.CancelledError("Chat cancelled")
                        elapsed = time.monotonic() - started
                        if not state["got_first"]:
                            if ttft_sec is not None and ttft_sec > 0:
                                step_timeout = float(ttft_sec) - elapsed
                                if step_timeout <= 0:
                                    raise TimeoutError(f"TTFT timed out after {ttft_sec}s")
                            else:
                                step_timeout = effective_total - elapsed
                                if step_timeout <= 0:
                                    raise TimeoutError(f"Total turn timed out after {effective_total}s")
                        else:
                            rem_total = effective_total - elapsed
                            if rem_total <= 0:
                                raise TimeoutError(f"Total turn timed out after {effective_total}s")
                            if STREAM_CHUNK_IDLE_TIMEOUT_SEC is not None and STREAM_CHUNK_IDLE_TIMEOUT_SEC > 0:
                                step_timeout = min(float(STREAM_CHUNK_IDLE_TIMEOUT_SEC), rem_total)
                            else:
                                step_timeout = rem_total

                        next_task = asyncio.create_task(it.__anext__())
                        wait_set = {next_task}
                        cancel_waiter: Optional[asyncio.Task] = None
                        try:
                            if cancel_event is not None:
                                cancel_waiter = asyncio.create_task(cancel_event.wait())
                                wait_set.add(cancel_waiter)
                            done, _ = await asyncio.wait(
                                wait_set,
                                timeout=step_timeout,
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            if next_task not in done:
                                next_task.cancel()
                                if cancel_event is not None and cancel_event.is_set():
                                    raise asyncio.CancelledError("Chat cancelled")
                                phase = "TTFT" if not state["got_first"] else "stream"
                                raise TimeoutError(f"Gemini Web {phase} timed out after {step_timeout:.2f}s")
                            try:
                                chunk = next_task.result()
                            except StopAsyncIteration:
                                break
                        finally:
                            if cancel_waiter is not None and not cancel_waiter.done():
                                cancel_waiter.cancel()
                                await asyncio.gather(cancel_waiter, return_exceptions=True)

                        if chunk is not None:
                            state["last_chunk"] = chunk
                            _capture_meta(chunk)
                        if session_obj is not None:
                            _capture_meta(session_obj)
                        if _has_valid_output(chunk):
                            state["got_first"] = True
                            state["last_output"] = chunk
                            c_text = _clean_model_response_text(getattr(chunk, "text", None) or "")
                            c_thoughts = getattr(chunk, "thoughts", None)
                            if c_text:
                                state["partial_text"] = c_text
                            if c_thoughts:
                                state["partial_thoughts"] = str(c_thoughts)
                            if stream_progress_cb is not None:
                                try:
                                    stream_progress_cb(len(c_text), bool(c_thoughts))
                                except Exception:
                                    pass
                            if stream_chunk_cb is not None:
                                try:
                                    stream_chunk_cb(c_text, c_thoughts)
                                except Exception:
                                    pass

                    out = state["last_output"] if state["last_output"] is not None else state["last_chunk"]
                    if out is None:
                        state["ended_empty"] = True
                        raise TimeoutError("Stream ended without valid output")
                    if not state["got_first"] and not _has_valid_output(out):
                        state["ended_empty"] = True
                        raise TimeoutError("Stream ended without valid output")
                    return out
                finally:
                    aclose_fn = getattr(agen, "aclose", None)
                    if callable(aclose_fn):
                        try:
                            await asyncio.wait_for(aclose_fn(), timeout=1.0)
                        except Exception:
                            pass

            stream_task = asyncio.create_task(_consume_stream())
            cancel_waiter_outer: Optional[asyncio.Task] = None
            try:
                wait_set_outer = {stream_task}
                if cancel_event is not None:
                    cancel_waiter_outer = asyncio.create_task(cancel_event.wait())
                    wait_set_outer.add(cancel_waiter_outer)
                hard_cap = max(float(ttft_sec or 0.0), effective_total) + 5.0
                done, _ = await asyncio.wait(
                    wait_set_outer,
                    timeout=hard_cap,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if stream_task in done:
                    try:
                        return stream_task.result()
                    except BaseException as exc:
                        cancelled = isinstance(exc, asyncio.CancelledError) or bool(
                            cancel_event is not None and cancel_event.is_set()
                        )
                        if cancelled:
                            await self.abort_inflight_client()
                            if client_obj is not None:
                                try:
                                    await asyncio.wait_for(client_obj.close(), timeout=3.0)
                                except Exception:
                                    pass
                            raise

                        if session_obj is not None:
                            _capture_meta(session_obj)
                        eff_cid = str(state["captured_cid"] or "").strip()
                        eligible_salvage = (
                            is_transient_network_error(exc)
                            or (isinstance(exc, TimeoutError) and (state["got_first"] or state["ended_empty"]))
                        )
                        if isinstance(exc, TimeoutError) or eligible_salvage:
                            await self.abort_inflight_client()
                            if client_obj is not None:
                                try:
                                    await asyncio.wait_for(client_obj.close(), timeout=3.0)
                                except Exception:
                                    pass

                        if eligible_salvage and eff_cid.startswith("c_"):
                            fresh_client = await self.init_client(force_refresh=True, refresh_cookies=False)
                            salvaged = await self._try_salvage_remote_response(
                                fresh_client,
                                eff_cid,
                                prev_rcid=prev_rcid,
                                min_partial_len=max(1, len(state["partial_text"]) - 32),
                                session_obj=session_obj,
                                reject_canned_refusal=reject_canned_refusal,
                                stream_progress_cb=stream_progress_cb,
                                stream_chunk_cb=stream_chunk_cb,
                                cancel_event=cancel_event,
                            )
                            if salvaged is not None:
                                return salvaged
                        raise

                cancelled = bool(cancel_event is not None and cancel_event.is_set())
                await self.abort_inflight_client()
                if client_obj is not None:
                    try:
                        await asyncio.wait_for(client_obj.close(), timeout=3.0)
                    except Exception:
                        pass
                stream_task.cancel()
                await asyncio.wait({stream_task}, timeout=2.0)
                if cancelled:
                    raise asyncio.CancelledError("Chat cancelled")
                if session_obj is not None:
                    _capture_meta(session_obj)
                eff_cid = str(state["captured_cid"] or "").strip()
                if state["got_first"] and eff_cid.startswith("c_"):
                    fresh_client = await self.init_client(force_refresh=True, refresh_cookies=False)
                    salvaged = await self._try_salvage_remote_response(
                        fresh_client,
                        eff_cid,
                        prev_rcid=prev_rcid,
                        min_partial_len=max(1, len(state["partial_text"]) - 32),
                        session_obj=session_obj,
                        reject_canned_refusal=reject_canned_refusal,
                        stream_progress_cb=stream_progress_cb,
                        stream_chunk_cb=stream_chunk_cb,
                        cancel_event=cancel_event,
                    )
                    if salvaged is not None:
                        return salvaged
                raise TimeoutError(f"Gemini Web turn timed out after {hard_cap:.1f}s")
            finally:
                if cancel_waiter_outer is not None and not cancel_waiter_outer.done():
                    cancel_waiter_outer.cancel()
                    await asyncio.gather(cancel_waiter_outer, return_exceptions=True)
        finally:
            self._inflight_turns = max(0, self._inflight_turns - 1)
            self._client_last_used_at = time.monotonic()
            self._client_turns_count += 1

    def has_session(self, session_id: str) -> bool:
        return session_id in self._sessions

    def will_rollover_web_epoch(self, session_id: str) -> bool:
        """Kiểm tra lượt tiếp theo của `session_id` có đang chờ cuộn sang epoch mới không."""
        return self._web_budget.will_rollover(session_id)

    def get_web_context_health(self, session_id: str) -> Dict[str, Any]:
        """Trả về trạng thái dung lượng/epoch hiện tại của phiên Gemini Web."""
        return self._web_budget.get_health(session_id)

    def seed_web_context_from_history(
        self, session_id: str, messages: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Gieo lại ước lượng dung lượng Web từ lịch sử cục bộ nếu chưa có state RAM."""
        self._web_budget.seed_from_history(session_id, messages)
        return self._web_budget.get_health(session_id)

    def will_start_fresh_remote_session(
        self,
        session_id: str,
        model: Optional[str] = None,
    ) -> bool:
        """Kiểm tra lượt gọi tiếp theo cho `session_id` với `model` có phải tạo phiên remote mới (`metadata=None`) không."""
        existing_sess = self._sessions.get(session_id)
        if existing_sess is None:
            return True
        meta = list(getattr(existing_sess, "metadata", None) or [])
        if not meta or not meta[0]:
            return True
        if model is None:
            return False
        effective_tag = (
            "auto"
            if (not _is_specific_model(model) or self.is_model_degraded(model))
            else model.strip().lower()
        )
        prev_tag = self._session_model_tags.get(session_id, "")
        if (
            prev_tag
            and prev_tag != effective_tag
            and callable(getattr(existing_sess, "send_message_stream", None))
        ):
            return True
        return False

    def get_synced_step(self, session_id: str) -> Optional[int]:
        return self._synced_steps.get(session_id)

    def set_synced_step(self, session_id: str, step: int) -> None:
        self._synced_steps[session_id] = step

    def get_session_lock(self, session_id: str) -> asyncio.Lock:
        lock = self._session_locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._session_locks[session_id] = lock
        return lock

    def get_session_generation(self, session_id: str) -> int:
        return self._session_generations.get(session_id, 0)

    async def init_client(
        self,
        force_refresh: bool = False,
        refresh_cookies: Optional[bool] = None,
    ) -> GeminiClient:
        """
        Khởi tạo hoặc trả về client hiện tại.
        Khi force_refresh=True hoặc client cũ mất phiên, giữ nguyên `_synced_steps`
        và gắn lại `metadata`/`model` cho các `ChatSession` đang sống.
        """
        need_fresh_disk_cookies = force_refresh if refresh_cookies is None else bool(refresh_cookies)
        self._init_in_progress += 1
        try:
            async with self._lock:
                preserved_sessions: Dict[str, Tuple[List[Any], Any]] = {}
                if self._client and not force_refresh:
                    acc_name = getattr(getattr(self._client, "account_status", None), "name", "")
                    is_running = bool(getattr(self._client, "_running", False))
                    has_usage = bool(
                        getattr(self._client, "usage_info", None)
                        or getattr(self._client, "_degraded_rpc", False)
                    )
                    if is_running and acc_name != "UNAUTHENTICATED" and has_usage:
                        return self._client
                    for sid, old_sess in self._sessions.items():
                        old_meta = list(getattr(old_sess, "metadata", None) or [])
                        old_model = getattr(old_sess, "model", None)
                        preserved_sessions[sid] = (old_meta, old_model)
                    try:
                        await asyncio.wait_for(self._client.close(), timeout=3.0)
                    except Exception:
                        pass
                    self._client = None
                elif self._client and force_refresh:
                    for sid, old_sess in self._sessions.items():
                        old_meta = list(getattr(old_sess, "metadata", None) or [])
                        old_model = getattr(old_sess, "model", None)
                        preserved_sessions[sid] = (old_meta, old_model)
                    try:
                        await asyncio.wait_for(self._client.close(), timeout=3.0)
                    except Exception:
                        pass
                    self._client = None
                elif self._sessions:
                    for sid, old_sess in self._sessions.items():
                        old_meta = list(getattr(old_sess, "metadata", None) or [])
                        old_model = getattr(old_sess, "model", None)
                        preserved_sessions[sid] = (old_meta, old_model)

                used_mem_cookie_cache = bool(
                    not need_fresh_disk_cookies
                    and self._cookie_mem_cache is not None
                    and (time.monotonic() - self._cookie_mem_cache[0]) < COOKIE_MEM_CACHE_TTL_SEC
                )
                if used_mem_cookie_cache and self._cookie_mem_cache is not None:
                    _, raw_cookies, cookie_source = self._cookie_mem_cache
                else:
                    raw_cookies, cookie_source = await asyncio.to_thread(get_browser_cookie_list)
                    if raw_cookies:
                        self._cookie_mem_cache = (time.monotonic(), raw_cookies, cookie_source)
                psid = psidts = psidcc = None
                source = ""
                filtered_cookies: list = []
                if raw_cookies:
                    filtered_cookies = filter_google_auth_cookies(raw_cookies)
                    creds = extract_psid_credentials_from_cookie_list(filtered_cookies)
                    if creds.get("__Secure-1PSID"):
                        psid = creds.get("__Secure-1PSID")
                        psidts = creds.get("__Secure-1PSIDTS")
                        psidcc = creds.get("__Secure-1PSIDCC")
                        source = cookie_source
                if not psid:
                    psid, psidts, psidcc, source = await asyncio.to_thread(get_gemini_credentials)
                if not psid:
                    self.invalidate_cookie_cache()
                    raise ValueError(
                        "Không tìm thấy Cookie đăng nhập Gemini! "
                        f"Hãy đăng nhập {GEMINI_WEB_LOGIN_URL} trên Microsoft Edge/Chrome/Firefox "
                        "hoặc cấu hình GEMINI_SECURE_1PSID trong file .env."
                    )

                self._account_hash = hashlib.sha256(psid.encode("utf-8")).hexdigest()[:12]
                self._auth_source = source
                proxy = get_proxy()
                _install_upstream_cookie_scan_guard()

                def _make_client(clear_cache: bool = False) -> GeminiClient:
                    c_inst = GeminiClient(
                        secure_1psid=psid,
                        secure_1psidts=psidts,
                        secure_1psidcc=psidcc,
                        proxy=proxy,
                    )
                    if isinstance(getattr(c_inst, "_lock", None), asyncio.Lock):
                        c_inst._lock = _ReentrantAsyncLock()
                    if filtered_cookies:
                        jar = Cookies()
                        for c in filtered_cookies:
                            name = c.get("name")
                            value = c.get("value")
                            if not name or not value:
                                continue
                            jar.set(
                                name,
                                value,
                                domain=c.get("domain") or ".google.com",
                                path=c.get("path") or "/",
                                secure=bool(c.get("secure", False)),
                            )
                        c_inst.cookies = jar
                        if clear_cache:
                            try:
                                from gemini_webapi.utils.rotate_1psidts import clear_cookies_cache
                                clear_cookies_cache(c_inst.cookies)
                            except Exception:
                                pass
                    return c_inst

                # Tuần tự hóa khởi tạo / xoay cookie theo từng tài khoản
                last_err = None
                client = None
                async with self._get_account_lock(self._account_hash):
                    for attempt in range(3):
                        cand_client = None
                        phase_box = {"phase": "cookie_token"}
                        try:
                            cand_client = _make_client(clear_cache=bool(force_refresh or attempt > 0))
                            _attach_fast_init_rpc(
                                cand_client, phase_box, float(CLIENT_INIT_RPC_TIMEOUT_SEC)
                            )
                            skip_scan = bool(psid and attempt < 2)
                            tok = _SKIP_UPSTREAM_SYNC_BROWSER_SCAN.set(skip_scan)
                            try:
                                await asyncio.wait_for(
                                    cand_client.init(timeout=int(CLIENT_GENERATION_TIMEOUT_SEC)),
                                    timeout=float(CLIENT_INIT_TIMEOUT_SEC),
                                )
                            except (asyncio.TimeoutError, TimeoutError, GeminiTimeoutError) as te:
                                raise GeminiTimeoutError(
                                    f"TimeoutError: Khởi tạo phiên Gemini Web vượt quá "
                                    f"{float(CLIENT_INIT_TIMEOUT_SEC):.0f}s (pha: {phase_box['phase']}). "
                                    "Hãy kiểm tra kết nối mạng hoặc bấm Làm mới."
                                ) from te
                            finally:
                                _SKIP_UPSTREAM_SYNC_BROWSER_SCAN.reset(tok)
                            if hasattr(cand_client, "watchdog_timeout"):
                                cand_client.watchdog_timeout = WEB_STREAM_WATCHDOG_SEC
                            acc_name = getattr(getattr(cand_client, "account_status", None), "name", "")
                            c_src = str(getattr(cand_client, "_cookie_source", "") or "")
                            if acc_name == "UNAUTHENTICATED" or c_src == "Guest":
                                if getattr(cand_client, "cookies", None) is not None:
                                    try:
                                        from gemini_webapi.utils.rotate_1psidts import clear_cookies_cache
                                        clear_cookies_cache(cand_client.cookies)
                                    except Exception:
                                        pass
                                self.invalidate_cookie_cache()
                                raise RuntimeError(
                                    "Phiên đăng nhập Google Gemini Web trên trình duyệt đã hết hạn hoặc chưa xác thực. "
                                    f"Hãy mở {GEMINI_WEB_LOGIN_URL} trên trình duyệt (Edge/Chrome/Firefox), "
                                    "đăng nhập lại rồi bấm Kết nối lại / Làm mới."
                                )
                            client = cand_client
                            self._client = client
                            self._cookie_cache_dirty = False
                            last_err = None
                            break
                        except Exception as e:
                            last_err = e
                            is_auth_err = isinstance(e, AuthError) or _is_auth_failure_exception(e)
                            if is_auth_err:
                                if cand_client is not None and getattr(cand_client, "cookies", None) is not None:
                                    try:
                                        from gemini_webapi.utils.rotate_1psidts import clear_cookies_cache
                                        clear_cookies_cache(cand_client.cookies)
                                    except Exception:
                                        pass
                                self.invalidate_cookie_cache()
                            if cand_client is not None:
                                try:
                                    await asyncio.wait_for(cand_client.close(), timeout=3.0)
                                except Exception:
                                    pass
                            if is_auth_err:
                                break
                            if attempt < 2:
                                await asyncio.sleep(1.0 * (attempt + 1))

                if last_err is not None or client is None:
                    raise last_err or RuntimeError("Không thể khởi tạo GeminiClient")

                now_init = time.monotonic()
                self._client_created_at = now_init
                self._client_last_used_at = now_init
                self._client_turns_count = 0
                if not used_mem_cookie_cache or self._client_cookie_checked_at <= 0.0:
                    self._client_cookie_checked_at = now_init

                try:
                    models = client.list_models()
                    if models:
                        self._available_models = [m.model_name for m in models]
                except Exception:
                    pass

                if preserved_sessions:
                    rebound: Dict[str, Any] = {}
                    for sid, (old_meta, old_model) in preserved_sessions.items():
                        if old_model is None and self._session_model_tags.get(sid):
                            old_model = self._resolve_model(client, self._session_model_tags[sid])
                        rebound[sid] = client.start_chat(metadata=old_meta, model=old_model)
                    self._sessions = rebound

                if getattr(self._client, "usage_info", None) or getattr(self._client, "_degraded_rpc", False):
                    self._snapshot_status_from_client(self._client)

                return self._client
        finally:
            self._init_in_progress = max(0, self._init_in_progress - 1)

    def _snapshot_status_from_client(self, client: Any) -> Dict[str, Any]:
        quotas_info: Dict[str, Any] = {}
        if hasattr(client, "quotas") and client.quotas:
            for k, v in client.quotas.items():
                if isinstance(v, dict):
                    quotas_info[k] = {
                        "remaining": v.get("remaining"),
                        "total": v.get("total"),
                        "reset_time": str(v.get("reset_time")),
                    }
                else:
                    quotas_info[k] = {
                        "remaining": getattr(v, "remaining", None),
                        "total": getattr(v, "total", None),
                        "reset_time": str(getattr(v, "reset_time", None)),
                    }

        abuse_status = getattr(client, "abuse_status", "clean")
        ui = getattr(client, "usage_info", None) or {}
        tier_raw = (ui.get("tier") or {}).get("label") or ""
        tier_map = {
            "PRO": "Google AI Pro",
            "ULTRA": "Google AI Ultra",
            "FREE": "Google AI Free",
            "PLUS": "Google AI Plus",
        }
        tier_label = tier_map.get(str(tier_raw).upper(), tier_raw or "Google Gemini Web")

        def _norm_window(w: Any) -> Dict[str, Any]:
            if not isinstance(w, dict) or not w:
                return {}
            used_pct = w.get("usage_percentage")
            left_pct = (
                max(0, min(100, 100 - int(used_pct)))
                if isinstance(used_pct, (int, float))
                else None
            )
            return {
                "left_pct": left_pct,
                "used_pct": used_pct,
                "remaining_credits": w.get("remaining_credits"),
                "reset_at": w.get("reset_at"),
            }

        usage_summary = {
            "tier_label": tier_label,
            "current_5h": _norm_window(ui.get("current_5h") or {}),
            "weekly": _norm_window(ui.get("weekly") or {}),
            "ai_credits_remaining": ui.get("ai_credits_remaining"),
        }

        result: Dict[str, Any] = {
            "status": "connected",
            "auth_source": self._auth_source,
            "abuse_status": abuse_status,
            "quotas": quotas_info,
            "available_models": self._available_models,
            "default_model": get_default_model(),
            "usage_summary": usage_summary,
            "degraded_models": self.list_degraded_models(),
            "circuit_breakers": self.get_circuit_breaker_summary(),
            "degraded_rpc": bool(getattr(client, "_degraded_rpc", False)),
        }
        if ui:
            result["usage_info"] = ui
        self._status_cache = dict(result)
        self._status_cache_ts = time.monotonic()
        self._status_cache_acct = self._account_hash
        return result

    async def get_status(
        self,
        force_refresh: bool = False,
        wait_timeout: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        Lấy thông tin trạng thái tài khoản, quota (cache TTL ngắn), circuit breaker và model khả dụng.
        Khi `wait_timeout` được truyền và `init_client` đang chạy chậm, trả nhanh trạng thái
        `initializing` (hoặc cache cũ) để không chặn UI.
        """
        if (
            not force_refresh
            and self._status_cache is not None
            and self._status_cache_acct == self._account_hash
            and (time.monotonic() - self._status_cache_ts) < STATUS_CACHE_TTL_SEC
            and self._client is not None
            and bool(getattr(self._client, "_running", False))
        ):
            cached = dict(self._status_cache)
            cached["degraded_models"] = self.list_degraded_models()
            cached["circuit_breakers"] = self.get_circuit_breaker_summary()
            return cached

        if not force_refresh and (self._lock.locked() or self._init_in_progress > 0):
            if self._status_cache is not None:
                cached = dict(self._status_cache)
                cached["initializing"] = True
                cached["degraded_models"] = self.list_degraded_models()
                cached["circuit_breakers"] = self.get_circuit_breaker_summary()
                return cached
            if wait_timeout is not None and wait_timeout > 0:
                init_task = asyncio.create_task(
                    self.init_client(force_refresh=False, refresh_cookies=False)
                )

                def _consume_bg_err(t: asyncio.Task) -> None:
                    if not t.cancelled():
                        try:
                            t.exception()
                        except BaseException:
                            pass

                init_task.add_done_callback(_consume_bg_err)
                try:
                    client = await asyncio.wait_for(
                        asyncio.shield(init_task), timeout=float(wait_timeout)
                    )
                    return self._snapshot_status_from_client(client)
                except (asyncio.TimeoutError, TimeoutError):
                    if not init_task.done():
                        return {
                            "status": "initializing",
                            "initializing": True,
                            "auth_source": self._auth_source,
                            "abuse_status": "clean",
                            "quotas": {},
                            "available_models": list(self._available_models),
                            "default_model": get_default_model(),
                            "usage_summary": {
                                "tier_label": "Google Gemini Web (Đang khởi tạo...)",
                                "current_5h": {},
                                "weekly": {},
                                "ai_credits_remaining": None,
                            },
                            "degraded_models": self.list_degraded_models(),
                            "circuit_breakers": self.get_circuit_breaker_summary(),
                        }
                    client = init_task.result()
                    return self._snapshot_status_from_client(client)

        if wait_timeout is not None and wait_timeout > 0 and not force_refresh:
            init_task = asyncio.create_task(
                self.init_client(force_refresh=False, refresh_cookies=False)
            )

            def _consume_bg_err2(t: asyncio.Task) -> None:
                if not t.cancelled():
                    try:
                        t.exception()
                    except BaseException:
                        pass

            init_task.add_done_callback(_consume_bg_err2)
            try:
                client = await asyncio.wait_for(
                    asyncio.shield(init_task), timeout=float(wait_timeout)
                )
            except (asyncio.TimeoutError, TimeoutError):
                if not init_task.done():
                    return {
                        "status": "initializing",
                        "initializing": True,
                        "auth_source": self._auth_source,
                        "abuse_status": "clean",
                        "quotas": {},
                        "available_models": list(self._available_models),
                        "default_model": get_default_model(),
                        "usage_summary": {
                            "tier_label": "Google Gemini Web (Đang khởi tạo...)",
                            "current_5h": {},
                            "weekly": {},
                            "ai_credits_remaining": None,
                        },
                        "degraded_models": self.list_degraded_models(),
                        "circuit_breakers": self.get_circuit_breaker_summary(),
                    }
                client = init_task.result()
        else:
            client = await self.init_client(force_refresh=force_refresh, refresh_cookies=force_refresh)

        if (
            not getattr(client, "usage_info", None)
            and not getattr(client, "_degraded_rpc", False)
            and not force_refresh
        ):
            client = await self.init_client(force_refresh=True, refresh_cookies=True)
        return self._snapshot_status_from_client(client)

    def _resolve_model(self, client: GeminiClient, model_name: Optional[str]) -> Optional[Any]:
        """Tìm model phù hợp trong registry của Gemini Web, mặc định tuyệt đối là Gemini 4 Argon."""
        if not model_name:
            model_name = get_default_model()

        def _try_candidates(candidates: List[str]) -> Optional[Any]:
            for cand in candidates:
                try:
                    return client.resolve_model(cand)
                except Exception:
                    continue
            return None

        name_clean = model_name.lower().strip()
        if name_clean in ["auto", "default", "gemini", "gemini-web", "current", "gemini-4", "gemini 4", "gemini4", "argon", "gemini-argon", "4-argon", "4 argon"]:
            resolved = _try_candidates(["gemini-argon", "gemini-tự-động", "gemini-auto", "auto"])
            if resolved is not None:
                return resolved
            try:
                models = client.list_models() or []
            except Exception:
                models = []
            for m in models:
                m_name = str(getattr(m, "model_name", "") or "").lower()
                m_desc = str(getattr(m, "description", "") or "").lower()
                hay = f"{m_name} {m_desc}"
                if any(tok in hay for tok in ("tự-động", "tự động", "auto", "adaptive", "thích ứng")):
                    return m
            return None

        alias_map = {
            "gemini-4": ["gemini-argon"],
            "gemini 4": ["gemini-argon"],
            "gemini4": ["gemini-argon"],
            "gemini-4-argon": ["gemini-argon"],
            "4-argon": ["gemini-argon"],
            "4 argon": ["gemini-argon"],
            "argon": ["gemini-argon"],
            "neon": ["gemini-neon"],
            "gemini-neon": ["gemini-neon"],
            "helium": ["gemini-helium"],
            "gemini-helium": ["gemini-helium"],
            "gemini-tự-động": ["gemini-tự-động"],
            "gemini-3.8-flash": ["gemini-flash"],
            "gemini-flash": ["gemini-flash"],
            "flash": ["gemini-flash"],
            "gemini-3.1-pro": ["gemini-pro"],
            "gemini-pro": ["gemini-pro"],
            "pro": ["gemini-pro"],
            "gemini-flash-lite": ["gemini-flash-lite"],
            "flash-lite": ["gemini-flash-lite"],
            "gpt-4": ["gemini-argon"],
            "gpt-4o": ["gemini-flash"],
            "claude-3-5-sonnet": ["gemini-argon"],
        }
        candidates = alias_map.get(name_clean, [name_clean])
        return _try_candidates(candidates)

    async def generate(
        self,
        prompt: str,
        model: Optional[str] = None,
        extended_thinking: Optional[bool] = None,
        files: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        """
        Tạo phản hồi hoàn chỉnh từ Gemini Web (mặc định Gemini 4 High - Extended Thinking).
        """
        if extended_thinking is None:
            extended_thinking = get_default_extended_thinking()

        last_err = None
        req_model = model or get_default_model()
        is_specific = _is_specific_model(req_model)
        effective_model = req_model
        fallback_from: Optional[str] = None
        if is_specific:
            allowed, _ = self.acquire_model_slot(req_model)
            if not allowed:
                fallback_from = req_model
                effective_model = "auto"

        for attempt in range(3):
            client = None
            try:
                if attempt == 0:
                    client = await self.ensure_healthy_client()
                else:
                    client = await self.init_client(force_refresh=True, refresh_cookies=False)
                _apply_turn_watchdog(client, bool(extended_thinking))
                resolved_model = self._resolve_model(client, effective_model)
                stream_fn = getattr(client, "generate_content_stream", None)
                s_factory = (
                    (lambda: stream_fn(prompt=prompt, model=resolved_model, extended_thinking=extended_thinking, files=files))
                    if callable(stream_fn)
                    else None
                )
                c_factory = lambda: client.generate_content(
                    prompt=prompt,
                    model=resolved_model,
                    extended_thinking=extended_thinking,
                    files=files,
                )
                try:
                    try:
                        response = await self._run_streaming_or_bounded(
                            client,
                            stream_factory=s_factory,
                            coro_factory=c_factory,
                            ttft_sec=_model_ttft_timeout(effective_model),
                            total_sec=TOTAL_TURN_TIMEOUT_SEC,
                            reject_canned_refusal=is_specific and not fallback_from,
                        )
                    except Exception as exc:
                        if s_factory is not None and is_transient_network_error(exc):
                            client = await self.init_client(force_refresh=True, refresh_cookies=False)
                            _apply_turn_watchdog(client, bool(extended_thinking))
                            resolved_model = self._resolve_model(client, effective_model)
                            ns_cf = lambda: client.generate_content(
                                prompt=prompt,
                                model=resolved_model,
                                extended_thinking=extended_thinking,
                                files=files,
                            )
                            response = await self._run_streaming_or_bounded(
                                client,
                                stream_factory=None,
                                coro_factory=ns_cf,
                                ttft_sec=None,
                                total_sec=TOTAL_TURN_TIMEOUT_SEC,
                                reject_canned_refusal=is_specific and not fallback_from,
                            )
                        else:
                            raise
                    if is_specific and not fallback_from and _is_upstream_canned_refusal(response):
                        raise _UpstreamRefusalError(
                            f"Model {req_model} returned upstream canned refusal"
                        )
                    if is_specific and not fallback_from:
                        self.record_model_success(req_model)
                except (TimeoutError, GeminiTimeoutError, _UpstreamRefusalError, ModelInvalidError) as exc:
                    if _is_auth_failure_exception(exc):
                        self.invalidate_cookie_cache()
                        raise
                    if not _is_specific_model(effective_model):
                        raise
                    reason = (
                        "upstream_refusal"
                        if isinstance(exc, _UpstreamRefusalError)
                        else (
                            "ttft_timeout"
                            if isinstance(exc, (TimeoutError, GeminiTimeoutError))
                            else type(exc).__name__.lower()
                        )
                    )
                    self.mark_model_degraded(effective_model, reason=reason)
                    fallback_from = req_model
                    effective_model = "auto"
                    client = await self.init_client(force_refresh=True, refresh_cookies=False)
                    _apply_turn_watchdog(client, bool(extended_thinking))
                    resolved_model = self._resolve_model(client, "auto")
                    fb_stream = getattr(client, "generate_content_stream", None)
                    fb_sf = (
                        (lambda: fb_stream(prompt=prompt, model=resolved_model, extended_thinking=extended_thinking, files=files))
                        if callable(fb_stream)
                        else None
                    )
                    fb_cf = lambda: client.generate_content(
                        prompt=prompt,
                        model=resolved_model,
                        extended_thinking=extended_thinking,
                        files=files,
                    )
                    response = await self._run_streaming_or_bounded(
                        client,
                        stream_factory=fb_sf,
                        coro_factory=fb_cf,
                        ttft_sec=AUTO_TTFT_TIMEOUT_SEC,
                        total_sec=TOTAL_TURN_TIMEOUT_SEC,
                    )
                res_payload: Dict[str, Any] = {
                    "text": _clean_model_response_text(response.text),
                    "model": effective_model,
                    "images": [getattr(img, "url", "") for img in (getattr(response, "images", None) or [])],
                    "thoughts": getattr(response, "thoughts", None),
                    "citations": _serialize_citations(response),
                }
                if fallback_from:
                    res_payload["fallback_from"] = fallback_from
                if self._client is not None and getattr(self._client, "_running", False) and getattr(self._client, "usage_info", None):
                    self._snapshot_status_from_client(self._client)
                return res_payload
            except (AuthError, TemporarilyBlockedError) as e:
                if _is_auth_failure_exception(e):
                    self.invalidate_cookie_cache()
                raise
            except Exception as e:
                if _is_auth_failure_exception(e):
                    self.invalidate_cookie_cache()
                    raise
                last_err = e
                if attempt < 2:
                    await asyncio.sleep(1.5 * (attempt + 1))

        raise last_err

    async def generate_stream(
        self,
        prompt: str,
        model: Optional[str] = None,
        extended_thinking: Optional[bool] = None,
        files: Optional[List[Any]] = None,
    ) -> AsyncGenerator[str, None]:
        """
        Stream từng mẩu phản hồi (token delta) từ Gemini Web.
        """
        if extended_thinking is None:
            extended_thinking = get_default_extended_thinking()

        client = await self.ensure_healthy_client()
        _apply_turn_watchdog(client, bool(extended_thinking))
        resolved_model = self._resolve_model(client, model)

        last_length = 0
        self._inflight_turns += 1
        self._client_last_used_at = time.monotonic()
        try:
            async for chunk in client.generate_content_stream(
                prompt=prompt,
                model=resolved_model,
                extended_thinking=extended_thinking,
                files=files,
            ):
                current_text = chunk.text or ""
                if len(current_text) > last_length:
                    delta = current_text[last_length:]
                    last_length = len(current_text)
                    yield delta
        finally:
            self._inflight_turns = max(0, self._inflight_turns - 1)
            self._client_last_used_at = time.monotonic()
            self._client_turns_count += 1

    async def create_ephemeral_chat(
        self,
        model: Optional[str] = None,
    ) -> EphemeralChatHandle:
        """Tạo ChatSession tạm thời cho một lượt hỏi (không lưu vào `self._sessions`)."""
        req_model = model or get_default_model()
        client = await self.ensure_healthy_client()
        eff_label = "auto" if (_is_specific_model(req_model) and self.is_model_degraded(req_model)) else req_model
        resolved_model = self._resolve_model(client, eff_label)
        chat_session = client.start_chat(model=resolved_model)
        return EphemeralChatHandle(
            chat_session,
            eff_label,
            bridge_ref=self,
            client_obj=client,
            requested_model=req_model,
        )

    async def chat(
        self,
        message: str,
        session_id: str = "default",
        model: Optional[str] = None,
        extended_thinking: Optional[bool] = None,
        expected_generation: Optional[int] = None,
        cancel_event: Optional[asyncio.Event] = None,
        stream_progress_cb: Optional[Callable[[int, bool], None]] = None,
        stream_chunk_cb: Optional[Callable[[str, Optional[str]], None]] = None,
        fallback_message: Optional[str] = None,
        files: Optional[List[Any]] = None,
    ) -> Dict[str, Any]:
        """
        Gửi tin nhắn trong phiên hội thoại nhiều lượt với Circuit Breaker, TTFT streaming timeout
        và cô lập metadata theo từng lần thử (chỉ commit khi thành công).
        """
        if extended_thinking is None:
            extended_thinking = get_default_extended_thinking()

        def _aborted_payload(model_val: Any) -> Dict[str, Any]:
            return {
                "aborted_by_reset": True,
                "text": "",
                "session_id": session_id,
                "model": model_val,
                "images": [],
                "thoughts": None,
                "citations": [],
            }

        def _make_session_factories(sess_obj: Any, msg_text: Optional[str] = None):
            use_text = message if msg_text is None else msg_text
            call_kwargs: Dict[str, Any] = {
                "prompt": use_text,
                "extended_thinking": extended_thinking,
            }
            if files:
                call_kwargs["files"] = files
            s_fn = getattr(sess_obj, "send_message_stream", None)
            sf = (
                (lambda: s_fn(**call_kwargs))
                if callable(s_fn)
                else None
            )
            cf = lambda: sess_obj.send_message(**call_kwargs)
            return sf, cf

        session_lock = self.get_session_lock(session_id)
        async with session_lock:
            if (
                expected_generation is not None
                and self.get_session_generation(session_id) != expected_generation
            ):
                return _aborted_payload(model or get_default_model())

            req_model = model or get_default_model()
            is_specific = _is_specific_model(model)
            fallback_from: Optional[str] = None
            target_model_name = req_model
            if is_specific:
                allowed, _ = self.acquire_model_slot(model)
                if not allowed:
                    fallback_from = model
                    target_model_name = "auto"

            client = await self.ensure_healthy_client()
            _apply_turn_watchdog(client, bool(extended_thinking))
            resolved_model = self._resolve_model(client, target_model_name)

            async with self._lock:
                cur_gen = self._session_generations.get(session_id, 0)
                if expected_generation is not None and cur_gen != expected_generation:
                    return _aborted_payload(resolved_model)
                gen_at_start = cur_gen
                existing_sess = self._sessions.get(session_id)
                prior_meta_raw = copy.deepcopy(list(getattr(existing_sess, "metadata", None) or []))
                prior_meta = prior_meta_raw if (prior_meta_raw and prior_meta_raw[0]) else None
                prev_tag = self._session_model_tags.get(session_id, "")
                cur_tag = "auto" if not _is_specific_model(target_model_name) else target_model_name.strip().lower()
                is_streaming_sess = callable(getattr(existing_sess, "send_message_stream", None))
                # Trên session thực (streaming), nếu đổi họ model thì bắt đầu metadata sạch để tránh MODEL_INCONSISTENT
                if is_streaming_sess and prev_tag and prev_tag != cur_tag:
                    attempt_meta = None
                else:
                    attempt_meta = prior_meta

            # Layer 1 & Layer 3: Post-Turn Deferred Epoch Rollover (không cuộn giữa vòng lặp tool)
            force_epoch_rollover, rollover_prefix = self._web_budget.prepare_outgoing_turn(
                session_id, message
            )
            if force_epoch_rollover:
                attempt_meta = None
                effective_message = f"{rollover_prefix}\n\n{message}" if rollover_prefix else message
                effective_fallback = (
                    f"{rollover_prefix}\n\n{fallback_message}"
                    if (rollover_prefix and fallback_message)
                    else (fallback_message or effective_message)
                )
            else:
                effective_message = message
                effective_fallback = fallback_message

            started_fresh_non_rollover = attempt_meta is None and not force_epoch_rollover

            # Cô lập metadata theo từng lần thử: KHÔNG ghi vào self._sessions cho tới khi hoàn tất hợp lệ
            attempt_session = client.start_chat(metadata=attempt_meta, model=resolved_model)
            if resolved_model is not None or fallback_from is not None:
                attempt_session.model = resolved_model

            salvage_cid = str(attempt_meta[0]).strip() if (attempt_meta and attempt_meta[0]) else ""
            prev_rcid = (
                str(attempt_meta[2]).strip()
                if (attempt_meta and len(attempt_meta) > 2 and attempt_meta[2])
                else ""
            )

            sf, cf = _make_session_factories(
                attempt_session,
                effective_fallback
                if (attempt_meta is None and effective_fallback and not force_epoch_rollover)
                else effective_message,
            )
            try:
                try:
                    response = await self._run_streaming_or_bounded(
                        client,
                        stream_factory=sf,
                        coro_factory=cf,
                        ttft_sec=_model_ttft_timeout(target_model_name),
                        total_sec=TOTAL_TURN_TIMEOUT_SEC,
                        cancel_event=cancel_event,
                        stream_progress_cb=stream_progress_cb,
                        stream_chunk_cb=stream_chunk_cb,
                        salvage_cid=salvage_cid,
                        prev_rcid=prev_rcid,
                        session_obj=attempt_session,
                        reject_canned_refusal=is_specific and fallback_from is None,
                    )
                except Exception as exc:
                    if attempt_meta and _is_model_inconsistent_error(exc):
                        attempt_meta = None
                        started_fresh_non_rollover = True
                        attempt_session = client.start_chat(metadata=None, model=resolved_model)
                        if resolved_model is not None or fallback_from is not None:
                            attempt_session.model = resolved_model
                        sf_r, cf_r = _make_session_factories(attempt_session, effective_fallback or effective_message)
                        response = await self._run_streaming_or_bounded(
                            client,
                            stream_factory=sf_r,
                            coro_factory=cf_r,
                            ttft_sec=_model_ttft_timeout(target_model_name),
                            total_sec=TOTAL_TURN_TIMEOUT_SEC,
                            cancel_event=cancel_event,
                            stream_progress_cb=stream_progress_cb,
                            stream_chunk_cb=stream_chunk_cb,
                            session_obj=attempt_session,
                            reject_canned_refusal=is_specific and fallback_from is None,
                        )
                    elif (
                        sf is not None
                        and is_transient_network_error(exc)
                        and callable(getattr(attempt_session, "send_message", None))
                    ):
                        if cancel_event is not None and cancel_event.is_set():
                            raise asyncio.CancelledError("Chat cancelled")
                        client = await self.init_client(force_refresh=True, refresh_cookies=False)
                        _apply_turn_watchdog(client, bool(extended_thinking))
                        retry_resolved = self._resolve_model(client, target_model_name)
                        async with self._lock:
                            cur_gen_mid = self._session_generations.get(session_id, 0)
                            if cur_gen_mid != gen_at_start or (
                                expected_generation is not None and cur_gen_mid != expected_generation
                            ):
                                return _aborted_payload(retry_resolved)
                        # Giữ nguyên attempt_meta khi phục hồi đứt stream sang non-streaming!
                        attempt_session = client.start_chat(metadata=attempt_meta, model=retry_resolved)
                        if retry_resolved is not None or fallback_from is not None:
                            attempt_session.model = retry_resolved
                        use_msg = (
                            effective_fallback
                            if (attempt_meta is None and effective_fallback and not force_epoch_rollover)
                            else effective_message
                        )
                        _, cf_ns = _make_session_factories(attempt_session, use_msg)
                        response = await self._run_streaming_or_bounded(
                            client,
                            stream_factory=None,
                            coro_factory=cf_ns,
                            ttft_sec=None,
                            total_sec=TOTAL_TURN_TIMEOUT_SEC,
                            cancel_event=cancel_event,
                            stream_progress_cb=stream_progress_cb,
                            stream_chunk_cb=stream_chunk_cb,
                            session_obj=attempt_session,
                            reject_canned_refusal=is_specific and fallback_from is None,
                        )
                    else:
                        raise
                if is_specific and fallback_from is None and _is_upstream_canned_refusal(response):
                    raise _UpstreamRefusalError(
                        f"Model {req_model} returned upstream canned refusal"
                    )
                if is_specific and fallback_from is None:
                    self.record_model_success(model)
            except _TURN_EXCEPTION_TYPES as exc:
                if cancel_event is not None and cancel_event.is_set():
                    raise asyncio.CancelledError("Chat cancelled")
                if isinstance(exc, (AuthError, TemporarilyBlockedError)) or _is_auth_failure_exception(exc):
                    if _is_auth_failure_exception(exc):
                        self.invalidate_cookie_cache()
                    raise
                if not is_specific or fallback_from is not None:
                    # Khi không dùng streaming (sf is None), để _call_bridge_chat xử lý retry + UI notification
                    if sf is None and is_transient_network_error(exc):
                        raise
                    if isinstance(exc, APIError) and is_transient_network_error(exc):
                        client = await self.init_client(force_refresh=True, refresh_cookies=False)
                        _apply_turn_watchdog(client, bool(extended_thinking))
                        retry_resolved = self._resolve_model(client, target_model_name)
                        async with self._lock:
                            cur_gen_mid = self._session_generations.get(session_id, 0)
                            if cur_gen_mid != gen_at_start or (
                                expected_generation is not None and cur_gen_mid != expected_generation
                            ):
                                return _aborted_payload(retry_resolved)
                        attempt_session = client.start_chat(metadata=attempt_meta, model=retry_resolved)
                        if retry_resolved is not None or fallback_from is not None:
                            attempt_session.model = retry_resolved
                        use_msg = (
                            effective_fallback
                            if (attempt_meta is None and effective_fallback and not force_epoch_rollover)
                            else effective_message
                        )
                        _, cf_ns = _make_session_factories(attempt_session, use_msg)
                        response = await self._run_streaming_or_bounded(
                            client,
                            stream_factory=None,
                            coro_factory=cf_ns,
                            ttft_sec=None,
                            total_sec=TOTAL_TURN_TIMEOUT_SEC,
                            cancel_event=cancel_event,
                            stream_progress_cb=stream_progress_cb,
                            stream_chunk_cb=stream_chunk_cb,
                            session_obj=attempt_session,
                        )
                    else:
                        raise
                else:
                    if (
                        sf is None
                        and is_transient_network_error(exc)
                        and not isinstance(exc, (GeminiTimeoutError, TimeoutError))
                    ):
                        raise
                    reason = (
                        "upstream_refusal"
                        if isinstance(exc, _UpstreamRefusalError)
                        else (
                            "ttft_timeout"
                            if isinstance(exc, (TimeoutError, GeminiTimeoutError))
                            else type(exc).__name__.lower()
                        )
                    )
                    self.mark_model_degraded(model, reason=reason)
                    fallback_from = model
                    target_model_name = "auto"
                    cur_tag = "auto"
                    started_fresh_non_rollover = True
                    client = await self.init_client(force_refresh=True, refresh_cookies=False)
                    _apply_turn_watchdog(client, bool(extended_thinking))
                    auto_resolved = self._resolve_model(client, "auto")
                    async with self._lock:
                        cur_gen_mid = self._session_generations.get(session_id, 0)
                        if cur_gen_mid != gen_at_start or (
                            expected_generation is not None and cur_gen_mid != expected_generation
                        ):
                            return _aborted_payload(auto_resolved)
                    attempt_session = client.start_chat(metadata=None, model=auto_resolved)
                    attempt_session.model = auto_resolved
                    sf_fb, cf_fb = _make_session_factories(attempt_session, effective_fallback or effective_message)
                    response = await self._run_streaming_or_bounded(
                        client,
                        stream_factory=sf_fb,
                        coro_factory=cf_fb,
                        ttft_sec=AUTO_TTFT_TIMEOUT_SEC,
                        total_sec=TOTAL_TURN_TIMEOUT_SEC,
                        cancel_event=cancel_event,
                        stream_progress_cb=stream_progress_cb,
                        stream_chunk_cb=stream_chunk_cb,
                        session_obj=attempt_session,
                    )

            async with self._lock:
                cur_gen_after = self._session_generations.get(session_id, 0)
                if cur_gen_after != gen_at_start or (
                    expected_generation is not None and cur_gen_after != expected_generation
                ):
                    if self._sessions.get(session_id) is attempt_session:
                        self._sessions.pop(session_id, None)
                    return _aborted_payload(resolved_model)
                # Commit session & đồng bộ ngược vào tham chiếu cũ nếu có
                self._sessions[session_id] = attempt_session
                self._session_model_tags[session_id] = cur_tag
                if existing_sess is not None and existing_sess is not attempt_session:
                    existing_sess.model = attempt_session.model
                    new_meta = getattr(attempt_session, "metadata", None)
                    if new_meta:
                        existing_sess.metadata = list(new_meta)

        raw_resp_txt = str(getattr(response, "text", "") or "")
        clean_txt = _clean_model_response_text(raw_resp_txt)
        sent_txt = (
            effective_fallback
            if (attempt_meta is None and effective_fallback and not force_epoch_rollover)
            else effective_message
        )
        budget_info = self._web_budget.record_turn_success(
            session_id,
            sent_message=sent_txt,
            raw_user_message=message,
            raw_response_text=raw_resp_txt,
            clean_reply_text=clean_txt,
            forced_fresh_epoch=force_epoch_rollover,
            external_fresh_session=started_fresh_non_rollover,
        )

        result: Dict[str, Any] = {
            "text": clean_txt,
            "session_id": session_id,
            "model": target_model_name if fallback_from else (model or get_default_model()),
            "images": [getattr(img, "url", "") for img in (getattr(response, "images", None) or [])],
            "thoughts": getattr(response, "thoughts", None),
            "citations": _serialize_citations(response),
            "web_context_health": budget_info,
            "epoch_rolled_over": bool(force_epoch_rollover),
        }
        if fallback_from:
            result["fallback_from"] = fallback_from
        if self._client is not None and getattr(self._client, "_running", False) and getattr(self._client, "usage_info", None):
            self._snapshot_status_from_client(self._client)
        return result

    def get_session_checkpoint(self, session_id: str) -> Dict[str, Any]:
        """Chụp trạng thái checkpoint `[cid, rid, rcid]` + model_tag + synced_step của phiên chat."""
        sess = self._sessions.get(session_id)
        meta_raw = copy.deepcopy(list(getattr(sess, "metadata", None) or [])) if sess is not None else []
        meta = meta_raw if (meta_raw and meta_raw[0]) else []
        return {
            "session_metadata": meta,
            "session_model_tag": self._session_model_tags.get(session_id, ""),
            "synced_step": self._synced_steps.get(session_id),
        }

    async def restore_session_checkpoint(
        self,
        session_id: str,
        checkpoint: Optional[Dict[str, Any]],
    ) -> None:
        """
        Khôi phục chính xác `ChatSession` của phiên về checkpoint trước đó (hoặc xóa sạch
        nếu hoàn tác về đầu phiên / hoàn tác lượt cũ không có metadata).
        """
        async with self._lock:
            self._session_generations[session_id] = (
                self._session_generations.get(session_id, 0) + 1
            )
            if not checkpoint or not isinstance(checkpoint, dict):
                self._sessions.pop(session_id, None)
                self._session_model_tags.pop(session_id, None)
                self._synced_steps.pop(session_id, None)
                self._web_budget.reset(session_id)
                return

            raw_meta = checkpoint.get("session_metadata")
            meta = list(raw_meta) if (isinstance(raw_meta, list) and raw_meta and raw_meta[0]) else []
            model_tag = str(checkpoint.get("session_model_tag") or "").strip()
            synced_step = checkpoint.get("synced_step")

            if meta:
                if synced_step is not None:
                    self._synced_steps[session_id] = int(synced_step)
                else:
                    self._synced_steps.pop(session_id, None)
                if model_tag:
                    self._session_model_tags[session_id] = model_tag
                else:
                    self._session_model_tags.pop(session_id, None)

                if self._client is not None and bool(getattr(self._client, "_running", False)):
                    resolved = self._resolve_model(self._client, model_tag or "auto")
                    sess = self._client.start_chat(metadata=list(meta), model=resolved)
                    sess.model = resolved
                    self._sessions[session_id] = sess
                else:
                    self._sessions[session_id] = _DeferredChatCheckpoint(
                        metadata=list(meta), model=None
                    )
            else:
                self._sessions.pop(session_id, None)
                self._session_model_tags.pop(session_id, None)
                self._synced_steps.pop(session_id, None)
                self._web_budget.reset(session_id)

    async def reset_session(self, session_id: str = "default") -> bool:
        """Đặt lại phiên hội thoại và tăng bộ đếm thế hệ để hủy ghi kết quả in-flight."""
        async with self._lock:
            self._session_generations[session_id] = (
                self._session_generations.get(session_id, 0) + 1
            )
            self._synced_steps.pop(session_id, None)
            self._session_model_tags.pop(session_id, None)
            self._web_budget.reset(session_id)
            if session_id in self._sessions:
                del self._sessions[session_id]
                return True
            return False

    async def list_remote_chats(self, limit: int = 25) -> List[Dict[str, Any]]:
        """Lấy danh sách lịch sử hội thoại trên tài khoản gemini.google.com/app."""
        client = await self.ensure_healthy_client()
        self._inflight_turns += 1
        self._client_last_used_at = time.monotonic()
        try:
            fetch_fn = getattr(client, "_fetch_recent_chats", None)
            if callable(fetch_fn):
                try:
                    await asyncio.wait_for(
                        fetch_fn(recent=max(13, min(int(limit), 40))), timeout=15.0
                    )
                except Exception:
                    pass
            list_fn = getattr(client, "list_chats", None)
            raw = list_fn() if callable(list_fn) else []
            out: List[Dict[str, Any]] = []
            for c in raw or []:
                cid = str(getattr(c, "cid", "") or "").strip()
                if not cid:
                    continue
                ts = float(getattr(c, "timestamp", 0.0) or 0.0)
                out.append(
                    {
                        "cid": cid,
                        "title": str(getattr(c, "title", "") or cid),
                        "is_pinned": bool(getattr(c, "is_pinned", False)),
                        "timestamp": ts,
                        "updated_label": _format_rel_time_vi(ts),
                    }
                )
            out.sort(key=lambda x: (not x["is_pinned"], -x["timestamp"]))
            return out
        finally:
            self._inflight_turns = max(0, self._inflight_turns - 1)
            self._client_last_used_at = time.monotonic()

    async def read_remote_chat(self, cid: str, limit: int = 12) -> Dict[str, Any]:
        """Đọc chi tiết chỉ-đọc 1 cuộc trò chuyện trên gemini.google.com/app."""
        clean_cid = (cid or "").strip()
        if not clean_cid.startswith("c_"):
            return {"ok": False, "cid": clean_cid, "error": "Mã cuộc trò chuyện Gemini Web không hợp lệ."}
        try:
            client = await self.ensure_healthy_client()
        except (asyncio.TimeoutError, TimeoutError, GeminiTimeoutError):
            return {
                "ok": False,
                "cid": clean_cid,
                "retryable": True,
                "error": (
                    f"TimeoutError: Kết nối lại Gemini Web vượt quá thời gian chờ "
                    f"({float(CLIENT_INIT_TIMEOUT_SEC):.0f}s). Vui lòng thử lại."
                ),
            }
        read_fn = getattr(client, "read_chat", None)
        if not callable(read_fn):
            return {"ok": False, "cid": clean_cid, "error": "Phiên bản gemini_webapi chưa hỗ trợ read_chat."}
        self._inflight_turns += 1
        self._client_last_used_at = time.monotonic()
        try:
            hist = await asyncio.wait_for(
                read_fn(clean_cid, limit=max(1, min(int(limit), 30))),
                timeout=float(REMOTE_CHAT_READ_TIMEOUT_SEC),
            )
            if hist is None:
                return {"ok": False, "cid": clean_cid, "error": "Không đọc được nội dung cuộc trò chuyện (có thể đã bị xóa)."}
            raw_turns = list(getattr(hist, "turns", None) or [])
            turns_chrono: List[Dict[str, Any]] = []
            for t in reversed(raw_turns):
                role = "user" if getattr(t, "role", "") == "user" else "assistant"
                mo = getattr(t, "model_output", None)
                turns_chrono.append(
                    {
                        "role": role,
                        "text": str(getattr(t, "text", "") or ""),
                        "thoughts": getattr(mo, "thoughts", None) if mo is not None else None,
                    }
                )
            return {"ok": True, "cid": clean_cid, "turns": turns_chrono}
        except (asyncio.TimeoutError, TimeoutError, GeminiTimeoutError):
            return {
                "ok": False,
                "cid": clean_cid,
                "retryable": True,
                "error": (
                    f"TimeoutError: Đọc lịch sử hội thoại Gemini Web vượt quá thời gian chờ "
                    f"({float(REMOTE_CHAT_READ_TIMEOUT_SEC):.0f}s). Vui lòng thử lại."
                ),
            }
        finally:
            self._inflight_turns = max(0, self._inflight_turns - 1)
            self._client_last_used_at = time.monotonic()

    async def delete_remote_chats(self, cids: List[str]) -> Dict[str, Any]:
        """Xóa best-effort một hoặc nhiều cuộc trò chuyện trên gemini.google.com/app."""
        unique_cids: List[str] = []
        seen = set()
        for c in cids or []:
            cs = str(c or "").strip()
            if cs.startswith("c_") and cs not in seen:
                seen.add(cs)
                unique_cids.append(cs)
        if not unique_cids:
            return {"deleted": [], "failed": []}

        deleted: List[str] = []
        failed: List[str] = []
        try:
            client = await self.ensure_healthy_client()
        except Exception:
            return {"deleted": [], "failed": unique_cids}

        del_fn = getattr(client, "delete_chat", None)
        if not callable(del_fn):
            return {"deleted": [], "failed": unique_cids}

        self._inflight_turns += 1
        self._client_last_used_at = time.monotonic()
        try:
            for cs in unique_cids:
                try:
                    await asyncio.wait_for(del_fn(cs), timeout=10.0)
                    deleted.append(cs)
                    rc = getattr(client, "_recent_chats", None)
                    if isinstance(rc, list):
                        client._recent_chats = [x for x in rc if getattr(x, "cid", "") != cs]
                except Exception:
                    failed.append(cs)
            return {"deleted": deleted, "failed": failed}
        finally:
            self._inflight_turns = max(0, self._inflight_turns - 1)
            self._client_last_used_at = time.monotonic()

    async def deep_research(self, topic: str) -> Dict[str, Any]:
        """
        Kích hoạt tính năng Deep Research của Google Gemini Web.
        """
        client = await self.ensure_healthy_client()
        _apply_turn_watchdog(client, True)
        self._inflight_turns += 1
        self._client_last_used_at = time.monotonic()
        try:
            result = await client.deep_research(topic)
            return {
                "topic": topic,
                "result": getattr(result, "text", str(result)),
            }
        finally:
            self._inflight_turns = max(0, self._inflight_turns - 1)
            self._client_last_used_at = time.monotonic()
            self._client_turns_count += 1


# Global singleton instance
bridge = GeminiWebBridge()
