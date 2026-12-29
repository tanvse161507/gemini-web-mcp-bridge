"""
Đọc trực tiếp lịch sử hội thoại Antigravity từ file nhật ký chuẩn trên máy cục bộ:
  ~/.gemini/antigravity/brain/<conversation-id>/.system_generated/logs/transcript.jsonl
  ~/.gemini/antigravity/brain/<conversation-id>/.system_generated/logs/transcript_full.jsonl

Cam kết cách ly tuyệt đối theo từng phiên:
- Chỉ đọc đúng file của `conversation_id` được ghim.
- TUYỆT ĐỐI KHÔNG tự fallback sang phiên khác nếu ID không tồn tại hoặc mơ hồ.
- Chế độ auto chỉ nhận diện khi có duy nhất 1 phiên vừa hoạt động trong `max_auto_age_sec` giây.
- Tự động che giấu cookie/token/API key/JWT/bí mật nhạy cảm trước khi trả về.
- Không bao giờ làm rò rỉ nội dung `SYSTEM | SYSTEM_MESSAGE` (`<Identity>`).
"""

from collections import deque
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any, Dict, Iterator, List, Optional, Tuple

BRAIN_DIR = Path(
    os.getenv("ANTIGRAVITY_BRAIN_DIR")
    or (Path.home() / ".gemini" / "antigravity" / "brain")
)
_PATH_HINTS_CACHE: Dict[Tuple[str, str], Tuple[int, int, Dict[str, Any]]] = {}
_MAX_PATH_HINTS_CACHE = 64
_CONV_META_CACHE: Dict[Tuple[str, str], Tuple[int, int, int, Optional[Dict[str, Any]]]] = {}
_MAX_CONV_META_CACHE = 2048
_LEADING_MD_HEADING_RE = re.compile(r"^\s*#{1,6}\s+")

_CONV_ID_RE = re.compile(r"^[0-9a-fA-F-]{8,64}$")
_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.S)
_ADD_META_RE = re.compile(r"<ADDITIONAL_METADATA>\s*(.*?)\s*</ADDITIONAL_METADATA>", re.S)
_ACTIVE_DOC_RE = re.compile(r"(?im)^Active Document:\s*(.+)$")
_CURSOR_LINE_RE = re.compile(r"(?im)^Cursor is on line:\s*(\d+)")
_WIN_ABS_PATH_RE = re.compile(r"([A-Za-z]:[\\/][^\s\"'<>|()*?,\r\n]+)")
_POSIX_ABS_PATH_RE = re.compile(r"(?<![A-Za-z0-9:/])(/(?:[^\s\"'<>|()*?,\r\n]+/)*[^\s\"'<>|()*?,\r\n]+)")

_PATH_ARG_KEYS = (
    "Path",
    "path",
    "TargetFile",
    "AbsolutePath",
    "file_path",
    "Directory",
    "SearchDirectory",
    "SearchPath",
    "TargetDir",
    "Cwd",
    "cwd",
    "ProjectDir",
    "project_dir",
    "workspace_dir",
    "scan_directory",
)

_SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
    re.compile(r"(?:g\.a000|sidts-|APD_)[^\s\"'<>`]+"),
    re.compile(r"AIza[0-9A-Za-z_-]{16,}"),
    re.compile(r"\bsk-[0-9A-Za-z_-]{16,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[0-9A-Za-z]{16,}"),
    re.compile(r"\bgithub_pat_[0-9A-Za-z_]{16,}"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.eyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]*"),
    re.compile(
        r"(?i)(?:__Secure-1PSID(?:TS|CC)?|GEMINI_SECURE_1PSID(?:TS|CC)?|FIREBASE_TOKEN|ANTIGRAVITY_CSRF_TOKEN)\s*[:=]\s*[^\s;,\"']+"
    ),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]{8,}"),
    re.compile(
        r"(?i)\b(authorization|cookie|set-cookie|api[_-]?key|password|secret|csrf_token|access_token|refresh_token|auth_token|token)\s*[:=]\s*(?:Bearer\s+)?(?:\"[^\"\r\n]+\"|'[^'\r\n]+'|[^\s;,]+)"
    ),
]


def redact_secrets(text: str) -> str:
    """Che giấu cookie, API key, JWT, token hoặc bí mật nhạy cảm nếu xuất hiện."""
    if not text:
        return ""
    out = text
    for pat in _SECRET_PATTERNS:
        if pat.groups >= 1:
            out = pat.sub(lambda m: f"{m.group(1)}=[REDACTED]", out)
        else:
            out = pat.sub("[REDACTED]", out)
    return out


def _extract_user_text(raw: str) -> str:
    reqs = _USER_REQ_RE.findall(raw or "")
    if reqs:
        return "\n".join(r.strip() for r in reqs if r.strip()).strip()
    cleaned = _ADD_META_RE.sub("", raw or "").strip()
    return cleaned


def _decode_arg_str(val: Any) -> str:
    if isinstance(val, str):
        s = val.strip()
        if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
            try:
                decoded = json.loads(s)
                if isinstance(decoded, str):
                    return decoded.strip()
            except Exception:
                pass
        return s
    return ""


def _is_inside_gemini_dir(path_str: str) -> bool:
    s = (path_str or "").strip()
    if not s:
        return False
    norm = s.replace("\\", "/").lower().rstrip("/")
    try:
        p = Path(s).resolve(strict=False)
        gem_root = (Path.home() / ".gemini").resolve(strict=False)
        scratch_root = (gem_root / "antigravity" / "scratch").resolve(strict=False)
        if p.is_relative_to(gem_root):
            if p != scratch_root and p.is_relative_to(scratch_root):
                return False
            return True
    except Exception:
        pass
    if "/.gemini/" in (norm + "/"):
        # Chỉ cho phép thư mục con trực tiếp/gián tiếp bên trong /.gemini/antigravity/scratch/<project>
        marker = "/.gemini/antigravity/scratch/"
        if marker in norm and not norm.endswith(marker.rstrip("/")) and ".." not in norm.split("/"):
            return False
        return True
    return False


