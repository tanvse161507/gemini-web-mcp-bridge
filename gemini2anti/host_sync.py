"""
Đồng bộ chế độ & bố cục hiển thị từ Antigravity sang bảng Gemini Web (chỉ-đọc).

- `read_host_mode`: đọc model + mức thinking Antigravity đang dùng ở ĐÚNG phiên `conversation_id`
  (từ trường `model` của lượt PLANNER_RESPONSE mới nhất trong transcript.jsonl của phiên đó).
- `build_sidebar`: dựng danh sách Projects / Conversations giống thanh bên của Antigravity
  (tiêu đề, dự án, ẩn phiên đã lưu trữ) từ file annotations và conversation_summaries.db (mở ở chế độ chỉ-đọc).

Không ghi/sửa bất kỳ file nào của Antigravity.
"""

import json
import math
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from gemini2anti import transcript_reader

FULL_TRANSCRIPT_CEILING_TOKENS = 400_000
COMPACT_TRANSCRIPT_CEILING_TOKENS = 175_000
_CONTEXT_HEALTH_CACHE: Dict[Tuple[str, str], Tuple[int, int, bytes, Dict[str, Any]]] = {}
_MAX_CONTEXT_HEALTH_CACHE = 64
_ANNOTATION_VIEW_CACHE: Dict[str, Tuple[int, Optional[Dict[str, Any]]]] = {}
_MAX_ANNOTATION_VIEW_CACHE = 256
_STEP_IDX_RE = re.compile(r'"step_index"\s*:\s*(\d+)')

_FAMILY_LABELS = {
    "neon": "Gemini Neon",
    "carbon": "Gemini Carbon",
    "helium": "Gemini Helium",
    "hydrogen": "Gemini Hydrogen",
    "argon": "Gemini Argon",
    "flash": "Gemini Flash",
    "pro": "Gemini Pro",
    "sonnet": "Claude Sonnet",
    "opus": "Claude Opus",
    "claude": "Claude",
    "gpt": "GPT",
    "orchestrator": "Orchestrator",
}
_EFFORT_LABELS = {
    "low": "Thấp",
    "medium": "Trung bình",
    "high": "Cao",
    "xhigh": "Rất cao",
    "extra": "Rất cao",
}
_EFFORT_RE = re.compile(r"[-_ ](xhigh|extra|high|medium|low)$", re.I)


def _antigravity_root() -> Path:
    return transcript_reader.BRAIN_DIR.parent


def parse_model_id(raw_model: str) -> Dict[str, Any]:
    """Phân tích chuỗi model của Antigravity (vd `gemini-4-neon-high`) thành họ model + mức thinking."""
    raw = (raw_model or "").strip()
    low = raw.lower()
    effort = ""
    m = _EFFORT_RE.search(low)
    if m:
        effort = m.group(1).lower()
    family = ""
    for key in _FAMILY_LABELS:
        if key in low:
            family = key
            break

    if family == "neon":
        panel_model = "gemini-neon"
    elif family == "helium":
        panel_model = "gemini-helium"
    else:
        panel_model = "auto"
    mapped = family in ("neon", "helium")

    if effort == "low":
        panel_thinking = "low"
    elif effort == "medium":
        panel_thinking = "medium"
    else:
        panel_thinking = "high"

    label = _FAMILY_LABELS.get(family) or raw or "Không rõ"
    return {
        "raw_model": raw,
        "family": family,
        "label": label,
        "effort": effort,
        "effort_label": _EFFORT_LABELS.get(effort, ""),
        "panel_model": panel_model,
        "panel_thinking": panel_thinking,
        "mapped": mapped,
    }


