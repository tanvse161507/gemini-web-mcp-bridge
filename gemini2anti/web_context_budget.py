"""
Kiến trúc 4 lớp chống tràn ngữ cảnh Gemini Web (v0.5.0):
  - Layer 1: Ephemeral Tool Scratchpad Detachment (tách nháp JSON công cụ chỉ-đọc sau khi lượt hoàn tất).
  - Layer 2: Double-Echo Suppression (nén phản hồi Gemini Web bị ghi ngược vào transcript.jsonl).
  - Layer 3: 75% Rolling Epoch Auto-Rollover (tự cuộn epoch ở ngưỡng 90,000 / 120,000 ký tự).
  - Layer 4: Shared Session Digest (sổ tay phiên chung Panel + MCP lưu tại panel_digests.json).
"""

from __future__ import annotations

import copy
from pathlib import Path
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from gemini2anti import transcript_reader

WEB_CONTEXT_CEILING_CHARS = 120_000
WEB_EPOCH_ROLLOVER_PCT = 75
WEB_EPOCH_ROLLOVER_CHARS = int(WEB_CONTEXT_CEILING_CHARS * WEB_EPOCH_ROLLOVER_PCT / 100)  # 90,000
WEB_CONTEXT_WARN_PCT = 60
TOOL_SCRATCHPAD_DETACH_CHARS = 16_000
MAX_ROLLING_EPOCH_DIGEST_CHARS = 2_800
MAX_SHARED_SESSION_DIGEST_CHARS = 1_800
MAX_SHARED_DIGEST_ENTRIES = 6
MAX_SHARED_DIGEST_CONVS = 80
TOOL_RESULT_PREFIX = "[KẾT QUẢ ĐỌC CHỈ-ĐỌC TỪ HỆ THỐNG]"
_USER_QUESTION_MARKER = "Câu hỏi / yêu cầu hiện tại của người dùng:\n"

_TOOL_TARGET_LINE_RE = re.compile(r"^###\s+([a-zA-Z0-9_]+)\s*\(([^)\n]*)\)", re.MULTILINE)
_MD_HEADING_RE = re.compile(r"^\s*#{1,4}\s+(.+?)\s*$", re.MULTILINE)
_FORWARD_MARKER = (
    "Dưới đây là kết quả/code do Google Gemini Web thiết kế sẵn. "
    "Hãy áp dụng trực tiếp vào workspace"
)
_PILL_DIRECTIVE_RE = re.compile(
    r"^\s*(?:\[Cấp quyền [^\]]+\]|\[PILL GEMINI WEB [^\]]+\])[\s\S]*?\n\nYêu cầu:\n",
    re.MULTILINE,
)

# Optional test override for digest & shared memory storage paths
_PANEL_DIGESTS_FILE: Optional[Path] = None
_PANEL_SHARED_MEMORY_FILE: Optional[Path] = None

MAX_SHARED_MEMORY_TURNS = 24
MAX_SHARED_MEMORY_DECISIONS = 12
MAX_SHARED_MEMORY_ACTIVE_FILES = 12
MAX_SHARED_MEMORY_CONVS = 80
SHARED_MEMORY_INLINE_FULL_CHARS = 2200

_DECISION_LINE_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:\*\*)?(?:Chốt|Quyết\s+định|Kết\s+luận|Decision|Agreed|Summary)(?:\*\*)?\s*:\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)
_NEXT_ACTION_LINE_RE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:\*\*)?(?:Bước\s+tiếp\s+theo|Tiếp\s+theo|Next\s+step|Next\s+action)(?:\*\*)?\s*:\s*(.+)$",
    re.IGNORECASE | re.MULTILINE,
)
_CONV_REF_URI_RE = re.compile(r"conversation://([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})")


def is_readonly_tool_round_message(message: str) -> bool:
    """Trả về True nếu prompt là lượt tiếp nối kết quả công cụ chỉ-đọc trong cùng 1 turn."""
    return (message or "").lstrip().startswith(TOOL_RESULT_PREFIX)


def has_standalone_tool_directive(raw_text: str) -> bool:
    """Kiểm tra phản hồi thô từ model có còn chứa chỉ thị `[[SESSION_TOOL: ...]]` cần chạy vòng sau không."""
    if not raw_text or "[[SESSION_TOOL:" not in raw_text:
        return False
    try:
        from gemini2anti.session_context import parse_readonly_requests

        reqs, _ = parse_readonly_requests(raw_text)
        return len(reqs) > 0
    except Exception:
        return False


def _collapse_ws(text: str, max_chars: int) -> str:
    cleaned = " ".join((text or "").split())
    if len(cleaned) > max_chars:
        return cleaned[: max(1, max_chars - 1)].rstrip() + "…"
    return cleaned


def extract_clean_user_question(prompt: str, max_chars: int = 420) -> str:
    """Tách câu hỏi thật của người dùng khỏi snapshot ngữ cảnh/lịch sử đính kèm và che bí mật."""
    raw = str(prompt or "")
    if _USER_QUESTION_MARKER in raw:
        raw = raw.rsplit(_USER_QUESTION_MARKER, 1)[-1]
    redacted = transcript_reader.redact_secrets(raw)
    return _collapse_ws(redacted, max_chars)


def extract_tool_round_targets(tool_message: str) -> List[str]:
    """Trích xuất danh sách nhãn công cụ gọn như `read_file(app.py)` từ kết quả vòng tool (tối đa 16)."""
    if not tool_message:
        return []
    out: List[str] = []
    seen = set()
    for m in _TOOL_TARGET_LINE_RE.finditer(tool_message):
        op = m.group(1).strip()
        target = transcript_reader.redact_secrets(m.group(2).strip())
        if len(target) > 48:
            target = target[:47].rstrip() + "…"
        label = f"{op}({target})" if target else op
        if label not in seen:
            seen.add(label)
            out.append(label)
            if len(out) >= 16:
                break
    return out


def _summarize_forwarded_body(body: str, max_chars: int = 180) -> str:
    headings = [
        _collapse_ws(transcript_reader.redact_secrets(m.group(1)), 60)
        for m in _MD_HEADING_RE.finditer(body)
    ]
    headings = [h for h in headings if h][:3]
    if headings:
        return _collapse_ws(" · ".join(headings), max_chars)
    for line in body.splitlines():
        s = line.strip()
        if s and not s.startswith("```"):
            return _collapse_ws(transcript_reader.redact_secrets(s), max_chars)
    return "nội dung code/thiết kế"


def compress_web_echo_in_text(text: str, role: str = "") -> str:
    """
    Layer 2 — Double-Echo Suppression:
    Nén các khối phản hồi dài của Gemini Web hoặc header chỉ thị Pill/Panel bị ghi ngược
    vào `transcript.jsonl` khi chuyển tiếp qua `Gửi Agent ghi file` hoặc `Giao Agent`,
    giữ nguyên yêu cầu thật của người dùng và kết quả thực thi/test từ Antigravity.
    """
    raw = str(text or "")
    if not raw:
        return raw

    out = raw
    # 1. Nén header chỉ thị Pill / Panel ở đầu yêu cầu `Giao Agent`
    if _PILL_DIRECTIVE_RE.search(out):
        m = _PILL_DIRECTIVE_RE.search(out)
        if m is not None:
            before = out[: m.start()]
            after = out[m.end() :]
            out = f"{before}[Giao từ Gemini Web Panel] Yêu cầu:\n{after}"

    # 2. Nén thân phản hồi `Gửi Agent ghi file` khi > 260 ký tự
    idx = out.find(_FORWARD_MARKER)
    if idx >= 0:
        sep_idx = out.find("\n\n", idx)
        if sep_idx >= 0:
            header_part = out[: sep_idx].rstrip()
            body_part = out[sep_idx + 2 :].strip()
            if len(body_part) > 260:
                summary = _summarize_forwarded_body(body_part, max_chars=180)
                out = (
                    f"{header_part}\n\n"
                    f"[Đã lược bỏ {len(body_part)} ký tự phản hồi Gemini Web chuyển tiếp "
                    f"để chống lặp ngữ cảnh — mục chính: {summary}]"
                )
    return out