def _extract_paths_from_text(text: str) -> List[str]:
    if not text:
        return []
    found: List[str] = []
    # Loại bỏ URL trước khi tìm đường dẫn
    no_urls = re.sub(r"https?://\S+", " ", text)
    stripped = no_urls.strip().strip("\"'")
    if re.match(r"^[A-Za-z]:[\\/]", stripped) or (
        stripped.startswith("/") and not stripped.startswith("//") and stripped.count("/") >= 2
    ):
        cand = stripped.rstrip(".,;:\"'")
        if cand and not _is_inside_gemini_dir(cand):
            try:
                if Path(cand).exists():
                    return [cand]
            except OSError:
                pass
    for m in _WIN_ABS_PATH_RE.findall(no_urls):
        p = m.rstrip(").,;:\"'")
        if p and not _is_inside_gemini_dir(p):
            found.append(p)
    for m in _POSIX_ABS_PATH_RE.findall(no_urls):
        p = m.rstrip(").,;:\"'")
        if p and p != "/" and not _is_inside_gemini_dir(p):
            # Chỉ giữ path có ít nhất 2 segment (ví dụ /workspace/repo)
            if p.count("/") >= 2:
                found.append(p)
    return found


def _extract_additional_metadata(raw: str) -> Dict[str, Any]:
    meta_match = _ADD_META_RE.search(raw or "")
    if not meta_match:
        return {}
    meta_body = meta_match.group(1)
    result: Dict[str, Any] = {}
    doc_match = _ACTIVE_DOC_RE.search(meta_body)
    if doc_match:
        doc_val = redact_secrets(doc_match.group(1).strip())
        if doc_val:
            result["active_document"] = doc_val
            doc_paths: List[str] = []
            stripped_doc = doc_val.strip().strip("\"'")
            is_abs = bool(re.match(r"^[A-Za-z]:[\\/]", stripped_doc)) or (
                stripped_doc.startswith("/") and not stripped_doc.startswith("//")
            )
            if is_abs:
                cand_path = stripped_doc
                lang_suffix_m = re.match(
                    r"^([A-Za-z]:[\\/].+?)\s+\([A-Z0-9_+-]{2,}\)$", stripped_doc
                ) or re.match(
                    r"^(/[^()\r\n]+?)\s+\([A-Z0-9_+-]{2,}\)$", stripped_doc
                )
                try:
                    exists_full = Path(stripped_doc).exists()
                except OSError:
                    exists_full = False
                if not exists_full and lang_suffix_m:
                    cand_path = lang_suffix_m.group(1).strip().strip("\"'")
                cand_path = cand_path.rstrip(".,;:\"'")
                if cand_path and not _is_inside_gemini_dir(cand_path):
                    doc_paths.append(cand_path)
            if not doc_paths:
                doc_paths = _extract_paths_from_text(doc_val)
            if doc_paths:
                result["path_hints"] = doc_paths
    cur_match = _CURSOR_LINE_RE.search(meta_body)
    if cur_match:
        try:
            result["cursor_line"] = int(cur_match.group(1))
        except ValueError:
            pass
    return result


def _summarize_tool_calls(tool_calls: Any) -> Tuple[List[Dict[str, Any]], List[str]]:
    if not isinstance(tool_calls, list):
        return [], []
    summaries: List[Dict[str, Any]] = []
    extracted_paths: List[str] = []
    for tc in tool_calls:
        if not isinstance(tc, dict):
            continue
        name = str(tc.get("name") or "tool").strip()
        args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
        arg_preview_parts: List[str] = []
        if name == "call_mcp_tool":
            srv = _decode_arg_str(args.get("ServerName"))
            tname = _decode_arg_str(args.get("ToolName"))
            label = f"{srv}.{tname}" if (srv and tname) else (tname or srv)
            if label:
                arg_preview_parts.append(_single_line(redact_secrets(label), 48))
            sub_args = args.get("Arguments")
            if isinstance(sub_args, dict):
                arg_preview_parts.append(f"{len(sub_args)} args")
                for k in _PATH_ARG_KEYS:
                    if k in sub_args:
                        p_str = _decode_arg_str(sub_args.get(k))
                        if p_str and not _is_inside_gemini_dir(p_str):
                            extracted_paths.append(p_str)
        elif name == "invoke_subagent":
            t_type = _decode_arg_str(args.get("TypeName"))
            role = _decode_arg_str(args.get("Role"))
            if t_type:
                arg_preview_parts.append(_single_line(redact_secrets(t_type), 24))
            if role:
                arg_preview_parts.append(_single_line(redact_secrets(role), 36))
        elif name == "send_message":
            recip = _decode_arg_str(args.get("Recipient"))
            if recip:
                arg_preview_parts.append(recip[:12])
        if not arg_preview_parts:
            for k in _PATH_ARG_KEYS:
                if k in args:
                    p_str = _decode_arg_str(args.get(k))
                    if p_str:
                        if not _is_inside_gemini_dir(p_str):
                            extracted_paths.append(p_str)
                        leaf = p_str.replace("\\", "/").rstrip("/").split("/")[-1] or p_str
                        arg_preview_parts.append(leaf)
                        break
        if not arg_preview_parts:
            for k in ("CommandLine", "query", "Query", "Pattern", "toolSummary"):
                if k in args:
                    v = _decode_arg_str(args.get(k))
                    if v:
                        arg_preview_parts.append(_single_line(redact_secrets(v), 48))
                        break
        summary_str = (
            f"{name}({', '.join(arg_preview_parts)})" if arg_preview_parts else f"{name}()"
        )
        summaries.append(
            {
                "name": name,
                "summary": redact_secrets(summary_str),
            }
        )
    return summaries, extracted_paths


