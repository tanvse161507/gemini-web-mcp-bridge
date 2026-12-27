"""
Module lõi quản lý kết nối và phiên làm việc với Google Gemini Web (gemini.google.com/app).
"""

import asyncio
import copy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import AsyncGenerator, Callable, Dict, List, Optional, Any, Tuple
import weakref
from curl_cffi.requests import Cookies
from gemini_webapi import GeminiClient
try:
    from gemini_webapi.exceptions import APIError, ModelInvalidError
except Exception:
    class APIError(Exception):
        pass

    class ModelInvalidError(Exception):
        pass
from gemini2anti.config import (
    get_browser_cookie_list,
    get_gemini_credentials,
    get_default_model,
    get_default_extended_thinking,
    get_proxy,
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

VALID_MODELS = ("auto", "gemini-neon", "gemini-helium")
VALID_THINKING_LEVELS = ("low", "medium", "high")

MODEL_SPECIFIC_TIMEOUT_SEC: float = 25.0
HELIUM_TTFT_TIMEOUT_SEC: Optional[float] = None
HELIUM_TIMEOUT_SEC: Optional[float] = HELIUM_TTFT_TIMEOUT_SEC
AUTO_TTFT_TIMEOUT_SEC: Optional[float] = None
STREAM_CHUNK_IDLE_TIMEOUT_SEC: Optional[float] = None
TOTAL_TURN_TIMEOUT_SEC: Optional[float] = None
HARD_SAFETY_TURN_TIMEOUT_SEC: float = 1800.0
AUTO_TURN_TIMEOUT_SEC: float = 1800.0
CLIENT_GENERATION_TIMEOUT_SEC: float = 1800.0
WEB_STREAM_WATCHDOG_SEC: float = 120.0
MODEL_DEGRADED_COOLDOWN_SEC: float = 180.0
CLIENT_INIT_TIMEOUT_SEC: float = 30.0
STATUS_CACHE_TTL_SEC: float = 45.0
COOKIE_MEM_CACHE_TTL_SEC: float = 60.0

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

DEFAULT_PANEL_PREFS: Dict[str, Any] = {
    "selected_model": "auto",
    "thinking_level": "high",
    "attach_pill": False,
    "sync_transcript": True,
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
    prefs = dict(DEFAULT_PANEL_PREFS)
    data = _read_json_dict(_PANEL_STATE_FILE)
    if data:
        if data.get("selected_model") in VALID_MODELS:
            prefs["selected_model"] = data["selected_model"]
        if data.get("thinking_level") in VALID_THINKING_LEVELS:
            prefs["thinking_level"] = data["thinking_level"]
        if isinstance(data.get("attach_pill"), bool):
            prefs["attach_pill"] = data["attach_pill"]
        if isinstance(data.get("sync_transcript"), bool):
            prefs["sync_transcript"] = data["sync_transcript"]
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
        if isinstance(updates.get("sync_transcript"), bool):
            prefs["sync_transcript"] = updates["sync_transcript"]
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


def load_panel_chat_history(conv_key: str) -> List[Dict[str, Any]]:
    """Đọc lịch sử chat trực tiếp của một phiên hội thoại."""
    with _FILE_THREAD_LOCK:
        all_chats = _read_all_panel_chats()
        items = all_chats.get(conv_key)
        return list(items) if isinstance(items, list) else []


def append_panel_chat_exchange(
    conv_key: str,
    user_msg: Dict[str, Any],
    assistant_msg: Dict[str, Any],
    max_messages: int = 60,
) -> List[Dict[str, Any]]:
    """Lưu thêm 1 cặp hỏi/đáp vào lịch sử chat của phiên (giới hạn max_messages)."""
    with _FILE_THREAD_LOCK:
        all_chats = _read_all_panel_chats()
        cur = list(all_chats.get(conv_key) or [])
        cur.append(user_msg)
        cur.append(assistant_msg)
        if len(cur) > max_messages:
            cur = cur[-max_messages:]
        all_chats[conv_key] = cur
        _write_all_panel_chats(all_chats)
        return cur


def revert_panel_chat_from(
    conv_key: str,
    message_index: int = -1,
    message_ts: int = 0,
    message_text: str = "",
) -> Dict[str, Any]:
    """
    Cắt bỏ tin nhắn `user` mục tiêu cùng toàn bộ các lượt phía sau trong `panel_chats.json`.
    Trả về checkpoint cần khôi phục để đồng bộ ngược lại `ChatSession` của Gemini Web.
    """
    with _FILE_THREAD_LOCK:
        all_chats = _read_all_panel_chats()
        cur = list(all_chats.get(conv_key) or [])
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

        if cut_idx < 0:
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

        if kept:
            all_chats[conv_key] = kept
        else:
            all_chats.pop(conv_key, None)
        _write_all_panel_chats(all_chats)

        return {
            "found": True,
            "cut_idx": cut_idx,
            "kept": kept,
            "removed": removed,
            "target_user": target_user,
            "restore_checkpoint": restore_checkpoint,
        }


def clear_panel_chat_history(conv_key: str) -> None:
    """Xóa lịch sử chat trực tiếp đã lưu của một phiên."""
    with _FILE_THREAD_LOCK:
        all_chats = _read_all_panel_chats()
        if conv_key in all_chats:
            del all_chats[conv_key]
            _write_all_panel_chats(all_chats)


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


async def async_clear_panel_chat_history(conv_key: str) -> None:
    async with get_persist_lock():
        clear_panel_chat_history(conv_key)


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
    ) -> Dict[str, Any]:
        if extended_thinking is None:
            extended_thinking = get_default_extended_thinking()
        effective_label = self.model_label
        fallback_from: Optional[str] = None
        async with self.lock:
            if self._bridge is None:
                response = await self.chat_session.send_message(
                    prompt=prompt,
                    extended_thinking=extended_thinking,
                )
            else:
                req_model = self._requested_model
                is_specific = _is_specific_model(req_model)
                client_obj = self._client
                if is_specific:
                    allowed, _ = self._bridge.acquire_model_slot(req_model)
                else:
                    allowed = True

                def _make_factories(sess_obj: Any):
                    stream_fn = getattr(sess_obj, "send_message_stream", None)
                    s_factory = (
                        (lambda: stream_fn(prompt=prompt, extended_thinking=extended_thinking))
                        if callable(stream_fn)
                        else None
                    )
                    c_factory = lambda: sess_obj.send_message(
                        prompt=prompt, extended_thinking=extended_thinking
                    )
                    return s_factory, c_factory

                if is_specific and not allowed:
                    fallback_from = req_model
                    effective_label = "auto"
                    client_obj = await self._bridge.init_client()
                    self._client = client_obj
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
                    )
                else:
                    try:
                        prior_meta = copy.deepcopy(list(getattr(self.chat_session, "metadata", None) or []))
                        use_meta = prior_meta if (prior_meta and prior_meta[0]) else None
                        eff_resolved = self._bridge._resolve_model(client_obj, req_model)
                        attempt_session = client_obj.start_chat(metadata=use_meta, model=eff_resolved)
                        if eff_resolved is not None:
                            attempt_session.model = eff_resolved
                        sf, cf = _make_factories(attempt_session)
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
                            )
                        except Exception as exc:
                            if use_meta and _is_model_inconsistent_error(exc):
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
                                )
                            else:
                                raise
                        self.chat_session = attempt_session
                        if is_specific:
                            self._bridge.record_model_success(req_model)
                    except (TimeoutError, ModelInvalidError, APIError) as exc:
                        if cancel_event is not None and cancel_event.is_set():
                            raise asyncio.CancelledError("Chat cancelled")
                        if not is_specific:
                            if isinstance(exc, APIError):
                                client_obj = await self._bridge.init_client(
                                    force_refresh=True, refresh_cookies=False
                                )
                                self._client = client_obj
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
                                )
                            else:
                                raise
                        else:
                            reason = "ttft_timeout" if isinstance(exc, TimeoutError) else type(exc).__name__.lower()
                            self._bridge.mark_model_degraded(req_model, reason=reason)
                            fallback_from = req_model
                            effective_label = "auto"
                            client_obj = await self._bridge.init_client(force_refresh=True, refresh_cookies=False)
                            self._client = client_obj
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
                            )
        result: Dict[str, Any] = {
            "text": response.text,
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
        self._auth_source: str = ""
        self._available_models: List[str] = ["gemini-pro", "gemini-flash", "gemini-flash-lite", "gemini-argon"]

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
    ) -> Any:
        effective_total = (
            float(total_sec)
            if (total_sec is not None and total_sec > 0)
            else HARD_SAFETY_TURN_TIMEOUT_SEC
        )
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
        state: Dict[str, Any] = {"got_first": False, "last_output": None, "last_chunk": None}

        async def _consume_stream() -> Any:
            agen = stream_factory()
            it = agen.__aiter__()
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
                if _has_valid_output(chunk):
                    state["got_first"] = True
                    state["last_output"] = chunk
                    c_text = str(getattr(chunk, "text", None) or "")
                    c_thoughts = getattr(chunk, "thoughts", None)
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
                raise TimeoutError("Stream ended without valid output")
            return out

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
                except (TimeoutError, asyncio.CancelledError):
                    await self.abort_inflight_client()
                    if client_obj is not None:
                        try:
                            await asyncio.wait_for(client_obj.close(), timeout=3.0)
                        except Exception:
                            pass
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
            raise TimeoutError(f"Gemini Web turn timed out after {hard_cap:.1f}s")
        finally:
            if cancel_waiter_outer is not None and not cancel_waiter_outer.done():
                cancel_waiter_outer.cancel()
                await asyncio.gather(cancel_waiter_outer, return_exceptions=True)

    def has_session(self, session_id: str) -> bool:
        return session_id in self._sessions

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
        async with self._lock:
            preserved_sessions: Dict[str, Tuple[List[Any], Any]] = {}
            if self._client and not force_refresh:
                acc_name = getattr(getattr(self._client, "account_status", None), "name", "")
                is_running = bool(getattr(self._client, "_running", False))
                has_usage = bool(getattr(self._client, "usage_info", None))
                if is_running and acc_name != "UNAUTHENTICATED" and has_usage:
                    return self._client
                for sid, old_sess in self._sessions.items():
                    old_meta = list(getattr(old_sess, "metadata", None) or [])
                    old_model = getattr(old_sess, "model", None)
                    preserved_sessions[sid] = (old_meta, old_model)
                try:
                    await self._client.close()
                except Exception:
                    pass
                self._client = None
            elif self._client and force_refresh:
                for sid, old_sess in self._sessions.items():
                    old_meta = list(getattr(old_sess, "metadata", None) or [])
                    old_model = getattr(old_sess, "model", None)
                    preserved_sessions[sid] = (old_meta, old_model)
                try:
                    await self._client.close()
                except Exception:
                    pass
                self._client = None
            elif self._sessions:
                for sid, old_sess in self._sessions.items():
                    old_meta = list(getattr(old_sess, "metadata", None) or [])
                    old_model = getattr(old_sess, "model", None)
                    preserved_sessions[sid] = (old_meta, old_model)

            if (
                not need_fresh_disk_cookies
                and self._cookie_mem_cache is not None
                and (time.monotonic() - self._cookie_mem_cache[0]) < COOKIE_MEM_CACHE_TTL_SEC
            ):
                _, raw_cookies, cookie_source = self._cookie_mem_cache
            else:
                raw_cookies, cookie_source = await asyncio.to_thread(get_browser_cookie_list)
                if raw_cookies:
                    self._cookie_mem_cache = (time.monotonic(), raw_cookies, cookie_source)
            psid = psidts = psidcc = None
            source = ""
            if raw_cookies:
                by_name = {c.get("name"): c.get("value") for c in raw_cookies if c.get("name") and c.get("value")}
                if by_name.get("__Secure-1PSID"):
                    psid = by_name.get("__Secure-1PSID")
                    psidts = by_name.get("__Secure-1PSIDTS")
                    psidcc = by_name.get("__Secure-1PSIDCC")
                    source = cookie_source
            if not psid:
                psid, psidts, psidcc, source = await asyncio.to_thread(get_gemini_credentials)
            if not psid:
                raise ValueError(
                    "Không tìm thấy Cookie đăng nhập Gemini! "
                    "Hãy đăng nhập https://gemini.google.com trên Microsoft Edge/Chrome/Firefox "
                    "hoặc cấu hình GEMINI_SECURE_1PSID trong file .env."
                )

            self._account_hash = hashlib.sha256(psid.encode("utf-8")).hexdigest()[:12]
            self._auth_source = source
            proxy = get_proxy()

            def _make_client() -> GeminiClient:
                c_inst = GeminiClient(
                    secure_1psid=psid,
                    secure_1psidts=psidts,
                    secure_1psidcc=psidcc,
                    proxy=proxy,
                )
                if raw_cookies:
                    jar = Cookies()
                    for c in raw_cookies:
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
                    try:
                        cand_client = _make_client()
                        await asyncio.wait_for(
                            cand_client.init(timeout=int(CLIENT_GENERATION_TIMEOUT_SEC)),
                            timeout=CLIENT_INIT_TIMEOUT_SEC,
                        )
                        if hasattr(cand_client, "watchdog_timeout"):
                            cand_client.watchdog_timeout = WEB_STREAM_WATCHDOG_SEC
                        acc_name = getattr(getattr(cand_client, "account_status", None), "name", "")
                        if acc_name == "UNAUTHENTICATED" and attempt < 2:
                            raise RuntimeError("Phiên cache chưa xác thực, đang thử lại bằng cookie trình duyệt mới...")
                        client = cand_client
                        self._client = client
                        last_err = None
                        break
                    except Exception as e:
                        last_err = e
                        if cand_client is not None:
                            try:
                                await asyncio.wait_for(cand_client.close(), timeout=3.0)
                            except Exception:
                                pass
                        if attempt < 2:
                            await asyncio.sleep(1.5 * (attempt + 1))

            if last_err is not None or client is None:
                raise last_err or RuntimeError("Không thể khởi tạo GeminiClient")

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

            if getattr(self._client, "usage_info", None):
                self._snapshot_status_from_client(self._client)

            return self._client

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
        }
        if ui:
            result["usage_info"] = ui
        self._status_cache = dict(result)
        self._status_cache_ts = time.monotonic()
        self._status_cache_acct = self._account_hash
        return result

    async def get_status(self, force_refresh: bool = False) -> Dict[str, Any]:
        """
        Lấy thông tin trạng thái tài khoản, quota (cache TTL ngắn), circuit breaker và model khả dụng.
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

        client = await self.init_client(force_refresh=force_refresh, refresh_cookies=force_refresh)
        if not getattr(client, "usage_info", None) and not force_refresh:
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
            return _try_candidates(["gemini-argon"])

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
                client = await self.init_client(force_refresh=(attempt > 0))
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
                    response = await self._run_streaming_or_bounded(
                        client,
                        stream_factory=s_factory,
                        coro_factory=c_factory,
                        ttft_sec=_model_ttft_timeout(effective_model),
                        total_sec=TOTAL_TURN_TIMEOUT_SEC,
                    )
                    if is_specific and not fallback_from:
                        self.record_model_success(req_model)
                except TimeoutError:
                    if not _is_specific_model(effective_model):
                        raise
                    self.mark_model_degraded(effective_model, reason="ttft_timeout")
                    fallback_from = req_model
                    effective_model = "auto"
                    client = await self.init_client(force_refresh=True, refresh_cookies=False)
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
                    "text": response.text,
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
            except Exception as e:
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

        client = await self.init_client()
        resolved_model = self._resolve_model(client, model)

        last_length = 0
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

    async def create_ephemeral_chat(
        self,
        model: Optional[str] = None,
    ) -> EphemeralChatHandle:
        """Tạo ChatSession tạm thời cho một lượt hỏi (không lưu vào `self._sessions`)."""
        req_model = model or get_default_model()
        client = await self.init_client()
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

        def _make_session_factories(sess_obj: Any):
            s_fn = getattr(sess_obj, "send_message_stream", None)
            sf = (
                (lambda: s_fn(prompt=message, extended_thinking=extended_thinking))
                if callable(s_fn)
                else None
            )
            cf = lambda: sess_obj.send_message(
                prompt=message, extended_thinking=extended_thinking
            )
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

            client = await self.init_client()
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

            # Cô lập metadata theo từng lần thử: KHÔNG ghi vào self._sessions cho tới khi hoàn tất hợp lệ
            attempt_session = client.start_chat(metadata=attempt_meta, model=resolved_model)
            if resolved_model is not None or fallback_from is not None:
                attempt_session.model = resolved_model

            try:
                sf, cf = _make_session_factories(attempt_session)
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
                    )
                except Exception as exc:
                    if attempt_meta and _is_model_inconsistent_error(exc):
                        attempt_session = client.start_chat(metadata=None, model=resolved_model)
                        if resolved_model is not None or fallback_from is not None:
                            attempt_session.model = resolved_model
                        sf, cf = _make_session_factories(attempt_session)
                        response = await self._run_streaming_or_bounded(
                            client,
                            stream_factory=sf,
                            coro_factory=cf,
                            ttft_sec=_model_ttft_timeout(target_model_name),
                            total_sec=TOTAL_TURN_TIMEOUT_SEC,
                            cancel_event=cancel_event,
                            stream_progress_cb=stream_progress_cb,
                            stream_chunk_cb=stream_chunk_cb,
                        )
                    else:
                        raise
                if is_specific and fallback_from is None:
                    self.record_model_success(model)
            except (TimeoutError, ModelInvalidError, APIError) as exc:
                if cancel_event is not None and cancel_event.is_set():
                    raise asyncio.CancelledError("Chat cancelled")
                if not is_specific or fallback_from is not None:
                    if isinstance(exc, APIError):
                        client = await self.init_client(force_refresh=True, refresh_cookies=False)
                        retry_resolved = self._resolve_model(client, target_model_name)
                        async with self._lock:
                            cur_gen_mid = self._session_generations.get(session_id, 0)
                            if cur_gen_mid != gen_at_start or (
                                expected_generation is not None and cur_gen_mid != expected_generation
                            ):
                                return _aborted_payload(retry_resolved)
                        attempt_session = client.start_chat(metadata=None, model=retry_resolved)
                        if retry_resolved is not None or fallback_from is not None:
                            attempt_session.model = retry_resolved
                        sf, cf = _make_session_factories(attempt_session)
                        response = await self._run_streaming_or_bounded(
                            client,
                            stream_factory=sf,
                            coro_factory=cf,
                            ttft_sec=AUTO_TTFT_TIMEOUT_SEC,
                            total_sec=TOTAL_TURN_TIMEOUT_SEC,
                            cancel_event=cancel_event,
                            stream_progress_cb=stream_progress_cb,
                            stream_chunk_cb=stream_chunk_cb,
                        )
                    else:
                        raise
                else:
                    reason = "ttft_timeout" if isinstance(exc, TimeoutError) else type(exc).__name__.lower()
                    self.mark_model_degraded(model, reason=reason)
                    fallback_from = model
                    target_model_name = "auto"
                    cur_tag = "auto"
                    client = await self.init_client(force_refresh=True, refresh_cookies=False)
                    auto_resolved = self._resolve_model(client, "auto")
                    async with self._lock:
                        cur_gen_mid = self._session_generations.get(session_id, 0)
                        if cur_gen_mid != gen_at_start or (
                            expected_generation is not None and cur_gen_mid != expected_generation
                        ):
                            return _aborted_payload(auto_resolved)
                    attempt_session = client.start_chat(metadata=None, model=auto_resolved)
                    attempt_session.model = auto_resolved
                    sf, cf = _make_session_factories(attempt_session)
                    response = await self._run_streaming_or_bounded(
                        client,
                        stream_factory=sf,
                        coro_factory=cf,
                        ttft_sec=AUTO_TTFT_TIMEOUT_SEC,
                        total_sec=TOTAL_TURN_TIMEOUT_SEC,
                        cancel_event=cancel_event,
                        stream_progress_cb=stream_progress_cb,
                        stream_chunk_cb=stream_chunk_cb,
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

        result: Dict[str, Any] = {
            "text": response.text,
            "session_id": session_id,
            "model": target_model_name if fallback_from else (model or get_default_model()),
            "images": [getattr(img, "url", "") for img in (getattr(response, "images", None) or [])],
            "thoughts": getattr(response, "thoughts", None),
            "citations": _serialize_citations(response),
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

    async def reset_session(self, session_id: str = "default") -> bool:
        """Đặt lại phiên hội thoại và tăng bộ đếm thế hệ để hủy ghi kết quả in-flight."""
        async with self._lock:
            self._session_generations[session_id] = (
                self._session_generations.get(session_id, 0) + 1
            )
            self._synced_steps.pop(session_id, None)
            self._session_model_tags.pop(session_id, None)
            if session_id in self._sessions:
                del self._sessions[session_id]
                return True
            return False

    async def deep_research(self, topic: str) -> Dict[str, Any]:
        """
        Kích hoạt tính năng Deep Research của Google Gemini Web.
        """
        client = await self.init_client()
        result = await client.deep_research(topic)
        return {
            "topic": topic,
            "result": getattr(result, "text", str(result)),
        }


# Global singleton instance
bridge = GeminiWebBridge()
