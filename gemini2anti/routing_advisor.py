"""
Bộ đánh giá rủi ro định tuyến trước khi suy luận (Pre-Reasoning Routing Advisor).

Module thuần Python (không I/O, không mạng, không đọc clock hệ thống trực tiếp):
dùng chung cho `mcp_server.py` (`app_preflight_check`, status payload) và
`delegation_policy.py` (`risk_context` cho Pill directive).
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Set, Tuple

VALID_ADVISOR_ACTIONS: Tuple[str, ...] = (
    "direct_chat",
    "send_agent",
    "forward_agent",
    "mcp_ask",
    "mcp_chat",
)

_AUTO_MODEL_ALIASES: Set[str] = {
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
}

_MODEL_SHORT_LABELS: Dict[str, str] = {
    "auto": "Tự động",
    "gemini-helium": "Helium",
    "gemini-neon": "Neon",
    "gemini-carbon": "Carbon",
}

_HEAVY_PROMPT_INDICATOR_RE = re.compile(
    r"(?:"
    r"\b(?:audit|entire\s+repo|all\s+files|codebase|multi[- ]?file|full\s+review|scan\s+all)\b"
    r"|toàn\s+bộ\s+repo|toàn\s+bộ\s+mã\s+nguồn|tất\s+cả\s+file|nhiều\s+file"
    r"|kiểm\s+tra\s+toàn|rà\s+soát\s+toàn|kiến\s+trúc\s+toàn"
    r")",
    re.IGNORECASE,
)

_REASONING_PROMPT_INDICATOR_RE = re.compile(
    r"(?:"
    r"\b(?:architect|architecture|refactor|debug|root\s+cause|design|review|audit|plan|analy[sz]e|investigate)\b"
    r"|kiến\s+trúc|phân\s+tích|tìm\s+nguyên\s+nhân|thiết\s+kế|gỡ\s+lỗi|kế\s+hoạch|suy\s+luận|phản\s+biện"
    r")",
    re.IGNORECASE,
)

_HEAVY_ALWAYS_FAMILIES: Set[str] = {"neon", "opus", "carbon", "orchestrator"}
_HEAVY_HIGH_EFFORT_FAMILIES: Set[str] = {"pro", "argon", "sonnet", "gpt", "claude"}
_HEAVY_EFFORTS: Set[str] = {"high", "xhigh", "extra"}
_EFFORT_SUFFIX_RE = re.compile(r"[-_ (]+(extra[-_ ]+high|xhigh|extra|high|medium|low)\)?$", re.IGNORECASE)
_EFFORT_LABELS_VI: Dict[str, str] = {
    "low": "Thấp",
    "medium": "Trung bình",
    "high": "Cao",
    "xhigh": "Rất cao",
}
_EFFORT_DISPLAY_EN: Dict[str, str] = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "Extra High",
}
_EFFORT_ORDER_LIST: Tuple[str, ...] = ("low", "medium", "high", "xhigh")
_MODEL_EFFORT_PROFILES_ADV: Dict[str, Tuple[str, ...]] = {
    "neon": ("low", "medium", "high", "xhigh"),
    "carbon": ("low", "medium", "high"),
    "helium": ("low", "medium", "high", "xhigh"),
    "hydrogen": ("low", "medium", "high", "xhigh"),
    "orchestrator": (),
    "opus": ("low", "medium", "high"),
    "sonnet": ("low", "medium", "high"),
    "claude": ("low", "medium", "high"),
    "pro": ("low", "medium", "high", "xhigh"),
    "argon": ("low", "medium", "high", "xhigh"),
    "gpt": ("low", "medium", "high"),
    "flash": ("low", "medium", "high"),
}

_NON_CODE_FENCE_LANGS: Set[str] = {"mermaid", "text", "txt", "markdown", "md"}
_FENCED_BLOCK_RE = re.compile(r"```([A-Za-z0-9_+-]*)[ \t]*\r?\n([\s\S]*?)```")
_DIFF_HEADERS_RE = re.compile(r"^---\s+\S+[\s\S]*?^\+\+\+\s+\S+", re.MULTILINE)
_DIFF_HUNK_RE = re.compile(r"^@@\s+-\d+", re.MULTILINE)
_URL_RE = re.compile(r"https?://\S+")
_TARGET_FILE_RE = re.compile(
    r"(?<![A-Za-z0-9_/@])([A-Za-z0-9_.\-/\\]+\."
    r"(?:py|js|mjs|cjs|ts|tsx|jsx|html|css|json|md|yml|yaml|toml|sh|bat|ps1|sql|go|rs|java|kt|dart|c|cpp|h))\b"
)
_VERIFY_CMD_RE = re.compile(
    r"(?:\bunittest\b|\bpytest\b|\bnpm\s+run\b|\bnode\s+\S+|\bgit\s+diff\b|\bgit\s+status\b|"
    r"\bcargo\s+test\b|\bgo\s+test\b|\bVerification\b|Kiểm\s+chứng)",
    re.IGNORECASE,
)


def analyze_reply_patch_readiness(reply_text: str) -> Dict[str, Any]:
    """
    Đánh giá nhanh (pure regex, 0 I/O) xem phản hồi của Gemini Web đã đủ
    dạng patch/diff áp trực tiếp chưa hay mới là dàn ý kiến trúc.
    """
    text = str(reply_text or "")
    stripped = text.strip()

    has_diff_fence = False
    code_block_count = 0
    for m in _FENCED_BLOCK_RE.finditer(text):
        lang = (m.group(1) or "").strip().lower()
        body = (m.group(2) or "").strip()
        if lang == "diff":
            has_diff_fence = True
            code_block_count += 1
        elif lang in _NON_CODE_FENCE_LANGS:
            continue
        elif lang:
            code_block_count += 1
        else:
            non_empty_lines = [ln for ln in body.splitlines() if ln.strip()]
            if len(non_empty_lines) >= 2:
                code_block_count += 1

    has_unified_diff = bool(
        has_diff_fence
        or _DIFF_HEADERS_RE.search(text)
        or _DIFF_HUNK_RE.search(text)
    )
    has_code_blocks = code_block_count > 0

    no_urls = _URL_RE.sub(" ", text)
    target_files: List[str] = []
    seen_files: Set[str] = set()
    for fm in _TARGET_FILE_RE.finditer(no_urls):
        fp = fm.group(1).strip()
        key = fp.lower()
        if key not in seen_files:
            seen_files.add(key)
            target_files.append(fp)
            if len(target_files) >= 12:
                break

    has_target_files = len(target_files) > 0
    has_verify_commands = bool(_VERIFY_CMD_RE.search(text))

    if has_unified_diff or (has_code_blocks and has_target_files):
        readiness = "patch_ready"
    elif has_code_blocks:
        readiness = "partial"
    elif len(stripped) >= 120:
        readiness = "outline_only"
    else:
        readiness = "short"

    return {
        "has_unified_diff": has_unified_diff,
        "code_block_count": code_block_count,
        "has_code_blocks": has_code_blocks,
        "target_files": target_files,
        "has_target_files": has_target_files,
        "has_verify_commands": has_verify_commands,
        "readiness": readiness,
    }


def _normalize_host_effort(raw_effort: Any) -> str:
    low = re.sub(r"[-_\s]+", " ", str(raw_effort or "").strip().lower())
    if low in ("xhigh", "extra", "extra high"):
        return "xhigh"
    if low in ("high", "medium", "low"):
        return low
    return ""


def _resolve_host_family_and_effort(hm: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    if not isinstance(hm, dict):
        return "", ""
    family = str(hm.get("family") or "").strip().lower()
    effort = _normalize_host_effort(hm.get("effort"))
    raw = str(hm.get("raw_model") or hm.get("panel_model") or "").strip().lower()
    if not family and raw:
        for cand in (
            "orchestrator",
            "neon",
            "carbon",
            "helium",
            "hydrogen",
            "argon",
            "flash",
            "pro",
            "sonnet",
            "opus",
            "claude",
            "gpt",
        ):
            if cand in raw:
                family = cand
                break
    if not effort and raw:
        em = _EFFORT_SUFFIX_RE.search(raw)
        if em:
            effort = _normalize_host_effort(em.group(1))
    return family, effort


def _is_heavy_host_mode(hm: Optional[Dict[str, Any]]) -> bool:
    if not isinstance(hm, dict):
        return False
    if "is_heavy_host" in hm:
        return bool(hm.get("is_heavy_host"))
    family, effort = _resolve_host_family_and_effort(hm)
    if family in _HEAVY_ALWAYS_FAMILIES:
        return True
    if family in _HEAVY_HIGH_EFFORT_FAMILIES and effort in _HEAVY_EFFORTS:
        return True
    return False


def _get_host_effort_info(hm: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(hm, dict):
        return {
            "family": "",
            "effort": "",
            "effort_label": "",
            "supported_efforts": [],
            "supported_efforts_display": "",
            "lower_effort_options": [],
            "recommended_lower_effort": "",
            "is_high_effort_host": False,
        }
    family, effort = _resolve_host_family_and_effort(hm)
    if isinstance(hm.get("supported_efforts"), list):
        supported = [
            _normalize_host_effort(e)
            for e in hm.get("supported_efforts")
            if _normalize_host_effort(e)
        ]
    else:
        base = list(_MODEL_EFFORT_PROFILES_ADV.get(family, ("low", "medium", "high") if family else ()))
        if effort and family != "orchestrator" and effort not in base:
            base.append(effort)
        rank = {k: i for i, k in enumerate(_EFFORT_ORDER_LIST)}
        supported = sorted(set(base), key=lambda k: rank.get(k, 99))

    lower_options: List[str] = []
    if effort and effort in supported:
        cur_idx = supported.index(effort)
        lower_options = list(reversed(supported[:cur_idx]))

    recommended_lower = str(hm.get("recommended_lower_effort") or "").strip().lower()
    if not recommended_lower and effort in ("high", "xhigh") and lower_options:
        recommended_lower = "medium" if "medium" in lower_options else lower_options[0]

    if "is_high_effort_host" in hm:
        is_high_effort = bool(hm.get("is_high_effort_host"))
    else:
        is_high_effort = bool(effort in _HEAVY_EFFORTS and bool(supported) and bool(lower_options))

    effort_label = str(hm.get("effort_label") or _EFFORT_LABELS_VI.get(effort, ""))
    supported_display = " / ".join(_EFFORT_DISPLAY_EN.get(e, e) for e in supported)
    return {
        "family": family,
        "effort": effort,
        "effort_label": effort_label,
        "supported_efforts": supported,
        "supported_efforts_display": supported_display,
        "lower_effort_options": lower_options,
        "recommended_lower_effort": recommended_lower,
        "is_high_effort_host": is_high_effort,
    }

_ERROR_REASON_LABELS: Dict[str, str] = {
    "upstream_refusal": "vừa trả về từ chối rập khuôn (upstream_refusal)",
    "ttft_timeout": "vừa bị timeout chờ phản hồi đầu (ttft_timeout)",
    "stream_dropped": "vừa bị đứt đường truyền stream (stream_dropped)",
    "timeout": "vừa bị timeout upstream",
}


def normalize_advisor_model(model_name: Any) -> str:
    low = str(model_name or "").strip().lower()
    if low in _AUTO_MODEL_ALIASES:
        return "auto"
    if low == "neon":
        return "gemini-neon"
    if low == "helium":
        return "gemini-helium"
    if low == "carbon":
        return "gemini-carbon"
    return low


def _model_display_name(norm_model: str) -> str:
    return _MODEL_SHORT_LABELS.get(norm_model, norm_model or "Tự động")


def _describe_cb_error(last_error: str, remaining_sec: float) -> str:
    err_key = (last_error or "").strip().lower()
    reason_desc = _ERROR_REASON_LABELS.get(err_key)
    if not reason_desc:
        reason_desc = f"vừa gặp lỗi ({last_error})" if last_error else "đang gặp sự cố upstream"
    if remaining_sec > 0:
        return f"{reason_desc}, còn ~{int(round(remaining_sec))}s hồi phục"
    return reason_desc


def _collect_attachment_stats(
    attachments: Optional[List[Dict[str, Any]]],
    prompt_text: str,
) -> Dict[str, Any]:
    atts = attachments if isinstance(attachments, list) else []
    att_count = len(atts)
    att_bytes = 0
    att_chars = 0
    for item in atts:
        if not isinstance(item, dict):
            continue
        raw_bytes = item.get("bytes")
        if raw_bytes is None:
            raw_bytes = item.get("size_bytes")
        if raw_bytes is None:
            raw_bytes = item.get("size")
        try:
            att_bytes += max(0, int(raw_bytes or 0))
        except (TypeError, ValueError):
            pass

        raw_chars = item.get("chars")
        if raw_chars is None:
            raw_chars = item.get("char_count")
        if raw_chars is not None:
            try:
                att_chars += max(0, int(raw_chars or 0))
            except (TypeError, ValueError):
                pass
        else:
            inline_txt = item.get("content")
            if inline_txt is None:
                inline_txt = item.get("text")
            if isinstance(inline_txt, str):
                att_chars += len(inline_txt)

    prompt_str = str(prompt_text or "")
    prompt_chars = len(prompt_str)
    total_chars = prompt_chars + att_chars
    has_heavy_indicator = bool(_HEAVY_PROMPT_INDICATOR_RE.search(prompt_str))
    has_reasoning_indicator = bool(_REASONING_PROMPT_INDICATOR_RE.search(prompt_str))
    return {
        "attachment_count": att_count,
        "attachment_bytes": att_bytes,
        "attachment_chars": att_chars,
        "prompt_chars": prompt_chars,
        "total_chars": total_chars,
        "heavy_indicator": has_heavy_indicator,
        "reasoning_indicator": has_reasoning_indicator,
    }


def evaluate_routing_risk(
    *,
    action: str = "direct_chat",
    selected_model: str = "auto",
    thinking_level: str = "high",
    prompt_text: str = "",
    attachments: Optional[List[Dict[str, Any]]] = None,
    host_mode: Optional[Dict[str, Any]] = None,
    context_health: Optional[Dict[str, Any]] = None,
    client_health: Optional[Dict[str, Any]] = None,
    degraded_models: Optional[List[str]] = None,
    circuit_breakers: Optional[Dict[str, Any]] = None,
    sync_transcript: bool = True,
    panel_turn_count: int = 0,
    prefs: Optional[Dict[str, Any]] = None,
    web_context_health: Optional[Dict[str, Any]] = None,
    session_telemetry: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Đánh giá toàn diện các tín hiệu rủi ro trước khi bước vào suy luận và đề xuất
    các lựa chọn chuyển đổi 1 chạm phù hợp.
    """
    prefs_dict = prefs if isinstance(prefs, dict) else {}

    norm_action = str(action or "direct_chat").strip().lower()
    if norm_action not in VALID_ADVISOR_ACTIONS:
        norm_action = "direct_chat"

    raw_model = str(selected_model or "").strip()
    if not raw_model and prefs_dict.get("selected_model"):
        raw_model = str(prefs_dict.get("selected_model") or "").strip()
    norm_model = normalize_advisor_model(raw_model or "auto")

    raw_thinking = str(thinking_level or "").strip().lower()
    if not raw_thinking and prefs_dict.get("thinking_level"):
        raw_thinking = str(prefs_dict.get("thinking_level") or "").strip().lower()
    norm_thinking = raw_thinking if raw_thinking in ("low", "medium", "high") else "high"

    pill_perm = str(prefs_dict.get("pill_permission") or "medium").strip().lower()
    if pill_perm not in ("low", "medium", "high"):
        pill_perm = "medium"

    ch_client = client_health if isinstance(client_health, dict) else {}
    raw_degraded = (
        degraded_models
        if degraded_models is not None
        else ch_client.get("degraded_models")
    )
    raw_cbs = (
        circuit_breakers
        if circuit_breakers is not None
        else ch_client.get("circuit_breakers")
    )

    cb_by_model: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw_cbs, dict):
        for k, v in raw_cbs.items():
            mk = normalize_advisor_model(k)
            if mk and isinstance(v, dict):
                cb_by_model[mk] = dict(v)

    degraded_set: Set[str] = set()
    if isinstance(raw_degraded, (list, tuple, set)):
        for m in raw_degraded:
            nm = normalize_advisor_model(m)
            if nm and nm != "auto":
                degraded_set.add(nm)
    for mk, entry in cb_by_model.items():
        if mk != "auto" and str(entry.get("state") or "").strip().lower() in ("open", "half_open"):
            degraded_set.add(mk)

    risks: List[Dict[str, Any]] = []
    summary_parts: List[str] = []

    # 1. model_degraded
    model_cb = cb_by_model.get(norm_model) or {}
    model_cb_state = str(model_cb.get("state") or "closed").strip().lower()
    is_locked_model = norm_model == "gemini-carbon"
    is_model_degraded = (
        is_locked_model
        or (norm_model != "auto" and norm_model in degraded_set)
        or (norm_model != "auto" and model_cb_state in ("open", "half_open"))
    )
    if is_model_degraded:
        m_label = _model_display_name(norm_model)
        last_err = str(model_cb.get("last_error") or "")
        try:
            rem_sec = max(0.0, float(model_cb.get("remaining_sec") or 0.0))
        except (TypeError, ValueError):
            rem_sec = 0.0
        if is_locked_model:
            title = "Model Carbon đang bị khóa"
            reason = (
                "gemini-carbon hiện bị khóa trên cầu nối Gemini Web; "
                "nên chuyển sang Tự động hoặc Helium."
            )
            summary_parts.append("Carbon bị khóa")
        else:
            title = f"Model {m_label} đang gặp sự cố upstream"
            detail = _describe_cb_error(last_err, rem_sec)
            reason = f"{norm_model} {detail}."
            summary_parts.append(f"{m_label} lỗi upstream")
        risks.append(
            {
                "code": "model_degraded",
                "severity": "high",
                "title": title,
                "reason": reason,
                "meta": {
                    "model": norm_model,
                    "cb_state": model_cb_state,
                    "last_error": last_err,
                    "remaining_sec": round(rem_sec, 1),
                    "locked": is_locked_model,
                },
            }
        )

    # 2. host_model_degraded & 3. host_panel_mismatch
    hm = host_mode if isinstance(host_mode, dict) else None
    host_panel_model = normalize_advisor_model(hm.get("panel_model")) if hm else "auto"
    host_mapped = bool(hm.get("mapped")) if hm else False
    host_raw_model = str(hm.get("raw_model") or "") if hm else ""
    host_label = str(hm.get("label") or _model_display_name(host_panel_model)) if hm else ""
    mirror_mode = bool(
        (hm and (hm.get("mirror_mode") or hm.get("mirrorMode")))
        or prefs_dict.get("mirror_mode")
        or prefs_dict.get("mirrorMode")
    )

    host_cb = cb_by_model.get(host_panel_model) or {}
    host_cb_state = str(host_cb.get("state") or "closed").strip().lower()
    is_host_degraded = bool(
        hm
        and (
            bool(hm.get("upstream_degraded"))
            or (
                host_panel_model != "auto"
                and (
                    host_panel_model in degraded_set
                    or host_cb_state in ("open", "half_open")
                )
            )
        )
    )
    host_degraded_sev = "high" if (norm_action == "send_agent" or mirror_mode) else "medium"
    if is_host_degraded and hm is not None:
        h_last_err = str(host_cb.get("last_error") or "")
        try:
            h_rem = max(0.0, float(host_cb.get("remaining_sec") or 0.0))
        except (TypeError, ValueError):
            h_rem = 0.0
        detail = _describe_cb_error(h_last_err, h_rem)
        risks.append(
            {
                "code": "host_model_degraded",
                "severity": host_degraded_sev,
                "title": f"Model Host ({host_label}) đang gặp sự cố upstream",
                "reason": (
                    f"Antigravity Host đang dùng {host_raw_model or host_label} "
                    f"(ánh xạ {host_panel_model}) nhưng {host_panel_model} {detail}."
                ),
                "meta": {
                    "host_raw_model": host_raw_model,
                    "host_label": host_label,
                    "panel_model": host_panel_model,
                    "last_error": h_last_err,
                    "remaining_sec": round(h_rem, 1),
                    "mirror_mode": mirror_mode,
                },
            }
        )
        summary_parts.append(f"Host {host_label} lỗi")

    if hm is not None and host_mapped and norm_model != "auto" and host_panel_model != norm_model:
        paired_degraded = is_model_degraded or is_host_degraded
        explicit_mismatch_warn = bool(prefs_dict.get("warn_host_panel_mismatch"))
        mismatch_sev = "medium" if (paired_degraded or explicit_mismatch_warn) else "info"
        risks.append(
            {
                "code": "host_panel_mismatch",
                "severity": mismatch_sev,
                "title": "Model Panel khác với model Host Antigravity",
                "reason": (
                    f"Panel đang chọn {_model_display_name(norm_model)} ({norm_model}), "
                    f"trong khi Host Antigravity đang chạy {host_label} ({host_panel_model})."
                ),
                "meta": {
                    "selected_model": norm_model,
                    "host_panel_model": host_panel_model,
                    "host_label": host_label,
                },
            }
        )
        if mismatch_sev == "medium":
            summary_parts.append("Lệch model Host/Panel")

    # 4. context_near_limit
    ch_ctx = context_health if isinstance(context_health, dict) else None
    has_valid_ctx = bool(sync_transcript and ch_ctx is not None)
    ctx_level = "ok"
    ctx_cp_token = "none"
    has_context_risk = False
    ctx_usage_pct = 0.0
    if has_valid_ctx and ch_ctx is not None:
        raw_level = str(ch_ctx.get("level") or "ok").strip().lower()
        ctx_level = raw_level if raw_level in ("ok", "warn", "critical") else "ok"
        cp_val = ch_ctx.get("checkpoint_count")
        if cp_val is not None:
            try:
                ctx_cp_token = f"cp{int(cp_val)}"
                cp_int = int(cp_val)
            except (TypeError, ValueError):
                cp_int = 0
                ctx_cp_token = "none"
        else:
            cp_int = 0
        try:
            ctx_usage_pct = float(ch_ctx.get("usage_pct") or 0.0)
        except (TypeError, ValueError):
            ctx_usage_pct = 0.0
        try:
            est_tokens = int(ch_ctx.get("estimated_tokens") or 0)
        except (TypeError, ValueError):
            est_tokens = 0
        try:
            ceil_tokens = int(ch_ctx.get("ceiling_tokens") or 0)
        except (TypeError, ValueError):
            ceil_tokens = 0
        try:
            active_steps = int(ch_ctx.get("active_steps") or 0)
        except (TypeError, ValueError):
            active_steps = 0
        try:
            thr_pct = int(ch_ctx.get("threshold_pct") or prefs_dict.get("compact_threshold_pct") or 75)
        except (TypeError, ValueError):
            thr_pct = 75
        near_limit = bool(ch_ctx.get("near_limit"))

        ctx_high = ctx_level == "critical" or near_limit
        ctx_med = (active_steps >= 80) or (ctx_usage_pct >= max(60, thr_pct - 10))
        if ctx_high or ctx_med:
            has_context_risk = True
            ctx_sev = "high" if ctx_high else "medium"
            if ctx_level == "ok":
                ctx_level = "warn"
            pct_str = f"{round(ctx_usage_pct, 1):g}"
            risks.append(
                {
                    "code": "context_near_limit",
                    "severity": ctx_sev,
                    "title": (
                        f"Ngữ cảnh Antigravity sắp đầy ({pct_str}%)"
                        if ctx_high
                        else f"Ngữ cảnh Antigravity đang tăng cao ({pct_str}%)"
                    ),
                    "reason": (
                        f"Phiên AGY đã dùng {pct_str}% ngữ cảnh "
                        f"({est_tokens:,}/{ceil_tokens:,} tokens, {active_steps} bước active, {cp_int} checkpoint)."
                    ),
                    "meta": {
                        "usage_pct": ctx_usage_pct,
                        "estimated_tokens": est_tokens,
                        "ceiling_tokens": ceil_tokens,
                        "active_steps": active_steps,
                        "checkpoint_count": cp_int,
                        "threshold_pct": thr_pct,
                        "level": ctx_level,
                        "near_limit": near_limit,
                    },
                }
            )
            summary_parts.append(f"Ngữ cảnh AGY {pct_str}%")

    # 5. heavy_payload
    payload_stats = _collect_attachment_stats(attachments, prompt_text)
    is_heavy_payload = bool(
        payload_stats["attachment_count"] >= 3
        or payload_stats["total_chars"] >= 12_000
        or payload_stats["attachment_bytes"] >= 24_000
        or (payload_stats["prompt_chars"] >= 4_000 and payload_stats["heavy_indicator"])
    )
    if is_heavy_payload:
        reasons_hp: List[str] = []
        if payload_stats["attachment_count"] >= 3:
            reasons_hp.append(f"{payload_stats['attachment_count']} tệp đính kèm")
        if payload_stats["total_chars"] >= 12_000:
            reasons_hp.append(f"{payload_stats['total_chars']:,} ký tự")
        if payload_stats["attachment_bytes"] >= 24_000:
            reasons_hp.append(f"{payload_stats['attachment_bytes']:,} bytes đính kèm")
        if payload_stats["prompt_chars"] >= 4_000 and payload_stats["heavy_indicator"]:
            reasons_hp.append("yêu cầu phân tích/quét nhiều file")
        risks.append(
            {
                "code": "heavy_payload",
                "severity": "medium",
                "title": "Tải trọng prompt / đính kèm lớn",
                "reason": (
                    "Ngữ cảnh gửi đi khá nặng ("
                    + ", ".join(reasons_hp)
                    + "), dễ kéo dài thời gian suy luận hoặc tăng nguy cơ đứt stream."
                ),
                "meta": {
                    "attachment_count": payload_stats["attachment_count"],
                    "prompt_chars": payload_stats["prompt_chars"],
                    "attachment_chars": payload_stats["attachment_chars"],
                    "attachment_bytes": payload_stats["attachment_bytes"],
                    "total_chars": payload_stats["total_chars"],
                    "heavy_indicator": payload_stats["heavy_indicator"],
                },
            }
        )
        summary_parts.append("Payload nặng")

    # 6. panel_thread_long
    try:
        turn_count = max(0, int(panel_turn_count or 0))
    except (TypeError, ValueError):
        turn_count = 0
    wch = web_context_health if isinstance(web_context_health, dict) else None
    wch_near_limit = bool(wch.get("near_limit")) if wch is not None else False
    wch_epoch = 1
    wch_usage_pct = 0.0
    eff_turn_count = turn_count
    if wch is not None:
        try:
            wch_epoch = max(1, int(wch.get("epoch") or 1))
        except (TypeError, ValueError):
            wch_epoch = 1
        try:
            wch_usage_pct = float(wch.get("usage_pct") or 0.0)
        except (TypeError, ValueError):
            wch_usage_pct = 0.0
        if wch_epoch > 1 and "turn_count_in_epoch" in wch and not wch_near_limit:
            try:
                eff_turn_count = max(0, int(wch.get("turn_count_in_epoch") or 0))
            except (TypeError, ValueError):
                eff_turn_count = turn_count
    is_panel_thread_long = norm_action == "direct_chat" and eff_turn_count >= 10
    is_web_near_limit = norm_action == "direct_chat" and (not is_panel_thread_long) and wch_near_limit
    if is_panel_thread_long:
        risks.append(
            {
                "code": "panel_thread_long",
                "severity": "medium",
                "title": f"Luồng chat Web hiện tại đã dài ({eff_turn_count} lượt)",
                "reason": (
                    f"Đoạn chat Gemini Web hiện có {eff_turn_count} tin nhắn/lượt; "
                    "luồng dài làm tăng độ trễ upstream và nguy cơ lệch ngữ cảnh."
                ),
                "meta": {"panel_turn_count": eff_turn_count},
            }
        )
        summary_parts.append(f"Luồng Web dài ({eff_turn_count})")
    elif is_web_near_limit:
        pct_w_str = f"{round(wch_usage_pct, 1):g}"
        risks.append(
            {
                "code": "panel_thread_long",
                "severity": "medium",
                "title": f"Ngữ cảnh phiên Gemini Web sắp đầy ({pct_w_str}%)",
                "reason": (
                    f"Phiên Gemini Web (Epoch {wch_epoch}) đã dùng {pct_w_str}% ngữ cảnh; "
                    "hệ thống sẽ tự tách nháp & cuộn epoch sạch ở lượt kế tiếp."
                ),
                "meta": {
                    "panel_turn_count": turn_count,
                    "web_usage_pct": wch_usage_pct,
                    "epoch": wch_epoch,
                },
            }
        )
        summary_parts.append(f"Ngữ cảnh Web {pct_w_str}%")
        is_panel_thread_long = True

    # 7. client_connection_risk
    needs_recycle = bool(ch_client.get("needs_recycle"))
    cookie_rotation_risk = bool(ch_client.get("cookie_rotation_risk"))
    has_client_conn_risk = needs_recycle or cookie_rotation_risk
    if has_client_conn_risk:
        conn_details: List[str] = []
        if needs_recycle:
            conn_details.append("kết nối HTTP/2 đã chạy lâu hoặc idle quá ngưỡng")
        if cookie_rotation_risk:
            conn_details.append("cookie phiên có thể sắp cần làm mới")
        risks.append(
            {
                "code": "client_connection_risk",
                "severity": "medium",
                "title": "Kết nối Gemini Web cần làm mới",
                "reason": (
                    "Phát hiện "
                    + " và ".join(conn_details)
                    + "; hệ thống sẽ tự làm mới sạch kết nối trước/cùng lượt chạy hoặc bạn có thể định tuyến lại."
                ),
                "meta": {
                    "needs_recycle": needs_recycle,
                    "cookie_rotation_risk": cookie_rotation_risk,
                    "client_age_sec": ch_client.get("client_age_sec"),
                    "client_idle_sec": ch_client.get("client_idle_sec"),
                    "cookie_age_sec": ch_client.get("cookie_age_sec"),
                },
            }
        )
        summary_parts.append("Kết nối cần làm mới")

    # 8. long_running_stream_risk
    high_thinking_risk_factors: List[str] = []
    neon_high_context = bool(
        norm_model == "gemini-neon" and has_valid_ctx and ctx_usage_pct >= 45.0
    )
    neon_ctx_label = (
        f"ngữ cảnh AGY {round(ctx_usage_pct, 1):g}% (>=45%, Neon dễ nghẽn stream)"
    )
    if norm_thinking == "high":
        if neon_high_context:
            high_thinking_risk_factors.append(neon_ctx_label)
        if norm_model == "gemini-neon" and is_model_degraded:
            high_thinking_risk_factors.append("model Neon đang nghẽn upstream")
        if norm_model == "gemini-neon" and not is_heavy_payload and payload_stats["prompt_chars"] >= 2_000:
            high_thinking_risk_factors.append(
                f"prompt dài ({payload_stats['prompt_chars']:,} ký tự trên Neon)"
            )
        if is_heavy_payload:
            high_thinking_risk_factors.append("payload nặng")
        if is_panel_thread_long:
            high_thinking_risk_factors.append(
                f"luồng Web {eff_turn_count} lượt" if not is_web_near_limit else f"ngữ cảnh Web {round(wch_usage_pct, 1):g}%"
            )
        if cookie_rotation_risk or (norm_model == "gemini-neon" and has_client_conn_risk):
            high_thinking_risk_factors.append("kết nối cần recycle")

    heavy_reasoning_prompt = bool(
        is_heavy_payload
        or (payload_stats["prompt_chars"] >= 1200 and payload_stats["reasoning_indicator"])
        or payload_stats["prompt_chars"] >= 6000
    )
    low_perm_heavy_agent = (
        norm_action == "send_agent"
        and pill_perm == "low"
        and heavy_reasoning_prompt
    )

    has_long_stream_risk = bool(high_thinking_risk_factors) or low_perm_heavy_agent or neon_high_context
    long_stream_sev = "medium"
    if has_long_stream_risk:
        if (
            len(high_thinking_risk_factors) >= 2
            or (
                norm_model == "gemini-neon"
                and neon_high_context
                and (norm_thinking == "high" or is_heavy_payload or is_model_degraded)
            )
            or (
                norm_thinking == "high"
                and norm_model == "gemini-neon"
                and (is_model_degraded or is_heavy_payload or is_panel_thread_long or has_client_conn_risk)
            )
        ):
            long_stream_sev = "high"

        lr_reasons: List[str] = []
        if high_thinking_risk_factors:
            lr_reasons.append(
                "Thinking Cao kết hợp với " + ", ".join(high_thinking_risk_factors)
            )
        elif neon_high_context:
            lr_reasons.append(
                f"Model Neon kết hợp với ngữ cảnh AGY {round(ctx_usage_pct, 1):g}% (>=45%, dễ nghẽn/timeout stream)"
            )
        if low_perm_heavy_agent:
            lr_reasons.append(
                "giao Agent khi quyền Pill đang ở mức Thấp với tác vụ suy luận nặng "
                "(nên đưa phần suy luận sang Panel Gemini Web / model=\"panel\")"
            )
        risks.append(
            {
                "code": "long_running_stream_risk",
                "severity": long_stream_sev,
                "title": "Nguy cơ đứt stream hoặc suy luận kéo dài",
                "reason": "; ".join(lr_reasons) + ".",
                "meta": {
                    "thinking_level": norm_thinking,
                    "factors": high_thinking_risk_factors,
                    "low_perm_heavy_agent": low_perm_heavy_agent,
                    "neon_high_context": neon_high_context,
                },
            }
        )
        summary_parts.append("Nguy cơ đứt stream dài")

    # 9. outline_not_patch_ready (ONLY for forward_agent)
    has_outline_not_patch_ready = False
    if norm_action == "forward_agent":
        patch_info = analyze_reply_patch_readiness(prompt_text)
        if patch_info["readiness"] == "outline_only":
            has_outline_not_patch_ready = True
            risks.append(
                {
                    "code": "outline_not_patch_ready",
                    "severity": "medium",
                    "title": "Phản hồi Web mới là dàn ý, chưa có patch/diff áp trực tiếp",
                    "reason": (
                        "Giao dàn ý thẳng cho Agent sẽ khiến Antigravity phải tự đọc nhiều file "
                        "và tự sinh code (đốt quota mạnh). Nên yêu cầu Gemini Web xuất Unified Diff / code hoàn chỉnh trước."
                    ),
                    "meta": patch_info,
                }
            )
            summary_parts.append("Chưa có Patch/Diff")

    # 10. heavy_host_quota_burn & 10b. high_host_thinking_burn (ONLY for send_agent / forward_agent)
    host_effort_info = _get_host_effort_info(hm)
    has_heavy_host_burn = False
    has_high_host_thinking_burn = False
    if (
        norm_action in ("send_agent", "forward_agent")
        and hm is not None
        and _is_heavy_host_mode(hm)
        and not is_host_degraded
        and prefs_dict.get("warn_heavy_host_burn", True) is not False
    ):
        has_heavy_host_burn = True
        effort_hint = ""
        if host_effort_info["is_high_effort_host"]:
            sup_str = host_effort_info["supported_efforts_display"]
            sup_note = f" ({sup_str})" if sup_str else ""
            effort_hint = (
                f" Đồng thời hạ Thinking effort của {host_label}{sup_note} xuống Medium hoặc Low."
            )
        risks.append(
            {
                "code": "heavy_host_quota_burn",
                "severity": "medium",
                "title": f"Host Antigravity đang chạy model nặng ({host_label})",
                "reason": (
                    "Giao Agent lúc này sẽ đốt mạnh quota Antigravity (Google AI Pro). "
                    "Khuyên hạ model Antigravity ở góc dưới trái sang Gemini Helium Medium hoặc Hydrogen Medium "
                    f"để làm Hands (giữ nguyên sức mạnh suy luận trên Gemini Web).{effort_hint}"
                ),
                "meta": {
                    "host_raw_model": host_raw_model,
                    "host_label": host_label,
                    "panel_model": host_panel_model,
                    "host_effort": host_effort_info["effort"],
                    "supported_efforts": host_effort_info["supported_efforts"],
                    "recommended_lower_effort": host_effort_info["recommended_lower_effort"],
                    "is_high_effort_host": host_effort_info["is_high_effort_host"],
                },
            }
        )
        summary_parts.append(f"Host nặng ({host_label})")
    elif (
        norm_action in ("send_agent", "forward_agent")
        and hm is not None
        and host_effort_info["is_high_effort_host"]
        and not is_host_degraded
        and prefs_dict.get("warn_heavy_host_burn", True) is not False
    ):
        has_high_host_thinking_burn = True
        eff_lbl = host_effort_info["effort_label"] or "Cao"
        sup_str = host_effort_info["supported_efforts_display"]
        sup_note = f" (hỗ trợ {sup_str})" if sup_str else ""
        rec_en = _EFFORT_DISPLAY_EN.get(
            host_effort_info["recommended_lower_effort"] or "medium", "Medium"
        )
        risks.append(
            {
                "code": "high_host_thinking_burn",
                "severity": "medium",
                "title": f"Thinking effort của Antigravity đang cao ({host_label} · {eff_lbl})",
                "reason": (
                    f"{host_label}{sup_note} đang chạy Thinking effort mức {eff_lbl}, dễ đốt nhiều token suy luận khi làm Hands. "
                    f"Khuyên hạ Thinking effort ở góc dưới trái Antigravity xuống {rec_en} hoặc Low "
                    "(giữ nguyên sức mạnh suy luận trên Gemini Web)."
                ),
                "meta": {
                    "host_raw_model": host_raw_model,
                    "host_label": host_label,
                    "host_effort": host_effort_info["effort"],
                    "effort_label": eff_lbl,
                    "supported_efforts": host_effort_info["supported_efforts"],
                    "recommended_lower_effort": host_effort_info["recommended_lower_effort"],
                },
            }
        )
        summary_parts.append(f"Thinking AGY {eff_lbl}")

    # 11. web_delegation_gap (ONLY for send_agent when pill_permission == "high")
    has_web_delegation_gap = False
    if (
        norm_action == "send_agent"
        and pill_perm == "high"
        and isinstance(session_telemetry, dict)
        and bool((session_telemetry.get("diagnostics") or {}).get("web_delegation_gap"))
    ):
        has_web_delegation_gap = True
        risks.append(
            {
                "code": "web_delegation_gap",
                "severity": "medium",
                "title": "Vòng gần nhất chưa ủy quyền cho Gemini Web (web_mcp_calls=0)",
                "reason": (
                    "Pill đang ở cấp Cao (Web chủ trì) nhưng các bước gần đây của Agent "
                    "không gọi gemini_web_ask/chat — nên chạy suy luận trên Panel Gemini Web trước."
                ),
                "meta": {
                    "planner_steps": (session_telemetry.get("transcript_metrics") or {}).get("planner_steps", 0),
                    "recent_window_web_mcp_calls": (session_telemetry.get("transcript_metrics") or {}).get("recent_window_web_mcp_calls", 0),
                },
            }
        )
        summary_parts.append("web_mcp_calls=0")

    # overall_level & should_confirm
    has_blocking_risk = any(r["severity"] in ("high", "medium") for r in risks)
    bypass_gate = bool(prefs_dict.get("skipAdvisorGate") or prefs_dict.get("skip_advisor_gate"))
    should_confirm = bool(has_blocking_risk and not bypass_gate)

    if not has_blocking_risk:
        overall_level = "ok"
    elif (
        ctx_level == "critical"
        or is_model_degraded
        or (is_host_degraded and host_degraded_sev == "high")
        or (has_long_stream_risk and long_stream_sev == "high")
    ):
        overall_level = "critical"
    else:
        overall_level = "warn"

    # Applicable options & recommended_option_id
    options: List[Dict[str, Any]] = []
    recommended_option_id = ""

    if should_confirm:
        can_switch_model = (
            norm_model != "auto"
            and (
                is_model_degraded
                or norm_model == "gemini-neon"
                or is_locked_model
            )
        )
        if can_switch_model:
            options.append(
                {
                    "id": "switch_model_and_run",
                    "label": "Chuyển sang Tự động & chạy ngay",
                    "description": "Đổi model sang Tự động (ổn định) rồi thực thi ngay yêu cầu.",
                    "kind": "secondary",
                    "target_model": "auto",
                    "target_thinking": "",
                }
            )

        can_lower_thinking = (
            norm_action == "direct_chat"
            and norm_thinking in ("high", "medium")
            and (
                has_long_stream_risk
                or is_heavy_payload
                or is_panel_thread_long
                or has_client_conn_risk
            )
        )
        if can_lower_thinking:
            next_thinking = "medium" if norm_thinking == "high" else "low"
            next_thinking_lbl = "Trung bình" if next_thinking == "medium" else "Thấp"
            options.append(
                {
                    "id": "lower_thinking_and_run",
                    "label": f"Hạ Thinking xuống {next_thinking_lbl} & chạy ngay",
                    "description": (
                        f"Giữ nguyên model hiện tại, hạ mức Thinking effort xuống {next_thinking_lbl} "
                        "để giảm thời gian suy luận và tránh đứt luồng."
                    ),
                    "kind": "secondary",
                    "target_model": "",
                    "target_thinking": next_thinking,
                }
            )

        if has_context_risk and has_valid_ctx:
            options.append(
                {
                    "id": "handover_new_session_and_run",
                    "label": "Sang phiên mới gọn & chạy tiếp",
                    "description": "Bàn giao ngữ cảnh gọn sang phiên 0% bloat rồi chạy tiếp.",
                    "kind": "secondary",
                }
            )

        if norm_action == "direct_chat" and (
            is_panel_thread_long or (is_heavy_payload and turn_count >= 5)
        ):
            options.append(
                {
                    "id": "new_panel_thread_and_run",
                    "label": "Mở đoạn chat Web mới & chạy",
                    "description": "Lưu đoạn hiện tại vào Lịch sử và bắt đầu luồng Web sạch.",
                    "kind": "secondary",
                }
            )

        if norm_action == "forward_agent" and (
            has_outline_not_patch_ready or has_heavy_host_burn or has_high_host_thinking_burn
        ):
            options.append(
                {
                    "id": "request_web_patch_first",
                    "label": "Yêu cầu Gemini Web xuất Patch/Diff trước",
                    "description": (
                        "Dùng quota Gemini Web chuyển nội dung này thành Unified Diff / code áp trực tiếp "
                        "+ lệnh kiểm chứng (0 tốn token Antigravity)."
                    ),
                    "kind": "secondary",
                }
            )

        if norm_action == "send_agent" and (
            is_host_degraded
            or has_context_risk
            or has_long_stream_risk
            or is_heavy_payload
            or has_heavy_host_burn
            or has_high_host_thinking_burn
            or has_web_delegation_gap
        ):
            options.append(
                {
                    "id": "route_to_gemini_web_panel",
                    "label": "Chạy suy luận trên Panel Gemini Web",
                    "description": "Đưa yêu cầu vào Panel Gemini Web (0 tốn token Antigravity).",
                    "kind": "secondary",
                }
            )

        if norm_action == "direct_chat" and (
            is_model_degraded
            or is_heavy_payload
            or is_panel_thread_long
            or has_client_conn_risk
            or has_long_stream_risk
        ) and not (is_host_degraded and host_degraded_sev == "high") and ctx_level != "critical":
            options.append(
                {
                    "id": "route_to_agent",
                    "label": "Chuyển sang Giao Agent thực thi",
                    "description": "Giao Antigravity Agent xử lý và sửa file/chạy lệnh.",
                    "kind": "secondary",
                }
            )

        options.append(
            {
                "id": "keep_and_run",
                "label": "Giữ nguyên & chạy tiếp",
                "description": "Tiếp tục với cấu hình hiện tại (tự làm mới kết nối nếu cần).",
                "kind": "ghost",
            }
        )

        option_ids = {opt["id"] for opt in options}
        if is_model_degraded and "switch_model_and_run" in option_ids:
            recommended_option_id = "switch_model_and_run"
        elif has_context_risk and "handover_new_session_and_run" in option_ids:
            recommended_option_id = "handover_new_session_and_run"
        elif norm_action == "forward_agent" and "request_web_patch_first" in option_ids:
            recommended_option_id = "request_web_patch_first"
        elif norm_action == "send_agent" and "route_to_gemini_web_panel" in option_ids:
            recommended_option_id = "route_to_gemini_web_panel"
        elif is_panel_thread_long and "new_panel_thread_and_run" in option_ids:
            recommended_option_id = "new_panel_thread_and_run"
        elif "switch_model_and_run" in option_ids:
            recommended_option_id = "switch_model_and_run"
        elif "lower_thinking_and_run" in option_ids:
            recommended_option_id = "lower_thinking_and_run"
        else:
            non_ghost = [opt["id"] for opt in options if opt["kind"] != "ghost"]
            recommended_option_id = non_ghost[0] if non_ghost else "keep_and_run"

        for opt in options:
            if opt["id"] == recommended_option_id and opt["kind"] != "ghost":
                opt["kind"] = "primary"

    # primary_reason
    sev_rank = {"high": 0, "medium": 1, "info": 2}
    if risks:
        top_risk = min(risks, key=lambda r: sev_rank.get(r["severity"], 9))
        primary_reason = str(top_risk.get("reason") or top_risk.get("title") or "")
    else:
        primary_reason = "Hệ thống khỏe mạnh — không phát hiện rủi ro trước suy luận."

    # snooze_key
    active_codes = sorted({r["code"] for r in risks if r["severity"] in ("high", "medium")})
    if not active_codes and risks:
        active_codes = sorted({r["code"] for r in risks})
    codes_token = ",".join(active_codes) if active_codes else "none"
    snooze_key = f"{norm_action}|{norm_model}|{ctx_cp_token}|{ctx_level}|{codes_token}"

    # pill_risk_summary
    if has_blocking_risk and summary_parts:
        dedup_parts: List[str] = []
        for sp in summary_parts:
            if sp not in dedup_parts:
                dedup_parts.append(sp)
        pill_risk_summary = "; ".join(dedup_parts)
        if len(pill_risk_summary) > 140:
            pill_risk_summary = pill_risk_summary[:139].rstrip() + "…"
    else:
        pill_risk_summary = ""

    return {
        "should_confirm": should_confirm,
        "overall_level": overall_level,
        "action": norm_action,
        "primary_reason": primary_reason,
        "risks": risks,
        "recommended_option_id": recommended_option_id,
        "options": options,
        "snooze_key": snooze_key,
        "pill_risk_summary": pill_risk_summary,
    }