class WebSessionBudgetTracker:
    """
    Theo dõi ngân sách ký tự/epoch cho từng `session_id` (`panel_<cid>`, `panel_standalone`,
    `mcp_<cid>:<sid>`, `mcp_raw:<sid>`) với cơ chế:
      - Layer 1: Detached Ephemeral Tool Scratchpad khi `scratch_tool_chars >= 16,000`.
      - Layer 3: Rolling Epoch Auto-Rollover khi `active_chars >= 90,000` (75% của 120,000).
      - Post-Turn Deferred Rollover: chỉ gán `rollover_pending=True` sau khi lượt hoàn tất
        (không còn tool directive), thực thi `metadata=None` khi lượt MỚI bắt đầu, nên:
          (a) các vòng trong 1 lượt tool-loop không bao giờ đứt mạch session;
          (b) `get_session_checkpoint` ngay sau lượt T luôn giữ nguyên `[cid, rid, rcid]` để Hoàn tác!
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._states: Dict[str, Dict[str, Any]] = {}

    def _new_state(self) -> Dict[str, Any]:
        return {
            "epoch": 1,
            "active_chars": 0,
            "scratch_tool_chars": 0,
            "last_turn_scratch_chars": 0,
            "turn_count_in_epoch": 0,
            "total_turns": 0,
            "rollover_pending": False,
            "rollover_reason": "",
            "detached_chars_total": 0,
            "rolling_digest": "",
            "exchanges": [],
            "_in_flight_turn": None,
        }

    def _ensure_state(self, session_id: str) -> Dict[str, Any]:
        sid = str(session_id or "default")
        st = self._states.get(sid)
        if st is None:
            st = self._new_state()
            self._states[sid] = st
        return st

    def _build_rolling_digest(self, st: Dict[str, Any]) -> str:
        next_epoch = int(st["epoch"]) + 1
        reason = str(st.get("rollover_reason") or "")
        reason_label = (
            "tách nháp JSON công cụ chỉ-đọc"
            if reason == "tool_scratchpad_detach"
            else f"ngữ cảnh đạt ngưỡng {WEB_EPOCH_ROLLOVER_PCT}%"
        )
        lines: List[str] = [
            f"[BẢN TÓM TẮT LIÊN TỤC EPOCH #{next_epoch} — TỰ ĐỘNG TÁCH NHÁP & CUỘN NGỮ CẢNH GEMINI WEB]",
            f"(Lý do cuộn: {reason_label}. Chỉ giữ trao đổi sạch và tên tệp đã kiểm tra, không kèm JSON thô.)",
        ]
        recent = list(st.get("exchanges") or [])[-6:]
        for idx, ex in enumerate(recent, start=1):
            u_txt = _collapse_ws(str(ex.get("user") or ""), 260)
            a_txt = _collapse_ws(str(ex.get("assistant") or ""), 380)
            tools = [str(t) for t in (ex.get("tools") or []) if t][:8]
            entry_lines = [f"{idx}. Người dùng: {u_txt or '(trống)'}"]
            if tools:
                entry_lines.append(f"   Đã đọc: {', '.join(tools)}")
            if a_txt:
                entry_lines.append(f"   Kết luận: {a_txt}")
            lines.append("\n".join(entry_lines))

        digest = transcript_reader.redact_secrets("\n".join(lines).strip())
        if len(digest) > MAX_ROLLING_EPOCH_DIGEST_CHARS:
            digest = digest[: MAX_ROLLING_EPOCH_DIGEST_CHARS - 16].rstrip() + "\n...[rút gọn]"
        return digest

    def will_rollover(self, session_id: str) -> bool:
        with self._lock:
            st = self._states.get(str(session_id or "default"))
            return bool(st and st.get("rollover_pending"))

    def prepare_outgoing_turn(self, session_id: str, message: str) -> Tuple[bool, str]:
        """
        Kiểm tra có cần cuộn sang epoch mới cho tin nhắn đi ra hay không.
        Tuyệt đối KHÔNG cuộn giữa vòng lặp `[[SESSION_TOOL: ...]]`.
        Không mutate state tại đây để tránh mất digest nếu lượt gọi bị hủy hoặc lỗi.
        """
        if is_readonly_tool_round_message(message):
            return False, ""
        with self._lock:
            st = self._states.get(str(session_id or "default"))
            if not st or not st.get("rollover_pending"):
                return False, ""
            return True, str(st.get("rolling_digest") or "")

    def record_turn_success(
        self,
        session_id: str,
        *,
        sent_message: str,
        raw_user_message: str,
        raw_response_text: str,
        clean_reply_text: str,
        forced_fresh_epoch: bool = False,
        external_fresh_session: bool = False,
    ) -> Dict[str, Any]:
        sid = str(session_id or "default")
        is_tool_round = is_readonly_tool_round_message(raw_user_message)
        reply_has_more_tools = has_standalone_tool_directive(raw_response_text)

        with self._lock:
            st = self._ensure_state(sid)
            if forced_fresh_epoch:
                st["epoch"] = int(st["epoch"]) + 1
                st["detached_chars_total"] = int(st["detached_chars_total"]) + int(st["active_chars"])
                st["active_chars"] = 0
                st["scratch_tool_chars"] = 0
                st["last_turn_scratch_chars"] = 0
                st["turn_count_in_epoch"] = 0
                st["rollover_pending"] = False
                st["rollover_reason"] = ""
            elif external_fresh_session and not is_tool_round:
                st["active_chars"] = 0
                st["scratch_tool_chars"] = 0
                st["last_turn_scratch_chars"] = 0
                st["turn_count_in_epoch"] = 0
                st["rollover_pending"] = False
                st["rollover_reason"] = ""

            st["active_chars"] = int(st["active_chars"]) + len(sent_message or "") + len(raw_response_text or "")

            if not is_tool_round:
                st["_in_flight_turn"] = {
                    "user": extract_clean_user_question(raw_user_message),
                    "tools": [],
                    "scratch_chars": 0,
                }
                st["turn_count_in_epoch"] = int(st["turn_count_in_epoch"]) + 1
                st["total_turns"] = int(st["total_turns"]) + 1
            else:
                t_len = len(raw_user_message or "")
                st["scratch_tool_chars"] = int(st["scratch_tool_chars"]) + t_len
                cur_turn = st.get("_in_flight_turn")
                if not isinstance(cur_turn, dict):
                    cur_turn = {"user": "(tiếp nối công cụ)", "tools": [], "scratch_chars": 0}
                    st["_in_flight_turn"] = cur_turn
                cur_turn["scratch_chars"] = int(cur_turn.get("scratch_chars") or 0) + t_len
                merged_tools = list(cur_turn.get("tools") or [])
                seen_tools = set(merged_tools)
                for lbl in extract_tool_round_targets(raw_user_message):
                    if lbl not in seen_tools:
                        seen_tools.add(lbl)
                        merged_tools.append(lbl)
                        if len(merged_tools) >= 16:
                            break
                cur_turn["tools"] = merged_tools

            if not reply_has_more_tools:
                cur_turn = st.get("_in_flight_turn")
                if isinstance(cur_turn, dict):
                    assistant_summary = _collapse_ws(
                        transcript_reader.redact_secrets(clean_reply_text or raw_response_text or ""),
                        600,
                    )
                    exchanges = list(st.get("exchanges") or [])
                    exchanges.append(
                        {
                            "user": str(cur_turn.get("user") or ""),
                            "assistant": assistant_summary,
                            "tools": list(cur_turn.get("tools") or []),
                        }
                    )
                    if len(exchanges) > 8:
                        exchanges = exchanges[-8:]
                    st["exchanges"] = exchanges
                    st["last_turn_scratch_chars"] = int(cur_turn.get("scratch_chars") or 0)
                st["_in_flight_turn"] = None

                if (
                    int(st["scratch_tool_chars"]) >= TOOL_SCRATCHPAD_DETACH_CHARS
                    or int(st["active_chars"]) >= WEB_EPOCH_ROLLOVER_CHARS
                ):
                    st["rollover_pending"] = True
                    st["rollover_reason"] = (
                        "tool_scratchpad_detach"
                        if int(st["scratch_tool_chars"]) >= TOOL_SCRATCHPAD_DETACH_CHARS
                        else "epoch_budget_75pct"
                    )
                    st["rolling_digest"] = self._build_rolling_digest(st)

            health = self._get_health_unlocked(sid, st)
            health["epoch_rolled_over"] = bool(forced_fresh_epoch)
            return health

    def seed_from_history(self, session_id: str, messages: List[Dict[str, Any]]) -> None:
        """Khởi tạo ước lượng ngân sách từ lịch sử cục bộ khi mới mở lại thread (không ghi đè state đang sống)."""
        if not messages:
            return
        sid = str(session_id or "default")
        with self._lock:
            existing = self._states.get(sid)
            if existing is not None and int(existing.get("total_turns") or 0) > 0:
                return
            st = self._new_state()
            total_chars = 0
            exchanges: List[Dict[str, Any]] = []
            pending_user = ""
            user_turns = 0
            for m in messages:
                if not isinstance(m, dict):
                    continue
                role = m.get("role")
                txt = str(m.get("text") or "")
                total_chars += len(txt)
                if role == "user":
                    user_turns += 1
                    pending_user = extract_clean_user_question(txt)
                elif role == "assistant":
                    tools = []
                    for item in m.get("inspected_items") or []:
                        if isinstance(item, dict):
                            k = str(item.get("kind") or "").strip()
                            tgt = str(item.get("target") or "").strip()
                            if k:
                                tools.append(f"{k}({tgt})" if tgt else k)
                    exchanges.append(
                        {
                            "user": pending_user,
                            "assistant": _collapse_ws(transcript_reader.redact_secrets(txt), 600),
                            "tools": tools[:16],
                        }
                    )
                    pending_user = ""
            st["active_chars"] = total_chars
            st["turn_count_in_epoch"] = user_turns
            st["total_turns"] = user_turns
            st["exchanges"] = exchanges[-8:]
            if total_chars >= WEB_EPOCH_ROLLOVER_CHARS:
                st["rollover_pending"] = True
                st["rollover_reason"] = "epoch_budget_75pct"
                st["rolling_digest"] = self._build_rolling_digest(st)
            self._states[sid] = st

    def reset(self, session_id: str) -> None:
        with self._lock:
            self._states.pop(str(session_id or "default"), None)

    def _get_health_unlocked(self, session_id: str, st: Optional[Dict[str, Any]]) -> Dict[str, Any]:
        if st is None:
            return {
                "session_id": session_id,
                "epoch": 1,
                "active_chars": 0,
                "raw_active_chars": 0,
                "scratch_tool_chars": 0,
                "ceiling_chars": WEB_CONTEXT_CEILING_CHARS,
                "usage_pct": 0.0,
                "raw_usage_pct": 0.0,
                "rollover_threshold_pct": WEB_EPOCH_ROLLOVER_PCT,
                "turn_count_in_epoch": 0,
                "total_turns": 0,
                "rollover_pending": False,
                "rollover_reason": "",
                "detached_chars_total": 0,
                "near_limit": False,
                "level": "ok",
            }
        rollover_pending = bool(st.get("rollover_pending"))
        raw_active = int(st.get("active_chars") or 0)
        digest_len = len(str(st.get("rolling_digest") or ""))
        effective_chars = digest_len if rollover_pending else raw_active
        usage_pct = round(min(100.0, (effective_chars / WEB_CONTEXT_CEILING_CHARS) * 100.0), 1)
        raw_usage_pct = round(min(100.0, (raw_active / WEB_CONTEXT_CEILING_CHARS) * 100.0), 1)
        near_limit = bool(not rollover_pending and usage_pct >= WEB_EPOCH_ROLLOVER_PCT)
        if not rollover_pending and usage_pct >= 85.0:
            level = "critical"
        elif not rollover_pending and usage_pct >= WEB_CONTEXT_WARN_PCT:
            level = "warn"
        else:
            level = "ok"
        return {
            "session_id": session_id,
            "epoch": int(st.get("epoch") or 1),
            "active_chars": effective_chars,
            "raw_active_chars": raw_active,
            "scratch_tool_chars": int(st.get("scratch_tool_chars") or 0),
            "ceiling_chars": WEB_CONTEXT_CEILING_CHARS,
            "usage_pct": usage_pct,
            "raw_usage_pct": raw_usage_pct,
            "rollover_threshold_pct": WEB_EPOCH_ROLLOVER_PCT,
            "turn_count_in_epoch": int(st.get("turn_count_in_epoch") or 0),
            "total_turns": int(st.get("total_turns") or 0),
            "rollover_pending": rollover_pending,
            "rollover_reason": str(st.get("rollover_reason") or ""),
            "detached_chars_total": int(st.get("detached_chars_total") or 0),
            "near_limit": near_limit,
            "level": level,
        }

    def get_health(self, session_id: str) -> Dict[str, Any]:
        sid = str(session_id or "default")
        with self._lock:
            return self._get_health_unlocked(sid, self._states.get(sid))


# ---------------------------------------------------------------------------
# Layer 4 — Shared Session Digest Store (`panel_digests.json`)
# ---------------------------------------------------------------------------


def _get_client_storage_helpers():
    from gemini2anti import client as _client

    digest_path = (
        _PANEL_DIGESTS_FILE
        if _PANEL_DIGESTS_FILE is not None
        else (_client._PANEL_CHATS_FILE.parent / "panel_digests.json")
    )
    return _client, digest_path


def _clean_inspected_files(inspected_items: Optional[List[Dict[str, Any]]]) -> List[str]:
    if not inspected_items or not isinstance(inspected_items, list):
        return []
    files: List[str] = []
    seen = set()
    for item in inspected_items:
        if not isinstance(item, dict):
            continue
        tgt = str(item.get("target") or "").strip()
        if not tgt:
            continue
        clean_tgt = _collapse_ws(transcript_reader.redact_secrets(tgt), 60)
        if clean_tgt and clean_tgt not in seen:
            seen.add(clean_tgt)
            files.append(clean_tgt)
            if len(files) >= 5:
                break
    return files


def load_shared_digest(cid: str) -> Dict[str, Any]:
    key = (cid or "").strip()
    if not key:
        return {}
    cl, digest_path = _get_client_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(digest_path)
        entry = data.get(key)
        return copy.deepcopy(entry) if isinstance(entry, dict) else {}


def update_shared_digest(
    cid: str,
    *,
    source: str,
    question: str,
    answer: str,
    inspected_items: Optional[List[Dict[str, Any]]] = None,
    last_step_index: Optional[int] = None,
    workspace_roots: Optional[List[str]] = None,
) -> Dict[str, Any]:
    key = (cid or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {}
    src_label = "Panel" if str(source or "").strip().lower() == "panel" else "MCP"
    q_clean = extract_clean_user_question(question, max_chars=160)
    a_clean = _collapse_ws(transcript_reader.redact_secrets(answer or ""), 240)
    files = _clean_inspected_files(inspected_items)
    now_ts = int(time.time())

    cl, digest_path = _get_client_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(digest_path)
        rec = data.get(key)
        if not isinstance(rec, dict):
            rec = {
                "last_step_index": -1,
                "workspace_roots": [],
                "entries": [],
                "updated_at": now_ts,
            }
        entries = list(rec.get("entries") or [])
        if q_clean or a_clean:
            entries.append(
                {
                    "source": src_label,
                    "q": q_clean,
                    "a": a_clean,
                    "files": files,
                    "ts": now_ts,
                }
            )
            if len(entries) > MAX_SHARED_DIGEST_ENTRIES:
                entries = entries[-MAX_SHARED_DIGEST_ENTRIES:]
        rec["entries"] = entries
        if isinstance(last_step_index, int) and last_step_index >= 0:
            prev_step = rec.get("last_step_index")
            if not isinstance(prev_step, int) or last_step_index > prev_step:
                rec["last_step_index"] = last_step_index
        if workspace_roots:
            rec["workspace_roots"] = [
                str(r).strip() for r in workspace_roots if isinstance(r, str) and r.strip()
            ][:6]
        rec["updated_at"] = now_ts
        data[key] = rec

        if len(data) > MAX_SHARED_DIGEST_CONVS:
            ordered = sorted(
                data.items(),
                key=lambda kv: int((kv[1] or {}).get("updated_at") or 0) if isinstance(kv[1], dict) else 0,
                reverse=True,
            )
            data = dict(ordered[:MAX_SHARED_DIGEST_CONVS])

        try:
            cl._atomic_write_json(digest_path, data)
        except Exception:
            pass
        return copy.deepcopy(rec)


def format_shared_digest_block(cid: str, max_chars: int = MAX_SHARED_SESSION_DIGEST_CHARS) -> str:
    rec = load_shared_digest(cid)
    entries = rec.get("entries") if isinstance(rec, dict) else None
    if not entries or not isinstance(entries, list):
        return ""
    lines: List[str] = ["[SỔ TAY PHIÊN CHUNG (PANEL + MCP)]"]
    for item in entries[-MAX_SHARED_DIGEST_ENTRIES:]:
        if not isinstance(item, dict):
            continue
        src = str(item.get("source") or "MCP")
        q_txt = _collapse_ws(transcript_reader.redact_secrets(str(item.get("q") or "")), 160)
        a_txt = _collapse_ws(transcript_reader.redact_secrets(str(item.get("a") or "")), 240)
        files = [str(f) for f in (item.get("files") or []) if f][:5]
        file_note = f" [tệp: {', '.join(files)}]" if files else ""
        lines.append(f"- [{src}] Q: {q_txt} → A: {a_txt}{file_note}")
    if len(lines) <= 1:
        return ""
    text = transcript_reader.redact_secrets("\n".join(lines).strip())
    if len(text) > max_chars:
        text = text[: max(1, max_chars - 14)].rstrip() + "\n...[rút gọn]"
    return text


def copy_shared_digest(old_cid: str, new_cid: str) -> Dict[str, Any]:
    src_key = (old_cid or "").strip()
    dst_key = (new_cid or "").strip()
    if not src_key or not dst_key or src_key.lower() == dst_key.lower():
        return {}
    cl, digest_path = _get_client_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(digest_path)
        src_rec = data.get(src_key)
        if not isinstance(src_rec, dict):
            return {}
        now_ts = int(time.time())
        copied = {
            "last_step_index": -1,
            "workspace_roots": list(src_rec.get("workspace_roots") or [])[:6],
            "entries": copy.deepcopy(list(src_rec.get("entries") or [])[-MAX_SHARED_DIGEST_ENTRIES:]),
            "updated_at": now_ts,
        }
        data[dst_key] = copied
        if len(data) > MAX_SHARED_DIGEST_CONVS:
            ordered = sorted(
                data.items(),
                key=lambda kv: int((kv[1] or {}).get("updated_at") or 0) if isinstance(kv[1], dict) else 0,
                reverse=True,
            )
            data = dict(ordered[:MAX_SHARED_DIGEST_CONVS])
        try:
            cl._atomic_write_json(digest_path, data)
        except Exception:
            pass
        return copy.deepcopy(copied)


def clear_shared_digest(cid: str = "", clear_all: bool = False) -> None:
    cl, digest_path = _get_client_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        if clear_all:
            if digest_path.exists():
                try:
                    cl._atomic_write_json(digest_path, {})
                except Exception:
                    pass
            return
        key = (cid or "").strip()
        if not key or not digest_path.exists():
            return
        data = cl._read_json_dict(digest_path)
        if key in data:
            data.pop(key, None)
            try:
                cl._atomic_write_json(digest_path, data)
            except Exception:
                pass


async def async_load_shared_digest(cid: str) -> Dict[str, Any]:
    cl, _ = _get_client_storage_helpers()
    async with cl.get_persist_lock():
        return load_shared_digest(cid)


async def async_update_shared_digest(
    cid: str,
    *,
    source: str,
    question: str,
    answer: str,
    inspected_items: Optional[List[Dict[str, Any]]] = None,
    last_step_index: Optional[int] = None,
    workspace_roots: Optional[List[str]] = None,
) -> Dict[str, Any]:
    cl, _ = _get_client_storage_helpers()
    async with cl.get_persist_lock():
        return update_shared_digest(
            cid,
            source=source,
            question=question,
            answer=answer,
            inspected_items=inspected_items,
            last_step_index=last_step_index,
            workspace_roots=workspace_roots,
        )


async def async_copy_shared_digest(old_cid: str, new_cid: str) -> Dict[str, Any]:
    cl, _ = _get_client_storage_helpers()
    async with cl.get_persist_lock():
        return copy_shared_digest(old_cid, new_cid)


async def async_clear_shared_digest(cid: str = "", clear_all: bool = False) -> None:
    cl, _ = _get_client_storage_helpers()
    async with cl.get_persist_lock():
        clear_shared_digest(cid=cid, clear_all=clear_all)


# ---------------------------------------------------------------------------
# Layer 5 — Shared Memory Store (`panel_shared_memory.json`) + Monotonic `rev`
# ---------------------------------------------------------------------------


def _get_shared_memory_storage_helpers():
    from gemini2anti import client as _client

    if _PANEL_SHARED_MEMORY_FILE is not None:
        mem_path = _PANEL_SHARED_MEMORY_FILE
    elif _PANEL_DIGESTS_FILE is not None:
        mem_path = _PANEL_DIGESTS_FILE.parent / "panel_shared_memory.json"
    else:
        mem_path = _client._PANEL_CHATS_FILE.parent / "panel_shared_memory.json"
    return _client, mem_path


def _new_shared_memory_record(cid: str, now_ts: Optional[int] = None) -> Dict[str, Any]:
    ts = int(now_ts if now_ts is not None else time.time())
    return {
        "schema_version": 1,
        "conversation_id": cid,
        "rev": 0,
        "inherited_from": "",
        "updated_at": ts,
        "cursors": {
            "agy_last_rev": 0,
            "agy_last_sync_at": 0,
            "web_last_step_index": -1,
            "web_last_sync_at": 0,
            "last_checkpoint_step": -1,
        },
        "host_snapshot": {},
        "summary_state": {
            "current_goal": "",
            "active_files": [],
            "decisions": [],
            "next_action": "",
        },
        "turns": [],
    }


def _extract_explicit_decisions(answer_text: str, rev: int) -> List[Dict[str, Any]]:
    """
    Chỉ trích xuất các dòng kết luận/quyết định tường minh (có nhãn `Chốt:`, `Quyết định:`,
    `Kết luận:`, `Decision:`, `Agreed:`) — tuyệt đối không bịa quyết định từ văn xuôi ngẫu nhiên.
    """
    if not answer_text:
        return []
    out: List[Dict[str, Any]] = []
    seen = set()
    for m in _DECISION_LINE_RE.finditer(answer_text):
        raw_line = m.group(1).strip().strip("*` ")
        cleaned = _collapse_ws(transcript_reader.redact_secrets(raw_line), 220)
        key = cleaned.lower()
        if len(cleaned) < 8 or key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "id": f"dec_r{rev}_{len(out) + 1}",
                "rev": rev,
                "text": cleaned,
                "status": "accepted",
            }
        )
        if len(out) >= 2:
            break
    return out


def _extract_explicit_next_action(answer_text: str) -> str:
    if not answer_text:
        return ""
    last_val = ""
    for m in _NEXT_ACTION_LINE_RE.finditer(answer_text):
        raw_line = m.group(1).strip().strip("*` ")
        cleaned = _collapse_ws(transcript_reader.redact_secrets(raw_line), 200)
        if len(cleaned) >= 6:
            last_val = cleaned
    return last_val


def _merge_unique_files(existing: List[str], additions: List[str], cap: int = MAX_SHARED_MEMORY_ACTIVE_FILES) -> List[str]:
    merged: List[str] = []
    seen = set()
    for f in additions + existing:
        s = _collapse_ws(transcript_reader.redact_secrets(str(f or "").strip()), 90)
        if not s:
            continue
        k = s.lower()
        if k not in seen:
            seen.add(k)
            merged.append(s)
            if len(merged) >= cap:
                break
    return merged


def _evict_shared_memory_map(data: Dict[str, Any]) -> Dict[str, Any]:
    if len(data) <= MAX_SHARED_MEMORY_CONVS:
        return data
    protected = set()
    for rec in data.values():
        if isinstance(rec, dict):
            parent_cid = str(rec.get("inherited_from") or "").strip()
            if parent_cid and parent_cid in data:
                protected.add(parent_cid)
    ordered = sorted(
        data.items(),
        key=lambda kv: (
            1 if kv[0] in protected else 0,
            int((kv[1] or {}).get("updated_at") or 0) if isinstance(kv[1], dict) else 0,
        ),
        reverse=True,
    )
    return dict(ordered[:MAX_SHARED_MEMORY_CONVS])


def _lazy_migrate_digest_unlocked(
    cl: Any,
    data: Dict[str, Any],
    cid: str,
) -> Optional[Dict[str, Any]]:
    """Nếu phiên chưa có trong panel_shared_memory.json nhưng có ở panel_digests.json thì di trú nhẹ."""
    existing = data.get(cid)
    if isinstance(existing, dict):
        return existing
    _, digest_path = _get_client_storage_helpers()
    if not digest_path.exists():
        return None
    digest_map = cl._read_json_dict(digest_path)
    d_rec = digest_map.get(cid)
    if not isinstance(d_rec, dict):
        return None
    entries = d_rec.get("entries")
    if not isinstance(entries, list) or not entries:
        return None

    now_ts = int(d_rec.get("updated_at") or time.time())
    rec = _new_shared_memory_record(cid, now_ts=now_ts)
    last_step = d_rec.get("last_step_index")
    if isinstance(last_step, int) and last_step >= 0:
        rec["cursors"]["web_last_step_index"] = last_step

    all_files: List[str] = []
    rev = 0
    for item in entries[-MAX_SHARED_MEMORY_TURNS:]:
        if not isinstance(item, dict):
            continue
        rev += 1
        src = "panel" if str(item.get("source") or "").strip().lower() == "panel" else "mcp"
        q_txt = _collapse_ws(transcript_reader.redact_secrets(str(item.get("q") or "")), 240)
        a_txt = _collapse_ws(transcript_reader.redact_secrets(str(item.get("a") or "")), 420)
        files = [str(f) for f in (item.get("files") or []) if isinstance(f, str) and f.strip()][:8]
        all_files.extend(files)
        rec["turns"].append(
            {
                "turn_id": f"t_{rev:04d}",
                "rev": rev,
                "source": src,
                "thread_id": "",
                "ts": int(item.get("ts") or now_ts),
                "host_step_at_turn": -1,
                "model": "",
                "user_q": q_txt,
                "assistant_digest": a_txt,
                "files": files,
                "patch_readiness": "",
                "full_text_chars": len(a_txt),
                "full_ref": {"store": "panel_digests.json", "thread_id": "", "msg_ts": 0},
                "superseded": False,
            }
        )
        if not rec["summary_state"]["current_goal"] and q_txt:
            rec["summary_state"]["current_goal"] = q_txt[:180]
    rec["rev"] = rev
    # Di trú dữ liệu cũ đặt agy_last_rev = rev để không báo giả tin cũ chưa đọc
    rec["cursors"]["agy_last_rev"] = rev
    rec["summary_state"]["active_files"] = _merge_unique_files([], all_files)
    data[cid] = rec
    try:
        cl._atomic_write_json(_get_shared_memory_storage_helpers()[1], _evict_shared_memory_map(data))
    except Exception:
        pass
    return rec


def load_shared_memory(cid: str) -> Dict[str, Any]:
    key = (cid or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {}
    cl, mem_path = _get_shared_memory_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(mem_path)
        rec = data.get(key)
        if not isinstance(rec, dict):
            rec = _lazy_migrate_digest_unlocked(cl, data, key)
        return copy.deepcopy(rec) if isinstance(rec, dict) else {}


def get_shared_memory_sync_badge(cid: str) -> Dict[str, Any]:
    """
    Trả trạng thái đồng bộ Web → AGY siêu gọn cho Pill/UI:
    chỉ đếm các lượt `source == "panel"` (không superseded) có `rev > agy_last_rev`.
    """
    key = (cid or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {
            "conversation_id": "",
            "current_rev": 0,
            "agy_last_rev": 0,
            "delta_count": 0,
            "has_unread": False,
        }
    rec = load_shared_memory(key)
    if not rec:
        return {
            "conversation_id": key,
            "current_rev": 0,
            "agy_last_rev": 0,
            "delta_count": 0,
            "has_unread": False,
        }
    cur_rev = int(rec.get("rev") or 0)
    cursors = rec.get("cursors") if isinstance(rec.get("cursors"), dict) else {}
    agy_rev = int(cursors.get("agy_last_rev") or 0)
    turns = rec.get("turns") if isinstance(rec.get("turns"), list) else []
    unread_panel = [
        t
        for t in turns
        if isinstance(t, dict)
        and not t.get("superseded")
        and str(t.get("source") or "panel").lower() == "panel"
        and int(t.get("rev") or 0) > agy_rev
    ]
    delta_count = len(unread_panel)
    return {
        "conversation_id": key,
        "current_rev": cur_rev,
        "agy_last_rev": agy_rev,
        "delta_count": delta_count,
        "has_unread": delta_count > 0,
    }


def record_shared_memory_turn(
    cid: str,
    *,
    source: str,
    question: str,
    answer: str,
    inspected_items: Optional[List[Dict[str, Any]]] = None,
    last_step_index: Optional[int] = None,
    workspace_roots: Optional[List[str]] = None,
    thread_id: str = "",
    msg_ts: int = 0,
    model: str = "",
    patch_readiness: str = "",
    target_files: Optional[List[str]] = None,
    host_snapshot: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Ghi nhận 1 lượt Panel hoặc MCP vào `panel_shared_memory.json` với `rev` tăng đơn điệu.
    - `source == "panel"`: giữ nguyên `agy_last_rev` để Pill phát tín hiệu `[WebSync: ...]`.
    - `source == "mcp"`: AGY vừa trực tiếp nhận kết quả tool này; nếu không có lượt Panel tồn đọng
      trước đó, tự nâng `agy_last_rev = rev` để tránh báo giả tin chưa đọc.
    """
    key = (cid or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {}
    src_norm = "panel" if str(source or "").strip().lower() == "panel" else "mcp"
    q_clean = extract_clean_user_question(question, max_chars=240)
    a_redacted = transcript_reader.redact_secrets(answer or "")
    a_digest = _collapse_ws(a_redacted, 420)
    inspected_files = _clean_inspected_files(inspected_items)
    extra_files = [
        _collapse_ws(transcript_reader.redact_secrets(str(f).strip()), 90)
        for f in (target_files or [])
        if isinstance(f, str) and f.strip()
    ]
    turn_files = _merge_unique_files([], inspected_files + extra_files, cap=8)
    now_ts = int(time.time())

    cl, mem_path = _get_shared_memory_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(mem_path)
        rec = data.get(key)
        if not isinstance(rec, dict):
            rec = _lazy_migrate_digest_unlocked(cl, data, key) or _new_shared_memory_record(key, now_ts=now_ts)
        cursors = rec.setdefault(
            "cursors",
            {
                "agy_last_rev": 0,
                "agy_last_sync_at": 0,
                "web_last_step_index": -1,
                "web_last_sync_at": 0,
                "last_checkpoint_step": -1,
            },
        )
        summary_state = rec.setdefault(
            "summary_state",
            {
                "current_goal": "",
                "active_files": [],
                "decisions": [],
                "next_action": "",
            },
        )
        turns = list(rec.get("turns") or [])

        prev_rev = int(rec.get("rev") or 0)
        new_rev = prev_rev + 1
        has_pending_panel = any(
            isinstance(t, dict)
            and not t.get("superseded")
            and str(t.get("source") or "panel").lower() == "panel"
            and int(t.get("rev") or 0) > int(cursors.get("agy_last_rev") or 0)
            for t in turns
        )

        new_decisions = _extract_explicit_decisions(a_redacted, new_rev)
        next_act = _extract_explicit_next_action(a_redacted)

        turn_entry = {
            "turn_id": f"t_{new_rev:04d}",
            "rev": new_rev,
            "source": src_norm,
            "thread_id": str(thread_id or ""),
            "ts": now_ts,
            "host_step_at_turn": int(last_step_index) if isinstance(last_step_index, int) and last_step_index >= 0 else -1,
            "model": str(model or ""),
            "user_q": q_clean,
            "assistant_digest": a_digest,
            "files": turn_files,
            "patch_readiness": str(patch_readiness or ""),
            "full_text_chars": len(a_redacted),
            "full_ref": {
                "store": "panel_chats_history.json" if src_norm == "panel" else "mcp_inline",
                "thread_id": str(thread_id or ""),
                "msg_ts": int(msg_ts or 0),
            },
            "superseded": False,
        }
        turns.append(turn_entry)
        if len(turns) > MAX_SHARED_MEMORY_TURNS:
            turns = turns[-MAX_SHARED_MEMORY_TURNS:]

        rec["rev"] = new_rev
        rec["updated_at"] = now_ts
        rec["turns"] = turns

        if isinstance(last_step_index, int) and last_step_index >= 0:
            prev_step = int(cursors.get("web_last_step_index", -1))
            if last_step_index > prev_step:
                cursors["web_last_step_index"] = last_step_index
            cursors["web_last_sync_at"] = now_ts

        if src_norm == "mcp" and not has_pending_panel:
            cursors["agy_last_rev"] = max(int(cursors.get("agy_last_rev") or 0), new_rev)
            cursors["agy_last_sync_at"] = now_ts

        if not summary_state.get("current_goal") and q_clean:
            summary_state["current_goal"] = q_clean[:180]
        summary_state["active_files"] = _merge_unique_files(
            list(summary_state.get("active_files") or []),
            turn_files,
            cap=MAX_SHARED_MEMORY_ACTIVE_FILES,
        )
        if new_decisions:
            cur_decs = list(summary_state.get("decisions") or [])
            seen_d = {str(d.get("text") or "").lower() for d in cur_decs if isinstance(d, dict)}
            for nd in new_decisions:
                if nd["text"].lower() not in seen_d:
                    cur_decs.append(nd)
                    seen_d.add(nd["text"].lower())
            summary_state["decisions"] = cur_decs[-MAX_SHARED_MEMORY_DECISIONS:]
        if next_act:
            summary_state["next_action"] = next_act

        if isinstance(host_snapshot, dict) and host_snapshot:
            rec["host_snapshot"] = copy.deepcopy(host_snapshot)
        if workspace_roots:
            rec["workspace_roots"] = [
                str(r).strip() for r in workspace_roots if isinstance(r, str) and r.strip()
            ][:6]

        data[key] = rec
        data = _evict_shared_memory_map(data)
        try:
            cl._atomic_write_json(mem_path, data)
        except Exception:
            pass
        return copy.deepcopy(rec)


def update_shared_memory_runtime(
    cid: str,
    *,
    web_last_step_index: Optional[int] = None,
    last_checkpoint_step: Optional[int] = None,
    host_snapshot: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Cập nhật con trỏ bước transcript & `host_snapshot` mà không làm tăng `rev`."""
    key = (cid or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {}
    cl, mem_path = _get_shared_memory_storage_helpers()
    now_ts = int(time.time())
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(mem_path)
        rec = data.get(key)
        if not isinstance(rec, dict):
            rec = _lazy_migrate_digest_unlocked(cl, data, key) or _new_shared_memory_record(key, now_ts=now_ts)
        cursors = rec.setdefault(
            "cursors",
            {
                "agy_last_rev": 0,
                "agy_last_sync_at": 0,
                "web_last_step_index": -1,
                "web_last_sync_at": 0,
                "last_checkpoint_step": -1,
            },
        )
        changed = False
        if isinstance(web_last_step_index, int) and web_last_step_index >= 0:
            if web_last_step_index > int(cursors.get("web_last_step_index", -1)):
                cursors["web_last_step_index"] = web_last_step_index
                cursors["web_last_sync_at"] = now_ts
                changed = True
        if isinstance(last_checkpoint_step, int) and last_checkpoint_step >= 0:
            if last_checkpoint_step != int(cursors.get("last_checkpoint_step", -1)):
                cursors["last_checkpoint_step"] = last_checkpoint_step
                changed = True
        if isinstance(host_snapshot, dict) and host_snapshot:
            prev_hash = str((rec.get("host_snapshot") or {}).get("state_hash") or "")
            new_hash = str(host_snapshot.get("state_hash") or "")
            if not prev_hash or new_hash != prev_hash:
                rec["host_snapshot"] = copy.deepcopy(host_snapshot)
                changed = True
        if changed:
            rec["updated_at"] = now_ts
            data[key] = rec
            data = _evict_shared_memory_map(data)
            try:
                cl._atomic_write_json(mem_path, data)
            except Exception:
                pass
        return copy.deepcopy(rec)


def _lookup_full_turn_text_unlocked(
    cl: Any,
    cid: str,
    turn: Dict[str, Any],
    inherited_from: str = "",
) -> Tuple[str, str]:
    """Đọc nguyên văn (question, answer) của 1 turn từ `panel_chats_history.json` hoặc `panel_chats.json`."""
    full_ref = turn.get("full_ref") if isinstance(turn.get("full_ref"), dict) else {}
    ref_tid = str(full_ref.get("thread_id") or turn.get("thread_id") or "").strip()
    ref_ts = int(full_ref.get("msg_ts") or 0)
    fallback_q = str(turn.get("user_q") or "")
    fallback_a = str(turn.get("assistant_digest") or "")

    hist_path = cl._PANEL_CHATS_FILE.parent / "panel_chats_history.json"
    candidate_keys = [cid]
    if inherited_from and inherited_from not in candidate_keys:
        candidate_keys.append(inherited_from)

    if hist_path.exists():
        hist_data = cl._read_json_dict(hist_path)
        for ck in candidate_keys:
            conv_rec = hist_data.get(ck)
            if not isinstance(conv_rec, dict):
                continue
            threads = conv_rec.get("threads")
            if not isinstance(threads, dict):
                continue
            search_threads = []
            if ref_tid and ref_tid in threads:
                search_threads.append(threads[ref_tid])
            for tid, th in threads.items():
                if tid != ref_tid:
                    search_threads.append(th)
            for th in search_threads:
                msgs = th.get("messages") if isinstance(th, dict) else None
                if not isinstance(msgs, list):
                    continue
                for idx, msg in enumerate(msgs):
                    if not isinstance(msg, dict) or msg.get("role") != "assistant":
                        continue
                    mts = int(msg.get("ts") or 0)
                    if ref_ts > 0 and mts == ref_ts:
                        a_full = str(msg.get("text") or "")
                        q_full = fallback_q
                        if idx > 0 and isinstance(msgs[idx - 1], dict) and msgs[idx - 1].get("role") == "user":
                            q_full = str(msgs[idx - 1].get("text") or q_full)
                        return q_full, a_full
    # Fallback theo panel_chats.json (legacy)
    if cl._PANEL_CHATS_FILE.exists():
        legacy = cl._read_json_dict(cl._PANEL_CHATS_FILE)
        for ck in candidate_keys:
            msgs = legacy.get(ck)
            if not isinstance(msgs, list):
                continue
            for idx, msg in enumerate(msgs):
                if not isinstance(msg, dict) or msg.get("role") != "assistant":
                    continue
                if ref_ts > 0 and int(msg.get("ts") or 0) == ref_ts:
                    a_full = str(msg.get("text") or "")
                    q_full = fallback_q
                    if idx > 0 and isinstance(msgs[idx - 1], dict) and msgs[idx - 1].get("role") == "user":
                        q_full = str(msgs[idx - 1].get("text") or q_full)
                    return q_full, a_full
    return fallback_q, fallback_a


def pull_shared_memory_delta(
    cid: str,
    *,
    since_rev: Optional[int] = None,
    max_turns: int = 6,
    max_chars: int = 6000,
    include_mcp: bool = False,
) -> Dict[str, Any]:
    """
    Kéo phần chênh lệch (Lazy Delta Pull) cho Antigravity theo đúng `conversation_id`.
    Cập nhật `agy_last_rev = max(agy_last_rev, max_returned_rev)` an toàn dưới cùng khóa
    `_FILE_THREAD_LOCK` khi `since_rev is None` để chống race condition.
    """
    key = (cid or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {"ok": False, "error": "Chưa ghim conversation_id hợp lệ.", "text": ""}

    cap_turns = max(1, min(24, int(max_turns or 6)))
    cap_chars = max(600, min(16000, int(max_chars or 6000)))
    cl, mem_path = _get_shared_memory_storage_helpers()
    now_ts = int(time.time())

    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(mem_path)
        rec = data.get(key)
        if not isinstance(rec, dict):
            rec = _lazy_migrate_digest_unlocked(cl, data, key)
        if not isinstance(rec, dict):
            return {
                "ok": True,
                "conversation_id": key,
                "base_rev": 0,
                "returned_max_rev": 0,
                "current_rev": 0,
                "count": 0,
                "text": "WebSync: Chưa có dữ liệu bộ nhớ chung trên Panel cho phiên này.",
            }

        cur_rev = int(rec.get("rev") or 0)
        cursors = rec.setdefault("cursors", {"agy_last_rev": 0, "agy_last_sync_at": 0, "web_last_step_index": -1, "web_last_sync_at": 0, "last_checkpoint_step": -1})
        base_rev = int(since_rev) if since_rev is not None else int(cursors.get("agy_last_rev") or 0)
        all_turns = list(rec.get("turns") or [])

        candidates = [
            t
            for t in all_turns
            if isinstance(t, dict)
            and not t.get("superseded")
            and int(t.get("rev") or 0) > base_rev
            and (include_mcp or since_rev is not None or str(t.get("source") or "panel").lower() == "panel")
        ]
        selected = candidates[-cap_turns:] if len(candidates) > cap_turns else candidates

        if not selected:
            # Nếu rev tăng do revert/marker mà không còn turn Panel nào mới, đồng bộ con trỏ nếu since_rev is None
            if since_rev is None and cur_rev > int(cursors.get("agy_last_rev") or 0):
                cursors["agy_last_rev"] = cur_rev
                cursors["agy_last_sync_at"] = now_ts
                data[key] = rec
                try:
                    cl._atomic_write_json(mem_path, data)
                except Exception:
                    pass
            return {
                "ok": True,
                "conversation_id": key,
                "base_rev": base_rev,
                "returned_max_rev": base_rev,
                "current_rev": cur_rev,
                "count": 0,
                "text": f"WebSync: Không có lượt Panel mới kể từ rev {base_rev} (đã đồng bộ).",
            }

        max_returned_rev = max(int(t.get("rev") or 0) for t in selected)
        summary_state = rec.get("summary_state") if isinstance(rec.get("summary_state"), dict) else {}
        inherited_from = str(rec.get("inherited_from") or "")

        lines: List[str] = [
            f"[WebSync Delta | phiên #{key[:8]} | rev {base_rev} → {max_returned_rev} | {len(selected)} lượt mới]"
        ]
        if summary_state.get("current_goal"):
            lines.append(f"- **Mục tiêu:** {summary_state['current_goal']}")
        if summary_state.get("active_files"):
            lines.append(f"- **Tệp trọng tâm:** {', '.join(summary_state['active_files'][:8])}")
        decs = [d for d in (summary_state.get("decisions") or []) if isinstance(d, dict) and d.get("text")]
        if decs:
            dec_parts = []
            for d in decs[-6:]:
                tag = "[MỚI] " if int(d.get("rev") or 0) > base_rev else ""
                dec_parts.append(f"  - {tag}{d['text']}")
            lines.append("- **Quyết định đã chốt:**\n" + "\n".join(dec_parts))
        if summary_state.get("next_action"):
            lines.append(f"- **Bước tiếp theo:** {summary_state['next_action']}")

        lines.append("\n### Lượt trao đổi mới từ Gemini Web")
        inline_single_full = (
            len(selected) == 1
            and int(selected[0].get("full_text_chars") or 0) <= SHARED_MEMORY_INLINE_FULL_CHARS
        )
        for t in selected:
            tid = str(t.get("turn_id") or "")
            trev = int(t.get("rev") or 0)
            src_lbl = "Panel" if str(t.get("source") or "panel").lower() == "panel" else "MCP"
            pr = str(t.get("patch_readiness") or "")
            pr_note = f" | patch={pr}" if pr else ""
            files = [str(f) for f in (t.get("files") or []) if f][:6]
            f_note = f"\n  - Tệp: {', '.join(files)}" if files else ""

            if inline_single_full:
                q_full, a_full = _lookup_full_turn_text_unlocked(cl, key, t, inherited_from=inherited_from)
                q_show = _collapse_ws(transcript_reader.redact_secrets(q_full), 320)
                a_show = transcript_reader.redact_secrets(a_full).strip()
                lines.append(
                    f"- **[{tid} | rev {trev} | {src_lbl}{pr_note}]**\n"
                    f"  - Hỏi: {q_show}\n"
                    f"  - Nội dung đầy đủ:\n{a_show}{f_note}"
                )
            else:
                q_show = str(t.get("user_q") or "")
                a_show = str(t.get("assistant_digest") or "")
                full_hint = (
                    f" *(toàn văn {int(t.get('full_text_chars') or 0)} ký tự — dùng `mode=\"full_turn\", turn_id=\"{tid}\"` nếu cần chi tiết)*"
                    if int(t.get("full_text_chars") or 0) > len(a_show) + 80
                    else ""
                )
                lines.append(
                    f"- **[{tid} | rev {trev} | {src_lbl}{pr_note}]**\n"
                    f"  - Hỏi: {q_show}\n"
                    f"  - Tóm tắt: {a_show}{full_hint}{f_note}"
                )

        if len(candidates) > len(selected):
            lines.append(
                f"\n*(Còn {len(candidates) - len(selected)} lượt cũ hơn ngoài cửa sổ `max_turns={cap_turns}`; dùng `mode=\"search\"` nếu cần tra cứu.)*"
            )

        out_text = transcript_reader.redact_secrets("\n".join(lines).strip())
        if len(out_text) > cap_chars:
            out_text = out_text[: cap_chars - 24].rstrip() + "\n...[đã rút gọn]"

        if since_rev is None:
            cursors["agy_last_rev"] = max(int(cursors.get("agy_last_rev") or 0), max_returned_rev)
            cursors["agy_last_sync_at"] = now_ts
            data[key] = rec
            try:
                cl._atomic_write_json(mem_path, data)
            except Exception:
                pass

        return {
            "ok": True,
            "conversation_id": key,
            "base_rev": base_rev,
            "returned_max_rev": max_returned_rev,
            "current_rev": cur_rev,
            "count": len(selected),
            "text": out_text,
        }


def get_shared_memory_full_turn(
    cid: str,
    turn_id: str,
    *,
    max_chars: int = 12000,
) -> Dict[str, Any]:
    """Đọc toàn văn 1 lượt cụ thể theo `turn_id` trong đúng phiên `conversation_id` (không lùi `agy_last_rev`)."""
    key = (cid or "").strip()
    tid = (turn_id or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {"ok": False, "error": "Chưa ghim conversation_id hợp lệ.", "text": ""}
    if not tid:
        return {"ok": False, "error": "Thiếu tham số turn_id cho mode='full_turn'.", "text": ""}

    cap_chars = max(800, min(16000, int(max_chars or 12000)))
    cl, mem_path = _get_shared_memory_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(mem_path)
        rec = data.get(key)
        if not isinstance(rec, dict):
            rec = _lazy_migrate_digest_unlocked(cl, data, key)
        if not isinstance(rec, dict):
            return {"ok": False, "error": f"Không tìm thấy bộ nhớ chung cho phiên #{key[:8]}.", "text": ""}

        turns = list(rec.get("turns") or [])
        target = next((t for t in turns if isinstance(t, dict) and str(t.get("turn_id") or "") == tid), None)
        if target is None:
            return {"ok": False, "error": f"Không tìm thấy turn_id='{tid}' trong phiên #{key[:8]}.", "text": ""}

        inherited_from = str(rec.get("inherited_from") or "")
        q_full, a_full = _lookup_full_turn_text_unlocked(cl, key, target, inherited_from=inherited_from)
        q_clean = transcript_reader.redact_secrets(q_full or "").strip()
        a_clean = transcript_reader.redact_secrets(a_full or "").strip()
        sup_note = " (ĐÃ HOÀN TÁC)" if target.get("superseded") else ""
        header = f"[WebSync Full Turn | {tid} | rev {int(target.get('rev') or 0)}{sup_note}]"
        body = f"{header}\n\n**Câu hỏi:**\n{q_clean}\n\n**Phản hồi Gemini Web:**\n{a_clean}"
        if len(body) > cap_chars:
            body = body[: cap_chars - 24].rstrip() + "\n...[đã rút gọn]"
        return {
            "ok": True,
            "conversation_id": key,
            "turn_id": tid,
            "rev": int(target.get("rev") or 0),
            "text": body,
        }


def search_shared_memory(
    cid: str,
    query: str,
    *,
    max_results: int = 6,
    max_chars: int = 6000,
) -> Dict[str, Any]:
    """Tìm kiếm chỉ trong phạm vi phiên `conversation_id` trên decisions, turns và lịch sử toàn văn Panel."""
    key = (cid or "").strip()
    q_raw = (query or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {"ok": False, "error": "Chưa ghim conversation_id hợp lệ.", "text": ""}
    if not q_raw:
        return {"ok": False, "error": "Thiếu từ khóa query cho mode='search'.", "text": ""}

    cap_res = max(1, min(12, int(max_results or 6)))
    cap_chars = max(800, min(16000, int(max_chars or 6000)))
    tokens = [tok.lower() for tok in re.split(r"\s+", q_raw) if len(tok.strip()) >= 2]
    if not tokens:
        tokens = [q_raw.lower()]

    def _match_score(text: str) -> int:
        low = (text or "").lower()
        if q_raw.lower() in low:
            return len(tokens) + 2
        return sum(1 for tok in tokens if tok in low)

    def _make_snippet(text: str, max_len: int = 280) -> str:
        clean = transcript_reader.redact_secrets(text or "")
        low = clean.lower()
        pos = low.find(q_raw.lower())
        if pos < 0:
            for tok in tokens:
                pos = low.find(tok)
                if pos >= 0:
                    break
        if pos < 0:
            return _collapse_ws(clean, max_len)
        start = max(0, pos - 90)
        end = min(len(clean), start + max_len)
        snippet = _collapse_ws(clean[start:end], max_len)
        if start > 0:
            snippet = "…" + snippet
        if end < len(clean):
            snippet = snippet.rstrip("…") + "…"
        return snippet

    cl, mem_path = _get_shared_memory_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(mem_path)
        rec = data.get(key)
        if not isinstance(rec, dict):
            rec = _lazy_migrate_digest_unlocked(cl, data, key)

        hits: List[Tuple[int, str]] = []
        seen_keys = set()
        inherited_from = ""

        if isinstance(rec, dict):
            inherited_from = str(rec.get("inherited_from") or "")
            decs = (rec.get("summary_state") or {}).get("decisions") or []
            for d in decs:
                if not isinstance(d, dict):
                    continue
                dtxt = str(d.get("text") or "")
                sc = _match_score(dtxt)
                if sc > 0:
                    hits.append((sc + 2, f"- **[Quyết định | rev {int(d.get('rev') or 0)}]** {dtxt}"))
            for t in reversed(list(rec.get("turns") or [])):
                if not isinstance(t, dict) or t.get("superseded"):
                    continue
                blob = " ".join(
                    [
                        str(t.get("user_q") or ""),
                        str(t.get("assistant_digest") or ""),
                        " ".join(str(f) for f in (t.get("files") or [])),
                    ]
                )
                sc = _match_score(blob)
                if sc > 0:
                    tid = str(t.get("turn_id") or "")
                    seen_keys.add(tid)
                    hits.append(
                        (
                            sc + 1,
                            f"- **[{tid} | rev {int(t.get('rev') or 0)}]** Q: {t.get('user_q') or ''}\n"
                            f"  Snippet: {_make_snippet(blob)}",
                        )
                    )

        # Tìm mở rộng trong panel_chats_history.json (các lượt cũ đã trôi khỏi ring-buffer 24 lượt)
        hist_path = cl._PANEL_CHATS_FILE.parent / "panel_chats_history.json"
        if hist_path.exists():
            hist_data = cl._read_json_dict(hist_path)
            for ck in ([key, inherited_from] if inherited_from else [key]):
                conv_rec = hist_data.get(ck)
                if not isinstance(conv_rec, dict):
                    continue
                threads = conv_rec.get("threads")
                if not isinstance(threads, dict):
                    continue
                for th_id, th in threads.items():
                    msgs = th.get("messages") if isinstance(th, dict) else None
                    if not isinstance(msgs, list):
                        continue
                    for idx, m in enumerate(msgs):
                        if not isinstance(m, dict):
                            continue
                        txt = str(m.get("text") or "")
                        sc = _match_score(txt)
                        if sc > 0:
                            dedup = f"{ck}:{th_id}:{idx}"
                            if dedup in seen_keys:
                                continue
                            seen_keys.add(dedup)
                            role_lbl = "User" if m.get("role") == "user" else "Gemini Web"
                            hits.append(
                                (
                                    sc,
                                    f"- **[Lịch sử {th_id} | {role_lbl}]** {_make_snippet(txt)}",
                                )
                            )

        if not hits:
            return {
                "ok": True,
                "conversation_id": key,
                "count": 0,
                "text": f"WebSync Search: Không tìm thấy kết quả khớp '{q_raw}' trong phiên #{key[:8]}.",
            }

        hits.sort(key=lambda item: item[0], reverse=True)
        top_lines = [h[1] for h in hits[:cap_res]]
        out_text = transcript_reader.redact_secrets(
            f"[WebSync Search | phiên #{key[:8]} | query='{q_raw}' | {len(top_lines)} kết quả]\n"
            + "\n".join(top_lines)
        )
        if len(out_text) > cap_chars:
            out_text = out_text[: cap_chars - 24].rstrip() + "\n...[đã rút gọn]"
        return {
            "ok": True,
            "conversation_id": key,
            "count": len(top_lines),
            "text": out_text,
        }


def mark_shared_memory_turns_superseded(
    cid: str,
    *,
    from_msg_ts: int = 0,
    thread_id: str = "",
) -> Dict[str, Any]:
    """Đánh dấu `superseded=True` các lượt Panel bị Hoàn tác (Undo) và tăng `rev += 1` đơn điệu."""
    key = (cid or "").strip()
    if not key or key in ("standalone", "unpinned"):
        return {}
    cl, mem_path = _get_shared_memory_storage_helpers()
    now_ts = int(time.time())
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(mem_path)
        rec = data.get(key)
        if not isinstance(rec, dict):
            return {}
        turns = list(rec.get("turns") or [])
        changed = False
        for t in turns:
            if not isinstance(t, dict) or t.get("superseded"):
                continue
            if str(t.get("source") or "panel").lower() != "panel":
                continue
            full_ref = t.get("full_ref") if isinstance(t.get("full_ref"), dict) else {}
            t_tid = str(full_ref.get("thread_id") or t.get("thread_id") or "")
            t_ts = int(full_ref.get("msg_ts") or 0)
            if thread_id and t_tid and t_tid != thread_id:
                continue
            if from_msg_ts > 0 and t_ts > 0 and t_ts >= from_msg_ts:
                t["superseded"] = True
                changed = True
            elif from_msg_ts <= 0 and (not thread_id or t_tid == thread_id):
                t["superseded"] = True
                changed = True
        if changed:
            rec["rev"] = int(rec.get("rev") or 0) + 1
            rec["updated_at"] = now_ts
            rec["turns"] = turns
            data[key] = rec
            try:
                cl._atomic_write_json(mem_path, data)
            except Exception:
                pass
        return copy.deepcopy(rec)


def clone_shared_memory_for_handover(old_cid: str, new_cid: str) -> Dict[str, Any]:
    """
    Sao chép độc lập (deep-clone) `summary_state` + tối đa 5 lượt chốt cuối từ `old_cid` sang `new_cid`.
    Đặt `rev = 1, agy_last_rev = 1` (vì AGY vừa nhận bản handover ở tin nhắn mở đầu) và `web_last_step_index = 0`.
    An toàn tuyệt đối kể cả khi người dùng xóa phiên cũ trên Antigravity sau đó.
    """
    src_key = (old_cid or "").strip()
    dst_key = (new_cid or "").strip()
    if not src_key or not dst_key or src_key.lower() == dst_key.lower():
        return {}
    cl, mem_path = _get_shared_memory_storage_helpers()
    now_ts = int(time.time())
    with cl._FILE_THREAD_LOCK:
        data = cl._read_json_dict(mem_path)
        src_rec = data.get(src_key)
        if not isinstance(src_rec, dict):
            src_rec = _lazy_migrate_digest_unlocked(cl, data, src_key)
        if not isinstance(src_rec, dict):
            return {}

        cloned = _new_shared_memory_record(dst_key, now_ts=now_ts)
        cloned["inherited_from"] = src_key
        cloned["rev"] = 1
        cloned["cursors"]["agy_last_rev"] = 1
        cloned["cursors"]["agy_last_sync_at"] = now_ts
        cloned["cursors"]["web_last_step_index"] = 0
        cloned["summary_state"] = copy.deepcopy(src_rec.get("summary_state") or cloned["summary_state"])
        if src_rec.get("workspace_roots"):
            cloned["workspace_roots"] = list(src_rec.get("workspace_roots") or [])[:6]
        valid_turns = [
            copy.deepcopy(t)
            for t in (src_rec.get("turns") or [])
            if isinstance(t, dict) and not t.get("superseded")
        ][-5:]
        for idx, t in enumerate(valid_turns, start=1):
            t["turn_id"] = f"h_{idx:04d}"
            t["rev"] = 1
        cloned["turns"] = valid_turns
        data[dst_key] = cloned
        data = _evict_shared_memory_map(data)
        try:
            cl._atomic_write_json(mem_path, data)
        except Exception:
            pass
        return copy.deepcopy(cloned)


def try_auto_inherit_shared_memory(new_cid: str, first_user_text: str) -> Dict[str, Any]:
    """
    Nếu phiên `new_cid` chưa có bộ nhớ chung (`rev == 0`) và tin nhắn đầu chứa tham chiếu chuẩn
    `conversation://<old_cid>` trỏ tới một phiên cũ còn tồn tại trong `panel_shared_memory.json`
    (kể cả khi `brain/<old_cid>` đã bị Antigravity xóa), tự động kế thừa `summary_state`.
    """
    dst_key = (new_cid or "").strip()
    if not dst_key or dst_key in ("standalone", "unpinned") or not first_user_text:
        return {}
    m = _CONV_REF_URI_RE.search(first_user_text)
    if not m:
        return {}
    old_cid = m.group(1).strip()
    if not old_cid or old_cid.lower() == dst_key.lower():
        return {}
    existing = load_shared_memory(dst_key)
    if existing and int(existing.get("rev") or 0) > 0:
        return existing
    return clone_shared_memory_for_handover(old_cid, dst_key)


def format_shared_memory_for_web(cid: str, max_chars: int = MAX_SHARED_SESSION_DIGEST_CHARS) -> str:
    """Định dạng sổ tay phiên chung từ `panel_shared_memory.json` để bơm sang Gemini Web (fallback digest cũ)."""
    rec = load_shared_memory(cid)
    if not rec:
        return format_shared_digest_block(cid, max_chars=max_chars)
    ss = rec.get("summary_state") if isinstance(rec.get("summary_state"), dict) else {}
    turns = [t for t in (rec.get("turns") or []) if isinstance(t, dict) and not t.get("superseded")]
    if not turns and not ss.get("decisions") and not ss.get("current_goal"):
        return format_shared_digest_block(cid, max_chars=max_chars)

    lines: List[str] = [f"[SỔ TAY PHIÊN CHUNG (PANEL + MCP)] (Shared Memory rev={int(rec.get('rev') or 0)})"]
    if rec.get("inherited_from"):
        lines.append(f"- Kế thừa từ phiên #{str(rec['inherited_from'])[:8]}")
    if ss.get("current_goal"):
        lines.append(f"- Mục tiêu: {ss['current_goal']}")
    decs = [d for d in (ss.get("decisions") or []) if isinstance(d, dict) and d.get("text")]
    if decs:
        lines.append("- Quyết định đã chốt: " + " | ".join(str(d["text"]) for d in decs[-5:]))
    if ss.get("active_files"):
        lines.append("- Tệp trọng tâm: " + ", ".join(str(f) for f in ss["active_files"][:8]))
    if ss.get("next_action"):
        lines.append(f"- Bước tiếp theo: {ss['next_action']}")
    for t in turns[-MAX_SHARED_DIGEST_ENTRIES:]:
        src = "Panel" if str(t.get("source") or "panel").lower() == "panel" else "MCP"
        q_txt = _collapse_ws(transcript_reader.redact_secrets(str(t.get("user_q") or "")), 140)
        a_txt = _collapse_ws(transcript_reader.redact_secrets(str(t.get("assistant_digest") or "")), 220)
        files = [str(f) for f in (t.get("files") or []) if f][:4]
        f_note = f" [tệp: {', '.join(files)}]" if files else ""
        lines.append(f"- [{src}|r{int(t.get('rev') or 0)}] Q: {q_txt} → A: {a_txt}{f_note}")

    text = transcript_reader.redact_secrets("\n".join(lines).strip())
    if len(text) > max_chars:
        text = text[: max(1, max_chars - 14)].rstrip() + "\n...[rút gọn]"
    return text


def clear_shared_memory(cid: str = "", clear_all: bool = False) -> None:
    cl, mem_path = _get_shared_memory_storage_helpers()
    with cl._FILE_THREAD_LOCK:
        if clear_all:
            if mem_path.exists():
                try:
                    cl._atomic_write_json(mem_path, {})
                except Exception:
                    pass
            return
        key = (cid or "").strip()
        if not key or not mem_path.exists():
            return
        data = cl._read_json_dict(mem_path)
        if key in data:
            data.pop(key, None)
            try:
                cl._atomic_write_json(mem_path, data)
            except Exception:
                pass


async def async_load_shared_memory(cid: str) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return load_shared_memory(cid)


async def async_get_shared_memory_sync_badge(cid: str) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return get_shared_memory_sync_badge(cid)


async def async_record_shared_memory_turn(cid: str, **kwargs: Any) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return record_shared_memory_turn(cid, **kwargs)


async def async_update_shared_memory_runtime(cid: str, **kwargs: Any) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return update_shared_memory_runtime(cid, **kwargs)


async def async_pull_shared_memory_delta(cid: str, **kwargs: Any) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return pull_shared_memory_delta(cid, **kwargs)


async def async_get_shared_memory_full_turn(cid: str, turn_id: str, **kwargs: Any) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return get_shared_memory_full_turn(cid, turn_id, **kwargs)


async def async_search_shared_memory(cid: str, query: str, **kwargs: Any) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return search_shared_memory(cid, query, **kwargs)


async def async_mark_shared_memory_turns_superseded(cid: str, **kwargs: Any) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return mark_shared_memory_turns_superseded(cid, **kwargs)


async def async_clone_shared_memory_for_handover(old_cid: str, new_cid: str) -> Dict[str, Any]:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        return clone_shared_memory_for_handover(old_cid, new_cid)


async def async_clear_shared_memory(cid: str = "", clear_all: bool = False) -> None:
    cl, _ = _get_shared_memory_storage_helpers()
    async with cl.get_persist_lock():
        clear_shared_memory(cid=cid, clear_all=clear_all)