def _format_updated_label(mtime: float) -> str:
    dt = datetime.fromtimestamp(mtime)
    now = datetime.now()
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    return dt.strftime("%d/%m %H:%M")


def _single_line(text: str, max_len: int) -> str:
    s = " ".join((text or "").split())
    if len(s) > max_len:
        return s[:max_len] + "…"
    return s


def _transcript_path(conversation_id: str, full: bool = False) -> Optional[Path]:
    cid = (conversation_id or "").strip()
    if not _CONV_ID_RE.fullmatch(cid):
        return None
    filename = "transcript_full.jsonl" if full else "transcript.jsonl"
    return BRAIN_DIR / cid / ".system_generated" / "logs" / filename


def is_user_conversation(conversation_id: str) -> bool:
    """
    Kiểm tra chặt chẽ `conversation_id` có phải cuộc trò chuyện người dùng hợp lệ hay không:
    - ID phải khớp `^[0-9a-fA-F-]{8,64}$`.
    - Dòng đầu tiên của `transcript.jsonl` phải có `source == "USER_EXPLICIT"` và `type == "USER_INPUT"`.
    """
    tp = _transcript_path(conversation_id, full=False)
    if tp is None:
        return False
    try:
        st = tp.stat()
    except OSError:
        return False
    if st.st_size <= 0:
        return False

    try:
        with tp.open("rb") as f:
            first_line = f.readline(2_000_000).decode("utf-8", errors="replace").strip()
        if not first_line:
            return False
        first_obj = json.loads(first_line)
        return (
            isinstance(first_obj, dict)
            and first_obj.get("source") == "USER_EXPLICIT"
            and first_obj.get("type") == "USER_INPUT"
        )
    except Exception:
        return False


def _extract_workspace_hint_from_lines(lines: List[str]) -> str:
    for line in reversed(lines):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        if obj.get("source") == "USER_EXPLICIT" and obj.get("type") == "USER_INPUT":
            meta = _extract_additional_metadata(obj.get("content") or "")
            for p in meta.get("path_hints") or []:
                leaf = p.replace("\\", "/").rstrip("/").split("/")[-1]
                if leaf:
                    return leaf
        elif obj.get("source") == "MODEL" and obj.get("type") == "PLANNER_RESPONSE":
            _, paths = _summarize_tool_calls(obj.get("tool_calls"))
            for p in paths:
                parts = [seg for seg in p.replace("\\", "/").split("/") if seg]
                if len(parts) >= 2:
                    return parts[-2]
                if parts:
                    return parts[-1]
    return ""


def _read_external_conv_title(cid: str) -> str:
    """Ưu tiên tiêu đề sạch từ annotations/<cid>.pbtxt hoặc conversation_summaries.db."""
    root = BRAIN_DIR.parent
    ann_path = root / "annotations" / f"{cid}.pbtxt"
    if ann_path.is_file():
        try:
            txt = ann_path.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'title:\s*"((?:[^"\\]|\\.)*)"', txt)
            if m:
                try:
                    val = json.loads(f'"{m.group(1)}"')
                except Exception:
                    val = m.group(1)
                cleaned = " ".join(str(val or "").split())
                if cleaned:
                    return cleaned
        except OSError:
            pass
    db_path = root / "conversation_summaries.db"
    if db_path.is_file():
        con = None
        try:
            con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=0.3)
            row = con.execute(
                "SELECT title FROM conversation_summaries WHERE conversation_id = ? LIMIT 1",
                (cid,),
            ).fetchone()
            if row and row[0]:
                cleaned = " ".join(str(row[0]).split())
                if cleaned:
                    return cleaned
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
    return ""


