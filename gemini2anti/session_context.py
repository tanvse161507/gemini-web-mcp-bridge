"""
Ngữ cảnh phiên chỉ-đọc và hộp cát bảo mật (Read-Only Session Context & Sandbox) cho Antigravity.

Cam kết:
- Chỉ-đọc tuyệt đối: không bao giờ tạo, sửa, xóa file trong workspace hay brain.
- Cách ly tuyệt đối theo từng `conversation_id`: chỉ suy đoán workspace từ chính `transcript.jsonl`
  của phiên đó (hoặc từ `explicit_dirs` / `mcp_roots`).
- Hộp cát đường dẫn nghiêm ngặt: chặn UNC/device prefix, Windows ADS, traversal `..`,
  trailing dot/space, symlink/junction thoát khỏi root, và danh sách đen (`.env`, key, cookies,
  `~/.gemini/config/*`, `panel_*.json`, `.git/config`, `.system_generated/logs/*`, `messages/*`).
"""

from datetime import datetime
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

from gemini2anti import transcript_reader

_INITIAL_BRAIN_DIR = transcript_reader.BRAIN_DIR
BRAIN_DIR = _INITIAL_BRAIN_DIR

_WORKSPACE_MARKERS = (".git", "pyproject.toml", "package.json", "Cargo.toml", "go.mod")
_DISCOVERED_WS_CACHE: Dict[Tuple[str, str], Tuple[int, int, List[str]]] = {}
_MAX_DISCOVERED_WS_CACHE = 64
_EXCLUDED_DIR_NAMES = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "build",
    ".next",
}
_DENYLIST_EXACT_NAMES = {
    "panel_state.json",
    "panel_chats.json",
    "panel_chats_history.json",
    "panel_workspaces.json",
    "panel_digests.json",
    "panel_shared_memory.json",
    "panel_stream_checkpoints.json",
}
_DENYLIST_EXTS = (".pem", ".key", ".p12", ".pfx")
_DENYLIST_SUBSTRS = ("id_rsa", "id_ed25519", "cookies")

_MAX_FILE_BYTES = 24 * 1024
_MAX_SEARCH_BYTES = 16 * 1024
_MAX_STEP_CHARS = 20 * 1024
_MAX_TASK_CHARS = 20 * 1024
_MAX_GIT_CHARS = 20 * 1024

_TOOL_LINE_RE = re.compile(r"^\[\[SESSION_TOOL:\s*(\{.*\})\s*\]\]$")
_FENCE_OPEN_RE = re.compile(r"^([`~]{3,})(.*)$")

READONLY_TOOL_PROMPT_APPENDIX = """[QUYỀN TRUY CẬP CHỈ-ĐỌC PHIÊN LÀM VIỆC]
Bạn có quyền **CHỈ-ĐỌC** đối với thư mục phiên Antigravity được ghim và các workspace đã gắn.
- Chỉ phát lệnh đọc thêm khi thông tin cần thiết chưa có trong ngữ cảnh hiện tại.
- Tối đa 1-3 lệnh mỗi lượt (tối đa 3 lượt), mỗi lệnh nằm trên MỘT DÒNG ĐỘC LẬP bên ngoài code block (``` hoặc ~~~) theo đúng định dạng:
[[SESSION_TOOL: {"op": "read_file", "path": "relative/path.py", "start_line": 1, "max_lines": 200, "root": ""}]]
[[SESSION_TOOL: {"op": "list_dir", "path": ".", "root": ""}]]
[[SESSION_TOOL: {"op": "search_text", "query": "symbol_or_regex", "path": ".", "root": ""}]]
[[SESSION_TOOL: {"op": "read_artifact", "name": "implementation_plan.md"}]]
[[SESSION_TOOL: {"op": "read_step", "step_index": 12}]]
[[SESSION_TOOL: {"op": "read_task", "name": "task-1.log"}]]
[[SESSION_TOOL: {"op": "git_status", "root": ""}]]
[[SESSION_TOOL: {"op": "git_diff", "path": "", "root": ""}]]
- Tham số "root" để trống "" khi chỉ có 1 workspace (hoặc dùng tên ngắn của root); chỉ gọi `git_status`/`git_diff` khi workspace được gắn nhãn `(git)`.
- Tuyệt đối KHÔNG tự nhận đã sửa/ghi file; mọi thao tác chỉnh sửa workspace do Antigravity Agent thực hiện."""


def _get_brain_dir() -> Path:
    if BRAIN_DIR != _INITIAL_BRAIN_DIR:
        return BRAIN_DIR
    return transcript_reader.BRAIN_DIR


def _is_user_conv(conversation_id: str) -> bool:
    orig = transcript_reader.BRAIN_DIR
    cur_brain = _get_brain_dir()
    if cur_brain != orig:
        transcript_reader.BRAIN_DIR = cur_brain
        try:
            return transcript_reader.is_user_conversation(conversation_id)
        finally:
            transcript_reader.BRAIN_DIR = orig
    return transcript_reader.is_user_conversation(conversation_id)


def _is_gemini_config_path(p: Path) -> bool:
    try:
        cfg_root = (Path.home() / ".gemini" / "config").resolve(strict=False)
        if p.resolve(strict=False).is_relative_to(cfg_root):
            return True
    except Exception:
        pass
    norm = p.as_posix().lower().rstrip("/")
    return "/.gemini/config/" in (norm + "/") or norm.endswith("/.gemini/config")


def _is_inside_gemini_root(p: Path) -> bool:
    """
    Trả về True nếu `p` nằm trong `~/.gemini` NHƯNG KHÔNG phải thư mục dự án
    bên trong `~/.gemini/antigravity/scratch/<project>`.
    """
    try:
        rp = p.resolve(strict=False)
        gem_root = (Path.home() / ".gemini").resolve(strict=False)
        scratch_root = (gem_root / "antigravity" / "scratch").resolve(strict=False)
        if rp.is_relative_to(gem_root):
            if rp != scratch_root and rp.is_relative_to(scratch_root):
                return False
            return True
    except Exception:
        pass
    norm = p.as_posix().lower().rstrip("/")
    if "/.gemini/" in (norm + "/"):
        marker = "/.gemini/antigravity/scratch/"
        if marker in norm and not norm.endswith(marker.rstrip("/")) and ".." not in norm.split("/"):
            return False
        return True
    return False


def _validate_raw_path(raw_path: str) -> Optional[str]:
    if not isinstance(raw_path, str) or not raw_path or not raw_path.strip():
        return "Empty path is not allowed"
    if "\x00" in raw_path:
        return "Null byte in path is not allowed"
    if raw_path != raw_path.rstrip():
        return "Trailing whitespace in path is not allowed"
    if raw_path != raw_path.lstrip():
        return "Leading whitespace in path is not allowed"
    s = raw_path
    if s.startswith("\\\\") or s.startswith("//"):
        return "UNC or device path prefixes are not allowed"
    if re.match(r"^[A-Za-z]:[^\\/]", s):
        return "Drive-relative path is not allowed"
    rest = s[2:] if re.match(r"^[A-Za-z]:", s) else s
    if ":" in rest:
        return "Windows Alternate Data Streams (:) are not allowed"

    parts = re.split(r"[\\/]+", rest)
    for seg in parts:
        if not seg or seg == ".":
            continue
        if seg == "..":
            return "Path traversal ('..') is not allowed"
        if seg.endswith(".") or seg.endswith(" "):
            return "Trailing dot or space in path component is not allowed"
    return None


def _is_denylisted_name(name: str) -> bool:
    low = name.lower()
    if low == ".env" or (low.startswith(".env.") and low != ".env.example"):
        return True
    if low.endswith(_DENYLIST_EXTS):
        return True
    if any(sub in low for sub in _DENYLIST_SUBSTRS):
        return True
    if low in _DENYLIST_EXACT_NAMES:
        return True
    return False