def read_host_mode(conversation_id: str) -> Optional[Dict[str, Any]]:
    """Đọc model/thinking Antigravity đang dùng ở đúng phiên (không bao giờ đọc phiên khác)."""
    tp = transcript_reader._transcript_path(conversation_id, full=False)
    if tp is None or not transcript_reader.is_user_conversation(conversation_id):
        return None
    try:
        size = tp.stat().st_size
        offset = max(0, size - 262_144)
        with tp.open("rb") as f:
            if offset:
                f.seek(offset)
                f.readline()
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None

    for line in reversed(lines):
        if not line.strip() or "PLANNER_RESPONSE" not in line:
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if (
            isinstance(obj, dict)
            and obj.get("source") == "MODEL"
            and obj.get("type") == "PLANNER_RESPONSE"
            and isinstance(obj.get("model"), str)
            and obj["model"].strip()
        ):
            info = parse_model_id(obj["model"])
            info["step_index"] = obj.get("step_index")
            return info
    return None


def _decode_workspace_leaf(workspace_uris_json: str) -> str:
    try:
        uris = json.loads(workspace_uris_json or "[]")
    except Exception:
        return ""
    if not isinstance(uris, list) or not uris or not isinstance(uris[0], str):
        return ""
    raw = uris[0]
    try:
        parsed = urlparse(raw)
        path = url2pathname(unquote(parsed.path)) if parsed.scheme == "file" else raw
    except Exception:
        path = raw
    parts = [p for p in re.split(r"[\\/]+", path) if p]
    return parts[-1] if parts else ""


def _read_annotation(conv_id: str) -> Dict[str, Any]:
    p = _antigravity_root() / "annotations" / f"{conv_id}.pbtxt"
    out: Dict[str, Any] = {}
    try:
        txt = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    m = re.search(r'title:\s*"((?:[^"\\]|\\.)*)"', txt)
    if m:
        try:
            out["title"] = json.loads(f'"{m.group(1)}"')
        except Exception:
            out["title"] = m.group(1)
    out["archived"] = bool(re.search(r"\barchived:\s*true\b", txt))
    return out


def _read_summaries() -> Dict[str, Dict[str, Any]]:
    db_path = _antigravity_root() / "conversation_summaries.db"
    if not db_path.is_file():
        return {}
    rows: Dict[str, Dict[str, Any]] = {}
    con = None
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=1.0)
        con.row_factory = sqlite3.Row
        for r in con.execute(
            "SELECT conversation_id, title, project_id, workspace_uris, pinned "
            "FROM conversation_summaries WHERE non_top_level = 0 AND parent_conversation_id = ''"
        ):
            rows[r["conversation_id"]] = dict(r)
    except Exception:
        return {}
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    return rows


def build_sidebar(limit: int = 40) -> Dict[str, Any]:
    """Dựng cây Projects → Conversations giống thanh bên Antigravity (chỉ các phiên người dùng hợp lệ)."""
    convs = transcript_reader.list_recent_conversations(limit=limit)
    summaries = _read_summaries()

    projects: Dict[str, Dict[str, Any]] = {}
    loose: List[Dict[str, Any]] = []
    for c in convs:
        cid = c["id"]
        ann = _read_annotation(cid)
        if ann.get("archived"):
            continue
        s = summaries.get(cid) or {}
        title = ann.get("title") or s.get("title") or c.get("title") or cid[:8]
        item = {
            "id": cid,
            "short_id": c.get("short_id") or cid[:8],
            "title": title,
            "updated_label": c.get("updated_label", ""),
            "last_user_msg": c.get("last_user_msg", ""),
            "pinned": bool(s.get("pinned")),
        }
        pid = (s.get("project_id") or "").strip()
        if pid and pid not in ("outside-of-project", "default-cli-project"):
            proj = projects.setdefault(
                pid,
                {
                    "id": pid,
                    "name": _decode_workspace_leaf(s.get("workspace_uris") or "") or pid[:8],
                    "conversations": [],
                },
            )
            proj["conversations"].append(item)
        else:
            loose.append(item)

    return {"projects": list(projects.values()), "conversations": loose}