def get_conversation_meta(conversation_id: str) -> Optional[Dict[str, Any]]:
    """
    Đọc metadata chính xác của 1 phiên người dùng từ disk (không bao giờ trả về phiên khác).
    Trả về None nếu ID sai định dạng, file không tồn tại, hoặc là phiên subagent.
    Cache theo (BRAIN_DIR, cid, st_mtime_ns, st_size, ann_mtime_ns) để tránh đọc lặp trên 1,800+ thư mục subagent.
    """
    cid = (conversation_id or "").strip()
    if not _CONV_ID_RE.fullmatch(cid):
        return None

    tp = _transcript_path(cid, full=False)
    if tp is None:
        return None
    try:
        st = tp.stat()
    except OSError:
        return None
    if st.st_size <= 0:
        return None

    ann_path = BRAIN_DIR.parent / "annotations" / f"{cid}.pbtxt"
    try:
        ann_mtime_ns = ann_path.stat().st_mtime_ns
    except OSError:
        ann_mtime_ns = 0

    cache_key = (str(BRAIN_DIR), cid)
    cached = _CONV_META_CACHE.get(cache_key)
    if (
        cached is not None
        and cached[0] == st.st_mtime_ns
        and cached[1] == st.st_size
        and cached[2] == ann_mtime_ns
    ):
        c_meta = cached[3]
        if c_meta is None:
            return None
        out = dict(c_meta)
        out["age_sec"] = max(0, int(time.time() - st.st_mtime))
        out["updated_label"] = _format_updated_label(st.st_mtime)
        return out

    try:
        with tp.open("rb") as f:
            first_line = f.readline(2_000_000).decode("utf-8", errors="replace").strip()
            if not first_line:
                return None
            first_obj = json.loads(first_line)
            if (
                not isinstance(first_obj, dict)
                or first_obj.get("source") != "USER_EXPLICIT"
                or first_obj.get("type") != "USER_INPUT"
            ):
                if len(_CONV_META_CACHE) >= _MAX_CONV_META_CACHE:
                    _CONV_META_CACHE.pop(next(iter(_CONV_META_CACHE)), None)
                _CONV_META_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, ann_mtime_ns, None)
                return None

            raw_first = first_obj.get("content") or ""
            first_user_txt = redact_secrets(_extract_user_text(raw_first))
            first_non_empty = next(
                (ln.strip() for ln in first_user_txt.splitlines() if ln.strip()), ""
            )
            cleaned_first = _LEADING_MD_HEADING_RE.sub("", first_non_empty).strip() if first_non_empty else ""
            ext_title = _read_external_conv_title(cid)
            if ext_title:
                title = _single_line(redact_secrets(ext_title), 52)
            else:
                title = _single_line(cleaned_first, 52) if cleaned_first else cid[:8]

            # Đọc tối đa 128 KiB cuối để lấy tin nhắn người dùng gần nhất & gợi ý workspace
            tail_offset = max(0, st.st_size - 131072)
            f.seek(tail_offset)
            if tail_offset > 0:
                f.readline()  # bỏ dòng bị cắt dở
            tail_lines = f.read().decode("utf-8", errors="replace").splitlines()
    except Exception:
        return None

    last_user_msg = ""
    for line in reversed(tail_lines):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if (
            isinstance(obj, dict)
            and obj.get("source") == "USER_EXPLICIT"
            and obj.get("type") == "USER_INPUT"
        ):
            txt = redact_secrets(_extract_user_text(obj.get("content") or ""))
            if txt:
                last_user_msg = _single_line(txt, 80)
                break

    workspace_hint = _extract_workspace_hint_from_lines(tail_lines)
    age_sec = max(0, int(time.time() - st.st_mtime))
    meta: Dict[str, Any] = {
        "id": cid,
        "short_id": cid[:8],
        "title": title,
        "last_user_msg": last_user_msg or title,
        "mtime": st.st_mtime,
        "age_sec": age_sec,
        "updated_label": _format_updated_label(st.st_mtime),
        "workspace_hint": workspace_hint,
        "rel_path": f"brain/{cid[:8]}…/transcript.jsonl",
    }
    if len(_CONV_META_CACHE) >= _MAX_CONV_META_CACHE:
        _CONV_META_CACHE.pop(next(iter(_CONV_META_CACHE)), None)
    _CONV_META_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, ann_mtime_ns, dict(meta))
    return meta


def list_recent_conversations(limit: int = 12) -> List[Dict[str, Any]]:
    """
    Quét nhanh danh sách cuộc trò chuyện người dùng mới nhất qua transcript.jsonl.
    Tận dụng `_CONV_META_CACHE` để bỏ qua 1,800+ thư mục subagent không đổi mà không bỏ sót phiên cũ hơn.
    """
    if not BRAIN_DIR.is_dir():
        return []

    stats: List[Tuple[float, int, int, str]] = []
    try:
        with os.scandir(BRAIN_DIR) as it:
            for entry in it:
                name = entry.name
                if name.startswith(".") or name == "tempmediaStorage":
                    continue
                if not _CONV_ID_RE.fullmatch(name):
                    continue
                tp = os.path.join(
                    entry.path, ".system_generated", "logs", "transcript.jsonl"
                )
                try:
                    st = os.stat(tp)
                except OSError:
                    continue
                if st.st_size <= 0:
                    continue
                stats.append((st.st_mtime, st.st_mtime_ns, st.st_size, name))
    except OSError:
        return []

    stats.sort(key=lambda x: x[0], reverse=True)

    results: List[Dict[str, Any]] = []
    uncached_reads = 0
    max_uncached = 400
    brain_str = str(BRAIN_DIR)
    for _, mtime_ns, size, cid in stats:
        cached = _CONV_META_CACHE.get((brain_str, cid))
        is_cached_hit = cached is not None and cached[0] == mtime_ns and cached[1] == size
        if not is_cached_hit:
            if uncached_reads >= max_uncached:
                continue
            uncached_reads += 1
        meta = get_conversation_meta(cid)
        if meta is None:
            continue
        results.append(meta)
        if len(results) >= limit:
            break

    return results


def _find_prefix_matches(prefix: str) -> List[str]:
    if len(prefix) < 8 or not _CONV_ID_RE.fullmatch(prefix) or not BRAIN_DIR.is_dir():
        return []
    pref_lower = prefix.lower()
    matches: List[str] = []
    try:
        with os.scandir(BRAIN_DIR) as it:
            for entry in it:
                if (
                    entry.is_dir(follow_symlinks=False)
                    and entry.name.lower().startswith(pref_lower)
                    and _CONV_ID_RE.fullmatch(entry.name)
                    and is_user_conversation(entry.name)
                ):
                    matches.append(entry.name)
    except OSError:
        return []
    return matches


def resolve_conversation_id(
    target: str,
    convs: Optional[List[Dict[str, Any]]] = None,
    max_auto_age_sec: int = 180,
) -> Optional[Dict[str, Any]]:
    """
    Giải quyết cuộc trò chuyện mục tiêu một cách chặt chẽ (tương thích ngược):
    - '' / 'off' / 'none' / 'unpinned' -> None
    - 'auto' -> chỉ trả về phiên mới nhất nếu vừa hoạt động trong `max_auto_age_sec` giây; ngược lại None.
    - UUID cụ thể / prefix >= 8 ký tự -> chỉ trả về đúng phiên đó (tìm thẳng trên disk);
      TUYỆT ĐỐI KHÔNG fallback sang phiên khác nếu không tìm thấy.
    """
    tgt = (target or "").strip()
    if not tgt or tgt.lower() in ("off", "none", "unpinned"):
        return None

    if tgt.lower() == "auto":
        available = convs if convs is not None else list_recent_conversations(limit=12)
        if not available:
            return None
        newest = available[0]
        if newest.get("age_sec", 999999) <= max_auto_age_sec:
            return newest
        return None

    if not _CONV_ID_RE.fullmatch(tgt):
        return None

    if convs:
        for c in convs:
            if c["id"].lower() == tgt.lower():
                return c

    if len(tgt) >= 32:
        return get_conversation_meta(tgt)

    matches = _find_prefix_matches(tgt)
    if len(matches) == 1:
        return get_conversation_meta(matches[0])

    return None


