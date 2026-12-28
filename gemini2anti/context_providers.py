"""
Hệ thống Add Context hợp nhất 6 chức năng cho Gemini Web Panel:
  1. Files    — File workspace, artifacts / .user_uploaded (Shared), và file cục bộ tải lên.
  2. Folder   — Duyệt thư mục gốc / thư mục con, gắn workspace riêng, tóm tắt cây thư mục.
  3. Mentions — Gộp @artifact, @upload, @file, @folder, @step, @task, @conversation, @mcp (chỉ Shared)
                và cô lập hoàn toàn khi tách riêng (Standalone).
  4. Actions  — 10 slash commands từ delegation_policy + Antigravity/workspace Skills & Workflows.
  5. Browser  — Đính kèm URL http(s) + tiêu đề/trích đoạn, ảnh/HTML từ brain/<cid>/ (Shared),
                hoặc ảnh chụp màn hình cục bộ.
  6. Drive    — Đọc chỉ-đọc Google Drive dùng chung xác thực plugin `gdrive` của Antigravity.

Nguyên tắc: Shared-First (chỉ-đọc, không ghi vào Antigravity), Split-When-Needed (không khóa
Add Context ở chế độ độc lập nhưng tuyệt đối không rò rỉ dữ liệu phiên Antigravity khác).
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from gemini2anti import delegation_policy, host_sync, transcript_reader
from gemini2anti.session_context import (
    SafeSessionReader,
    _EXCLUDED_DIR_NAMES,
    _canonical_valid_workspace_dir,
    _get_brain_dir,
    _is_denylisted,
    _is_denylisted_name,
    _is_gemini_config_path,
    _validate_raw_path,
)

MAX_ATTACHMENTS_PER_TURN = 8
MAX_BINARY_FILES_PER_TURN = 4
MAX_UPLOAD_FILE_BYTES = 12 * 1024 * 1024
MAX_TEXT_ATTACHMENT_CHARS = 6000
STAGE_UPLOAD_TTL_SEC = 2 * 3600

BINARY_UPLOAD_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".bmp",
    ".pdf",
    ".docx",
    ".xlsx",
    ".pptx",
    ".csv",
    ".mp3",
    ".wav",
    ".mp4",
}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
BROWSER_MEDIA_EXTS = IMAGE_EXTS | {".html", ".htm"}

STAGE_UPLOAD_DIR = Path(tempfile.gettempdir()) / "gemini2anti_staged_uploads"
_UPLOAD_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{4,120}$")
_DRIVE_FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_FRONTMATTER_RE = re.compile(r"^\s*---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|$)", re.DOTALL)
_AUTH_ERROR_RE = re.compile(
    r"(needs authentication|not signed in|no credentials found|run gdrive auth login|unauthenticated|invalid_grant)",
    re.IGNORECASE,
)

_DRIVE_STATUS_CACHE_TTL_SEC = 20.0
_DRIVE_STATUS_LOCK = threading.Lock()
_DRIVE_STATUS_CACHE: Dict[str, Any] = {"ts": 0.0, "exe": "", "data": None}


def _antigravity_root() -> Path:
    return _get_brain_dir().parent


def _is_binary_ext(name_or_path: str) -> bool:
    return Path(name_or_path).suffix.lower() in BINARY_UPLOAD_EXTS


def _is_image_ext(name_or_path: str) -> bool:
    return Path(name_or_path).suffix.lower() in IMAGE_EXTS


def _sanitize_scope_key(scope_key: str) -> str:
    raw = (scope_key or "standalone").strip()
    if not raw or raw.lower() in ("unpinned", "none", "off", "standalone"):
        return "standalone"
    cleaned = _SAFE_FILENAME_RE.sub("_", raw)[:64].strip("._-")
    return cleaned or "standalone"


def _sanitize_filename(raw_name: str) -> str:
    base = Path(str(raw_name or "").replace("\\", "/")).name.strip()
    if not base or base in (".", ".."):
        return "upload.bin"
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip("._")
    if not cleaned:
        return "upload.bin"
    if len(cleaned) > 80:
        stem = Path(cleaned).stem[:60]
        ext = Path(cleaned).suffix[:16]
        cleaned = f"{stem}{ext}"
    return cleaned


def _stage_dir_for_scope(scope_key: str) -> Path:
    return STAGE_UPLOAD_DIR / _sanitize_scope_key(scope_key)


def _prune_staged_uploads(max_age_sec: float = STAGE_UPLOAD_TTL_SEC) -> int:
    if not STAGE_UPLOAD_DIR.is_dir():
        return 0
    now = time.time()
    removed = 0
    try:
        for scope_dir in list(STAGE_UPLOAD_DIR.iterdir()):
            if not scope_dir.is_dir():
                continue
            for item in list(scope_dir.iterdir()):
                if not item.is_file():
                    continue
                try:
                    if (now - item.stat().st_mtime) > max_age_sec:
                        item.unlink(missing_ok=True)
                        removed += 1
                except OSError:
                    continue
            try:
                if not any(scope_dir.iterdir()):
                    scope_dir.rmdir()
            except OSError:
                pass
    except OSError:
        pass
    return removed


def stage_local_upload(
    filename: str,
    content_base64: str,
    mime_type: str = "",
    scope_key: str = "standalone",
) -> Dict[str, Any]:
    """Lưu tạm file người dùng chọn từ Panel `<input type='file'>` vào thư mục staged tách biệt theo phiên."""
    _prune_staged_uploads()
    raw_name = Path(str(filename or "").replace("\\", "/")).name.strip()
    if not raw_name or _validate_raw_path(raw_name) is not None:
        return {"ok": False, "error": "Tên file không hợp lệ."}
    if _is_denylisted_name(raw_name):
        return {"ok": False, "error": f"Từ chối tải lên file nhạy cảm: {raw_name}"}

    b64 = (content_base64 or "").strip()
    if b64.startswith("data:") and "," in b64:
        b64 = b64.split(",", 1)[1].strip()
    if not b64:
        return {"ok": False, "error": "Nội dung file trống."}

    try:
        data = base64.b64decode(b64, validate=False)
    except Exception:
        return {"ok": False, "error": "Dữ liệu base64 không hợp lệ."}

    if not data:
        return {"ok": False, "error": "File tải lên không có dữ liệu."}
    if len(data) > MAX_UPLOAD_FILE_BYTES:
        mb = MAX_UPLOAD_FILE_BYTES // (1024 * 1024)
        return {"ok": False, "error": f"File vượt quá giới hạn {mb} MB."}

    safe_name = _sanitize_filename(raw_name)
    if _is_denylisted_name(safe_name):
        return {"ok": False, "error": f"Từ chối tải lên file nhạy cảm: {safe_name}"}

    scope = _sanitize_scope_key(scope_key)
    scope_dir = _stage_dir_for_scope(scope)
    scope_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:12]
    upload_id = f"{token}_{safe_name}"
    dest = scope_dir / upload_id
    try:
        dest.write_bytes(data)
    except OSError as e:
        return {"ok": False, "error": f"Không thể lưu tạm file tải lên: {e}"}

    is_bin = _is_binary_ext(safe_name) or (
        bool(mime_type)
        and (
            mime_type.startswith("image/")
            or mime_type in ("application/pdf", "audio/mpeg", "audio/wav", "video/mp4")
        )
    )
    return {
        "ok": True,
        "upload_id": upload_id,
        "scope_key": scope,
        "label": raw_name,
        "mime_type": (mime_type or "").strip(),
        "size_bytes": len(data),
        "binary": is_bin,
        "transport": "files" if is_bin else "text",
    }


def list_staged_uploads(scope_key: str) -> List[Dict[str, Any]]:
    _prune_staged_uploads()
    scope_dir = _stage_dir_for_scope(scope_key)
    if not scope_dir.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    try:
        for item in sorted(scope_dir.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
            if not item.is_file() or _is_denylisted_name(item.name):
                continue
            parts = item.name.split("_", 1)
            label = parts[1] if len(parts) == 2 else item.name
            is_bin = _is_binary_ext(label)
            st = item.stat()
            out.append(
                {
                    "kind": "local_upload",
                    "target": item.name,
                    "root": "",
                    "label": label,
                    "size": st.st_size,
                    "binary": is_bin,
                    "transport": "files" if is_bin else "text",
                    "modified_label": datetime.fromtimestamp(st.st_mtime).strftime("%H:%M"),
                    "source": "local",
                }
            )
            if len(out) >= 20:
                break
    except OSError:
        pass
    return out


def _resolve_staged_upload_path(upload_id: str, scope_key: str) -> Tuple[Optional[Path], Optional[str]]:
    uid = (upload_id or "").strip()
    if not uid or not _UPLOAD_ID_RE.fullmatch(uid):
        return None, f"Invalid upload_id: '{upload_id}'"
    if _validate_raw_path(uid) is not None or _is_denylisted_name(uid):
        return None, "Access denied: invalid upload target"
    scope_dir = _stage_dir_for_scope(scope_key).resolve(strict=False)
    candidate = (scope_dir / uid)
    try:
        resolved = candidate.resolve(strict=True)
    except OSError:
        return None, f"Staged upload not found: {uid}"
    if not resolved.is_relative_to(scope_dir) or not resolved.is_file():
        return None, "Access denied: upload path escapes scope directory"
    return resolved, None


class StandaloneWorkspaceReader:
    """
    Trình đọc chỉ-đọc trong hộp cát chỉ dành cho các thư mục workspace được gắn ở chế độ
    Tách riêng (Standalone). TUYỆT ĐỐI KHÔNG đọc `brain/<cid>/` hay `conversation_summaries.db`.
    """

    def __init__(self, workspace_roots: Optional[List[str]] = None):
        self.conversation_id = "standalone"
        self.brain_root: Optional[Path] = None
        self.workspace_roots: List[Path] = []
        seen = set()
        for raw in workspace_roots or []:
            if not isinstance(raw, str):
                continue
            p = _canonical_valid_workspace_dir(raw)
            if p is None:
                continue
            key = str(p).lower() if os.name == "nt" else str(p)
            if key not in seen:
                seen.add(key)
                self.workspace_roots.append(p)
                if len(self.workspace_roots) >= 3:
                    break
        self.valid = bool(self.workspace_roots)

    def _root_names(self) -> List[str]:
        return [r.name for r in self.workspace_roots]

    def _find_root_by_name(self, root_name: str) -> Tuple[Optional[Path], Optional[str]]:
        if not root_name:
            return None, None
        exact = [r for r in self.workspace_roots if r.name == root_name]
        if len(exact) == 1:
            return exact[0], None
        ci = [r for r in self.workspace_roots if r.name.lower() == root_name.lower()]
        if len(ci) == 1:
            return ci[0], None
        if len(ci) > 1:
            return None, f"Ambiguous root name '{root_name}': {[r.name for r in ci]}"
        return None, f"Workspace root '{root_name}' not found. Available: {self._root_names()}"

    def _resolve_in_root(self, base_root: Path, raw_path: str) -> Tuple[Optional[Path], Optional[str]]:
        err = _validate_raw_path(raw_path)
        if err:
            return None, err
        raw_p = Path(raw_path)
        candidate = raw_p if raw_p.is_absolute() else (base_root / raw_p)
        if _is_denylisted(candidate, base_root):
            return None, "Access denied: path matches security denylist"
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            return None, f"Path not found: {raw_path}"
        if not resolved.is_relative_to(base_root):
            return None, "Access denied: path escapes allowed root boundary"
        if _is_denylisted(resolved, base_root):
            return None, "Access denied: resolved target matches security denylist"
        return resolved, None

    def _split_root_prefix(self, raw_path: str, root: str) -> Tuple[str, str]:
        if root or not raw_path or len(self.workspace_roots) <= 1:
            return raw_path, root
        norm = raw_path.replace("\\", "/")
        if "/" in norm:
            first, rest = norm.split("/", 1)
            for r in self.workspace_roots:
                if r.name == first or r.name.lower() == first.lower():
                    return (rest or "."), r.name
        else:
            for r in self.workspace_roots:
                if r.name == norm or r.name.lower() == norm.lower():
                    return ".", r.name
        return raw_path, root

    def _resolve_workspace_target(
        self,
        path: str,
        root: str = "",
        expect_dir: Optional[bool] = None,
    ) -> Tuple[Optional[Path], Optional[Path], Optional[str]]:
        if not self.workspace_roots:
            return None, None, "Chưa gắn thư mục workspace riêng cho phiên độc lập."
        err = _validate_raw_path(path)
        if err:
            return None, None, err
        eff_path, eff_root = self._split_root_prefix(path, (root or "").strip())
        if eff_root:
            matched_root, r_err = self._find_root_by_name(eff_root)
            if r_err or matched_root is None:
                return None, None, r_err or "Workspace root not found"
            resolved, p_err = self._resolve_in_root(matched_root, eff_path)
            if p_err or resolved is None:
                return None, matched_root, p_err
            if expect_dir is True and not resolved.is_dir():
                return None, matched_root, f"Not a directory: {eff_path}"
            if expect_dir is False and not resolved.is_file():
                return None, matched_root, f"Not a file: {eff_path}"
            return resolved, matched_root, None

        hits: List[Tuple[Path, Path]] = []
        deny_err: Optional[str] = None
        for wr in self.workspace_roots:
            resolved, p_err = self._resolve_in_root(wr, eff_path)
            if resolved is not None:
                if expect_dir is True and not resolved.is_dir():
                    continue
                if expect_dir is False and not resolved.is_file():
                    continue
                hits.append((resolved, wr))
            elif p_err and "denylist" in p_err.lower():
                deny_err = p_err
        if deny_err and not hits:
            return None, None, deny_err
        if not hits:
            return None, None, f"Path not found in standalone workspace roots: {eff_path}"
        if len(hits) > 1:
            return (
                None,
                None,
                f"Ambiguous path '{eff_path}' in roots {[wr.name for _, wr in hits]}",
            )
        return hits[0][0], hits[0][1], None

    def read_file(
        self,
        path: str,
        start_line: int = 1,
        max_lines: int = 250,
        root: str = "",
    ) -> Dict[str, Any]:
        resolved, matched_root, err = self._resolve_workspace_target(path, root=root, expect_dir=False)
        if err or resolved is None or matched_root is None:
            return {"ok": False, "error": err or "Cannot read file"}
        start = max(1, int(start_line) if isinstance(start_line, int) else 1)
        limit_lines = max(1, min(int(max_lines) if isinstance(max_lines, int) else 250, 500))
        try:
            with resolved.open("rb") as fb:
                sample = fb.read(65536)
                if b"\x00" in sample:
                    return {"ok": False, "error": "Binary file cannot be read as text"}
            raw_text = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            return {"ok": False, "error": f"Failed to read file: {e}"}
        all_lines = raw_text.splitlines()
        selected = all_lines[start - 1 : start - 1 + limit_lines]
        out_lines: List[str] = []
        used = 0
        truncated = (start - 1 + limit_lines) < len(all_lines)
        for idx, line in enumerate(selected, start=start):
            formatted = f"{idx}: {transcript_reader.redact_secrets(line)}"
            used += len(formatted) + 1
            if used > MAX_TEXT_ATTACHMENT_CHARS and out_lines:
                truncated = True
                break
            out_lines.append(formatted)
        return {
            "ok": True,
            "root": matched_root.name,
            "path": resolved.relative_to(matched_root).as_posix(),
            "start_line": start,
            "end_line": start + len(out_lines) - 1 if out_lines else start - 1,
            "total_lines": len(all_lines),
            "truncated": truncated,
            "content": "\n".join(out_lines),
        }

    def list_dir(self, path: str = ".", max_entries: int = 120, root: str = "") -> Dict[str, Any]:
        if not self.workspace_roots:
            return {"ok": True, "root": "", "path": ".", "entries": [], "truncated": False}
        cap = max(1, min(int(max_entries) if isinstance(max_entries, int) else 120, 200))
        req_path = "." if not path else path
        req_root = (root or "").strip()
        if len(self.workspace_roots) > 1 and not req_root and req_path in (".", ""):
            return {
                "ok": True,
                "root": "",
                "path": ".",
                "entries": [
                    {"name": wr.name, "type": "root", "size": 0, "rel_path": wr.name, "root": wr.name}
                    for wr in self.workspace_roots
                ],
                "truncated": False,
            }
        resolved, matched_root, err = self._resolve_workspace_target(req_path, root=req_root, expect_dir=True)
        if err or resolved is None or matched_root is None:
            return {"ok": False, "error": err or "Cannot list directory"}
        entries: List[Dict[str, Any]] = []
        truncated = False
        try:
            for child in sorted(resolved.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if child.name in _EXCLUDED_DIR_NAMES or _is_denylisted(child, matched_root):
                    continue
                try:
                    c_res = child.resolve(strict=True)
                    if not c_res.is_relative_to(matched_root) or _is_denylisted(c_res, matched_root):
                        continue
                    is_dir = c_res.is_dir()
                    size = 0 if is_dir else c_res.stat().st_size
                except OSError:
                    continue
                entries.append(
                    {
                        "name": child.name,
                        "type": "dir" if is_dir else "file",
                        "size": size,
                        "rel_path": child.relative_to(matched_root).as_posix(),
                        "root": matched_root.name,
                    }
                )
                if len(entries) >= cap:
                    truncated = True
                    break
        except OSError as e:
            return {"ok": False, "error": f"Failed to list directory: {e}"}
        return {
            "ok": True,
            "root": matched_root.name,
            "path": resolved.relative_to(matched_root).as_posix() if resolved != matched_root else ".",
            "entries": entries,
            "truncated": truncated,
        }

    def overview(self) -> Dict[str, Any]:
        return {
            "ok": self.valid,
            "conversation_id": "standalone",
            "workspace_roots": [str(r) for r in self.workspace_roots],
            "artifacts": [],
            "recent_steps": [],
            "tasks": [],
        }

    def read_artifact(self, name: str) -> Dict[str, Any]:
        return {"ok": False, "error": "Artifacts của Antigravity không khả dụng ở chế độ Tách riêng."}

    def read_step(self, step_index: int) -> Dict[str, Any]:
        return {"ok": False, "error": "Steps của Antigravity không khả dụng ở chế độ Tách riêng."}

    def read_task(self, task_name: str) -> Dict[str, Any]:
        return {"ok": False, "error": "Tasks của Antigravity không khả dụng ở chế độ Tách riêng."}


def _shallow_walk_workspace(
    roots: List[Path],
    *,
    want_dirs: bool = False,
    want_files: bool = False,
    max_depth: int = 2,
    max_items: int = 120,
    query: str = "",
) -> List[Dict[str, Any]]:
    q = (query or "").strip().lower()
    results: List[Dict[str, Any]] = []
    for wr in roots:
        if want_dirs:
            label = wr.name
            if not q or q in label.lower():
                results.append(
                    {
                        "name": wr.name,
                        "type": "root",
                        "rel_path": ".",
                        "root": wr.name,
                        "size": 0,
                        "label": f"{wr.name}/",
                    }
                )
        stack: List[Tuple[Path, int]] = [(wr, 0)]
        visited = 0
        while stack and len(results) < max_items and visited < 500:
            cur_dir, depth = stack.pop(0)
            if depth >= max_depth:
                continue
            try:
                children = sorted(cur_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            except OSError:
                continue
            for child in children:
                visited += 1
                if child.name in _EXCLUDED_DIR_NAMES or _is_denylisted(child, wr):
                    continue
                try:
                    c_res = child.resolve(strict=True)
                    if not c_res.is_relative_to(wr) or _is_denylisted(c_res, wr):
                        continue
                    is_dir = c_res.is_dir()
                    size = 0 if is_dir else c_res.stat().st_size
                except OSError:
                    continue
                rel = c_res.relative_to(wr).as_posix()
                label = f"{wr.name}/{rel}" if len(roots) > 1 else rel
                if is_dir:
                    if want_dirs and (not q or q in label.lower() or q in child.name.lower()):
                        results.append(
                            {
                                "name": child.name,
                                "type": "dir",
                                "rel_path": rel,
                                "root": wr.name,
                                "size": 0,
                                "label": f"{label}/",
                            }
                        )
                    if depth + 1 < max_depth:
                        stack.append((c_res, depth + 1))
                elif want_files:
                    if not q or q in label.lower() or q in child.name.lower():
                        is_bin = _is_binary_ext(child.name)
                        results.append(
                            {
                                "name": child.name,
                                "type": "file",
                                "rel_path": rel,
                                "root": wr.name,
                                "size": size,
                                "label": label,
                                "binary": is_bin,
                                "transport": "files" if is_bin else "text",
                            }
                        )
                if len(results) >= max_items:
                    break
    return results


def _list_brain_uploads(brain_root: Optional[Path], *, media_only: bool = False) -> List[Dict[str, Any]]:
    if brain_root is None or not brain_root.is_dir():
        return []
    out: List[Dict[str, Any]] = []
    candidates: List[Tuple[str, Path]] = []
    upload_dir = brain_root / ".user_uploaded"
    if upload_dir.is_dir():
        candidates.append((".user_uploaded", upload_dir))
    if media_only:
        candidates.append(("", brain_root))
    for prefix, folder in candidates:
        try:
            for item in sorted(folder.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                if not item.is_file() or item.name.startswith("."):
                    continue
                if _is_denylisted(item, brain_root):
                    continue
                if media_only and item.suffix.lower() not in BROWSER_MEDIA_EXTS:
                    continue
                rel = f"{prefix}/{item.name}" if prefix else item.name
                try:
                    st = item.stat()
                except OSError:
                    continue
                is_bin = _is_binary_ext(item.name)
                out.append(
                    {
                        "name": item.name,
                        "rel_path": rel,
                        "label": item.name,
                        "size": st.st_size,
                        "binary": is_bin,
                        "transport": "files" if is_bin else "text",
                        "modified_label": datetime.fromtimestamp(st.st_mtime).strftime("%H:%M"),
                    }
                )
                if len(out) >= 30:
                    return out
        except OSError:
            continue
    return out


def _resolve_brain_upload_file(brain_root: Optional[Path], rel_name: str) -> Tuple[Optional[Path], Optional[str]]:
    if brain_root is None or not brain_root.is_dir():
        return None, "Không có thư mục phiên Antigravity."
    err = _validate_raw_path(rel_name)
    if err:
        return None, err
    norm = rel_name.replace("\\", "/").lstrip("/")
    if not norm.startswith(".user_uploaded/"):
        candidate = brain_root / ".user_uploaded" / norm
        if not candidate.exists():
            candidate = brain_root / norm
    else:
        candidate = brain_root / norm
    if _is_denylisted(candidate, brain_root):
        return None, "Access denied: path matches security denylist"
    try:
        resolved = candidate.resolve(strict=True)
    except OSError:
        return None, f"Brain file not found: {rel_name}"
    if not resolved.is_relative_to(brain_root) or not resolved.is_file():
        return None, "Access denied: path escapes session brain boundary"
    if _is_denylisted(resolved, brain_root):
        return None, "Access denied: resolved path matches security denylist"
    return resolved, None


# ---------------------------------------------------------------------------
# Provider 1: Files
# ---------------------------------------------------------------------------

def list_files_catalog(
    reader: Any,
    *,
    scope_key: str = "standalone",
    shared_mode: bool = True,
    query: str = "",
    path: str = ".",
    root: str = "",
) -> List[Dict[str, Any]]:
    q = (query or "").strip().lower()
    items: List[Dict[str, Any]] = []

    for up in list_staged_uploads(scope_key):
        if not q or q in up["label"].lower():
            items.append(up)

    if shared_mode and getattr(reader, "brain_root", None) is not None:
        for bu in _list_brain_uploads(reader.brain_root, media_only=False):
            if not q or q in bu["label"].lower() or q in bu["rel_path"].lower():
                items.append(
                    {
                        "kind": "upload",
                        "target": bu["rel_path"],
                        "root": "",
                        "label": bu["label"],
                        "size": bu["size"],
                        "binary": bu["binary"],
                        "transport": bu["transport"],
                        "modified_label": bu["modified_label"],
                        "source": "antigravity",
                    }
                )
        ov = reader.overview() if callable(getattr(reader, "overview", None)) else {}
        for art in ov.get("artifacts") or []:
            nm = str(art.get("name") or "")
            if not nm or (q and q not in nm.lower()):
                continue
            is_bin = _is_binary_ext(nm)
            items.append(
                {
                    "kind": "artifact",
                    "target": nm,
                    "root": "",
                    "label": nm,
                    "size": int(art.get("size") or 0),
                    "binary": is_bin,
                    "transport": "files" if is_bin else "text",
                    "modified_label": art.get("modified_label") or "",
                    "source": "antigravity",
                }
            )

    ws_roots = list(getattr(reader, "workspace_roots", None) or [])
    if ws_roots:
        for f in _shallow_walk_workspace(ws_roots, want_files=True, max_depth=2, max_items=90, query=q):
            items.append(
                {
                    "kind": "file",
                    "target": f["rel_path"],
                    "root": f["root"],
                    "label": f["label"],
                    "size": f["size"],
                    "binary": f["binary"],
                    "transport": f["transport"],
                    "source": "workspace" if shared_mode else "standalone",
                }
            )
    return items[:120]


# ---------------------------------------------------------------------------
# Provider 2: Folder
# ---------------------------------------------------------------------------

def list_folders_catalog(
    reader: Any,
    *,
    shared_mode: bool = True,
    query: str = "",
) -> List[Dict[str, Any]]:
    ws_roots = list(getattr(reader, "workspace_roots", None) or [])
    if not ws_roots:
        return []
    out: List[Dict[str, Any]] = []
    for d in _shallow_walk_workspace(ws_roots, want_dirs=True, max_depth=2, max_items=60, query=query):
        out.append(
            {
                "kind": "folder",
                "target": d["rel_path"],
                "root": d["root"],
                "label": d["label"],
                "type": d["type"],
                "transport": "text",
                "source": "workspace" if shared_mode else "standalone",
            }
        )
    return out


def summarize_folder(reader: Any, path: str = ".", root: str = "") -> Dict[str, Any]:
    if not callable(getattr(reader, "_resolve_workspace_target", None)):
        return {"ok": False, "error": "Chưa có workspace nào được gắn."}
    req_path = "." if not path else path
    resolved, matched_root, err = reader._resolve_workspace_target(req_path, root=root, expect_dir=True)
    if err or resolved is None or matched_root is None:
        return {"ok": False, "error": err or "Không thể đọc thư mục."}

    lines: List[str] = []
    manifest_hits: List[str] = []
    manifest_names = {"readme.md", "pyproject.toml", "package.json", "cargo.toml", "go.mod", "requirements.txt"}
    count = 0
    max_entries = 80
    truncated = False

    def _walk(cur: Path, depth: int) -> None:
        nonlocal count, truncated
        if depth > 3 or truncated:
            return
        try:
            children = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        indent = "  " * depth
        for child in children:
            if count >= max_entries:
                truncated = True
                return
            if child.name in _EXCLUDED_DIR_NAMES or _is_denylisted(child, matched_root):
                continue
            try:
                c_res = child.resolve(strict=True)
                if not c_res.is_relative_to(matched_root) or _is_denylisted(c_res, matched_root):
                    continue
                is_dir = c_res.is_dir()
            except OSError:
                continue
            count += 1
            safe_name = transcript_reader.redact_secrets(child.name)
            if is_dir:
                lines.append(f"{indent}- {safe_name}/")
                if depth < 3:
                    _walk(c_res, depth + 1)
            else:
                lines.append(f"{indent}- {safe_name}")
                if child.name.lower() in manifest_names and len(manifest_hits) < 6:
                    manifest_hits.append(c_res.relative_to(matched_root).as_posix())

    _walk(resolved, 0)
    rel_dir = "." if resolved == matched_root else resolved.relative_to(matched_root).as_posix()
    header = f"Thư mục: {matched_root.name}/{rel_dir if rel_dir != '.' else ''}"
    body = [header]
    if manifest_hits:
        body.append("Tệp cấu hình/tài liệu chính: " + ", ".join(manifest_hits))
    body.append("\n".join(lines) if lines else "(thư mục trống hoặc chỉ chứa file bị ẩn)")
    if truncated:
        body.append(f"...[đã rút gọn ở {max_entries} mục]")
    content = transcript_reader.redact_secrets("\n".join(body))
    if len(content) > MAX_TEXT_ATTACHMENT_CHARS:
        content = content[:MAX_TEXT_ATTACHMENT_CHARS] + "\n...[đã rút gọn]"
    return {"ok": True, "root": matched_root.name, "path": rel_dir, "content": content, "truncated": truncated}


# ---------------------------------------------------------------------------
# Provider 3: Mentions (@)
# ---------------------------------------------------------------------------

def _list_mcp_server_names() -> List[str]:
    """CHỈ đọc tên key của `mcpServers` trong `mcp_config.json`, tuyệt đối không đọc args/env/secrets."""
    cfg_path = _antigravity_root() / "mcp_config.json"
    if not cfg_path.is_file():
        return []
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return []
    servers = data.get("mcpServers") if isinstance(data, dict) else None
    if not isinstance(servers, dict):
        return []
    return sorted(str(k).strip() for k in servers.keys() if str(k).strip())[:40]


def list_mentions_catalog(
    reader: Any,
    *,
    shared_mode: bool = True,
    conversation_id: str = "",
    scope_key: str = "standalone",
    query: str = "",
) -> List[Dict[str, Any]]:
    q = (query or "").strip().lower()
    items: List[Dict[str, Any]] = []

    def _push(entry: Dict[str, Any]) -> None:
        hay = f"{entry.get('kind', '')} {entry.get('label', '')} {entry.get('target', '')}".lower()
        if not q or q in hay:
            items.append(entry)

    for up in list_staged_uploads(scope_key):
        _push(up)

    if shared_mode and getattr(reader, "brain_root", None) is not None:
        ov = reader.overview() if callable(getattr(reader, "overview", None)) else {}
        for art in ov.get("artifacts") or []:
            nm = str(art.get("name") or "")
            if nm:
                _push(
                    {
                        "kind": "artifact",
                        "target": nm,
                        "root": "",
                        "label": nm,
                        "transport": "files" if _is_binary_ext(nm) else "text",
                        "source": "antigravity",
                    }
                )
        for bu in _list_brain_uploads(reader.brain_root, media_only=False):
            _push(
                {
                    "kind": "upload",
                    "target": bu["rel_path"],
                    "root": "",
                    "label": bu["label"],
                    "binary": bu["binary"],
                    "transport": bu["transport"],
                    "source": "antigravity",
                }
            )
        for s in reversed(ov.get("recent_steps") or []):
            idx = s.get("step_index")
            if idx is None:
                continue
            tools = ", ".join((s.get("tool_names") or [])[:2])
            lbl = f"Step #{idx}" + (f" ({tools})" if tools else "")
            _push({"kind": "step", "target": str(idx), "root": "", "label": lbl, "transport": "text", "source": "antigravity"})
        for t in (ov.get("tasks") or [])[:12]:
            tn = str(t.get("name") or "")
            if tn:
                _push({"kind": "task", "target": tn, "root": "", "label": tn, "transport": "text", "source": "antigravity"})

    ws_roots = list(getattr(reader, "workspace_roots", None) or [])
    if ws_roots:
        for f in _shallow_walk_workspace(ws_roots, want_files=True, max_depth=2, max_items=50, query=q):
            items.append(
                {
                    "kind": "file",
                    "target": f["rel_path"],
                    "root": f["root"],
                    "label": f["label"],
                    "binary": f["binary"],
                    "transport": f["transport"],
                    "source": "workspace" if shared_mode else "standalone",
                }
            )
        for d in _shallow_walk_workspace(ws_roots, want_dirs=True, max_depth=1, max_items=15, query=q):
            items.append(
                {
                    "kind": "folder",
                    "target": d["rel_path"],
                    "root": d["root"],
                    "label": d["label"],
                    "transport": "text",
                    "source": "workspace" if shared_mode else "standalone",
                }
            )

    if shared_mode:
        try:
            sb = host_sync.build_sidebar(limit=15)
            convs: List[Dict[str, Any]] = []
            for p in sb.get("projects") or []:
                convs.extend(p.get("conversations") or [])
            convs.extend(sb.get("conversations") or [])
            seen_c = set()
            for c in convs:
                cid = str(c.get("id") or "")
                if not cid or cid == conversation_id or cid in seen_c:
                    continue
                seen_c.add(cid)
                title = str(c.get("title") or cid[:8])
                _push(
                    {
                        "kind": "conversation",
                        "target": cid,
                        "root": "",
                        "label": f"{title} (#{c.get('short_id') or cid[:8]})",
                        "transport": "text",
                        "source": "antigravity",
                    }
                )
        except Exception:
            pass
        for srv in _list_mcp_server_names():
            _push(
                {
                    "kind": "mcp",
                    "target": srv,
                    "root": "",
                    "label": srv,
                    "transport": "text",
                    "source": "antigravity",
                }
            )

    return items[:100]


# ---------------------------------------------------------------------------
# Provider 4: Actions (/) — Slash Commands + Skills + Workflows
# ---------------------------------------------------------------------------

def _parse_skill_frontmatter(text: str, fallback_name: str) -> Tuple[str, str]:
    name = fallback_name
    desc = ""
    m = _FRONTMATTER_RE.match(text)
    if m:
        block = m.group(1)
        for line in block.splitlines():
            if ":" not in line:
                continue
            k, v = line.split(":", 1)
            key = k.strip().lower()
            val = v.strip().strip('"').strip("'")
            if key == "name" and val:
                name = val
            elif key == "description" and val:
                desc = val
    if not desc:
        for line in text.splitlines():
            stripped = line.strip()
            if stripped and not stripped.startswith("---") and not stripped.startswith("#"):
                desc = stripped[:120]
                break
    return name, desc


def _allowed_action_roots(workspace_roots: List[Path]) -> List[Tuple[str, str, Path]]:
    """Trả về danh sách `(source_label, kind, root_dir)` chỉ-đọc hợp lệ cho Skills & Workflows."""
    ag = _antigravity_root()
    home = Path.home()
    roots: List[Tuple[str, str, Path]] = []
    candidates = [
        ("antigravity", "skill", ag / "skills"),
        ("builtin", "skill", ag / "builtin" / "skills"),
        ("agents", "skill", home / ".agents" / "skills"),
    ]
    for ws in workspace_roots:
        candidates.append(("workspace", "skill", ws / ".agents" / "skills"))
        candidates.append(("workspace", "skill", ws / "skills"))
        candidates.append(("workspace", "workflow", ws / "workflows"))
        candidates.append(("workspace", "workflow", ws / ".agents" / "workflows"))
    seen = set()
    for src, kind, d in candidates:
        try:
            if not d.is_dir() or _is_gemini_config_path(d):
                continue
            resolved = d.resolve(strict=True)
            if _is_gemini_config_path(resolved):
                continue
            key = str(resolved).lower() if os.name == "nt" else str(resolved)
            if key in seen:
                continue
            seen.add(key)
            roots.append((src, kind, resolved))
        except OSError:
            continue
    return roots


def list_actions_catalog(
    workspace_roots: List[Path],
    *,
    prefs: Optional[Dict[str, Any]] = None,
    shared_mode: bool = True,
    query: str = "",
) -> List[Dict[str, Any]]:
    q = (query or "").strip().lower().lstrip("/")
    items: List[Dict[str, Any]] = []

    matrix = delegation_policy.get_delegation_matrix_payload(prefs or {})
    for spec in matrix.get("commands") or []:
        cmd = str(spec.get("command") or "")
        lbl = str(spec.get("label") or cmd)
        hay = f"{cmd} {lbl} {spec.get('mode_label', '')}".lower()
        if q and q not in hay:
            continue
        items.append(
            {
                "kind": "action",
                "subkind": "slash",
                "target": cmd,
                "root": "",
                "label": f"{cmd} · {lbl}",
                "description": str(spec.get("web_role") or ""),
                "mode": str(spec.get("mode") or ""),
                "mode_label": str(spec.get("mode_label") or ""),
                "source": "delegation",
                "transport": "text",
            }
        )

    seen_names = set()
    for src, kind, root_dir in _allowed_action_roots(workspace_roots):
        if not shared_mode and src in ("antigravity",):
            continue
        try:
            if kind == "skill":
                for sub in sorted(root_dir.iterdir(), key=lambda p: p.name.lower()):
                    if not sub.is_dir():
                        continue
                    sf = sub / "SKILL.md"
                    if not sf.is_file() or _is_denylisted(sf, root_dir):
                        continue
                    try:
                        s_res = sf.resolve(strict=True)
                        if not s_res.is_relative_to(root_dir):
                            continue
                        head = s_res.read_text(encoding="utf-8", errors="replace")[:2000]
                    except OSError:
                        continue
                    nm, desc = _parse_skill_frontmatter(head, sub.name)
                    if nm.lower() in seen_names:
                        continue
                    hay = f"{nm} {desc} {src}".lower()
                    if q and q not in hay:
                        continue
                    seen_names.add(nm.lower())
                    items.append(
                        {
                            "kind": "action",
                            "subkind": "skill",
                            "target": f"skill:{src}:{sub.name}",
                            "root": "",
                            "label": f"/{nm}",
                            "description": transcript_reader.redact_secrets(desc)[:140],
                            "source": src,
                            "transport": "text",
                        }
                    )
            else:
                for wf in sorted(root_dir.iterdir(), key=lambda p: p.name.lower()):
                    if not wf.is_file() or wf.suffix.lower() not in (".md", ".txt"):
                        continue
                    if _is_denylisted(wf, root_dir):
                        continue
                    try:
                        w_res = wf.resolve(strict=True)
                        if not w_res.is_relative_to(root_dir):
                            continue
                        head = w_res.read_text(encoding="utf-8", errors="replace")[:1500]
                    except OSError:
                        continue
                    nm, desc = _parse_skill_frontmatter(head, wf.stem)
                    hay = f"{nm} {desc} workflow".lower()
                    if q and q not in hay:
                        continue
                    items.append(
                        {
                            "kind": "action",
                            "subkind": "workflow",
                            "target": f"workflow:{wf.name}",
                            "root": "",
                            "label": f"/{wf.stem}",
                            "description": transcript_reader.redact_secrets(desc)[:140],
                            "source": src,
                            "transport": "text",
                        }
                    )
        except OSError:
            continue
        if len(items) >= 80:
            break

    return items[:80]


def read_action_context(
    target: str,
    workspace_roots: List[Path],
    *,
    prefs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    raw = (target or "").strip()
    if not raw:
        return {"ok": False, "error": "Thiếu tên Action."}

    if raw.startswith("/"):
        matrix = delegation_policy.get_delegation_matrix_payload(prefs or {})
        for spec in matrix.get("commands") or []:
            if str(spec.get("command") or "").lower() == raw.lower():
                txt = (
                    f"Action Slash: {spec['command']} ({spec.get('label', '')})\n"
                    f"Chế độ phân bổ: {spec.get('mode_label', spec.get('mode', ''))}\n"
                    f"Vai trò Gemini Web: {spec.get('web_role', '')}\n"
                    f"Vai trò Antigravity: {spec.get('antigravity_role', '')}"
                )
                return {"ok": True, "label": spec["command"], "content": txt}

    if raw.startswith("skill:"):
        parts = raw.split(":", 2)
        if len(parts) != 3:
            return {"ok": False, "error": f"Invalid skill target: {raw}"}
        _, want_src, folder_name = parts
        if _validate_raw_path(folder_name) is not None or "/" in folder_name or "\\" in folder_name:
            return {"ok": False, "error": "Invalid skill name"}
        for src, kind, root_dir in _allowed_action_roots(workspace_roots):
            if kind != "skill" or src != want_src:
                continue
            sf = root_dir / folder_name / "SKILL.md"
            try:
                resolved = sf.resolve(strict=True)
                if not resolved.is_relative_to(root_dir) or _is_denylisted(resolved, root_dir):
                    continue
                content = transcript_reader.redact_secrets(
                    resolved.read_text(encoding="utf-8", errors="replace")[:5000]
                )
                return {"ok": True, "label": f"/{folder_name}", "content": content}
            except OSError:
                continue
        return {"ok": False, "error": f"Không tìm thấy skill: {raw}"}

    if raw.startswith("workflow:"):
        wf_name = raw.split(":", 1)[1]
        if _validate_raw_path(wf_name) is not None or "/" in wf_name or "\\" in wf_name:
            return {"ok": False, "error": "Invalid workflow name"}
        for _src, kind, root_dir in _allowed_action_roots(workspace_roots):
            if kind != "workflow":
                continue
            wf = root_dir / wf_name
            try:
                resolved = wf.resolve(strict=True)
                if not resolved.is_relative_to(root_dir) or _is_denylisted(resolved, root_dir):
                    continue
                content = transcript_reader.redact_secrets(
                    resolved.read_text(encoding="utf-8", errors="replace")[:5000]
                )
                return {"ok": True, "label": f"/{Path(wf_name).stem}", "content": content}
            except OSError:
                continue
        return {"ok": False, "error": f"Không tìm thấy workflow: {raw}"}

    return {"ok": False, "error": f"Action không được hỗ trợ: {raw}"}


# ---------------------------------------------------------------------------
# Provider 5: Browser
# ---------------------------------------------------------------------------

def list_browser_catalog(reader: Any, *, shared_mode: bool = True) -> List[Dict[str, Any]]:
    if not shared_mode or getattr(reader, "brain_root", None) is None:
        return []
    items: List[Dict[str, Any]] = []
    for bm in _list_brain_uploads(reader.brain_root, media_only=True):
        items.append(
            {
                "kind": "browser",
                "subkind": "brain_media",
                "target": bm["rel_path"],
                "root": "",
                "label": bm["label"],
                "size": bm["size"],
                "binary": _is_binary_ext(bm["label"]),
                "transport": "files" if _is_binary_ext(bm["label"]) else "text",
                "modified_label": bm["modified_label"],
                "source": "antigravity",
            }
        )
    return items[:25]


def _validate_http_url(url: str) -> Tuple[Optional[str], Optional[str]]:
    raw = (url or "").strip()
    if not raw:
        return None, "URL trống."
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None, f"Chỉ hỗ trợ URL http:// hoặc https:// (từ chối: {raw[:80]})."
    return raw[:2000], None


# ---------------------------------------------------------------------------
# Provider 6: Drive (Read-Only via Antigravity `gdrive` plugin CLI)
# ---------------------------------------------------------------------------

def _find_gdrive_cli() -> Optional[str]:
    found = shutil.which("gdrive")
    if found:
        return found
    shims_dir = _antigravity_root() / "plugin_cli_shims"
    if shims_dir.is_dir():
        pattern_names = ("gdrive.cmd", "gdrive.exe", "gdrive") if os.name == "nt" else ("gdrive",)
        try:
            for sub in shims_dir.iterdir():
                if not sub.is_dir():
                    continue
                for nm in pattern_names:
                    cand = sub / nm
                    if cand.is_file():
                        return str(cand)
        except OSError:
            pass
    return None


def _run_gdrive_cmd(exe: str, args: List[str], timeout: float = 12.0) -> Tuple[int, str, str]:
    cmd = (
        ["cmd", "/c", exe, *args]
        if (os.name == "nt" and exe.lower().endswith((".cmd", ".bat")))
        else [exe, *args]
    )
    kwargs: Dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "shell": False,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(cmd, **kwargs)
        return int(proc.returncode), proc.stdout or "", proc.stderr or ""
    except subprocess.TimeoutExpired:
        return -1, "", "Timeout khi gọi lệnh gdrive CLI."
    except OSError as e:
        return -1, "", str(e)


class DriveReadonlyAdapter:
    """Adapter chỉ-đọc bọc quanh shim CLI `gdrive` của Antigravity (dùng chung xác thực host)."""

    def probe_drive_status(self, *, force_refresh: bool = False) -> Dict[str, Any]:
        exe = _find_gdrive_cli() or ""
        now = time.time()
        with _DRIVE_STATUS_LOCK:
            if (
                not force_refresh
                and _DRIVE_STATUS_CACHE["data"] is not None
                and _DRIVE_STATUS_CACHE["exe"] == exe
                and (now - float(_DRIVE_STATUS_CACHE["ts"])) < _DRIVE_STATUS_CACHE_TTL_SEC
            ):
                return dict(_DRIVE_STATUS_CACHE["data"])

        if not exe:
            data = {
                "installed": False,
                "connected": False,
                "auth_required": True,
                "badge": "Log in",
                "status": "missing_cli",
                "message": "Chưa tìm thấy plugin Google Drive (gdrive CLI) trong Antigravity.",
            }
        else:
            rc, out, err = _run_gdrive_cmd(exe, ["readonly", "ls", "--limit", "1"], timeout=10.0)
            combined = f"{out}\n{err}"
            if _AUTH_ERROR_RE.search(combined):
                data = {
                    "installed": True,
                    "connected": False,
                    "auth_required": True,
                    "badge": "Log in",
                    "status": "auth_required",
                    "message": (
                        "Google Drive chưa đăng nhập trong Antigravity. "
                        "Mở Plugins Manager → Google Drive → Sign in để dùng chung cho cả Antigravity và Gemini Web."
                    ),
                }
            elif rc == 0:
                data = {
                    "installed": True,
                    "connected": True,
                    "auth_required": False,
                    "badge": "Connected",
                    "status": "connected",
                    "message": "Đã kết nối Google Drive dùng chung với Antigravity.",
                }
            else:
                data = {
                    "installed": True,
                    "connected": False,
                    "auth_required": True,
                    "badge": "Log in",
                    "status": "error",
                    "message": transcript_reader.redact_secrets((err or out or "Không rõ lỗi gdrive").strip())[:240],
                }

        with _DRIVE_STATUS_LOCK:
            _DRIVE_STATUS_CACHE["ts"] = now
            _DRIVE_STATUS_CACHE["exe"] = exe
            _DRIVE_STATUS_CACHE["data"] = dict(data)
        return dict(data)

    def _parse_drive_rows(self, stdout: str) -> List[Dict[str, Any]]:
        txt = (stdout or "").strip()
        if not txt:
            return []
        try:
            parsed = json.loads(txt)
            raw_list = parsed if isinstance(parsed, list) else (parsed.get("files") or parsed.get("items") or [])
            if isinstance(raw_list, list):
                out: List[Dict[str, Any]] = []
                for row in raw_list[:30]:
                    if not isinstance(row, dict):
                        continue
                    fid = str(row.get("id") or row.get("fileId") or "").strip()
                    name = str(row.get("name") or row.get("title") or fid).strip()
                    if not fid:
                        continue
                    out.append(
                        {
                            "kind": "drive",
                            "target": fid,
                            "root": "",
                            "label": name,
                            "mime_type": str(row.get("mimeType") or row.get("mime_type") or ""),
                            "modified_label": str(row.get("modifiedTime") or row.get("modified") or "")[:16],
                            "url": str(row.get("webViewLink") or row.get("url") or f"https://drive.google.com/file/d/{fid}/view"),
                            "transport": "text",
                            "source": "gdrive",
                        }
                    )
                return out
        except Exception:
            pass

        items: List[Dict[str, Any]] = []
        for line in txt.splitlines():
            clean = line.strip()
            if not clean or clean.startswith(("---", "===")) or clean.lower().startswith("id "):
                continue
            parts = re.split(r"\t+|\s{2,}", clean)
            if len(parts) >= 2 and _DRIVE_FILE_ID_RE.fullmatch(parts[0].strip()):
                fid = parts[0].strip()
                name = parts[1].strip()
                items.append(
                    {
                        "kind": "drive",
                        "target": fid,
                        "root": "",
                        "label": name,
                        "mime_type": parts[2].strip() if len(parts) >= 3 else "",
                        "modified_label": parts[3].strip()[:16] if len(parts) >= 4 else "",
                        "url": f"https://drive.google.com/file/d/{fid}/view",
                        "transport": "text",
                        "source": "gdrive",
                    }
                )
                if len(items) >= 30:
                    break
        return items

    def list_drive_files(self, query: str = "", limit: int = 20) -> Dict[str, Any]:
        exe = _find_gdrive_cli()
        if not exe:
            st = self.probe_drive_status()
            return {"ok": False, "auth_required": True, "drive_status": st, "items": [], "error": st["message"]}
        q = (query or "").strip()
        cap = str(max(1, min(int(limit), 30)))
        if q:
            args = ["readonly", "search", q, "--limit", cap]
        else:
            args = ["readonly", "ls", "--limit", cap]
        rc, out, err = _run_gdrive_cmd(exe, args, timeout=15.0)
        combined = f"{out}\n{err}"
        if _AUTH_ERROR_RE.search(combined):
            with _DRIVE_STATUS_LOCK:
                _DRIVE_STATUS_CACHE["ts"] = 0.0
            st = self.probe_drive_status(force_refresh=True)
            return {"ok": False, "auth_required": True, "drive_status": st, "items": [], "error": st["message"]}
        if rc != 0:
            msg = transcript_reader.redact_secrets((err or out or "Lỗi liệt kê Google Drive").strip())[:240]
            return {"ok": False, "auth_required": False, "items": [], "error": msg}
        rows = self._parse_drive_rows(out)
        st = {
            "installed": True,
            "connected": True,
            "auth_required": False,
            "badge": "Connected",
            "status": "connected",
            "message": "Đã kết nối Google Drive dùng chung với Antigravity.",
        }
        return {"ok": True, "auth_required": False, "drive_status": st, "items": rows}

    def read_drive_file(self, file_id: str, name: str = "", mime_type: str = "") -> Dict[str, Any]:
        fid = (file_id or "").strip()
        if not _DRIVE_FILE_ID_RE.fullmatch(fid):
            return {"ok": False, "error": f"Drive file ID không hợp lệ: '{fid}'"}
        exe = _find_gdrive_cli()
        if not exe:
            return {"ok": False, "auth_required": True, "error": "Chưa tìm thấy plugin Google Drive (gdrive CLI)."}
        is_google_doc = (mime_type or "").startswith("application/vnd.google-apps.")
        args = ["readonly", "export", fid, "--format", "md"] if is_google_doc else ["readonly", "cat", fid]
        rc, out, err = _run_gdrive_cmd(exe, args, timeout=20.0)
        combined = f"{out}\n{err}"
        if _AUTH_ERROR_RE.search(combined):
            return {
                "ok": False,
                "auth_required": True,
                "error": "Google Drive chưa đăng nhập trong Antigravity. Mở Plugins Manager → Google Drive → Sign in.",
            }
        if rc != 0 and is_google_doc:
            rc, out, err = _run_gdrive_cmd(exe, ["readonly", "export", fid, "--format", "txt"], timeout=20.0)
        if rc != 0:
            return {"ok": False, "error": transcript_reader.redact_secrets((err or out or "Không đọc được file Drive").strip())[:240]}
        content = transcript_reader.redact_secrets((out or "").strip())
        if len(content) > MAX_TEXT_ATTACHMENT_CHARS:
            content = content[:MAX_TEXT_ATTACHMENT_CHARS] + "\n...[đã rút gọn]"
        return {"ok": True, "file_id": fid, "label": name or fid, "content": content}


drive_adapter = DriveReadonlyAdapter()


# ---------------------------------------------------------------------------
# Unified Catalog & Attachment Resolution
# ---------------------------------------------------------------------------

def build_context_catalog(
    category: str,
    reader: Any,
    *,
    shared_mode: bool = True,
    conversation_id: str = "",
    scope_key: str = "standalone",
    prefs: Optional[Dict[str, Any]] = None,
    query: str = "",
    path: str = ".",
    root: str = "",
    refresh_drive: bool = False,
) -> Dict[str, Any]:
    cat = (category or "summary").strip().lower()
    ws_roots = list(getattr(reader, "workspace_roots", None) or [])
    ws_strs = [str(r) for r in ws_roots]

    payload: Dict[str, Any] = {
        "ok": True,
        "category": cat,
        "shared_mode": bool(shared_mode),
        "scope_key": _sanitize_scope_key(scope_key),
        "workspace_roots": ws_strs,
        "items": [],
        "drive_status": drive_adapter.probe_drive_status(force_refresh=bool(refresh_drive)),
    }

    if cat == "summary":
        payload["counts"] = {
            "files": len(list_files_catalog(reader, scope_key=scope_key, shared_mode=shared_mode)),
            "folder": len(list_folders_catalog(reader, shared_mode=shared_mode)),
            "mentions": len(
                list_mentions_catalog(
                    reader, shared_mode=shared_mode, conversation_id=conversation_id, scope_key=scope_key
                )
            ),
            "actions": len(list_actions_catalog(ws_roots, prefs=prefs, shared_mode=shared_mode)),
            "browser": len(list_browser_catalog(reader, shared_mode=shared_mode)),
        }
        return payload

    if cat in ("files", "all"):
        payload["files"] = list_files_catalog(
            reader, scope_key=scope_key, shared_mode=shared_mode, query=query, path=path, root=root
        )
        if cat == "files":
            payload["items"] = payload["files"]
    if cat in ("folder", "folders", "all"):
        payload["folders"] = list_folders_catalog(reader, shared_mode=shared_mode, query=query)
        if cat in ("folder", "folders"):
            payload["items"] = payload["folders"]
    if cat in ("mentions", "all"):
        payload["mentions"] = list_mentions_catalog(
            reader,
            shared_mode=shared_mode,
            conversation_id=conversation_id,
            scope_key=scope_key,
            query=query,
        )
        if cat == "mentions":
            payload["items"] = payload["mentions"]
    if cat in ("actions", "all"):
        payload["actions"] = list_actions_catalog(ws_roots, prefs=prefs, shared_mode=shared_mode, query=query)
        if cat == "actions":
            payload["items"] = payload["actions"]
    if cat in ("browser", "all"):
        payload["browser"] = list_browser_catalog(reader, shared_mode=shared_mode)
        if cat == "browser":
            payload["items"] = payload["browser"]
    if cat in ("drive", "all"):
        if payload["drive_status"].get("connected"):
            dres = drive_adapter.list_drive_files(query=query)
            payload["drive_status"] = dres.get("drive_status") or payload["drive_status"]
            payload["drive"] = dres.get("items") or []
            if not dres.get("ok"):
                payload["drive_error"] = dres.get("error") or ""
        else:
            payload["drive"] = []
        if cat == "drive":
            payload["items"] = payload["drive"]
    return payload


def _read_text_file_safe(path: Path) -> Tuple[Optional[str], Optional[str]]:
    try:
        with path.open("rb") as fb:
            sample = fb.read(65536)
            if b"\x00" in sample:
                return None, "Binary file"
        raw = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return None, str(e)
    redacted = transcript_reader.redact_secrets(raw)
    if len(redacted) > MAX_TEXT_ATTACHMENT_CHARS:
        redacted = redacted[:MAX_TEXT_ATTACHMENT_CHARS] + "\n...[đã rút gọn]"
    return redacted, None


def resolve_attachments_bundle(
    reader: Any,
    attachments: Optional[List[Dict[str, Any]]],
    *,
    shared_mode: bool = True,
    scope_key: str = "standalone",
    prefs: Optional[Dict[str, Any]] = None,
) -> Tuple[str, List[str], List[Dict[str, Any]]]:
    """
    Phân giải toàn bộ 6 nhóm đính kèm thành:
      - `text_context_block`: khối ngữ cảnh văn bản đã qua `redact_secrets`
      - `binary_files`: danh sách đường dẫn tuyệt đối hợp lệ để gửi qua `files=[...]`
      - `meta_list`: danh sách metadata để hiển thị chip trong lịch sử chat
    """
    if not attachments or not isinstance(attachments, list):
        return "", [], []

    blocks: List[str] = []
    binary_files: List[str] = []
    meta_list: List[Dict[str, Any]] = []
    ws_roots = list(getattr(reader, "workspace_roots", None) or [])
    brain_root = getattr(reader, "brain_root", None) if shared_mode else None

    for item in attachments[:MAX_ATTACHMENTS_PER_TURN]:
        if not isinstance(item, dict):
            continue
        k = str(item.get("kind") or "").strip().lower()
        subkind = str(item.get("subkind") or "").strip().lower()
        target = str(item.get("target") or "").strip()
        root = str(item.get("root") or "").strip()
        label = str(item.get("label") or target).strip()
        if not target:
            continue

        ok = False
        transport = "text"
        content = ""
        err_msg = ""

        if k == "artifact":
            if not shared_mode:
                err_msg = "Artifacts không khả dụng ở chế độ Tách riêng."
            else:
                res = reader.read_artifact(target)
                ok = bool(res.get("ok"))
                content = str(res.get("content") or "") if ok else ""
                err_msg = str(res.get("error") or "")

        elif k == "file":
            # Hỗ trợ gửi nhị phân ảnh/PDF nếu có workspace root hợp lệ
            if _is_binary_ext(target) and callable(getattr(reader, "_resolve_workspace_target", None)):
                resolved, _mr, r_err = reader._resolve_workspace_target(target, root=root, expect_dir=False)
                if resolved is not None and not r_err and len(binary_files) < MAX_BINARY_FILES_PER_TURN:
                    try:
                        if resolved.stat().st_size <= MAX_UPLOAD_FILE_BYTES:
                            binary_files.append(str(resolved))
                            ok = True
                            transport = "files"
                        else:
                            err_msg = "File vượt giới hạn kích thước tải lên."
                    except OSError as e:
                        err_msg = str(e)
                else:
                    err_msg = r_err or "Đã đạt tối đa số file nhị phân mỗi lượt."
            else:
                res = reader.read_file(target, root=root)
                ok = bool(res.get("ok"))
                content = str(res.get("content") or "") if ok else ""
                err_msg = str(res.get("error") or "")

        elif k == "folder":
            res = summarize_folder(reader, path=target, root=root)
            ok = bool(res.get("ok"))
            content = str(res.get("content") or "") if ok else ""
            err_msg = str(res.get("error") or "")

        elif k == "step":
            if not shared_mode:
                err_msg = "Steps không khả dụng ở chế độ Tách riêng."
            else:
                try:
                    res = reader.read_step(int(target))
                    ok = bool(res.get("ok"))
                    content = str(res.get("content") or "") if ok else ""
                    err_msg = str(res.get("error") or "")
                except (TypeError, ValueError):
                    err_msg = f"Invalid step index: {target}"

        elif k == "task":
            if not shared_mode:
                err_msg = "Tasks không khả dụng ở chế độ Tách riêng."
            else:
                res = reader.read_task(target)
                ok = bool(res.get("ok"))
                content = str(res.get("content") or "") if ok else ""
                err_msg = str(res.get("error") or "")

        elif k == "upload":
            if not shared_mode or brain_root is None:
                err_msg = "File tải lên của phiên Antigravity không khả dụng ở chế độ Tách riêng."
            else:
                resolved, r_err = _resolve_brain_upload_file(brain_root, target)
                if resolved is None:
                    err_msg = r_err or "Không tìm thấy file trong brain."
                elif _is_binary_ext(resolved.name):
                    if len(binary_files) < MAX_BINARY_FILES_PER_TURN and resolved.stat().st_size <= MAX_UPLOAD_FILE_BYTES:
                        binary_files.append(str(resolved))
                        ok = True
                        transport = "files"
                    else:
                        err_msg = "File nhị phân vượt giới hạn số lượng/kích thước."
                else:
                    txt, t_err = _read_text_file_safe(resolved)
                    if txt is not None:
                        content = txt
                        ok = True
                    else:
                        err_msg = t_err or "Không đọc được file."

        elif k == "local_upload":
            resolved, r_err = _resolve_staged_upload_path(target, scope_key)
            if resolved is None:
                err_msg = r_err or "Không tìm thấy file tải lên cục bộ."
            else:
                parts = resolved.name.split("_", 1)
                orig_label = label or (parts[1] if len(parts) == 2 else resolved.name)
                label = orig_label
                if _is_binary_ext(resolved.name):
                    if len(binary_files) < MAX_BINARY_FILES_PER_TURN:
                        binary_files.append(str(resolved))
                        ok = True
                        transport = "files"
                    else:
                        err_msg = "Đã đạt tối đa số file nhị phân mỗi lượt."
                else:
                    txt, t_err = _read_text_file_safe(resolved)
                    if txt is not None:
                        content = txt
                        ok = True
                    else:
                        err_msg = t_err or "Không đọc được file."

        elif k == "conversation":
            if not shared_mode:
                err_msg = "Tham chiếu phiên Antigravity khác bị tắt ở chế độ Tách riêng."
            else:
                try:
                    turns_res = transcript_reader.read_conversation_turns(target, max_turns=4)
                    turns = turns_res if isinstance(turns_res, list) else (turns_res.get("turns") or [])
                    if turns:
                        lines: List[str] = []
                        for t in turns[-4:]:
                            if isinstance(t, dict):
                                role = str(t.get("role") or "msg")
                                txt = transcript_reader.redact_secrets(str(t.get("text") or "").strip())
                                if len(txt) > 650:
                                    txt = txt[:650] + "..."
                                lines.append(f"- {role}: {txt}")
                        content = "\n".join(lines)[:3000]
                        ok = bool(content)
                    else:
                        err_msg = "Phiên tham chiếu không có nội dung."
                except Exception as e:
                    err_msg = str(e)

        elif k == "mcp":
            if not shared_mode:
                err_msg = "Danh sách MCP của Antigravity bị tắt ở chế độ Tách riêng."
            else:
                known = set(_list_mcp_server_names())
                if target in known:
                    content = f"MCP Server: `{target}` (đang được cấu hình trong Antigravity mcp_config.json; chỉ chia sẻ tên định danh, không lộ secrets/env)."
                    ok = True
                else:
                    err_msg = f"Không tìm thấy MCP server: {target}"

        elif k == "action":
            res = read_action_context(target, ws_roots, prefs=prefs)
            ok = bool(res.get("ok"))
            content = str(res.get("content") or "") if ok else ""
            label = str(res.get("label") or label)
            err_msg = str(res.get("error") or "")

        elif k == "browser":
            if subkind == "brain_media":
                if not shared_mode or brain_root is None:
                    err_msg = "Ảnh chụp trình duyệt từ brain không khả dụng ở chế độ Tách riêng."
                else:
                    resolved, r_err = _resolve_brain_upload_file(brain_root, target)
                    if resolved is None:
                        err_msg = r_err or "Không tìm thấy ảnh trình duyệt."
                    elif _is_binary_ext(resolved.name):
                        if len(binary_files) < MAX_BINARY_FILES_PER_TURN:
                            binary_files.append(str(resolved))
                            ok = True
                            transport = "files"
                        else:
                            err_msg = "Đã đạt tối đa số file nhị phân mỗi lượt."
                    else:
                        txt, t_err = _read_text_file_safe(resolved)
                        if txt is not None:
                            content = txt
                            ok = True
                        else:
                            err_msg = t_err or "Không đọc được snapshot."
            else:
                valid_url, u_err = _validate_http_url(target)
                if u_err or not valid_url:
                    err_msg = u_err or "URL không hợp lệ."
                else:
                    title = transcript_reader.redact_secrets(str(item.get("title") or "").strip())[:200]
                    excerpt = transcript_reader.redact_secrets(str(item.get("excerpt") or "").strip())[:3000]
                    lines = [f"URL: {valid_url}"]
                    if title:
                        lines.append(f"Tiêu đề: {title}")
                    if excerpt:
                        lines.append(f"Nội dung/Ghi chú:\n{excerpt}")
                    content = "\n".join(lines)
                    ok = True

        elif k == "drive":
            if target.lower().startswith(("http://", "https://")):
                valid_url, u_err = _validate_http_url(target)
                if u_err or not valid_url:
                    err_msg = u_err or "Link Drive không hợp lệ."
                else:
                    content = f"Liên kết Google Drive: {valid_url}"
                    ok = True
            else:
                res = drive_adapter.read_drive_file(
                    target, name=label, mime_type=str(item.get("mime_type") or "")
                )
                ok = bool(res.get("ok"))
                content = str(res.get("content") or "") if ok else ""
                err_msg = str(res.get("error") or "")

        else:
            err_msg = f"Unsupported attachment kind: {k}"

        redacted_content = transcript_reader.redact_secrets(content) if content else ""
        if len(redacted_content) > MAX_TEXT_ATTACHMENT_CHARS:
            redacted_content = redacted_content[:MAX_TEXT_ATTACHMENT_CHARS] + "\n...[đã rút gọn]"

        if transport == "files" and ok:
            summary = f"Attached file ({k}): {label}"
        elif ok:
            summary = f"Attached {k}: {label}"
        else:
            summary = f"Attach {k} {label} failed: {err_msg}"

        meta_list.append(
            {
                "kind": k,
                "target": target,
                "root": root,
                "label": label,
                "transport": transport,
                "ok": ok,
                "summary": transcript_reader.redact_secrets(summary),
            }
        )
        if transport == "files" and ok:
            blocks.append(f"### Đính kèm file ({k}: {label})\n[Đã đính kèm trực tiếp dưới dạng file gốc gửi tới Gemini Web]")
        elif ok and redacted_content:
            blocks.append(f"### Đính kèm ({k}: {label})\n{redacted_content}")
        elif not ok:
            blocks.append(f"### Đính kèm ({k}: {label})\n[Lỗi đọc: {transcript_reader.redact_secrets(err_msg)}]")

    if not blocks:
        return "", binary_files, meta_list
    return "[TÀI LIỆU NGƯỜI DÙNG ĐÍNH KÈM (@ / Add Context)]\n" + "\n\n".join(blocks), binary_files, meta_list