def read_summary_workspace_dirs(conversation_id: str) -> List[str]:
    """Đọc nhanh danh sách workspace_uris từ conversation_summaries.db (chỉ-đọc, timeout ngắn)."""
    cid = (conversation_id or "").strip()
    if not cid or not transcript_reader._CONV_ID_RE.fullmatch(cid):
        return []
    db_path = _antigravity_root() / "conversation_summaries.db"
    if not db_path.is_file():
        return []
    con = None
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True, timeout=0.5)
        row = con.execute(
            "SELECT workspace_uris FROM conversation_summaries WHERE conversation_id = ? LIMIT 1",
            (cid,),
        ).fetchone()
    except Exception:
        return []
    finally:
        if con is not None:
            try:
                con.close()
            except Exception:
                pass
    if not row or not row[0]:
        return []
    try:
        uris = json.loads(row[0])
    except Exception:
        return []
    if not isinstance(uris, list):
        return []
    out: List[str] = []
    for raw in uris:
        if not isinstance(raw, str) or not raw.strip():
            continue
        val = raw.strip()
        if val.lower().startswith("file://"):
            try:
                parsed = urlparse(val)
                val = url2pathname(unquote(parsed.path))
            except Exception:
                continue
        if val:
            out.append(val)
    return out


def detect_viewed_conversation_info() -> Dict[str, Any]:
    """
    Nhận diện cuộc trò chuyện người dùng ĐANG XEM trong Antigravity kèm nguồn & mốc thời gian .pbtxt:
      - `source="annotation"`: đọc từ `annotations/<cid>.pbtxt` (`last_user_view_time` ns + `st_mtime_ns`).
      - `source="brand_new"`: phiên mới tạo (`+ New Conversation`) <= 15s chưa kịp ghi `.pbtxt`.
    """
    ann_dir = _antigravity_root() / "annotations"
    best_cid: Optional[str] = None
    best_score: Tuple[int, int] = (-1, -1)
    best_view_ns = 0

    if ann_dir.is_dir():
        try:
            with os.scandir(ann_dir) as it:
                for entry in it:
                    name = entry.name
                    if not name.endswith(".pbtxt"):
                        continue
                    cid = name[:-6]
                    if not transcript_reader._CONV_ID_RE.fullmatch(cid):
                        continue
                    try:
                        st = entry.stat()
                    except OSError:
                        continue
                    cache_key = entry.path
                    cached = _ANNOTATION_VIEW_CACHE.get(cache_key)
                    if cached is not None and cached[0] == st.st_mtime_ns:
                        parsed = cached[1]
                    else:
                        try:
                            txt = Path(entry.path).read_text(encoding="utf-8", errors="replace")
                        except OSError:
                            continue
                        if not txt.strip():
                            continue
                        if re.search(r"\barchived:\s*true\b", txt):
                            parsed = {"archived": True, "view_ns": 0}
                        else:
                            m = re.search(
                                r"last_user_view_time:\s*\{\s*seconds:\s*(\d+)(?:\s+nanos:\s*(\d+))?",
                                txt,
                            )
                            if not m:
                                # Không cache file có thể đang bị ghi dở
                                continue
                            secs = int(m.group(1))
                            nanos = int(m.group(2) or 0)
                            parsed = {
                                "archived": False,
                                "view_ns": secs * 1_000_000_000 + nanos,
                            }
                        if len(_ANNOTATION_VIEW_CACHE) >= _MAX_ANNOTATION_VIEW_CACHE:
                            _ANNOTATION_VIEW_CACHE.pop(next(iter(_ANNOTATION_VIEW_CACHE)), None)
                        _ANNOTATION_VIEW_CACHE[cache_key] = (st.st_mtime_ns, parsed)

                    if not parsed or parsed.get("archived"):
                        continue
                    view_ns = int(parsed.get("view_ns") or 0)
                    score = (view_ns, st.st_mtime_ns)
                    if score <= best_score:
                        continue
                    if not transcript_reader.is_user_conversation(cid):
                        continue
                    best_score = score
                    best_view_ns = view_ns
                    best_cid = cid
        except OSError:
            pass

    used_brand_new = False
    # Bắt trường hợp người dùng bấm `+ New Conversation` và gửi tin nhắn trước khi Antigravity kịp ghi .pbtxt
    # Chỉ chọn nếu có DUY NHẤT 1 phiên mới tạo (<= 15s) chưa có annotation để giữ nguyên bảo vệ chống mơ hồ.
    try:
        brand_new = [
            c for c in transcript_reader.list_recent_conversations(limit=3)
            if c.get("age_sec", 999999) <= 15
            and int(float(c.get("mtime") or 0) * 1_000_000_000) > best_view_ns + 1_000_000_000
            and not (ann_dir / f"{c['id']}.pbtxt").is_file()
        ]
        if len(brand_new) == 1:
            best_cid = brand_new[0]["id"]
            used_brand_new = True
    except Exception:
        pass

    return {
        "cid": best_cid or "",
        "ann_view_ns": best_view_ns,
        "source": "brand_new" if used_brand_new else ("annotation" if best_cid else ""),
    }