def resolve_conversation_id_strict(
    conversation_id: str = "",
    max_auto_age_sec: int = 180,
) -> Dict[str, Any]:
    """
    Giải quyết cuộc trò chuyện mục tiêu với cơ chế chống đoán nhầm phiên khi có nhiều phiên đang mở:
    - Khi truyền UUID/prefix cụ thể:
      - Khớp duy nhất 1 phiên người dùng -> status="pinned", pin_source="explicit".
      - Khớp >= 2 prefix -> status="ambiguous", conversation_id=None.
      - Không tồn tại hoặc là phiên subagent -> status="unpinned", conversation_id=None (không bao giờ fallback).
    - Khi truyền "" hoặc "auto":
      - 0 phiên hoạt động <= `max_auto_age_sec` -> status="unpinned".
      - Đúng 1 phiên hoạt động <= `max_auto_age_sec` -> status="pinned", pin_source="auto_unique".
      - >= 2 phiên hoạt động <= `max_auto_age_sec` -> status="ambiguous", trả danh sách `ambiguous_candidates`.
    """
    cid = (conversation_id or "").strip()
    if cid.lower() in ("unpinned", "off", "none"):
        return {
            "status": "unpinned",
            "pin_source": "",
            "conversation_id": None,
            "active_conversation": None,
            "ambiguous_candidates": [],
            "error": None,
        }

    if cid and cid.lower() != "auto":
        if not _CONV_ID_RE.fullmatch(cid):
            return {
                "status": "unpinned",
                "pin_source": "",
                "conversation_id": None,
                "active_conversation": None,
                "ambiguous_candidates": [],
                "error": f"Invalid conversation_id format: '{cid}'",
            }

        meta = get_conversation_meta(cid)
        if meta is not None:
            return {
                "status": "pinned",
                "pin_source": "explicit",
                "conversation_id": meta["id"],
                "active_conversation": meta,
                "ambiguous_candidates": [],
                "error": None,
            }

        if len(cid) < 32:
            matches = _find_prefix_matches(cid)
            if len(matches) == 1:
                m_meta = get_conversation_meta(matches[0])
                if m_meta is not None:
                    return {
                        "status": "pinned",
                        "pin_source": "explicit",
                        "conversation_id": m_meta["id"],
                        "active_conversation": m_meta,
                        "ambiguous_candidates": [],
                        "error": None,
                    }
            elif len(matches) > 1:
                cands = []
                for m_id in matches[:12]:
                    m_meta = get_conversation_meta(m_id)
                    if m_meta is not None:
                        cands.append(
                            {
                                "id": m_meta["id"],
                                "short_id": m_meta["short_id"],
                                "title": m_meta["title"],
                                "last_user_msg": m_meta["last_user_msg"],
                                "updated_label": m_meta["updated_label"],
                                "workspace_hint": m_meta.get("workspace_hint", ""),
                            }
                        )
                return {
                    "status": "ambiguous",
                    "pin_source": "",
                    "conversation_id": None,
                    "active_conversation": None,
                    "ambiguous_candidates": cands,
                    "error": f"Ambiguous conversation_id prefix: '{cid}'",
                }

        return {
            "status": "unpinned",
            "pin_source": "",
            "conversation_id": None,
            "active_conversation": None,
            "ambiguous_candidates": [],
            "error": f"Conversation '{cid}' not found or is not a user conversation",
        }

    recent = list_recent_conversations(limit=12)
    active = [c for c in recent if c.get("age_sec", 999999) <= max_auto_age_sec]
    if len(active) == 0:
        return {
            "status": "unpinned",
            "pin_source": "",
            "conversation_id": None,
            "active_conversation": None,
            "ambiguous_candidates": [],
            "error": None,
        }
    if len(active) == 1:
        sole = active[0]
        return {
            "status": "pinned",
            "pin_source": "auto_unique",
            "conversation_id": sole["id"],
            "active_conversation": sole,
            "ambiguous_candidates": [],
            "error": None,
        }

    candidates = [
        {
            "id": c["id"],
            "short_id": c["short_id"],
            "title": c["title"],
            "last_user_msg": c["last_user_msg"],
            "updated_label": c["updated_label"],
            "workspace_hint": c.get("workspace_hint", ""),
        }
        for c in active
    ]
    return {
        "status": "ambiguous",
        "pin_source": "",
        "conversation_id": None,
        "active_conversation": None,
        "ambiguous_candidates": candidates,
        "error": None,
    }


def _iter_transcript_objects(
    conversation_id: str, full: bool = False
) -> Iterator[Dict[str, Any]]:
    """Đọc từng dòng JSON từ transcript an toàn (streaming, không cắt xén dòng >360KB)."""
    tp = _transcript_path(conversation_id, full=full)
    if tp is None or not tp.is_file():
        return
    try:
        with tp.open("r", encoding="utf-8", errors="replace") as f:
            for raw_line in f:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def _iter_tail_transcript_objects(
    conversation_id: str,
    full: bool = False,
    tail_bytes: int = 2_097_152,
) -> Iterator[Dict[str, Any]]:
    """
    Đọc nhanh các dòng JSONL ở cuối file (O(1)) thay vì quét từ byte 0 đối với transcript 30–100+ MB.
    Tự động bỏ dòng đầu bị cắt dở khi seek; nếu vùng tail chưa có dict hợp lệ nào (1 dòng khổng lồ),
    nới 1 lần lên tối đa 8 MiB.
    """
    tp = _transcript_path(conversation_id, full=full)
    if tp is None or not tp.is_file():
        return
    try:
        file_size = tp.stat().st_size
    except OSError:
        return
    if file_size <= tail_bytes:
        yield from _iter_transcript_objects(conversation_id, full=full)
        return

    def _scan_tail(window: int) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        offset = max(0, file_size - window)
        try:
            with tp.open("rb") as f:
                if offset > 0:
                    f.seek(offset - 1)
                    prev_byte = f.read(1)
                    if prev_byte != b"\n":
                        f.readline()  # bỏ phần đuôi dòng bị cắt dở
                for raw_bytes in f:
                    line = raw_bytes.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        out.append(obj)
        except OSError:
            return out
        return out

    items = _scan_tail(tail_bytes)
    if not items and file_size > tail_bytes:
        items = _scan_tail(min(file_size, 8_388_608))
    yield from items