def _is_denylisted(target_path: Path, base_root: Optional[Path] = None) -> bool:
    if _is_gemini_config_path(target_path):
        return True

    if base_root is not None:
        try:
            rel = target_path.relative_to(base_root)
            rel_parts = [p.lower() for p in rel.parts]
            for idx, part in enumerate(rel.parts):
                if _is_denylisted_name(part):
                    return True
                if rel_parts[idx] == ".git" and idx + 1 < len(rel_parts) and rel_parts[idx + 1] == "config":
                    return True
                if (
                    rel_parts[idx] == ".system_generated"
                    and idx + 1 < len(rel_parts)
                    and rel_parts[idx + 1] in ("logs", "messages")
                ):
                    return True
            return False
        except ValueError:
            pass

    if _is_denylisted_name(target_path.name):
        return True
    parts_lower = [part.lower() for part in target_path.parts]
    for i in range(len(parts_lower) - 1):
        if parts_lower[i] == ".git" and parts_lower[i + 1] == "config":
            return True
        if parts_lower[i] == ".system_generated" and parts_lower[i + 1] in ("logs", "messages"):
            return True
    return False


def _is_denylisted_rel_str(rel_str: str) -> bool:
    cleaned = rel_str.strip().strip('"').replace("\\", "/")
    if not cleaned:
        return False
    p = PurePosixPath(cleaned)
    parts = [part.lower() for part in p.parts if part not in ("", ".")]
    for idx, part in enumerate(parts):
        if _is_denylisted_name(part):
            return True
        if part == ".git" and idx + 1 < len(parts) and parts[idx + 1] == "config":
            return True
        if (
            part == ".system_generated"
            and idx + 1 < len(parts)
            and parts[idx + 1] in ("logs", "messages")
        ):
            return True
    return False


def _decode_file_uri(raw: str) -> Optional[str]:
    s = (raw or "").strip()
    if not s:
        return None
    if s.lower().startswith("file://"):
        parsed = urlparse(s)
        if parsed.scheme.lower() != "file":
            return None
        if parsed.netloc and parsed.netloc.lower() not in ("localhost", ""):
            return None
        path_str = url2pathname(unquote(parsed.path))
        return path_str
    return s


def _canonical_valid_workspace_dir(raw_dir: str) -> Optional[Path]:
    decoded = _decode_file_uri(raw_dir)
    if not decoded:
        return None
    if _validate_raw_path(decoded) is not None:
        return None
    try:
        resolved = Path(decoded).resolve(strict=True)
    except OSError:
        return None
    if not resolved.is_dir():
        return None
    if _is_gemini_config_path(resolved) or _is_inside_gemini_root(resolved):
        return None
    if resolved == resolved.parent:
        return None
    try:
        if resolved == Path.home().resolve(strict=False):
            return None
    except Exception:
        pass
    return resolved


def discover_session_workspaces(
    conversation_id: str,
    explicit_dirs: Optional[List[str]] = None,
    mcp_roots: Optional[List[str]] = None,
) -> List[str]:
    """
    Phát hiện tối đa 3 thư mục workspace hợp lệ cho ĐÚNG phiên `conversation_id`:
      1. `explicit_dirs`
      2. `mcp_roots` (`file://` URI hoặc đường dẫn)
      3. Suy đoán chỉ từ `transcript.jsonl` của chính phiên này (tool_calls + Active Document),
         leo ngược tối đa 4 cấp tìm `.git`, `pyproject.toml`, `package.json`, `Cargo.toml`, `go.mod`.
    """
    if not _is_user_conv(conversation_id):
        return []

    def _dedup_cap(candidates: List[Path], limit: int = 3) -> List[str]:
        out: List[str] = []
        seen = set()
        for c in candidates:
            key = str(c).lower() if os.name == "nt" else str(c)
            if key not in seen:
                seen.add(key)
                out.append(str(c))
                if len(out) >= limit:
                    break
        return out

    if explicit_dirs:
        valid_exp = [
            p
            for d in explicit_dirs
            if isinstance(d, str)
            for p in [_canonical_valid_workspace_dir(d)]
            if p is not None
        ]
        if valid_exp:
            return _dedup_cap(valid_exp)

    if mcp_roots:
        valid_mcp = [
            p
            for r in mcp_roots
            if isinstance(r, str)
            for p in [_canonical_valid_workspace_dir(r)]
            if p is not None
        ]
        if valid_mcp:
            return _dedup_cap(valid_mcp)

    home_resolved = Path.home().resolve(strict=False)
    cur_brain = _get_brain_dir()
    tp_cache_path = cur_brain / conversation_id / ".system_generated" / "logs" / "transcript.jsonl"
    cache_key: Optional[Tuple[str, str]] = None
    cache_stamp: Optional[Tuple[int, int]] = None
    try:
        st_tx = tp_cache_path.stat()
        cache_key = (conversation_id, str(tp_cache_path))
        cache_stamp = (st_tx.st_mtime_ns, st_tx.st_size)
        cached_ws = _DISCOVERED_WS_CACHE.get(cache_key)
        if cached_ws is not None and cached_ws[0] == cache_stamp[0] and cached_ws[1] == cache_stamp[1]:
            return list(cached_ws[2])
    except OSError:
        pass

    inferred: List[Path] = []
    # Ưu tiên metadata có cấu trúc từ conversation_summaries.db (không phụ thuộc độ dài transcript)
    if cur_brain == transcript_reader.BRAIN_DIR:
        try:
            from gemini2anti import host_sync as _hs

            for raw_ws in _hs.read_summary_workspace_dirs(conversation_id):
                p_ws = _canonical_valid_workspace_dir(raw_ws)
                if p_ws is not None:
                    inferred.append(p_ws)
        except Exception:
            pass

    orig = transcript_reader.BRAIN_DIR
    if cur_brain != orig:
        transcript_reader.BRAIN_DIR = cur_brain
        try:
            hints = transcript_reader.extract_session_path_hints(conversation_id)
        finally:
            transcript_reader.BRAIN_DIR = orig
    else:
        hints = transcript_reader.extract_session_path_hints(conversation_id)

    for raw_p in hints.get("paths") or []:
        if len(inferred) >= 3:
            break
        if _validate_raw_path(raw_p) is not None:
            continue
        try:
            resolved = Path(raw_p).resolve(strict=True)
        except OSError:
            continue
        if _is_gemini_config_path(resolved) or _is_inside_gemini_root(resolved):
            continue
        start_dir = resolved if resolved.is_dir() else resolved.parent
        if start_dir == start_dir.parent or start_dir == home_resolved:
            continue

        chosen: Optional[Path] = None
        cur = start_dir
        for _ in range(5):  # bản thân start_dir + tối đa 4 cấp lên trên
            if (
                cur == cur.parent
                or cur == home_resolved
                or _is_inside_gemini_root(cur)
                or _is_gemini_config_path(cur)
            ):
                break
            if any((cur / marker).exists() for marker in _WORKSPACE_MARKERS):
                chosen = cur
                break
            cur = cur.parent

        final_dir = chosen or start_dir
        if (
            final_dir.is_dir()
            and final_dir != final_dir.parent
            and final_dir != home_resolved
            and not _is_inside_gemini_root(final_dir)
            and not _is_gemini_config_path(final_dir)
        ):
            inferred.append(final_dir)

    result_roots = _dedup_cap(inferred)
    if cache_key is not None and cache_stamp is not None:
        if len(_DISCOVERED_WS_CACHE) >= _MAX_DISCOVERED_WS_CACHE:
            _DISCOVERED_WS_CACHE.pop(next(iter(_DISCOVERED_WS_CACHE)), None)
        _DISCOVERED_WS_CACHE[cache_key] = (cache_stamp[0], cache_stamp[1], list(result_roots))
    return result_roots


def _match_workspace_root(
    workspace_roots: List[Path],
    root_name: str,
) -> Tuple[Optional[Path], Optional[str]]:
    raw = (root_name or "").strip()
    if not raw:
        return None, None
    exact = [r for r in workspace_roots if r.name == raw]
    if len(exact) == 1:
        return exact[0], None
    ci = [r for r in workspace_roots if r.name.lower() == raw.lower()]
    if len(ci) == 1:
        return ci[0], None
    if len(ci) > 1:
        return None, f"Ambiguous root name '{raw}': {[r.name for r in ci]}"

    # Step B: match exact bound full path (or file:// URI, forward/backslash, optional trailing slash)
    decoded = _decode_file_uri(raw) or raw
    cleaned = re.sub(r"[\\/]+$", "", decoded)
    if not cleaned or re.match(r"^[A-Za-z]:$", cleaned):
        cleaned = decoded
    if _validate_raw_path(cleaned) is None:
        norm_cand = cleaned.replace("\\", "/")
        if os.name == "nt":
            norm_cand_cmp = norm_cand.lower()
            str_hits = [r for r in workspace_roots if r.as_posix().rstrip("/").lower() == norm_cand_cmp]
        else:
            str_hits = [r for r in workspace_roots if r.as_posix().rstrip("/") == norm_cand]
        if len(str_hits) == 1:
            return str_hits[0], None
        try:
            resolved_cand = Path(cleaned).resolve(strict=True)
            res_hits = [r for r in workspace_roots if resolved_cand == r]
            if len(res_hits) == 1:
                return res_hits[0], None
        except OSError:
            pass

    return None, f"Workspace root '{raw}' not found. Available: {[r.name for r in workspace_roots]}"


