"""
Quản lý checkpoint/resume bền vững cho các luồng stream dài (đặc biệt trên `gemini-neon`):
- Lưu `partial_output`, `cursor_offset`, `input_hash`, `preflight_flags` và `completed_chunks`
  bằng ghi nguyên tử (`NamedTemporaryFile` + `os.replace`).
- Tự động che giấu bí mật (`redact_secrets`) trước khi ghi đĩa.
- Cách ly chặt chẽ theo `conv_key` (không cho resume chéo phiên).
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import uuid
from typing import Any, Dict, List, Optional, Set

from gemini2anti.transcript_reader import redact_secrets

NEON_CONTEXT_SAFE_PCT: float = 45.0
MAX_STORED_CHECKPOINTS: int = 60
_STREAM_CHECKPOINTS_FILE = (
    Path(__file__).resolve().parent.parent / "panel_stream_checkpoints.json"
)
_STORE_LOCK = threading.RLock()


def compute_input_hash(
    conv_key: str,
    model: str,
    message: str,
    output_contract: str = "",
) -> str:
    """Tính mã băm ổn định SHA-256 (16 hex) để chống chạy lặp cùng một yêu cầu/chặng."""
    payload = json.dumps(
        {
            "conv_key": str(conv_key or "").strip(),
            "model": str(model or "auto").strip().lower(),
            "message": str(message or "").strip(),
            "output_contract": str(output_contract or "").strip().lower(),
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def evaluate_neon_stream_preflight(
    *,
    selected_model: str,
    host_mode: Optional[Dict[str, Any]] = None,
    context_health: Optional[Dict[str, Any]] = None,
    degraded_models: Optional[List[str]] = None,
    circuit_breakers: Optional[Dict[str, Any]] = None,
    prompt_text: str = "",
) -> Dict[str, Any]:
    """
    Đánh giá nhanh rủi ro nghẽn/timeout stream riêng cho `gemini-neon`
    kết hợp ngưỡng ngữ cảnh an toàn (`NEON_CONTEXT_SAFE_PCT = 45%`), trạng thái
    degraded/circuit-breaker và độ dài prompt.
    """
    sel_low = str(selected_model or "auto").strip().lower()
    hm = host_mode if isinstance(host_mode, dict) else {}
    hm_fam = str(hm.get("family") or "").strip().lower()
    hm_panel = str(hm.get("panel_model") or "").strip().lower()
    is_neon = (
        sel_low in ("neon", "gemini-neon")
        or hm_fam == "neon"
        or hm_panel == "gemini-neon"
    )

    ch = context_health if isinstance(context_health, dict) else {}
    try:
        context_usage_pct = float(ch.get("usage_pct") or 0.0)
    except (TypeError, ValueError):
        context_usage_pct = 0.0
    context_high = bool(context_usage_pct >= NEON_CONTEXT_SAFE_PCT)

    deg_set: Set[str] = set()
    if isinstance(degraded_models, (list, tuple, set)):
        for m in degraded_models:
            ml = str(m or "").strip().lower()
            if ml:
                deg_set.add("gemini-neon" if ml == "neon" else ml)

    cb_state = "closed"
    if isinstance(circuit_breakers, dict):
        cb_entry = circuit_breakers.get("gemini-neon") or circuit_breakers.get("neon")
        if isinstance(cb_entry, dict):
            cb_state = str(cb_entry.get("state") or "closed").strip().lower()

    upstream_degraded = bool(
        "gemini-neon" in deg_set or cb_state in ("open", "half_open")
    )
    long_payload = bool(len(str(prompt_text or "")) >= 2000)

    preflight_flags: List[str] = []
    if is_neon:
        preflight_flags.append("neon_selected")
    if context_high:
        preflight_flags.append("context_above_45pct")
    if upstream_degraded:
        preflight_flags.append("neon_upstream_degraded")
    if long_payload:
        preflight_flags.append("long_payload")

    should_guard = bool(is_neon and (context_high or upstream_degraded or long_payload))
    recommended_fallback = (
        "auto" if (is_neon and (upstream_degraded or context_high)) else ""
    )

    return {
        "is_neon": is_neon,
        "context_usage_pct": context_usage_pct,
        "context_high": context_high,
        "upstream_degraded": upstream_degraded,
        "long_payload": long_payload,
        "should_guard": should_guard,
        "recommended_fallback": recommended_fallback,
        "preflight_flags": preflight_flags,
    }


def stitch_resumed_output(prior_partial: str, continuation: str) -> str:
    """Ghép phần đã cứu (`prior_partial`) với phần nối tiếp (`continuation`), loại bỏ đoạn trùng ở mối nối."""
    prior = str(prior_partial or "")
    cont = str(continuation or "")
    if not prior:
        return cont
    if not cont:
        return prior

    max_overlap = min(240, len(prior), len(cont))
    cont_lstrip = cont.lstrip()
    for candidate_cont in (cont, cont_lstrip):
        if not candidate_cont:
            continue
        cap = min(max_overlap, len(candidate_cont))
        for k in range(cap, 11, -1):
            if prior.endswith(candidate_cont[:k]):
                return prior + candidate_cont[k:]

    return prior + cont


def build_resume_prompt(
    original_message: str,
    partial_output: str,
    cursor_offset: int,
    checkpoint_id: str,
    completed_chunks: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Tạo prompt nối tiếp ngắn gọn từ checkpoint, yêu cầu tiếp tục đúng điểm dừng và không lặp lại."""
    tail_anchor = str(partial_output or "")[-600:]
    lines: List[str] = [
        f"[KHÔI PHỤC TỪ CHECKPOINT `{checkpoint_id}` · cursor_offset={int(cursor_offset or 0)}]",
        "Phản hồi trước bị ngắt giữa chừng khi đang stream. Hãy TIẾP TỤC trực tiếp từ đúng điểm dừng, "
        "TUYỆT ĐỐI KHÔNG lặp lại nội dung hoặc chặng đã hoàn thành.",
    ]
    if completed_chunks:
        chunk_labels: List[str] = []
        for ch in completed_chunks[:12]:
            if not isinstance(ch, dict):
                continue
            idx = ch.get("chunk_index", "?")
            lbl = str(ch.get("label") or "").strip()
            ch_hash = str(ch.get("chunk_hash") or "")[:8]
            desc = f"#{idx}"
            if lbl:
                desc += f" {lbl}"
            if ch_hash:
                desc += f" ({ch_hash})"
            chunk_labels.append(desc)
        if chunk_labels:
            lines.append("Các chặng đã hoàn tất (BỎ QUA): " + ", ".join(chunk_labels))

    if tail_anchor:
        lines.append(
            "Đoạn cuối đã nhận được (chỉ dùng để canh vị trí nối tiếp):\n"
            f"```text\n{tail_anchor}\n```"
        )
    else:
        lines.append("(Chưa nhận được nội dung đầu ra trước khi ngắt kết nối — hãy thực hiện yêu cầu gốc đầy đủ.)")

    orig = str(original_message or "").strip()
    if orig:
        lines.append(f"Yêu cầu gốc:\n{orig}")

    return "\n\n".join(lines)