def extract_session_path_hints(conversation_id: str) -> Dict[str, Any]:
    """
    Trích xuất gợi ý đường dẫn & ngữ cảnh metadata chỉ từ đúng `transcript.jsonl` của phiên này.
    Với file > 1 MiB, chỉ đọc Head 192 KiB + Tail 768 KiB và cache theo (st_mtime_ns, st_size).
    Không bao giờ suy đoán từ phiên khác.
    """
    if not is_user_conversation(conversation_id):
        return {"active_document": "", "cursor_line": None, "paths": []}

    tp = _transcript_path(conversation_id, full=False)
    if tp is None or not tp.is_file():
        return {"active_document": "", "cursor_line": None, "paths": []}

    try:
        st = tp.stat()
    except OSError:
        return {"active_document": "", "cursor_line": None, "paths": []}

    cache_key = (conversation_id, str(tp))
    cached = _PATH_HINTS_CACHE.get(cache_key)
    if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
        c_val = cached[2]
        return {
            "active_document": c_val["active_document"],
            "cursor_line": c_val["cursor_line"],
            "paths": list(c_val["paths"]),
        }

    active_document = ""
    cursor_line: Optional[int] = None
    paths: List[str] = []
    seen_paths = set()
    max_paths = 48

    def _add_path(p: str) -> None:
        if len(paths) >= max_paths:
            return
        cleaned = (p or "").strip()
        if not cleaned or _is_inside_gemini_dir(cleaned):
            return
        key = cleaned.lower()
        if key not in seen_paths:
            seen_paths.add(key)
            paths.append(cleaned)

    def _consume_obj(obj: Dict[str, Any]) -> None:
        nonlocal active_document, cursor_line
        src = obj.get("source")
        tp_name = obj.get("type")
        if src == "USER_EXPLICIT" and tp_name == "USER_INPUT":
            meta = _extract_additional_metadata(obj.get("content") or "")
            if meta.get("active_document"):
                active_document = meta["active_document"]
            if meta.get("cursor_line") is not None:
                cursor_line = meta["cursor_line"]
            for p in meta.get("path_hints") or []:
                _add_path(p)
        elif src == "MODEL" and tp_name == "PLANNER_RESPONSE":
            _, tc_paths = _summarize_tool_calls(obj.get("tool_calls"))
            for p in tc_paths:
                _add_path(p)

    if st.st_size <= 1_048_576:
        for obj in _iter_transcript_objects(conversation_id, full=False):
            _consume_obj(obj)
    else:
        head_objs: List[Dict[str, Any]] = []
        tail_objs: List[Dict[str, Any]] = []
        try:
            with tp.open("rb") as f:
                read_bytes = 0
                head_cap = 196_608
                while read_bytes < head_cap:
                    raw_line = f.readline()
                    if not raw_line:
                        break
                    read_bytes += len(raw_line)
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        head_objs.append(obj)

                tail_cap = 786_432
                offset = max(0, st.st_size - tail_cap)
                if offset > 0:
                    f.seek(offset - 1)
                    if f.read(1) != b"\n":
                        f.readline()
                for raw_line in f:
                    line = raw_line.decode("utf-8", errors="replace").strip()
                    if not line:
                        continue
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        tail_objs.append(obj)
        except OSError:
            pass

        # Đọc active_document/cursor_line mới nhất từ tail trước (đảo ngược để ưu tiên path mới nhất),
        # rồi bổ sung path mở đầu từ head.
        for obj in tail_objs:
            if obj.get("source") == "USER_EXPLICIT" and obj.get("type") == "USER_INPUT":
                meta = _extract_additional_metadata(obj.get("content") or "")
                if meta.get("active_document"):
                    active_document = meta["active_document"]
                if meta.get("cursor_line") is not None:
                    cursor_line = meta["cursor_line"]
        for obj in reversed(tail_objs):
            _consume_obj_paths_only(obj, _add_path)
        for obj in head_objs:
            _consume_obj_paths_only(obj, _add_path)

    result = {
        "active_document": active_document,
        "cursor_line": cursor_line,
        "paths": paths,
    }
    if len(_PATH_HINTS_CACHE) >= _MAX_PATH_HINTS_CACHE:
        _PATH_HINTS_CACHE.pop(next(iter(_PATH_HINTS_CACHE)), None)
    _PATH_HINTS_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, dict(result))
    return {
        "active_document": result["active_document"],
        "cursor_line": result["cursor_line"],
        "paths": list(result["paths"]),
    }


def _consume_obj_paths_only(obj: Dict[str, Any], add_path: Any) -> None:
    src = obj.get("source")
    tp_name = obj.get("type")
    if src == "USER_EXPLICIT" and tp_name == "USER_INPUT":
        meta = _extract_additional_metadata(obj.get("content") or "")
        for p in meta.get("path_hints") or []:
            add_path(p)
    elif src == "MODEL" and tp_name == "PLANNER_RESPONSE":
        _, tc_paths = _summarize_tool_calls(obj.get("tool_calls"))
        for p in tc_paths:
            add_path(p)