def detect_viewed_conversation() -> Optional[str]:
    """Nhận diện ID cuộc trò chuyện đang xem (tương thích ngược)."""
    return detect_viewed_conversation_info()["cid"] or None


def _scan_context_health_stream(f: Any, acc: Dict[str, Any], fast_large: bool) -> None:
    last_non_empty = ""
    for line in f:
        if not line or not line.strip():
            continue
        last_non_empty = line
        if fast_large and acc["pending_slash_step"] < 0 and "CHECKPOINT" not in line and "/compact" not in line:
            acc["active_steps"] += 1
            acc["active_chars"] += len(line)
            m_step = _STEP_IDX_RE.search(line[:200])
            if m_step:
                acc["latest_step_index"] = int(m_step.group(1))
            continue
        try:
            obj = json.loads(line)
        except Exception:
            if fast_large:
                acc["active_steps"] += 1
                acc["active_chars"] += len(line)
            continue
        if not isinstance(obj, dict):
            continue
        last_source = str(obj.get("source") or "")
        last_type = str(obj.get("type") or "")
        acc["last_source"] = last_source
        acc["last_type"] = last_type
        step_val = obj.get("step_index")
        if isinstance(step_val, int):
            acc["latest_step_index"] = step_val
        if last_source == "SYSTEM" and last_type == "CHECKPOINT":
            acc["checkpoint_count"] += 1
            acc["last_checkpoint_step"] = acc["latest_step_index"]
            acc["active_chars"] = 0
            acc["active_steps"] = 0
            acc["pending_slash_step"] = -1
            acc["slash_literal_step"] = -1
            continue
        acc["active_steps"] += 1
        acc["active_chars"] += len(line)
        if last_source == "USER_EXPLICIT" and last_type == "USER_INPUT":
            user_txt = transcript_reader._extract_user_text(str(obj.get("content") or ""))
            if user_txt.strip().lower() == "/compact":
                acc["pending_slash_step"] = acc["latest_step_index"]
        elif (
            acc["pending_slash_step"] >= 0
            and last_source == "MODEL"
            and last_type == "PLANNER_RESPONSE"
        ):
            acc["slash_literal_step"] = acc["pending_slash_step"]
            acc["pending_slash_step"] = -1

    if fast_large and last_non_empty:
        try:
            last_obj = json.loads(last_non_empty)
            if isinstance(last_obj, dict):
                acc["last_source"] = str(last_obj.get("source") or acc["last_source"])
                acc["last_type"] = str(last_obj.get("type") or acc["last_type"])
                sv = last_obj.get("step_index")
                if isinstance(sv, int):
                    acc["latest_step_index"] = sv
        except Exception:
            pass