class StreamCheckpointStore:
    """Kho lưu checkpoint stream cục bộ dạng JSON nguyên tử, an toàn luồng và cô lập theo `conv_key`."""

    def __init__(self, path: Optional[Path] = None) -> None:
        self._explicit_path = Path(path) if path is not None else None

    @property
    def path(self) -> Path:
        return self._explicit_path if self._explicit_path is not None else _STREAM_CHECKPOINTS_FILE

    def _read_all(self) -> Dict[str, Dict[str, Any]]:
        target = self.path
        if not target.is_file():
            return {}
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        except Exception:
            pass
        return {}

    def _write_all(self, data: Dict[str, Dict[str, Any]]) -> None:
        target = self.path
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Optional[str] = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(target.parent),
                prefix=f".{target.stem}_",
                suffix=".tmp",
                delete=False,
            ) as tf:
                tmp_path = tf.name
                json.dump(data, tf, ensure_ascii=False, indent=2)
                tf.flush()
                os.fsync(tf.fileno())
            os.replace(tmp_path, str(target))
            tmp_path = None
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    def _prune(self, data: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        if len(data) <= MAX_STORED_CHECKPOINTS:
            return data
        ordered = sorted(
            data.items(),
            key=lambda kv: float(kv[1].get("updated_at") or kv[1].get("created_at") or 0.0),
            reverse=True,
        )
        return dict(ordered[:MAX_STORED_CHECKPOINTS])

    def save_chunk_progress(
        self,
        checkpoint_id: str,
        conv_key: str,
        input_hash: str,
        model: str,
        chunk_index: int,
        label: str,
        output_text: str,
        preflight_flags: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Lưu tiến độ từng chặng một cách idempotent theo `(chunk_index, chunk_hash)`."""
        cp_id = str(checkpoint_id or "").strip() or f"cp_{uuid.uuid4().hex[:12]}"
        safe_out = redact_secrets(str(output_text or ""))
        chunk_hash = hashlib.sha256(safe_out.encode("utf-8")).hexdigest()[:16]
        now_ts = time.time()

        with _STORE_LOCK:
            data = self._read_all()
            existing = data.get(cp_id)
            if existing is None:
                existing = {
                    "checkpoint_id": cp_id,
                    "conv_key": str(conv_key or ""),
                    "input_hash": str(input_hash or ""),
                    "model": str(model or "auto"),
                    "original_message": "",
                    "output_contract": "",
                    "partial_output": "",
                    "cursor_offset": 0,
                    "status": "in_progress",
                    "error": "",
                    "recommended_fallback": "auto",
                    "preflight_flags": list(preflight_flags or []),
                    "completed_chunks": [],
                    "created_at": now_ts,
                    "updated_at": now_ts,
                }
            elif existing.get("conv_key") != str(conv_key or ""):
                raise ValueError(f"Checkpoint {cp_id} does not belong to conv_key {conv_key!r}")

            chunks: List[Dict[str, Any]] = [
                dict(c) for c in (existing.get("completed_chunks") or []) if isinstance(c, dict)
            ]
            already = any(
                c.get("chunk_index") == chunk_index and c.get("chunk_hash") == chunk_hash
                for c in chunks
            )
            if not already:
                chunks.append(
                    {
                        "chunk_index": int(chunk_index),
                        "label": str(label or ""),
                        "chunk_hash": chunk_hash,
                        "length": len(safe_out),
                        "saved_at": now_ts,
                    }
                )
                prior = str(existing.get("partial_output") or "")
                existing["partial_output"] = stitch_resumed_output(prior, safe_out)
                existing["cursor_offset"] = len(existing["partial_output"])

            existing["completed_chunks"] = chunks
            if preflight_flags is not None:
                existing["preflight_flags"] = list(preflight_flags)
            existing["updated_at"] = now_ts
            data[cp_id] = existing
            self._write_all(self._prune(data))
            return dict(existing)

    def save_interrupted(
        self,
        *,
        conv_key: str,
        input_hash: str,
        model: str,
        original_message: str,
        partial_output: str,
        error: str,
        output_contract: str = "",
        preflight_flags: Optional[List[str]] = None,
        completed_chunks: Optional[List[Dict[str, Any]]] = None,
        checkpoint_id: str = "",
    ) -> Dict[str, Any]:
        """Lưu trạng thái stream bị ngắt để cho phép nối tiếp (`resume`) hoặc hạ model sang `auto`."""
        cp_id = str(checkpoint_id or "").strip() or f"cp_{uuid.uuid4().hex[:12]}"
        safe_partial = redact_secrets(str(partial_output or ""))
        safe_error = redact_secrets(str(error or ""))
        safe_orig = redact_secrets(str(original_message or ""))
        now_ts = time.time()

        with _STORE_LOCK:
            data = self._read_all()
            prev = data.get(cp_id)
            created_at = float(prev.get("created_at") or now_ts) if isinstance(prev, dict) else now_ts
            entry: Dict[str, Any] = {
                "checkpoint_id": cp_id,
                "conv_key": str(conv_key or ""),
                "input_hash": str(input_hash or ""),
                "model": str(model or "auto"),
                "original_message": safe_orig,
                "output_contract": str(output_contract or ""),
                "partial_output": safe_partial,
                "cursor_offset": len(safe_partial),
                "status": "interrupted",
                "error": safe_error,
                "recommended_fallback": "auto",
                "preflight_flags": list(preflight_flags or []),
                "completed_chunks": list(completed_chunks or []),
                "created_at": created_at,
                "updated_at": now_ts,
            }
            data[cp_id] = entry
            self._write_all(self._prune(data))
            return dict(entry)

    def get_checkpoint(self, checkpoint_id: str, conv_key: str = "") -> Optional[Dict[str, Any]]:
        """Lấy checkpoint theo ID; nếu truyền `conv_key`, từ chối mọi checkpoint thuộc phiên khác."""
        cp_id = str(checkpoint_id or "").strip()
        if not cp_id:
            return None
        with _STORE_LOCK:
            data = self._read_all()
            entry = data.get(cp_id)
            if not isinstance(entry, dict):
                return None
            if conv_key and str(entry.get("conv_key") or "") != str(conv_key):
                return None
            return dict(entry)

    def list_checkpoints(self, conv_key: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Liệt kê checkpoint của riêng `conv_key` (mới nhất trước)."""
        target_key = str(conv_key or "")
        cap = max(1, int(limit or 10))
        with _STORE_LOCK:
            data = self._read_all()
            items = [
                dict(v)
                for v in data.values()
                if isinstance(v, dict) and str(v.get("conv_key") or "") == target_key
            ]
        items.sort(
            key=lambda x: float(x.get("updated_at") or x.get("created_at") or 0.0),
            reverse=True,
        )
        return items[:cap]

    def mark_resumed(
        self,
        checkpoint_id: str,
        final_text: str,
        fallback_model: str = "",
        conv_key: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Đánh dấu checkpoint đã được nối tiếp hoàn tất."""
        cp_id = str(checkpoint_id or "").strip()
        if not cp_id:
            return None
        now_ts = time.time()
        with _STORE_LOCK:
            data = self._read_all()
            entry = data.get(cp_id)
            if not isinstance(entry, dict):
                return None
            if conv_key and str(entry.get("conv_key") or "") != str(conv_key):
                return None
            entry["status"] = "completed"
            entry["fallback_model"] = str(fallback_model or "")
            entry["final_length"] = len(str(final_text or ""))
            entry["resumed_at"] = now_ts
            entry["updated_at"] = now_ts
            data[cp_id] = entry
            self._write_all(data)
            return dict(entry)


checkpoint_store = StreamCheckpointStore()