def read_step_from_transcript_full(
    conversation_id: str, step_index: int, max_chars: int = 20000
) -> Optional[Dict[str, Any]]:
    """
    Đọc chi tiết 1 bước từ `transcript_full.jsonl` (fallback sang `transcript.jsonl`) bằng streaming line-by-line.
    Chặn tuyệt đối các entry `SYSTEM | SYSTEM_MESSAGE`.
    """
    if not isinstance(step_index, int) or step_index < 0:
        return None
    if not is_user_conversation(conversation_id):
        return None

    use_full = True
    tf = _transcript_path(conversation_id, full=True)
    if tf is None or not tf.is_file():
        use_full = False

    matched_entries: List[Dict[str, Any]] = []
    has_system_only = False
    for obj in _iter_transcript_objects(conversation_id, full=use_full):
        if obj.get("step_index") != step_index:
            continue
        src = obj.get("source")
        tp_name = obj.get("type")
        if src == "SYSTEM" or tp_name == "SYSTEM_MESSAGE":
            has_system_only = True
            continue
        matched_entries.append(obj)

    if not matched_entries and use_full:
        for obj in _iter_transcript_objects(conversation_id, full=False):
            if obj.get("step_index") != step_index:
                continue
            src = obj.get("source")
            tp_name = obj.get("type")
            if src == "SYSTEM" or tp_name == "SYSTEM_MESSAGE":
                has_system_only = True
                continue
            matched_entries.append(obj)

    if not matched_entries:
        if has_system_only:
            return {"step_index": step_index, "restricted": True, "text": ""}
        return None

    parts: List[str] = []
    for obj in matched_entries:
        src = obj.get("source")
        tp_name = obj.get("type")
        if src == "USER_EXPLICIT" and tp_name == "USER_INPUT":
            txt = redact_secrets(_extract_user_text(obj.get("content") or ""))
            meta = _extract_additional_metadata(obj.get("content") or "")
            if meta.get("active_document"):
                parts.append(f"Active Document: {meta['active_document']}")
            if txt:
                parts.append(f"User:\n{txt}")
        elif src == "MODEL" and tp_name == "PLANNER_RESPONSE":
            tc_summaries, _ = _summarize_tool_calls(obj.get("tool_calls"))
            content = redact_secrets((obj.get("content") or "").strip())
            if content:
                parts.append(f"Antigravity:\n{content}")
            if tc_summaries:
                parts.append("Tool calls: " + ", ".join(t["summary"] for t in tc_summaries))
        elif src == "MODEL" and tp_name == "GENERIC":
            exit_code = obj.get("exit_code")
            err = redact_secrets(str(obj.get("error") or "").strip())
            content = redact_secrets((obj.get("content") or "").strip())
            header = "[Tool output"
            if obj.get("status"):
                header += f" | status={obj.get('status')}"
            if exit_code is not None:
                header += f" | exit_code={exit_code}"
            header += "]"
            if err:
                parts.append(f"{header}\nError: {err}")
            if content:
                parts.append(f"{header}\n{content}" if not err else content)

    combined = "\n\n".join(p for p in parts if p).strip()
    truncated = False
    if len(combined) > max_chars:
        combined = combined[:max_chars] + "\n...[đã rút gọn]"
        truncated = True

    return {
        "step_index": step_index,
        "restricted": False,
        "text": combined,
        "truncated": truncated,
    }