class SafeSessionReader:
    """
    Trình đọc chỉ-đọc trong hộp cát cho một phiên Antigravity duy nhất (`conversation_id`).
    Mọi thao tác đọc đều được chuẩn hóa `Path.resolve(strict=True)`, kiểm tra ranh giới `is_relative_to`,
    và lọc qua Hard Denylist + `redact_secrets`.
    """

    def __init__(
        self,
        conversation_id: str,
        workspace_roots: Optional[List[str]] = None,
    ):
        self.conversation_id = (conversation_id or "").strip()
        self._brain_dir = _get_brain_dir()
        self.valid = _is_user_conv(self.conversation_id)
        self.brain_root: Optional[Path] = None
        self.workspace_roots: List[Path] = []

        if self.valid:
            try:
                br = (self._brain_dir / self.conversation_id).resolve(strict=True)
                if br.is_dir() and not _is_gemini_config_path(br):
                    self.brain_root = br
            except OSError:
                self.brain_root = None

            if workspace_roots is None:
                discovered = discover_session_workspaces(self.conversation_id)
                self.workspace_roots = [
                    p
                    for d in discovered
                    for p in [_canonical_valid_workspace_dir(d)]
                    if p is not None
                ]
            else:
                seen = set()
                for d in workspace_roots:
                    if not isinstance(d, str):
                        continue
                    p = _canonical_valid_workspace_dir(d)
                    if p is not None:
                        key = str(p).lower() if os.name == "nt" else str(p)
                        if key not in seen:
                            seen.add(key)
                            self.workspace_roots.append(p)
                            if len(self.workspace_roots) >= 3:
                                break

    def _root_names(self) -> List[str]:
        return [r.name for r in self.workspace_roots]

    def _find_root_by_name(self, root_name: str) -> Tuple[Optional[Path], Optional[str]]:
        return _match_workspace_root(self.workspace_roots, root_name)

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
        try:
            if not resolved.is_relative_to(base_root):
                return None, "Access denied: path escapes allowed root boundary"
        except ValueError:
            return None, "Access denied: path escapes allowed root boundary"
        if _is_denylisted(resolved, base_root):
            return None, "Access denied: resolved target matches security denylist"
        return resolved, None

    def _resolve_workspace_target(
        self,
        path: str,
        root: str = "",
        expect_dir: Optional[bool] = None,
    ) -> Tuple[Optional[Path], Optional[Path], Optional[str]]:
        """Trả về `(resolved_target, matched_root, error_msg)` với phân giải đa-root."""
        if not self.valid:
            return None, None, "Invalid or non-user conversation_id"
        if not self.workspace_roots:
            return None, None, "No workspace roots bound to this session"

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

        raw_p = Path(eff_path)
        if raw_p.is_absolute():
            # Khớp trực tiếp theo root chứa đường dẫn tuyệt đối
            for wr in self.workspace_roots:
                resolved, p_err = self._resolve_in_root(wr, eff_path)
                if resolved is not None:
                    if expect_dir is True and not resolved.is_dir():
                        return None, wr, f"Not a directory: {eff_path}"
                    if expect_dir is False and not resolved.is_file():
                        return None, wr, f"Not a file: {eff_path}"
                    return resolved, wr, None
                if p_err and "denylist" in p_err.lower():
                    return None, wr, p_err
            return None, None, "Access denied: absolute path is outside bound workspace roots"

        # Đường dẫn tương đối khi chưa chỉ định `root`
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
        if len(hits) == 0:
            return None, None, f"Path not found in bound workspace roots: {eff_path}"
        if len(hits) > 1:
            matching_names = [wr.name for _, wr in hits]
            return (
                None,
                None,
                f"Ambiguous path '{eff_path}' found in multiple roots {matching_names}. "
                f"Specify 'root' or '<root_name>/{eff_path}'.",
            )
        return hits[0][0], hits[0][1], None

    def read_file(
        self,
        path: str,
        start_line: int = 1,
        max_lines: int = 250,
        root: str = "",
    ) -> Dict[str, Any]:
        """Đọc file văn bản có đánh số dòng trong workspace (tối đa 24 KB, stream kiểm tra nhị phân & redaction)."""
        resolved, matched_root, err = self._resolve_workspace_target(
            path, root=root, expect_dir=False
        )
        if err or resolved is None or matched_root is None:
            return {"ok": False, "error": err or "Cannot read file"}

        start = max(1, int(start_line) if isinstance(start_line, int) else 1)
        limit_lines = max(1, min(int(max_lines) if isinstance(max_lines, int) else 250, 500))
        target_end_line = start + limit_lines - 1

        selected_lines: List[str] = []
        used_bytes = 0
        end_line = start - 1
        truncated = False
        total_lines = 0
        bytes_scanned = 0
        min_binary_scan = 65536
        max_total_scan = 50 * 1024 * 1024

        def _process_line_bytes(raw_line: bytes) -> None:
            nonlocal total_lines, used_bytes, end_line, truncated
            total_lines += 1
            if total_lines < start or total_lines > target_end_line or truncated:
                return
            text_line = raw_line.rstrip(b"\r").decode("utf-8", errors="replace")
            redacted_line = transcript_reader.redact_secrets(text_line)
            formatted = f"{total_lines}: {redacted_line}"
            line_bytes = len(formatted.encode("utf-8", errors="replace")) + 1
            if used_bytes + line_bytes > _MAX_FILE_BYTES and selected_lines:
                truncated = True
                return
            if used_bytes + line_bytes > _MAX_FILE_BYTES:
                formatted = formatted[: _MAX_FILE_BYTES - 20] + "…"
                selected_lines.append(formatted)
                end_line = total_lines
                truncated = True
                return
            selected_lines.append(formatted)
            used_bytes += line_bytes
            end_line = total_lines

        try:
            carry = b""
            with resolved.open("rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    bytes_scanned += len(chunk)
                    if b"\x00" in chunk:
                        return {"ok": False, "error": "Binary file cannot be read as text"}

                    # Sau khi đã qua vùng cửa sổ cần đọc và đã quét tối thiểu 64 KB, chỉ đếm thêm số dòng nhẹ nhàng
                    if (total_lines >= target_end_line or truncated) and bytes_scanned >= min_binary_scan:
                        nl_count = chunk.count(b"\n")
                        total_lines += nl_count
                        if nl_count > 0:
                            carry = b"x" if not chunk.endswith(b"\n") else b""
                        else:
                            carry = carry or (b"x" if chunk else b"")
                        if bytes_scanned >= max_total_scan:
                            truncated = True
                            break
                        continue

                    data = carry + chunk
                    parts = data.split(b"\n")
                    carry = parts.pop()
                    for part in parts:
                        _process_line_bytes(part)
                    # Giới hạn bộ nhớ nếu gặp 1 dòng siêu dài không có '\n'
                    if len(carry) > _MAX_FILE_BYTES * 2 and total_lines + 1 >= start:
                        _process_line_bytes(carry[: _MAX_FILE_BYTES + 128])
                        carry = b""
                        truncated = True

                if carry:
                    _process_line_bytes(carry)
        except OSError as e:
            return {"ok": False, "error": f"Failed to read file: {e}"}

        if end_line < total_lines:
            truncated = True

        rel_str = resolved.relative_to(matched_root).as_posix()
        return {
            "ok": True,
            "root": matched_root.name,
            "path": rel_str,
            "start_line": start,
            "end_line": end_line,
            "total_lines": total_lines,
            "truncated": truncated,
            "content": "\n".join(selected_lines),
        }

    def list_dir(
        self,
        path: str = ".",
        max_entries: int = 120,
        root: str = "",
    ) -> Dict[str, Any]:
        """Liệt kê thư mục trong workspace (ẩn các thư mục nhiễu và mọi file thuộc denylist)."""
        if not self.valid:
            return {"ok": False, "error": "Invalid or non-user conversation_id"}

        cap = max(1, min(int(max_entries) if isinstance(max_entries, int) else 120, 200))
        req_path = "." if (path is None or path == "") else path
        req_root = (root or "").strip()

        if len(self.workspace_roots) > 1 and not req_root and req_path in (".", ""):
            entries = [
                {
                    "name": wr.name,
                    "type": "root",
                    "size": 0,
                    "rel_path": wr.name,
                    "root": wr.name,
                }
                for wr in self.workspace_roots
            ]
            ov = self.overview()
            return {
                "ok": True,
                "root": "",
                "path": ".",
                "entries": entries,
                "truncated": False,
                "brain_summary": {
                    "artifacts_count": len(ov.get("artifacts") or []),
                    "recent_steps_count": len(ov.get("recent_steps") or []),
                    "tasks_count": len(ov.get("tasks") or []),
                },
            }

        resolved, matched_root, err = self._resolve_workspace_target(
            req_path, root=req_root, expect_dir=True
        )
        if err or resolved is None or matched_root is None:
            return {"ok": False, "error": err or "Cannot list directory"}

        entries: List[Dict[str, Any]] = []
        truncated = False
        try:
            items = sorted(resolved.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
            for child in items:
                if child.name in _EXCLUDED_DIR_NAMES:
                    continue
                if _is_denylisted(child, matched_root):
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

    def search_text(
        self,
        query: str,
        path: str = ".",
        max_matches: int = 40,
        root: str = "",
    ) -> Dict[str, Any]:
        """Tìm kiếm văn bản/regex thuần Python (không gọi shell grep), giới hạn 40 kết quả & 16 KB."""
        if not self.valid:
            return {"ok": False, "error": "Invalid or non-user conversation_id"}
        q = (query or "").strip()
        if not q:
            return {"ok": False, "error": "Empty search query"}
        if not self.workspace_roots:
            return {"ok": False, "error": "No workspace roots bound to this session"}

        try:
            pattern = re.compile(q)
        except re.error:
            pattern = re.compile(re.escape(q))

        cap = max(1, min(int(max_matches) if isinstance(max_matches, int) else 40, 40))
        req_path = "." if (path is None or path == "") else path
        req_root = (root or "").strip()

        targets: List[Tuple[Path, Path]] = []
        if len(self.workspace_roots) > 1 and not req_root and req_path in (".", ""):
            targets = [(wr, wr) for wr in self.workspace_roots]
        else:
            resolved, matched_root, err = self._resolve_workspace_target(req_path, root=req_root)
            if err or resolved is None or matched_root is None:
                return {"ok": False, "error": err or "Cannot search target"}
            targets = [(resolved, matched_root)]

        matches: List[Dict[str, Any]] = []
        used_bytes = 0
        truncated = False

        def _scan_file(fp: Path, base_root: Path) -> None:
            nonlocal used_bytes, truncated
            if truncated or len(matches) >= cap:
                truncated = True
                return
            if _is_denylisted(fp, base_root):
                return
            try:
                f_res = fp.resolve(strict=True)
                if not f_res.is_relative_to(base_root) or _is_denylisted(f_res, base_root):
                    return
                st = f_res.stat()
                if st.st_size > 1_048_576:
                    return
                with f_res.open("rb") as fb:
                    if b"\x00" in fb.read(4096):
                        return
                text = f_res.read_text(encoding="utf-8", errors="replace")
            except OSError:
                return

            rel = fp.relative_to(base_root).as_posix()
            for lineno, line in enumerate(text.splitlines(), start=1):
                if pattern.search(line):
                    redacted = transcript_reader.redact_secrets(line.strip())
                    if len(redacted) > 240:
                        redacted = redacted[:240] + "…"
                    item = {
                        "root": base_root.name,
                        "path": rel,
                        "line": lineno,
                        "text": redacted,
                    }
                    item_bytes = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
                    if used_bytes + item_bytes > _MAX_SEARCH_BYTES:
                        truncated = True
                        return
                    matches.append(item)
                    used_bytes += item_bytes
                    if len(matches) >= cap:
                        truncated = True
                        return

        for start_target, base_root in targets:
            if truncated:
                break
            if start_target.is_file():
                _scan_file(start_target, base_root)
            else:
                for dirpath, dirnames, filenames in os.walk(start_target, followlinks=False):
                    dirnames[:] = sorted(
                        d
                        for d in dirnames
                        if d not in _EXCLUDED_DIR_NAMES
                        and not _is_denylisted_name(d)
                    )
                    for fname in sorted(filenames):
                        _scan_file(Path(dirpath) / fname, base_root)
                        if truncated:
                            break
                    if truncated:
                        break

        return {
            "ok": True,
            "query": q,
            "matches": matches,
            "count": len(matches),
            "truncated": truncated,
        }

    def read_artifact(self, name: str) -> Dict[str, Any]:
        """Đọc artifact chỉ-đọc trong thư mục brain của phiên (`*.md`, `*.resolved`, `scratch/*`)."""
        if not self.valid or self.brain_root is None:
            return {"ok": False, "error": "Invalid or unavailable session brain directory"}

        resolved, err = self._resolve_in_root(self.brain_root, name)
        if err or resolved is None:
            return {"ok": False, "error": err or "Artifact not found"}
        if not resolved.is_file():
            return {"ok": False, "error": f"Artifact is not a file: {name}"}

        try:
            with resolved.open("rb") as f:
                if b"\x00" in f.read(4096):
                    return {"ok": False, "error": "Binary artifact cannot be read as text"}
            raw_text = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            return {"ok": False, "error": f"Failed to read artifact: {e}"}

        redacted = transcript_reader.redact_secrets(raw_text)
        truncated = False
        if len(redacted) > _MAX_FILE_BYTES:
            redacted = redacted[:_MAX_FILE_BYTES] + "\n...[đã rút gọn]"
            truncated = True

        return {
            "ok": True,
            "name": resolved.relative_to(self.brain_root).as_posix(),
            "truncated": truncated,
            "content": redacted,
        }

    def read_step(self, step_index: int, max_chars: int = _MAX_STEP_CHARS) -> Dict[str, Any]:
        """
        Đọc chi tiết 1 step: ưu tiên `.system_generated/steps/<step_index>/output.txt`,
        fallback sang streaming `transcript_full.jsonl` line-by-line. Chặn `SYSTEM_MESSAGE`.
        """
        if not self.valid or self.brain_root is None:
            return {"ok": False, "error": "Invalid or unavailable session brain directory"}
        if not isinstance(step_index, int) or step_index < 0:
            return {"ok": False, "error": "step_index must be a non-negative integer"}

        cap = max(256, min(int(max_chars), _MAX_STEP_CHARS))
        step_file = self.brain_root / ".system_generated" / "steps" / str(step_index) / "output.txt"
        if step_file.exists():
            try:
                resolved = step_file.resolve(strict=True)
                if resolved.is_relative_to(self.brain_root) and resolved.is_file():
                    raw = resolved.read_text(encoding="utf-8", errors="replace")
                    redacted = transcript_reader.redact_secrets(raw)
                    truncated = False
                    if len(redacted) > cap:
                        redacted = redacted[:cap] + "\n...[đã rút gọn]"
                        truncated = True
                    return {
                        "ok": True,
                        "step_index": step_index,
                        "source": "steps_output",
                        "truncated": truncated,
                        "content": redacted,
                    }
            except OSError:
                pass

        orig = transcript_reader.BRAIN_DIR
        cur_brain = _get_brain_dir()
        if cur_brain != orig:
            transcript_reader.BRAIN_DIR = cur_brain
            try:
                entry = transcript_reader.read_step_from_transcript_full(
                    self.conversation_id, step_index, max_chars=cap
                )
            finally:
                transcript_reader.BRAIN_DIR = orig
        else:
            entry = transcript_reader.read_step_from_transcript_full(
                self.conversation_id, step_index, max_chars=cap
            )

        if entry is None:
            return {"ok": False, "error": f"Step {step_index} not found"}
        if entry.get("restricted"):
            return {"ok": False, "error": "System message steps are restricted"}
        return {
            "ok": True,
            "step_index": step_index,
            "source": "transcript_full",
            "truncated": bool(entry.get("truncated")),
            "content": entry.get("text") or "",
        }

    def read_task(self, task_name: str, max_chars: int = _MAX_TASK_CHARS) -> Dict[str, Any]:
        """Đọc log tác vụ nền trong `.system_generated/tasks/<task_name>` (tối đa 20 KB, đã redaction)."""
        if not self.valid or self.brain_root is None:
            return {"ok": False, "error": "Invalid or unavailable session brain directory"}
        tasks_root = self.brain_root / ".system_generated" / "tasks"
        if not tasks_root.is_dir():
            return {"ok": False, "error": "No tasks directory in session"}
        err = _validate_raw_path(task_name)
        if err:
            return {"ok": False, "error": err}
        rel = task_name.replace("\\", "/")
        if "/" in rel:
            return {"ok": False, "error": "Task name must be a file inside tasks directory"}
        candidate = tasks_root / rel
        if _is_denylisted(candidate, self.brain_root):
            return {"ok": False, "error": "Access denied: denylisted task name"}
        try:
            resolved = candidate.resolve(strict=True)
            tasks_resolved = tasks_root.resolve(strict=True)
        except OSError:
            return {"ok": False, "error": f"Task log not found: {task_name}"}
        if not resolved.is_relative_to(tasks_resolved) or not resolved.is_file():
            return {"ok": False, "error": "Access denied: invalid task target"}

        cap = max(256, min(int(max_chars), _MAX_TASK_CHARS))
        try:
            raw = resolved.read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            return {"ok": False, "error": f"Failed to read task log: {e}"}

        redacted = transcript_reader.redact_secrets(raw)
        truncated = False
        if len(redacted) > cap:
            redacted = redacted[:cap] + "\n...[đã rút gọn]"
            truncated = True
        return {
            "ok": True,
            "name": resolved.name,
            "truncated": truncated,
            "content": redacted,
        }

    def _is_valid_git_root(self, root_path: Path) -> bool:
        dot_git = root_path / ".git"
        if not (dot_git.exists() or dot_git.is_symlink()):
            return False
        try:
            dot_git_res = dot_git.resolve(strict=True)
            if not dot_git_res.is_relative_to(root_path):
                return False
            if dot_git_res.is_file():
                content = dot_git_res.read_text(encoding="utf-8", errors="replace")[:1024]
                m = re.search(r"(?im)^\s*gitdir:\s*(.+)$", content)
                if not m:
                    return False
                gd_raw = m.group(1).strip()
                gd_path = Path(gd_raw)
                gd_cand = gd_path if gd_path.is_absolute() else (root_path / gd_path)
                gd_res = gd_cand.resolve(strict=True)
                if not gd_res.is_relative_to(root_path):
                    return False
        except OSError:
            return False
        return True

    def _git_roots(self, root: str = "") -> Tuple[List[Path], Optional[str]]:
        if not self.valid:
            return [], "Invalid or non-user conversation_id"
        if not self.workspace_roots:
            return [], "No workspace roots bound to this session"
        req_root = (root or "").strip()
        if req_root:
            matched, r_err = self._find_root_by_name(req_root)
            if r_err or matched is None:
                return [], r_err or "Workspace root not found"
            if not self._is_valid_git_root(matched):
                return [], f"Root '{matched.name}' is not a valid git repository inside workspace"
            return [matched], None
        git_roots = [r for r in self.workspace_roots if self._is_valid_git_root(r)]
        if not git_roots:
            return [], "No valid git repository found in bound workspace roots"
        return git_roots, None

    def git_status(self, root: str = "") -> Dict[str, Any]:
        """Chạy `git -C <root> status --short` (timeout 5s), lọc bỏ đường dẫn denylist và redaction."""
        git_roots, err = self._git_roots(root=root)
        if err:
            return {"ok": False, "error": err}

        sections: List[str] = []
        for gr in git_roots:
            try:
                proc = subprocess.run(
                    ["git", "-C", str(gr), "status", "--short"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    encoding="utf-8",
                    errors="replace",
                )
            except Exception as e:
                return {"ok": False, "error": f"git status failed for {gr.name}: {e}"}
            if proc.returncode != 0:
                return {
                    "ok": False,
                    "error": transcript_reader.redact_secrets(
                        (proc.stderr or proc.stdout or "git status error").strip()
                    ),
                }
            filtered_lines: List[str] = []
            for ln in (proc.stdout or "").splitlines():
                if not ln.strip():
                    continue
                path_part = ln[3:].strip() if len(ln) > 3 else ln.strip()
                if " -> " in path_part:
                    src_p, dst_p = path_part.split(" -> ", 1)
                    if _is_denylisted_rel_str(src_p) or _is_denylisted_rel_str(dst_p):
                        continue
                elif _is_denylisted_rel_str(path_part):
                    continue
                filtered_lines.append(transcript_reader.redact_secrets(ln))
            body = "\n".join(filtered_lines) if filtered_lines else "(clean)"
            if len(git_roots) > 1:
                sections.append(f"[{gr.name}]\n{body}")
            else:
                sections.append(body)

        out = "\n\n".join(sections)
        truncated = False
        if len(out) > _MAX_GIT_CHARS:
            out = out[:_MAX_GIT_CHARS] + "\n...[đã rút gọn]"
            truncated = True
        return {
            "ok": True,
            "roots": [gr.name for gr in git_roots],
            "truncated": truncated,
            "content": out,
        }

    @staticmethod
    def _strip_diff_prefix(token: str) -> str:
        s = token.strip()
        if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
            s = s[1:-1].replace('\\"', '"').replace("\\\\", "\\")
        if re.match(r"^[abiwco]/", s):
            return s[2:]
        return s

    @classmethod
    def _extract_diff_header_paths(cls, line: str) -> List[str]:
        rest = line[len("diff --git "):].strip()
        if not rest:
            return []
        # 1. Xử lý token có dấu ngoặc kép (ví dụ "a/dir with space/.env" "b/dir with space/.env")
        if '"' in rest:
            tokens: List[str] = []
            i = 0
            n = len(rest)
            while i < n:
                while i < n and rest[i].isspace():
                    i += 1
                if i >= n:
                    break
                if rest[i] == '"':
                    j = i + 1
                    buf: List[str] = []
                    while j < n:
                        ch = rest[j]
                        if ch == "\\" and j + 1 < n:
                            buf.append(rest[j + 1])
                            j += 2
                            continue
                        if ch == '"':
                            j += 1
                            break
                        buf.append(ch)
                        j += 1
                    tokens.append(cls._strip_diff_prefix("".join(buf)))
                    i = j
                else:
                    j = i
                    while j < n and not rest[j].isspace():
                        j += 1
                    tokens.append(cls._strip_diff_prefix(rest[i:j]))
                    i = j
            return [t for t in tokens if t]

        # 2. Không có ngoặc kép (hỗ trợ cả dấu cách và diff.mnemonicPrefix như a/ b/ i/ w/ c/ o/)
        paths: List[str] = []
        if len(rest) % 2 == 1:
            mid = len(rest) // 2
            if rest[mid] == " ":
                left = rest[:mid]
                right = rest[mid + 1 :]
                if re.match(r"^[abiwco]/", left) and re.match(r"^[abiwco]/", right):
                    if left[2:] == right[2:]:
                        return [left[2:], right[2:]]
        for m in re.finditer(r"\s+([abiwco]/)", rest):
            left = rest[: m.start()]
            right = rest[m.start() :].lstrip()
            if re.match(r"^[abiwco]/", left) and re.match(r"^[abiwco]/", right):
                paths.append(left[2:])
                paths.append(right[2:])
        if not paths:
            for tok in rest.split():
                paths.append(cls._strip_diff_prefix(tok))
        return [p for p in paths if p]

    def _filter_diff_hunks(self, diff_text: str) -> str:
        if not diff_text:
            return ""
        kept_blocks: List[str] = []
        current_block: List[str] = []
        current_allowed = True

        def _flush() -> None:
            if current_block and current_allowed:
                kept_blocks.append("\n".join(current_block))

        for line in diff_text.splitlines():
            if line.startswith("diff --git "):
                _flush()
                current_block = [line]
                hdr_paths = self._extract_diff_header_paths(line)
                current_allowed = not any(_is_denylisted_rel_str(p) for p in hdr_paths)
            else:
                if current_allowed:
                    if line.startswith("--- ") or line.startswith("+++ "):
                        raw_p = line[4:].strip()
                        if raw_p != "/dev/null":
                            if _is_denylisted_rel_str(self._strip_diff_prefix(raw_p)):
                                current_allowed = False
                    elif line.startswith("rename from ") or line.startswith("rename to "):
                        raw_p = line.split(" ", 2)[2].strip()
                        if _is_denylisted_rel_str(self._strip_diff_prefix(raw_p)):
                            current_allowed = False
                current_block.append(line)
        _flush()
        return "\n".join(kept_blocks)

    def git_diff(self, path: str = "", root: str = "") -> Dict[str, Any]:
        """Chạy `git -C <root> -c diff.external=false diff --no-ext-diff --no-textconv`, lọc denylist trước khi redact."""
        req_path = path if isinstance(path, str) else ""
        req_root = (root or "").strip()

        target_rel: Optional[str] = None
        target_root: Optional[Path] = None

        if req_path:
            resolved, matched_root, err = self._resolve_workspace_target(req_path, root=req_root)
            if err or resolved is None or matched_root is None:
                return {"ok": False, "error": err or "Invalid diff path"}
            if not self._is_valid_git_root(matched_root):
                return {"ok": False, "error": f"Root '{matched_root.name}' is not a valid git repository inside workspace"}
            target_root = matched_root
            target_rel = "." if resolved == matched_root else resolved.relative_to(matched_root).as_posix()
        else:
            git_roots, err = self._git_roots(root=req_root)
            if err:
                return {"ok": False, "error": err}
            if len(git_roots) > 1:
                return {
                    "ok": False,
                    "error": f"Ambiguous git_diff across multiple git roots {[r.name for r in git_roots]}. Specify 'root'.",
                }
            target_root = git_roots[0]

        cmd = [
            "git",
            "-C",
            str(target_root),
            "-c",
            "diff.external=false",
            "-c",
            "diff.mnemonicPrefix=false",
            "-c",
            "core.quotepath=false",
            "diff",
            "--no-ext-diff",
            "--no-textconv",
        ]
        if target_rel and target_rel != ".":
            cmd.extend(["--", target_rel])

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=5,
                encoding="utf-8",
                errors="replace",
            )
        except Exception as e:
            return {"ok": False, "error": f"git diff failed: {e}"}

        if proc.returncode != 0:
            return {
                "ok": False,
                "error": transcript_reader.redact_secrets(
                    (proc.stderr or proc.stdout or "git diff error").strip()
                ),
            }

        filtered = self._filter_diff_hunks(proc.stdout or "")
        redacted = transcript_reader.redact_secrets(filtered)
        truncated = False
        if len(redacted) > _MAX_GIT_CHARS:
            redacted = redacted[:_MAX_GIT_CHARS] + "\n...[đã rút gọn]"
            truncated = True

        return {
            "ok": True,
            "root": target_root.name,
            "path": target_rel or "",
            "truncated": truncated,
            "content": redacted or "(no diff)",
        }

    def overview(self) -> Dict[str, Any]:
        """Tổng hợp danh sách artifacts, recent_steps, tasks và workspace_roots của phiên."""
        if not self.valid or self.brain_root is None:
            return {
                "ok": False,
                "conversation_id": self.conversation_id,
                "workspace_roots": [],
                "artifacts": [],
                "recent_steps": [],
                "tasks": [],
            }

        artifacts: List[Dict[str, Any]] = []
        try:
            for item in sorted(self.brain_root.iterdir(), key=lambda p: p.name.lower()):
                if item.name.startswith("."):
                    continue
                if item.is_file() and not _is_denylisted(item, self.brain_root):
                    try:
                        st = item.stat()
                    except OSError:
                        continue
                    artifacts.append(
                        {
                            "name": item.name,
                            "size": st.st_size,
                            "modified_label": datetime.fromtimestamp(st.st_mtime).strftime("%H:%M"),
                        }
                    )
            scratch_dir = self.brain_root / "scratch"
            if scratch_dir.is_dir():
                for item in sorted(scratch_dir.iterdir(), key=lambda p: p.name.lower()):
                    if len(artifacts) >= 40:
                        break
                    if item.is_file() and not _is_denylisted(item, self.brain_root):
                        try:
                            st = item.stat()
                        except OSError:
                            continue
                        artifacts.append(
                            {
                                "name": f"scratch/{item.name}",
                                "size": st.st_size,
                                "modified_label": datetime.fromtimestamp(st.st_mtime).strftime("%H:%M"),
                            }
                        )
        except OSError:
            pass

        step_outputs = set()
        steps_dir = self.brain_root / ".system_generated" / "steps"
        if steps_dir.is_dir():
            try:
                for entry in steps_dir.iterdir():
                    if entry.is_dir() and entry.name.isdigit() and (entry / "output.txt").is_file():
                        step_outputs.add(int(entry.name))
            except OSError:
                pass

        steps_map: Dict[int, Dict[str, Any]] = {}
        orig = transcript_reader.BRAIN_DIR
        cur_brain = _get_brain_dir()
        if cur_brain != orig:
            transcript_reader.BRAIN_DIR = cur_brain
        try:
            turns, _ = transcript_reader.read_conversation_turns(
                self.conversation_id, min_step_index=-1, max_turns=40, max_chars=40000
            )
        finally:
            if cur_brain != orig:
                transcript_reader.BRAIN_DIR = orig

        for t in turns:
            s_idx = t.get("step_index")
            if not isinstance(s_idx, int):
                continue
            info = steps_map.setdefault(
                s_idx,
                {
                    "step_index": s_idx,
                    "tool_names": [],
                    "exit_code": None,
                    "has_output": s_idx in step_outputs,
                },
            )
            for tc in t.get("tool_calls") or []:
                nm = tc.get("name")
                if nm and nm not in info["tool_names"]:
                    info["tool_names"].append(nm)
            if t.get("exit_code") is not None:
                info["exit_code"] = t.get("exit_code")
                info["has_output"] = True

        recent_steps = [steps_map[k] for k in sorted(steps_map.keys())[-15:]]

        tasks: List[Dict[str, Any]] = []
        tasks_dir = self.brain_root / ".system_generated" / "tasks"
        if tasks_dir.is_dir():
            try:
                for item in sorted(tasks_dir.iterdir(), key=lambda p: p.name.lower())[:20]:
                    if item.is_file() and not _is_denylisted(item, self.brain_root):
                        tasks.append({"name": item.name, "size": item.stat().st_size})
            except OSError:
                pass

        return {
            "ok": True,
            "conversation_id": self.conversation_id,
            "workspace_roots": [str(r) for r in self.workspace_roots],
            "artifacts": artifacts,
            "recent_steps": recent_steps,
            "tasks": tasks,
        }


def build_session_snapshot(
    conversation_id: str,
    workspace_roots: Optional[List[str]] = None,
    min_step_index: int = 0,
    is_initial: bool = True,
    *,
    suppress_web_echo: bool = True,
    shared_digest_block: str = "",
    host_runtime_block: str = "",
    include_readonly_appendix: bool = False,
) -> Dict[str, Any]:
    """
    Tạo gói ngữ cảnh chuẩn hóa có giới hạn ngân sách ký tự:
    - Initial (`is_initial=True`): <= 14,000 ký tự
    - Delta (`is_initial=False`): <= 8,000 ký tự (<= 9,500 khi kèm `include_readonly_appendix=True`)
    Luôn bảo toàn nguyên vẹn `READONLY_TOOL_PROMPT_APPENDIX` khi đính kèm.
    Trả về `{"meta": ..., "context_text": ...}`.
    """
    orig = transcript_reader.BRAIN_DIR
    cur_brain = _get_brain_dir()
    if cur_brain != orig:
        transcript_reader.BRAIN_DIR = cur_brain
    try:
        conv_meta = transcript_reader.get_conversation_meta(conversation_id)
        if conv_meta is None:
            return {"meta": None, "context_text": ""}
        hints = transcript_reader.extract_session_path_hints(conversation_id)
        effective_min = -1 if (is_initial and min_step_index == 0) else min_step_index
        turns, latest_step = transcript_reader.read_conversation_turns(
            conversation_id,
            min_step_index=effective_min,
            max_turns=14 if is_initial else 8,
            max_chars=9000 if is_initial else 5500,
            suppress_web_echo=suppress_web_echo,
        )
    finally:
        if cur_brain != orig:
            transcript_reader.BRAIN_DIR = orig

    reader = SafeSessionReader(conversation_id, workspace_roots=workspace_roots)
    ov = reader.overview()

    meta: Dict[str, Any] = {
        "id": conv_meta["id"],
        "short_id": conv_meta["short_id"],
        "title": conv_meta["title"],
        "rel_path": conv_meta["rel_path"],
        "updated_label": conv_meta["updated_label"],
        "latest_step_index": latest_step,
        "synced_turns": len(turns),
        "active_document": hints.get("active_document") or "",
        "cursor_line": hints.get("cursor_line"),
        "workspace_roots": ov.get("workspace_roots") or [],
        "artifacts": ov.get("artifacts") or [],
        "recent_steps": ov.get("recent_steps") or [],
        "tasks": ov.get("tasks") or [],
    }

    want_appendix = bool(is_initial or include_readonly_appendix)
    budget = 14000 if is_initial else (9500 if include_readonly_appendix else 8000)
    digest_clean = (shared_digest_block or "").strip()
    runtime_clean = (host_runtime_block or "").strip()
    sections: List[str] = []

    def _fmt_ws_roots() -> str:
        if not reader.workspace_roots:
            return "(chưa gắn workspace)"
        parts: List[str] = []
        for r in reader.workspace_roots:
            git_tag = "git" if reader._is_valid_git_root(r) else "no-git"
            parts.append(f"{r.name} ({r}, {git_tag})")
        return ", ".join(parts)

    if is_initial:
        ws_str = _fmt_ws_roots()
        doc_str = meta["active_document"] or "(không có)"
        if meta["cursor_line"] is not None and meta["active_document"]:
            doc_str += f" (line {meta['cursor_line']})"
        sections.append(
            f"[NGỮ CẢNH PHIÊN ANTIGRAVITY #{meta['short_id']} — \"{meta['title']}\"]\n"
            f"- Nguồn transcript: {meta['rel_path']}\n"
            f"- Workspace roots: {ws_str}\n"
            f"- Active Document: {doc_str}"
        )

        if runtime_clean:
            sections.append(runtime_clean)

        if digest_clean:
            sections.append(digest_clean)

        art_names = [a["name"] for a in meta["artifacts"][:15]]
        if art_names:
            sections.append("- Artifacts phiên: " + ", ".join(art_names))

        # Trích đoạn ngắn gọn các artifact kế hoạch/tác vụ trọng tâm (tối đa 2,000 ký tự)
        priority_artifacts = ("task.md", "implementation_plan.md", "walkthrough.md")
        art_excerpts: List[str] = []
        used_art_chars = 0
        existing_names = {a["name"] for a in meta["artifacts"]}
        for pa in priority_artifacts:
            if pa not in existing_names or used_art_chars >= 2000:
                continue
            res = reader.read_artifact(pa)
            if res.get("ok") and res.get("content"):
                remain = 2000 - used_art_chars
                snippet = res["content"][: min(remain, 800)]
                if len(res["content"]) > len(snippet):
                    snippet += "\n...[rút gọn]"
                art_excerpts.append(f"### {pa}\n{snippet}")
                used_art_chars += len(snippet)
        if art_excerpts:
            sections.append("\n".join(art_excerpts))

        if turns:
            delta_txt = transcript_reader.format_transcript_delta(
                turns, conv_meta=conv_meta, is_delta=False
            )
            sections.append("### Diễn biến gần đây\n" + delta_txt)
    else:
        header_lines = [f"[CẬP NHẬT MỚI TỪ PHIÊN #{meta['short_id']} — \"{meta['title']}\"]"]
        if include_readonly_appendix:
            ws_str = _fmt_ws_roots()
            header_lines.append(f"- Workspace roots: {ws_str}")
        if meta["active_document"]:
            cur = f" (line {meta['cursor_line']})" if meta["cursor_line"] is not None else ""
            header_lines.append(f"- Active Document: {meta['active_document']}{cur}")
        sections.append("\n".join(header_lines))

        if runtime_clean:
            sections.append(runtime_clean)

        if digest_clean:
            sections.append(digest_clean)

        if turns:
            sections.append(
                transcript_reader.format_transcript_delta(
                    turns, conv_meta=conv_meta, is_delta=True
                )
            )
        else:
            sections.append("(Không có lượt hội thoại mới trong transcript kể từ lần đồng bộ trước.)")

    body_text = transcript_reader.redact_secrets("\n\n".join(s for s in sections if s).strip())
    if want_appendix:
        appendix_txt = READONLY_TOOL_PROMPT_APPENDIX
        max_body = max(0, budget - len(appendix_txt) - 2)
        if len(body_text) > max_body:
            body_text = body_text[: max(0, max_body - 20)].rstrip() + "\n...[đã rút gọn]"
        context_text = f"{body_text}\n\n{appendix_txt}".strip() if body_text else appendix_txt
    else:
        if len(body_text) > budget:
            body_text = body_text[: budget - 20].rstrip() + "\n...[đã rút gọn]"
        context_text = body_text

    return {"meta": meta, "context_text": context_text}


def _strip_all_standalone_directives(text: str) -> str:
    if not text:
        return ""
    lines = text.splitlines()
    clean_lines: List[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in lines:
        stripped_left = line.lstrip()
        m_fence = _FENCE_OPEN_RE.match(stripped_left)
        if m_fence:
            seq = m_fence.group(1)
            rest = m_fence.group(2).strip()
            if not in_fence:
                in_fence = True
                fence_char = seq[0]
                fence_len = len(seq)
            elif seq[0] == fence_char and len(seq) >= fence_len and not rest:
                in_fence = False
                fence_char = ""
                fence_len = 0
            clean_lines.append(line)
            continue

        if not in_fence and _TOOL_LINE_RE.match(line.strip()):
            continue
        clean_lines.append(line)

    return "\n".join(clean_lines).strip()


_TRAILING_PARTIAL_TOOL_RE = re.compile(r"(?:^|\n)[ \t]*\[\[SESSION_TOOL:[^\n]*$")


def strip_streaming_readonly_directives(raw_text: str) -> str:
    """Làm sạch text đang stream: ẩn các dòng [[SESSION_TOOL: ...]] hoàn chỉnh và mảnh cuối chưa đóng."""
    if not raw_text:
        return ""
    cleaned = _strip_all_standalone_directives(raw_text)
    if not cleaned:
        return ""
    cleaned = _TRAILING_PARTIAL_TOOL_RE.sub("", cleaned).strip()
    return cleaned


def parse_readonly_requests(text: str) -> Tuple[List[Dict[str, Any]], str]:
    """
    Quét từng dòng ngoài fenced code blocks (``` hoặc ~~~) và chỉ trích xuất + gỡ bỏ
    các dòng độc lập có dạng `[[SESSION_TOOL: {...}]]` với JSON hợp lệ chứa khóa `"op"`.
    Trả về `(requests, clean_text)`.
    """
    if not text:
        return [], ""

    requests: List[Dict[str, Any]] = []
    clean_lines: List[str] = []
    in_fence = False
    fence_char = ""
    fence_len = 0

    for line in text.splitlines():
        stripped_left = line.lstrip()
        m_fence = _FENCE_OPEN_RE.match(stripped_left)
        if m_fence:
            seq = m_fence.group(1)
            rest = m_fence.group(2).strip()
            if not in_fence:
                in_fence = True
                fence_char = seq[0]
                fence_len = len(seq)
            elif seq[0] == fence_char and len(seq) >= fence_len and not rest:
                in_fence = False
                fence_char = ""
                fence_len = 0
            clean_lines.append(line)
            continue

        if not in_fence:
            m_tool = _TOOL_LINE_RE.match(line.strip())
            if m_tool:
                try:
                    payload = json.loads(m_tool.group(1))
                    if isinstance(payload, dict) and isinstance(payload.get("op"), str):
                        requests.append(payload)
                        continue
                except Exception:
                    pass

        clean_lines.append(line)

    return requests, "\n".join(clean_lines).strip()


def execute_readonly_requests(
    reader: SafeSessionReader,
    requests: List[Dict[str, Any]],
    max_per_round: int = 3,
) -> List[Dict[str, Any]]:
    """
    Thực thi tối đa `max_per_round` yêu cầu chỉ-đọc qua `SafeSessionReader`.
    Trả về danh sách `[{"op", "kind", "target", "ok", "summary", "result"}, ...]`.
    """
    cap = max(1, int(max_per_round))
    executed: List[Dict[str, Any]] = []

    for req in (requests or [])[:cap]:
        if not isinstance(req, dict):
            continue
        op = str(req.get("op") or "").strip()
        root = str(req.get("root") or "")
        target_label = ""
        summary = ""
        res: Dict[str, Any]

        if op == "read_file":
            path = str(req.get("path") or "")
            target_label = path or "."
            try:
                start_line = int(req.get("start_line") or 1)
            except (TypeError, ValueError):
                start_line = 1
            try:
                max_lines = int(req.get("max_lines") or 200)
            except (TypeError, ValueError):
                max_lines = 200
            res = reader.read_file(path, start_line=start_line, max_lines=max_lines, root=root)
            if res.get("ok"):
                summary = f"Read {res.get('path')} (L{res.get('start_line')}-{res.get('end_line')})"
            else:
                summary = f"Read {target_label} failed: {res.get('error')}"

        elif op == "list_dir":
            path = str(req.get("path") or ".")
            target_label = path
            res = reader.list_dir(path=path, root=root)
            if res.get("ok"):
                summary = f"Listed {res.get('path')} ({len(res.get('entries') or [])} items)"
            else:
                summary = f"List {target_label} failed: {res.get('error')}"

        elif op == "search_text":
            query = str(req.get("query") or "")
            path = str(req.get("path") or ".")
            target_label = query
            res = reader.search_text(query=query, path=path, root=root)
            if res.get("ok"):
                summary = f"Searched '{query}' ({res.get('count', 0)} matches)"
            else:
                summary = f"Search '{query}' failed: {res.get('error')}"

        elif op == "read_artifact":
            name = str(req.get("name") or req.get("path") or "")
            target_label = name
            res = reader.read_artifact(name)
            if res.get("ok"):
                summary = f"Read artifact {res.get('name')}"
            else:
                summary = f"Read artifact {name} failed: {res.get('error')}"

        elif op == "read_step":
            raw_idx = req.get("step_index")
            target_label = f"step {raw_idx}"
            try:
                step_idx = int(raw_idx)
                res = reader.read_step(step_idx)
            except (TypeError, ValueError):
                res = {"ok": False, "error": f"Invalid step_index: {raw_idx}"}
            if res.get("ok"):
                summary = f"Read step {res.get('step_index')}"
            else:
                summary = f"Read {target_label} failed: {res.get('error')}"

        elif op == "read_task":
            name = str(req.get("name") or req.get("task_name") or "")
            target_label = name
            res = reader.read_task(name)
            if res.get("ok"):
                summary = f"Read task {res.get('name')}"
            else:
                summary = f"Read task {name} failed: {res.get('error')}"

        elif op == "git_status":
            target_label = root or "git"
            res = reader.git_status(root=root)
            if res.get("ok"):
                summary = f"Git status ({', '.join(res.get('roots') or [])})"
            else:
                summary = f"Git status failed: {res.get('error')}"

        elif op == "git_diff":
            path = str(req.get("path") or "")
            target_label = path or root or "git"
            res = reader.git_diff(path=path, root=root)
            if res.get("ok"):
                summary = f"Git diff {res.get('path') or res.get('root')}"
            else:
                summary = f"Git diff failed: {res.get('error')}"

        else:
            target_label = op
            res = {"ok": False, "error": f"Unsupported read-only op: {op}"}
            summary = res["error"]

        executed.append(
            {
                "op": op,
                "kind": op,
                "target": target_label,
                "ok": bool(res.get("ok")),
                "summary": transcript_reader.redact_secrets(summary),
                "result": res,
            }
        )

    return executed


async def run_with_readonly_tools(
    send_fn: Callable[[str], Awaitable[Any]],
    reader: SafeSessionReader,
    initial_prompt: str,
    max_rounds: int = 6,
    max_per_round: int = 4,
    check_cancelled: Optional[Callable[[], bool]] = None,
    on_round_tools: Optional[Callable[[List[Dict[str, Any]]], None]] = None,
) -> Dict[str, Any]:
    """
    Vòng lặp gọi model kèm công cụ chỉ-đọc giới hạn tối đa `max_rounds` vòng và `max_per_round` lệnh/vòng.
    Hỗ trợ hủy giữa chừng qua `check_cancelled`, callback tiến độ `on_round_tools`, và gom `thoughts` qua nhiều vòng.
    Trả về dict kết quả của `send_fn` đã gộp `"text"` sạch và `"inspected_items"`.
    """
    current_prompt = initial_prompt
    inspected_items: List[Dict[str, Any]] = []
    collected_thoughts: List[str] = []
    last_res: Dict[str, Any] = {}
    rounds_limit = max(0, int(max_rounds))

    for round_idx in range(rounds_limit + 1):
        if check_cancelled and check_cancelled():
            return {"text": "", "aborted_by_reset": True, "inspected_items": inspected_items}

        raw_res = await send_fn(current_prompt)

        if check_cancelled and check_cancelled():
            return {"text": "", "aborted_by_reset": True, "inspected_items": inspected_items}

        if isinstance(raw_res, dict):
            last_res = dict(raw_res)
            raw_text = str(raw_res.get("text") or "")
            raw_thoughts = raw_res.get("thoughts")
            if isinstance(raw_thoughts, str) and raw_thoughts.strip():
                th_clean = raw_thoughts.strip()
                if not collected_thoughts or collected_thoughts[-1] != th_clean:
                    collected_thoughts.append(th_clean)
        else:
            last_res = {"text": str(raw_res or "")}
            raw_text = last_res["text"]

        requests, clean_text = parse_readonly_requests(raw_text)
        if not requests or round_idx >= rounds_limit:
            final_text = _strip_all_standalone_directives(clean_text)
            last_res["text"] = final_text
            last_res["inspected_items"] = inspected_items
            if collected_thoughts:
                last_res["thoughts"] = "\n\n".join(collected_thoughts)
            return last_res

        results = execute_readonly_requests(
            reader, requests, max_per_round=max_per_round
        )
        result_blocks: List[str] = []
        for item in results:
            inspected_items.append(
                {
                    "kind": item["kind"],
                    "target": item["target"],
                    "ok": item["ok"],
                    "summary": item["summary"],
                }
            )
            payload_json = transcript_reader.redact_secrets(
                json.dumps(item["result"], ensure_ascii=False)
            )
            if len(payload_json) > 12000:
                payload_json = payload_json[:12000] + "...[truncated]"
            result_blocks.append(
                f"### {item['op']} ({item['target']})\n{payload_json}"
            )

        if on_round_tools is not None:
            try:
                on_round_tools(list(inspected_items))
            except Exception:
                pass

        is_final_next = (round_idx + 1) >= rounds_limit
        closing_note = (
            "Đây là lượt cuối cùng; hãy trả lời đầy đủ dựa trên dữ liệu đã đọc và KHÔNG phát thêm bất kỳ dòng [[SESSION_TOOL: ...]] nào."
            if is_final_next
            else "Hãy tiếp tục trả lời người dùng (chỉ phát thêm [[SESSION_TOOL: ...]] nếu thực sự còn thiếu dữ liệu)."
        )
        current_prompt = (
            "[KẾT QUẢ ĐỌC CHỈ-ĐỌC TỪ HỆ THỐNG]\n\n"
            + "\n\n".join(result_blocks)
            + f"\n\n{closing_note}"
        )

    last_res["text"] = _strip_all_standalone_directives(str(last_res.get("text") or ""))
    last_res["inspected_items"] = inspected_items
    if collected_thoughts:
        last_res["thoughts"] = "\n\n".join(collected_thoughts)
    return last_res
