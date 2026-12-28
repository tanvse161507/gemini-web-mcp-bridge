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

# Optional test override for digest storage path
_PANEL_DIGESTS_FILE: Optional[Path] = None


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