def read_conversation_turns(
    conversation_id: str,
    min_step_index: int = -1,
    max_turns: int = 12,
    max_chars: int = 12000,
    include_tools: bool = True,
    suppress_web_echo: bool = False,
) -> Tuple[List[Dict[str, Any]], int]:
    """
    Đọc các lượt trao đổi (Người dùng, Antigravity kèm tool_calls, và kết quả Tool GENERIC)
    bằng streaming line-by-line từ `transcript.jsonl` để không bao giờ mất dòng lớn (>360KB).
    Không bao giờ đọc hay trả về `SYSTEM | SYSTEM_MESSAGE`.
    Trả về `(selected_turns, latest_step_index)`.
    """
    cid = (conversation_id or "").strip()
    if not is_user_conversation(cid):
        return [], min_step_index

    recent_buf: deque = deque(maxlen=max(max_turns * 6, 80))
    latest_step = min_step_index

    if min_step_index <= 0:
        obj_iter: Any = _iter_tail_transcript_objects(cid, full=False, tail_bytes=2_097_152)
    else:
        tail_objs = list(_iter_tail_transcript_objects(cid, full=False, tail_bytes=2_097_152))
        first_tail_step: Optional[int] = None
        for _o in tail_objs:
            _si = _o.get("step_index")
            if isinstance(_si, int):
                first_tail_step = _si
                break
        if not tail_objs or (first_tail_step is not None and first_tail_step <= min_step_index):
            obj_iter = tail_objs
        else:
            obj_iter = _iter_transcript_objects(cid, full=False)

    echo_fn = None
    if suppress_web_echo:
        from gemini2anti.web_context_budget import compress_web_echo_in_text as _echo_fn

        echo_fn = _echo_fn

    last_planner_had_web_tool = False

    for obj in obj_iter:
        src = obj.get("source")
        tp_name = obj.get("type")
        step_idx = obj.get("step_index")
        if not isinstance(step_idx, int):
            continue
        if step_idx > latest_step:
            latest_step = step_idx

        if src == "SYSTEM" or tp_name == "SYSTEM_MESSAGE":
            continue

        content = obj.get("content") or ""

        if src == "USER_EXPLICIT" and tp_name == "USER_INPUT":
            last_planner_had_web_tool = False
            txt = redact_secrets(_extract_user_text(content))
            if echo_fn is not None and txt:
                txt = echo_fn(txt, role="Người dùng")
            meta = _extract_additional_metadata(content)
            if not txt and not meta.get("active_document"):
                continue
            if len(txt) > 2200:
                txt = txt[:2200] + "\n...[đã rút gọn]"
            turn: Dict[str, Any] = {
                "step_index": step_idx,
                "role": "Người dùng",
                "text": txt,
            }
            if meta.get("active_document"):
                turn["active_document"] = meta["active_document"]
            if meta.get("cursor_line") is not None:
                turn["cursor_line"] = meta["cursor_line"]
            recent_buf.append(turn)

        elif src == "MODEL" and tp_name == "PLANNER_RESPONSE":
            txt = redact_secrets(content.strip())
            tc_summaries, _ = _summarize_tool_calls(obj.get("tool_calls"))
            last_planner_had_web_tool = any(
                ("gemini_web_ask" in str(t.get("summary") or ""))
                or ("gemini_web_chat" in str(t.get("summary") or ""))
                or ("gemini_web_sync_memory" in str(t.get("summary") or ""))
                for t in tc_summaries
            )
            if not txt and not tc_summaries:
                continue
            if tc_summaries:
                tc_line = "[Tool calls: " + ", ".join(t["summary"] for t in tc_summaries[:8]) + "]"
                if len(tc_summaries) > 8:
                    tc_line = tc_line[:-1] + f", +{len(tc_summaries) - 8} more]"
                combined_txt = f"{txt}\n{tc_line}" if txt else tc_line
            else:
                combined_txt = txt
            if len(combined_txt) > 2500:
                combined_txt = combined_txt[:2500] + "\n...[đã rút gọn]"
            turn = {
                "step_index": step_idx,
                "role": "Antigravity",
                "text": combined_txt,
            }
            if tc_summaries:
                turn["tool_calls"] = tc_summaries
            recent_buf.append(turn)

        elif include_tools and src == "MODEL" and tp_name == "GENERIC":
            exit_code = obj.get("exit_code")
            err = redact_secrets(str(obj.get("error") or "").strip())
            status = str(obj.get("status") or "").strip()
            raw_out = redact_secrets(content.strip())
            if not err and exit_code is None and not raw_out:
                continue
            if suppress_web_echo and last_planner_had_web_tool and len(raw_out) > 220:
                compact_out = (
                    f"[Kết quả Gemini Web MCP đã đồng bộ ({len(raw_out)} ký tự): "
                    f"{raw_out[:140]}…]"
                )
            else:
                compact_out = raw_out[:450] + ("…" if len(raw_out) > 450 else "")
            if err:
                line_txt = f"[Tool error] {err}"
                if compact_out:
                    line_txt += f"\n{compact_out}"
            elif exit_code is not None:
                line_txt = f"[Tool output | exit_code={exit_code}]"
                if compact_out:
                    line_txt += f" {compact_out}"
            else:
                line_txt = f"[Tool output] {compact_out}"
            recent_buf.append(
                {
                    "step_index": step_idx,
                    "role": "Tool",
                    "text": line_txt,
                    "exit_code": exit_code,
                    "error": err or None,
                    "status": status or None,
                }
            )

    filtered = [t for t in recent_buf if t["step_index"] > min_step_index]
    selected = filtered[-max_turns:] if max_turns > 0 else []

    while selected and sum(len(t["text"]) for t in selected) > max_chars:
        if len(selected) == 1:
            selected[0] = {
                **selected[0],
                "text": selected[0]["text"][-max_chars:],
            }
            break
        selected.pop(0)

    return selected, latest_step


def format_transcript_delta(
    turns: List[Dict[str, Any]],
    conv_meta: Optional[Dict[str, Any]] = None,
    is_delta: bool = True,
) -> str:
    """Định dạng danh sách các lượt hội thoại (kèm step_index, tool calls, metadata) thành văn bản sạch."""
    if not turns:
        return ""
    blocks: List[str] = []
    for t in turns:
        step = t.get("step_index")
        role = t.get("role") or "Event"
        text = redact_secrets(t.get("text") or "")
        meta_notes: List[str] = []
        if t.get("active_document"):
            cur = f" (line {t['cursor_line']})" if t.get("cursor_line") is not None else ""
            meta_notes.append(f"Active Document: {t['active_document']}{cur}")
        prefix = f"[Step {step}] " if isinstance(step, int) else ""
        meta_suffix = ("\n" + "\n".join(meta_notes)) if meta_notes else ""
        blocks.append(f"{prefix}**{role}:**\n{text}{meta_suffix}".strip())
    return "\n\n".join(blocks)


def build_augmented_prompt(
    user_message: str,
    conv_meta: Dict[str, Any],
    turns: List[Dict[str, Any]],
    is_delta: bool = False,
) -> str:
    """Đóng gói ngữ cảnh transcript (ban đầu hoặc phần cập nhật mới) kèm câu hỏi người dùng."""
    if not turns:
        return user_message

    title = conv_meta.get("title") or conv_meta.get("short_id") or ""
    short_id = conv_meta.get("short_id") or ""
    rel_path = conv_meta.get("rel_path") or f"brain/{short_id}…/transcript.jsonl"
    header = (
        f'[CẬP NHẬT MỚI TỪ FILE "{rel_path}" — "{title}"]'
        if is_delta
        else f'[NGỮ CẢNH HỆ THỐNG — ĐỌC CHÍNH XÁC TỪ "{rel_path}" — "{title}"]'
    )

    body = format_transcript_delta(turns, conv_meta=conv_meta, is_delta=is_delta)
    return (
        f"{header}\n"
        f"{body}\n"
        f"[/NGỮ CẢNH HỆ THỐNG]\n\n"
        f"Câu hỏi / yêu cầu hiện tại của người dùng:\n{user_message}"
    )