def read_context_health(conversation_id: str, threshold_pct: int = 75) -> Optional[Dict[str, Any]]:
    """
    Ước lượng mức sử dụng ngữ cảnh hiện tại của đúng phiên `conversation_id`
    kể từ `SYSTEM:CHECKPOINT` gần nhất (dựa trên transcript_full.jsonl nếu có, fallback transcript.jsonl).
    Hỗ trợ đọc tăng dần (O(delta)) khi file được ghi thêm và bỏ qua `json.loads` với dòng thường trên file > 2 MiB.
    """
    if not conversation_id or not transcript_reader.is_user_conversation(conversation_id):
        return None
    full_path = transcript_reader._transcript_path(conversation_id, full=True)
    compact_path = transcript_reader._transcript_path(conversation_id, full=False)
    if full_path is not None and full_path.is_file():
        target_path = full_path
        ceiling = FULL_TRANSCRIPT_CEILING_TOKENS
    elif compact_path is not None and compact_path.is_file():
        target_path = compact_path
        ceiling = COMPACT_TRANSCRIPT_CEILING_TOKENS
    else:
        return None

    try:
        st = target_path.stat()
    except OSError:
        return None

    cache_key = (conversation_id, str(target_path))
    cached = _CONTEXT_HEALTH_CACHE.get(cache_key)
    raw: Optional[Dict[str, Any]] = None
    if cached is not None and len(cached) == 4:
        prev_mtime_ns, prev_size, prev_head, prev_raw = cached
        if prev_mtime_ns == st.st_mtime_ns and prev_size == st.st_size:
            raw = dict(prev_raw)
        elif 0 < prev_size < st.st_size:
            try:
                with target_path.open("rb") as fb:
                    cur_head = fb.read(128)
                    if cur_head == prev_head:
                        fb.seek(prev_size)
                        tail_bytes = fb.read()
                        if tail_bytes:
                            acc = dict(prev_raw)
                            acc.setdefault("pending_slash_step", -1)
                            import io
                            _scan_context_health_stream(
                                io.StringIO(tail_bytes.decode("utf-8", errors="replace")),
                                acc,
                                fast_large=(st.st_size > 2_097_152),
                            )
                            raw = acc
                            _CONTEXT_HEALTH_CACHE[cache_key] = (
                                st.st_mtime_ns,
                                st.st_size,
                                cur_head,
                                dict(raw),
                            )
            except OSError:
                raw = None

    if raw is None:
        acc = {
            "active_chars": 0,
            "active_steps": 0,
            "checkpoint_count": 0,
            "last_checkpoint_step": -1,
            "latest_step_index": -1,
            "last_source": "",
            "last_type": "",
            "pending_slash_step": -1,
            "slash_literal_step": -1,
            "ceiling_tokens": ceiling,
        }
        try:
            with target_path.open("rb") as fb:
                head_sig = fb.read(128)
            with target_path.open("r", encoding="utf-8", errors="replace") as f:
                _scan_context_health_stream(f, acc, fast_large=(st.st_size > 2_097_152))
        except OSError:
            return None

        raw = acc
        if len(_CONTEXT_HEALTH_CACHE) >= _MAX_CONTEXT_HEALTH_CACHE:
            _CONTEXT_HEALTH_CACHE.pop(next(iter(_CONTEXT_HEALTH_CACHE)), None)
        _CONTEXT_HEALTH_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, head_sig, dict(raw))

    thr = max(40, min(95, int(threshold_pct or 75)))
    estimated_tokens = int(math.ceil(raw["active_chars"] / 4.0))
    usage_pct = min(100.0, round((estimated_tokens * 100.0) / float(raw["ceiling_tokens"]), 1))
    near_limit = bool(usage_pct >= thr)
    level = "critical" if usage_pct >= 88.0 else ("warn" if near_limit else "ok")
    return {
        "conversation_id": conversation_id,
        "usage_pct": usage_pct,
        "estimated_tokens": estimated_tokens,
        "ceiling_tokens": raw["ceiling_tokens"],
        "active_steps": raw["active_steps"],
        "checkpoint_count": raw["checkpoint_count"],
        "last_checkpoint_step": raw["last_checkpoint_step"],
        "latest_step_index": raw["latest_step_index"],
        "threshold_pct": thr,
        "near_limit": near_limit,
        "level": level,
        "last_source": raw["last_source"],
        "last_type": raw["last_type"],
        "slash_literal_step": raw["slash_literal_step"],
    }
