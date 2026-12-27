"""
Đồng bộ chế độ & bố cục hiển thị từ Antigravity sang bảng Gemini Web (chỉ-đọc).

- `read_host_mode`: đọc model + mức thinking Antigravity đang dùng ở ĐÚNG phiên `conversation_id`
  (từ trường `model` của lượt PLANNER_RESPONSE mới nhất trong transcript.jsonl của phiên đó).
- `build_sidebar`: dựng danh sách Projects / Conversations giống thanh bên của Antigravity
  (tiêu đề, dự án, ẩn phiên đã lưu trữ) từ file annotations và conversation_summaries.db (mở ở chế độ chỉ-đọc).

Không ghi/sửa bất kỳ file nào của Antigravity.
"""

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from gemini2anti import transcript_reader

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
        if not line.strip():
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
