"""
Chính sách phân quyền Pill Gemini Web và ma trận phân bổ lệnh Slash giữa
Google Gemini Web (suy luận/nghiên cứu) và Google Antigravity (thực thi/kiểm chứng).

Module thuần Python (không phụ thuộc mạng, file I/O hay MCP runtime) để dùng chung
cho `client.py`, `mcp_server.py` và đối chiếu đồng bộ với giao diện MCP App (`ui_src/`).
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

VALID_PILL_PERMISSIONS: Tuple[str, ...] = ("low", "medium", "high")
DEFAULT_PILL_PERMISSION: str = "medium"

VALID_ALLOCATION_MODES: Tuple[str, ...] = (
    "web_only",
    "web_lead",
    "hybrid",
    "antigravity_lead",
    "antigravity_only",
)

MAX_PILL_DIRECTIVE_CHARS: int = 1200

_MODEL_LABELS: Dict[str, Dict[str, str]] = {
    "auto": {"name": "Tự động", "short": "Tự động"},
    "gemini-helium": {"name": "Helium", "short": "Helium"},
    "gemini-neon": {"name": "Neon", "short": "Neon"},
    "gemini-carbon": {"name": "Carbon (Khóa)", "short": "Carbon"},
}

_THINKING_LABELS: Dict[str, str] = {
    "low": "Thấp",
    "medium": "Trung bình",
    "high": "Cao",
}

ALLOCATION_MODE_META: Dict[str, Dict[str, str]] = {
    "web_only": {
        "id": "web_only",
        "label": "Web trực tiếp",
        "short_label": "Web",
        "group": "web",
    },
    "web_lead": {
        "id": "web_lead",
        "label": "Web chủ trì",
        "short_label": "Web chủ trì",
        "group": "web",
    },
    "hybrid": {
        "id": "hybrid",
        "label": "Song song (Web + AGY)",
        "short_label": "Song song",
        "group": "hybrid",
    },
    "antigravity_lead": {
        "id": "antigravity_lead",
        "label": "AGY chủ trì",
        "short_label": "AGY chủ trì",
        "group": "antigravity",
    },
    "antigravity_only": {
        "id": "antigravity_only",
        "label": "AGY độc quyền",
        "short_label": "AGY",
        "group": "antigravity",
    },
}

TIER_META: Dict[str, Dict[str, str]] = {
    "low": {
        "id": "low",
        "label": "Thấp · Tư vấn",
        "short_label": "Thấp",
        "badge": "Tư vấn",
        "brain_owner": "Antigravity chủ trì (Web tư vấn phụ)",
        "hands_owner": "Antigravity",
        "description": "AGY tự suy luận và thực thi; chỉ gọi Gemini Web khi cần ý kiến thứ 2, nghiên cứu ngoài hoặc /kg4.",
    },
    "medium": {
        "id": "medium",
        "label": "Trung bình · Đồng dẫn",
        "short_label": "Trung bình",
        "badge": "Đồng dẫn",
        "brain_owner": "Web dẫn suy luận nặng + AGY đồng tinh chỉnh",
        "hands_owner": "Antigravity",
        "description": "Web xử lý kiến trúc, kế hoạch, code dài và gỡ lỗi khó; AGY gom ngữ cảnh, sửa file và chạy test.",
    },
    "high": {
        "id": "high",
        "label": "Cao · Web chủ trì",
        "short_label": "Cao",
        "badge": "Web chủ trì",
        "brain_owner": "Gemini Web (Brain)",
        "hands_owner": "Antigravity (Hands)",
        "description": "Gemini Web chủ trì toàn bộ suy luận; AGY chỉ gom dữ liệu thô, thực thi patch và chạy kiểm chứng.",
    },
}

SLASH_COMMAND_SPECS: Tuple[Dict[str, Any], ...] = (
    {
        "command": "/kg4",
        "aliases": ("/g4", "kg4:", "g4:"),
        "label": "Suy luận Gemini 4 Argon",
        "category": "reasoning",
        "web_strength": "Gemini 4 Argon + Extended Thinking (gemini-4) cho suy luận chuyên sâu trực tiếp.",
        "antigravity_strength": "Ghi file/chạy lệnh trong workspace nếu người dùng yêu cầu áp dụng kết quả.",
        "allowed_modes": ("web_only", "web_lead"),
        "default_by_tier": {
            "low": "web_only",
            "medium": "web_only",
            "high": "web_only",
        },
        "locked_reason": "",
        "web_role": "Gọi trực tiếp gemini_web_ask/chat với model='gemini-4', extended_thinking=True.",
        "antigravity_role": "Chuyển tiếp prompt/ngữ cảnh và áp dụng kết quả vào workspace nếu được yêu cầu.",
        "roles_by_mode": {
            "web_only": (
                "Chạy trực tiếp trên Gemini Web với model='gemini-4', extended_thinking=True.",
                "Chuyển tiếp ngữ cảnh và trả nguyên văn/áp dụng nhẹ khi có yêu cầu.",
            ),
            "web_lead": (
                "Chủ trì suy luận sâu bằng model='gemini-4', extended_thinking=True.",
                "Gom ngữ cảnh thiếu, áp dụng patch vào workspace và chạy kiểm chứng thật.",
            ),
        },
    },
    {
        "command": "/plan",
        "aliases": (),
        "label": "Lập kế hoạch kiến trúc",
        "category": "planning",
        "web_strength": "Tổng hợp dài hạn, thiết kế kiến trúc tổng thể và phát hiện edge-case.",
        "antigravity_strength": "Đối chiếu repo thực tế, runner/build hiện có và ghi artifact kế hoạch.",
        "allowed_modes": ("web_lead", "hybrid", "antigravity_lead"),
        "default_by_tier": {
            "low": "antigravity_lead",
            "medium": "hybrid",
            "high": "web_lead",
        },
        "locked_reason": "",
        "web_role": "Phác thảo/thẩm định kiến trúc, ranh giới module và edge-case.",
        "antigravity_role": "Đối chiếu codebase thực tế, ghi artifact kế hoạch và xác minh ràng buộc.",
        "roles_by_mode": {
            "web_lead": (
                "Chủ trì thiết kế kiến trúc, phân rã bước và edge-case qua model='panel'.",
                "Chỉ cung cấp sự thật thô từ repo, ghi file kế hoạch và xác nhận lại.",
            ),
            "hybrid": (
                "Lập khung kiến trúc và phản biện edge-case qua gemini_web_ask(model='panel').",
                "Kiểm tra khớp mã nguồn thực tế, tinh chỉnh chi tiết và ghi artifact.",
            ),
            "antigravity_lead": (
                "Tư vấn/rà soát nhanh kiến trúc khi AGY yêu cầu ý kiến thứ 2.",
                "Chủ trì đọc repo, lập kế hoạch và lưu artifact.",
            ),
        },
    },
    {
        "command": "/grill-me",
        "aliases": (),
        "label": "Phỏng vấn phản biện",
        "category": "planning",
        "web_strength": "Phản biện đối kháng đa góc nhìn và đặt câu hỏi xoáy sâu qua gemini_web_chat.",
        "antigravity_strength": "Hỏi đáp trực tiếp với người dùng trong IDE và chốt quyết định vào file.",
        "allowed_modes": ("web_lead", "hybrid", "antigravity_lead"),
        "default_by_tier": {
            "low": "antigravity_lead",
            "medium": "hybrid",
            "high": "web_lead",
        },
        "locked_reason": "",
        "web_role": "Sinh chuỗi câu hỏi phản biện sâu và phân tích đánh đổi via gemini_web_chat.",
        "antigravity_role": "Tương tác với người dùng trong IDE, thu thập câu trả lời và chốt quyết định.",
        "roles_by_mode": {
            "web_lead": (
                "Chủ trì phản biện đa lượt qua gemini_web_chat(model='panel') để chốt thiết kế.",
                "Chuyển tiếp câu trả lời của người dùng và ghi lại quyết định đã chốt.",
            ),
            "hybrid": (
                "Đề xuất câu hỏi phản biện gai góc và phân tích rủi ro.",
                "Điều phối hỏi đáp trực tiếp trong IDE và đối chiếu bối cảnh dự án.",
            ),
            "antigravity_lead": (
                "Hỗ trợ phản biện bổ sung khi vấn đề kiến trúc phức tạp.",
                "Chủ trì phỏng vấn người dùng và chốt quyết định.",
            ),
        },
    },
    {
        "command": "/boost",
        "aliases": (),
        "label": "Suy luận tăng cường",
        "category": "reasoning",
        "web_strength": "Extended Thinking sâu nhất kết hợp gemini_web_deep_research cho bài toán khó.",
        "antigravity_strength": "Chạy benchmark, test thực nghiệm và kiểm chứng số liệu tại local.",
        "allowed_modes": ("web_lead", "hybrid", "antigravity_lead"),
        "default_by_tier": {
            "low": "antigravity_lead",
            "medium": "hybrid",
            "high": "web_lead",
        },
        "locked_reason": "",
        "web_role": "Phân tích đa giả thuyết, tìm nguyên nhân gốc hoặc nghiên cứu sâu ngoài web.",
        "antigravity_role": "Chạy benchmark/test thực nghiệm để xác minh giả thuyết.",
        "roles_by_mode": {
            "web_lead": (
                "Chủ trì suy luận sâu (model='panel') hoặc deep_research trước khi kết luận.",
                "Cung cấp log/metric thô và chạy kiểm chứng thực nghiệm tại local.",
            ),
            "hybrid": (
                "Đào sâu giả thuyết, thiết kế giải pháp và rà soát blind-spot.",
                "Thực nghiệm, đo đạc thực tế và phản hồi kết quả kiểm chứng.",
            ),
            "antigravity_lead": (
                "Tham vấn thêm khi gặp nút thắt khó hoặc cần tra cứu ngoài.",
                "Chủ trì phân tích, thử nghiệm và xác minh tại chỗ.",
            ),
        },
    },
    {
        "command": "/teamwork",
        "aliases": (),
        "label": "Điều phối đa tác nhân",
        "category": "orchestration",
        "web_strength": "Phân rã SPEC/milestone, giao diện hợp đồng và review kiến trúc tổng thể.",
        "antigravity_strength": "Sinh subagent (invoke_subagent), send_message và chạy gate kiểm chứng.",
        "allowed_modes": ("hybrid", "antigravity_lead", "antigravity_only"),
        "default_by_tier": {
            "low": "antigravity_only",
            "medium": "hybrid",
            "high": "hybrid",
        },
        "locked_reason": "",
        "web_role": "Thiết kế SPEC/milestone và review kiến trúc; không thể tự sinh subagent.",
        "antigravity_role": "Điều phối subagent, quản lý quyền sở hữu file và chạy gate kiểm tra.",
        "roles_by_mode": {
            "hybrid": (
                "Phân rã SPEC, mốc triển khai và rà soát chéo kiến trúc qua model='panel'.",
                "Khởi chạy invoke_subagent, gửi send_message và kiểm tra gate thực tế.",
            ),
            "antigravity_lead": (
                "Rà soát SPEC hoặc gỡ vướng kiến trúc khi có xung đột giữa các mốc.",
                "Chủ trì lập SPEC, điều phối subagent và nghiệm thu gate.",
            ),
            "antigravity_only": (
                "Không tham gia điều phối; giữ ở mức hỏi đáp rời nếu cần.",
                "Độc quyền lập SPEC, phân công subagent và chạy gate kiểm chứng.",
            ),
        },
    },
    {
        "command": "/goal",
        "aliases": (),
        "label": "Vòng lặp mục tiêu tự kiểm",
        "category": "execution",
        "web_strength": "Định hướng chiến lược ban đầu và chẩn đoán nguyên nhân gốc khi bế tắc.",
        "antigravity_strength": "Vòng lặp sửa-chạy-kiểm-chứng có trạng thái cho tới khi đạt tiêu chí.",
        "allowed_modes": ("hybrid", "antigravity_lead", "antigravity_only"),
        "default_by_tier": {
            "low": "antigravity_only",
            "medium": "hybrid",
            "high": "hybrid",
        },
        "locked_reason": "",
        "web_role": "Đề xuất lộ trình ban đầu và tái chẩn đoán khi vòng lặp gặp lỗi dai dẳng.",
        "antigravity_role": "Chạy vòng lặp sửa code, thực thi lệnh/test và tự kiểm chứng tiêu chí thoát.",
        "roles_by_mode": {
            "hybrid": (
                "Đặt chiến lược/patch định hướng và phân tích lỗi thô khi vòng lặp vấp.",
                "Thực thi vòng lặp edit-test-verify cho đến khi pass toàn bộ tiêu chí.",
            ),
            "antigravity_lead": (
                "Hỗ trợ chẩn đoán khi vòng lặp local kẹt nhiều lần.",
                "Chủ trì vòng lặp mục tiêu và tự kiểm chứng.",
            ),
            "antigravity_only": (
                "Không tham gia vòng lặp; chỉ phục vụ hỏi đáp độc lập nếu được gọi.",
                "Độc quyền chạy vòng lặp mục tiêu và xác minh đầu ra.",
            ),
        },
    },
    {
        "command": "/learn",
        "aliases": (),
        "label": "Đúc kết quy tắc & kỹ năng",
        "category": "knowledge",
        "web_strength": "Chắt lọc mẫu kinh nghiệm ngắn gọn từ transcript dài.",
        "antigravity_strength": "Ghi bền vững quy tắc, skill hoặc memory vào file cục bộ của host.",
        "allowed_modes": ("hybrid", "antigravity_lead", "antigravity_only"),
        "default_by_tier": {
            "low": "antigravity_only",
            "medium": "antigravity_lead",
            "high": "hybrid",
        },
        "locked_reason": "",
        "web_role": "Tổng hợp bài học/quy tắc cô đọng; không có quyền ghi file quy tắc của host.",
        "antigravity_role": "Chuẩn hóa và ghi file rule/skill/memory vào hệ thống cục bộ.",
        "roles_by_mode": {
            "hybrid": (
                "Chắt lọc bản nháp quy tắc/anti-pattern từ ngữ cảnh phiên qua model='panel'.",
                "Rà soát tính chính xác và ghi rule/skill vào file cục bộ.",
            ),
            "antigravity_lead": (
                "Gợi ý tóm tắt nếu transcript quá dài.",
                "Chủ trì tổng hợp và lưu quy tắc vào cấu hình cục bộ.",
            ),
            "antigravity_only": (
                "Không ghi được rule/skill của host.",
                "Độc quyền trích xuất và lưu quy tắc/hành vi cho phiên sau.",
            ),
        },
    },
    {
        "command": "/browser",
        "aliases": (),
        "label": "Tương tác trình duyệt trực tiếp",
        "category": "host_runtime",
        "web_strength": "Không truy cập được trình duyệt cục bộ (chỉ deep_research web công khai).",
        "antigravity_strength": "Điều khiển webview trực tiếp, Chrome DevTools DOM, network và cookies.",
        "allowed_modes": ("antigravity_only",),
        "default_by_tier": {
            "low": "antigravity_only",
            "medium": "antigravity_only",
            "high": "antigravity_only",
        },
        "locked_reason": "Gemini Web không có quyền điều khiển trình duyệt/DevTools trực tiếp; chỉ AGY thực thi.",
        "web_role": "Không khả dụng (có thể tư vấn giả thuyết nếu AGY gửi DOM/lỗi thô).",
        "antigravity_role": "Độc quyền mở trang, thao tác DOM, chụp màn hình và kiểm tra DevTools.",
    },
    {
        "command": "/schedule",
        "aliases": (),
        "label": "Lập lịch & hẹn giờ nền",
        "category": "host_runtime",
        "web_strength": "Có thể soạn thảo nội dung prompt trước khi hẹn giờ.",
        "antigravity_strength": "Quản lý daemon cron/timer (schedule, manage_task) trên host.",
        "allowed_modes": ("antigravity_only",),
        "default_by_tier": {
            "low": "antigravity_only",
            "medium": "antigravity_only",
            "high": "antigravity_only",
        },
        "locked_reason": "Gemini Web không có cron/timer runtime; chỉ AGY tạo và quản lý lịch nền.",
        "web_role": "Không chạy lịch nền (chỉ hỗ trợ viết prompt mẫu nếu được hỏi).",
        "antigravity_role": "Độc quyền tạo, theo dõi và hủy lịch cron/timer trên host.",
    },
    {
        "command": "/compact",
        "aliases": (),
        "label": "Nén & bàn giao phiên mới",
        "category": "host_runtime",
        "web_strength": "Mở thread Web mới (+ Mới) qua app_new_chat_thread.",
        "antigravity_strength": "Chạy /compact của host hoặc bàn giao 1-click sang phiên mới gọn nhẹ.",
        "allowed_modes": ("antigravity_only",),
        "default_by_tier": {
            "low": "antigravity_only",
            "medium": "antigravity_only",
            "high": "antigravity_only",
        },
        "locked_reason": "Chỉ AGY/Host nén ngữ cảnh phiên hoặc điều phối bàn giao 1-click.",
        "web_role": "Không nén được ngữ cảnh AGY (bên Panel có nút '+ Mới' tạo thread Web riêng).",
        "antigravity_role": "Độc quyền thực thi /compact của host hoặc bàn giao phiên mới.",
    },
)

_SPEC_BY_COMMAND: Dict[str, Dict[str, Any]] = {
    spec["command"]: spec for spec in SLASH_COMMAND_SPECS
}


def normalize_pill_permission(
    value: Any,
    fallback: str = DEFAULT_PILL_PERMISSION,
) -> str:
    """Chuẩn hóa cấp quyền Pill Gemini Web về ('low' | 'medium' | 'high')."""
    if isinstance(value, str):
        cand = value.strip().lower()
        if cand in VALID_PILL_PERMISSIONS:
            return cand
    if isinstance(fallback, str):
        fb = fallback.strip().lower()
        if fb in VALID_PILL_PERMISSIONS:
            return fb
    return DEFAULT_PILL_PERMISSION


def _normalize_command_key(raw_key: Any) -> str:
    if not isinstance(raw_key, str):
        return ""
    key = raw_key.strip().lower()
    if not key:
        return ""
    if not key.startswith("/"):
        key = "/" + key
    return key


def sanitize_command_overrides(raw: Any) -> Dict[str, str]:
    """
    Làm sạch map ghi đè lệnh slash:
    - Chuẩn hóa tên lệnh (thêm `/` đầu, chữ thường).
    - Loại bỏ lệnh không tồn tại, mode không hợp lệ hoặc mode nằm ngoài `allowed_modes` của lệnh đó.
    """
    if not isinstance(raw, dict):
        return {}
    cleaned: Dict[str, str] = {}
    raw_norm: Dict[str, str] = {}
    for k, v in raw.items():
        cmd = _normalize_command_key(k)
        if not cmd or cmd not in _SPEC_BY_COMMAND or not isinstance(v, str):
            continue
        mode = v.strip().lower()
        if mode not in VALID_ALLOCATION_MODES:
            continue
        if mode in _SPEC_BY_COMMAND[cmd]["allowed_modes"]:
            raw_norm[cmd] = mode

    # Giữ thứ tự chuẩn theo SLASH_COMMAND_SPECS để output và signature luôn ổn định
    for spec in SLASH_COMMAND_SPECS:
        cmd = spec["command"]
        if cmd in raw_norm:
            cleaned[cmd] = raw_norm[cmd]
    return cleaned


def resolve_command_allocation(
    pill_permission: str,
    command_overrides: Optional[Dict[str, str]] = None,
) -> List[Dict[str, Any]]:
    """Tính phân bổ hiệu lực cho toàn bộ 10 lệnh slash theo cấp quyền hiện tại và ghi đè hợp lệ."""
    norm_perm = normalize_pill_permission(pill_permission)
    clean_overrides = sanitize_command_overrides(command_overrides)
    resolved: List[Dict[str, Any]] = []

    for spec in SLASH_COMMAND_SPECS:
        cmd = spec["command"]
        default_mode = spec["default_by_tier"][norm_perm]
        explicit_override = cmd in clean_overrides
        mode = clean_overrides[cmd] if explicit_override else default_mode
        is_overridden = bool(explicit_override and mode != default_mode)
        allowed_modes = tuple(spec["allowed_modes"])
        locked = len(allowed_modes) <= 1

        role_pair = (spec.get("roles_by_mode") or {}).get(mode)
        if isinstance(role_pair, tuple) and len(role_pair) == 2:
            web_role, agy_role = role_pair
        else:
            web_role = spec["web_role"]
            agy_role = spec["antigravity_role"]

        resolved.append(
            {
                "command": cmd,
                "aliases": list(spec.get("aliases") or ()),
                "label": spec["label"],
                "category": spec["category"],
                "mode": mode,
                "mode_label": ALLOCATION_MODE_META[mode]["label"],
                "default_mode": default_mode,
                "is_overridden": is_overridden,
                "explicit_override": explicit_override,
                "allowed_modes": list(allowed_modes),
                "locked": locked,
                "locked_reason": spec.get("locked_reason") or "",
                "web_role": web_role,
                "antigravity_role": agy_role,
                "web_strength": spec["web_strength"],
                "antigravity_strength": spec["antigravity_strength"],
            }
        )
    return resolved


def _format_allocation_summary(resolved: List[Dict[str, Any]]) -> str:
    web_cmds: List[str] = []
    hybrid_cmds: List[str] = []
    agy_cmds: List[str] = []
    for item in resolved:
        cmd = item["command"]
        grp = ALLOCATION_MODE_META[item["mode"]]["group"]
        if grp == "web":
            web_cmds.append(cmd)
        elif grp == "hybrid":
            hybrid_cmds.append(cmd)
        else:
            agy_cmds.append(cmd)

    parts: List[str] = []
    if web_cmds:
        parts.append("Web: " + ",".join(web_cmds))
    if hybrid_cmds:
        parts.append("Song song: " + ",".join(hybrid_cmds))
    if agy_cmds:
        parts.append("AGY: " + ",".join(agy_cmds))
    return " | ".join(parts)


def _compact_model_label(value: Any, max_len: int = 48) -> str:
    text = " ".join(str(value or "").split()) or "auto"
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


def _resolve_pill_risk_warning(
    risk_context: Optional[Dict[str, Any]],
    selected_model: str,
    thinking_level: str,
) -> Tuple[str, str, str]:
    """
    Trích xuất `(summary, risk_key, overall_level)` từ `risk_context` (có thể là
    `RoutingAdvisory` đầy đủ hoặc dict gọn `{degraded_models, host_model, context_health, client_health}`).
    Trả về `("", "", "ok")` khi an toàn hoặc `risk_context` là `None`.
    """
    if not isinstance(risk_context, dict) or not risk_context:
        return "", "", "ok"

    if "overall_level" in risk_context:
        lvl = str(risk_context.get("overall_level") or "ok").strip().lower()
        if lvl not in ("warn", "critical"):
            return "", "", "ok"
        summary = " ".join(str(risk_context.get("pill_risk_summary") or "").split())
        if not summary:
            parts: List[str] = []
            for r in risk_context.get("risks") or []:
                if isinstance(r, dict) and r.get("severity") in ("high", "medium"):
                    piece = str(r.get("title") or r.get("code") or "").strip()
                    if piece:
                        parts.append(piece)
            summary = "; ".join(parts)
        if not summary:
            summary = " ".join(str(risk_context.get("primary_reason") or "").split())
        if not summary:
            summary = "Cảnh báo rủi ro phiên/model"
        risk_key = str(risk_context.get("snooze_key") or f"{lvl}|{summary}")
        return summary, risk_key, lvl

    from gemini2anti.routing_advisor import evaluate_routing_risk

    raw_hm = risk_context.get("host_mode")
    hm: Optional[Dict[str, Any]] = None
    if isinstance(raw_hm, dict):
        hm = raw_hm
    else:
        host_model = risk_context.get("host_model")
        if isinstance(host_model, dict):
            hm = host_model
        elif isinstance(host_model, str) and host_model.strip():
            hm_str = host_model.strip()
            hm = {"panel_model": hm_str, "mapped": True, "label": hm_str}

    try:
        panel_turns = int(risk_context.get("panel_turn_count") or 0)
    except (TypeError, ValueError):
        panel_turns = 0

    advisory = evaluate_routing_risk(
        action=str(risk_context.get("action") or "direct_chat"),
        selected_model=selected_model,
        thinking_level=thinking_level,
        host_mode=hm,
        context_health=risk_context.get("context_health") if isinstance(risk_context.get("context_health"), dict) else None,
        client_health=risk_context.get("client_health") if isinstance(risk_context.get("client_health"), dict) else None,
        degraded_models=risk_context.get("degraded_models") if isinstance(risk_context.get("degraded_models"), list) else None,
        circuit_breakers=risk_context.get("circuit_breakers") if isinstance(risk_context.get("circuit_breakers"), dict) else None,
        sync_transcript=bool(risk_context.get("sync_transcript", True)),
        panel_turn_count=panel_turns,
    )
    lvl = str(advisory.get("overall_level") or "ok")
    if lvl not in ("warn", "critical"):
        return "", "", "ok"
    summary = str(advisory.get("pill_risk_summary") or advisory.get("primary_reason") or "").strip()
    risk_key = str(advisory.get("snooze_key") or f"{lvl}|{summary}")
    return summary, risk_key, lvl


_PREFLIGHT_ACTION_GUIDANCE = (
    "Nếu tác vụ nặng/dễ đứt stream, báo ngắn và hỏi người dùng đồng ý "
    "chuyển model/phiên gọn hoặc chia nhỏ bước trước khi suy luận."
)


def _format_websync_line(sync_badge: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    """
    Sinh đúng 1 dòng tín hiệu siêu gọn (~15-22 token, KHÔNG chứa nội dung chat) khi có lượt Panel mới
    chưa được AGY kéo (`delta_count > 0`). Trả về `("", "")` khi đã đồng bộ (0 token phát sinh).
    """
    if not isinstance(sync_badge, dict) or not sync_badge:
        return "", ""
    try:
        cur_rev = int(sync_badge.get("current_rev") or 0)
        agy_rev = int(sync_badge.get("agy_last_rev") or 0)
        delta_count = int(sync_badge.get("delta_count") or 0)
    except (TypeError, ValueError):
        return "", ""
    if delta_count <= 0 or cur_rev <= agy_rev:
        return "", ""
    cid = str(sync_badge.get("conversation_id") or "").strip()
    cid_arg = f'conversation_id="{cid}"' if cid else ""
    line = (
        f"[WebSync: rev={cur_rev} (+{delta_count} lượt Panel mới). "
        f"Gọi gemini_web_sync_memory({cid_arg}) nếu cần ngữ cảnh.]"
    )
    sync_key = f"{cid}|{cur_rev}|{agy_rev}|{delta_count}"
    return line, sync_key


def build_pill_directive(
    selected_model: str,
    thinking_level: str,
    pill_permission: str,
    command_overrides: Optional[Dict[str, str]] = None,
    risk_context: Optional[Dict[str, Any]] = None,
    sync_badge: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """
    Sinh directive gắn vào Pill ô chat Antigravity (`updateModelContext`) theo **Compact Pill Mode**:
    tiết kiệm ~40–50% token cố định cho Antigravity nhưng giữ trọn sức mạnh suy luận, quy tắc Patch-First,
    ngoại lệ `/kg4`, giới hạn chỉ-đọc và ma trận phân bổ lệnh slash (`len(text) <= 1200`).
    Khi `sync_badge` có lượt Panel mới (`delta_count > 0`), chừa sẵn vùng đệm để nối 1 dòng `[WebSync: ...]`
    không bao giờ bị cắt cụt (0 ký tự phát sinh khi đã đồng bộ).
    """
    sel_key = (selected_model or "auto").strip().lower() or "auto"
    fallback_model = _compact_model_label(selected_model, 48)
    model_info = _MODEL_LABELS.get(sel_key, {"name": fallback_model, "short": fallback_model})
    model_name = _compact_model_label(model_info["name"], 48)
    model_short = _compact_model_label(model_info["short"], 48)
    think_key = (thinking_level or "high").strip().lower()
    if think_key not in _THINKING_LABELS:
        think_key = "high"
    think_label = _THINKING_LABELS[think_key]

    norm_perm = normalize_pill_permission(pill_permission)
    tier = TIER_META[norm_perm]
    resolved = resolve_command_allocation(norm_perm, command_overrides)
    summary_line = _format_allocation_summary(resolved)

    label = f"Gemini Web · {model_short} ({think_label}) · {tier['badge']}"
    description = f"Phân quyền {tier['label']} — {tier['description']}"

    meta_line = (
        f'Model: {model_name} ({think_label}) · Pill dùng model="panel"; '
        f'/kg4 giữ model="gemini-4", extended_thinking=True. '
        f"Web chỉ-đọc; AGY giữ ghi file, shell/test, /browser, /schedule, /compact, /teamwork."
    )

    if norm_perm == "low":
        core_rule = (
            "[PILL GEMINI WEB · QUYỀN THẤP (TƯ VẤN)] "
            "AGY chủ trì đọc/sửa/test; chỉ gọi `gemini_web_ask` (`model=\"panel\"`, `conversation_id`, `workspace_dir`) "
            "hoặc `gemini_web_deep_research` khi cần ý kiến thứ 2 hoặc tra cứu ngoài."
        )
    elif norm_perm == "medium":
        core_rule = (
            "[PILL GEMINI WEB · QUYỀN TRUNG BÌNH (ĐỒNG DẪN)] "
            "Thiết kế, lập kế hoạch, refactor nhiều file, gỡ lỗi khó: gọi `gemini_web_ask`/`gemini_web_chat` "
            "(`model=\"panel\"`, `conversation_id`, `workspace_dir`) xuất patch trước, rồi AGY áp & test. Việc nhỏ làm trực tiếp."
        )
    else:
        core_rule = (
            "[PILL GEMINI WEB · QUYỀN CAO (WEB CHỦ TRÌ)] "
            "Web là Brain, AGY là Hands: không tự thiết kế cục bộ cho việc khó — chỉ gom dữ liệu thô thiếu, "
            "gọi `gemini_web_ask`/`gemini_web_chat` (`model=\"panel\"`, `conversation_id`, `workspace_dir`), "
            "áp đúng patch & chạy test kiểm chứng."
        )

    text = f"{core_rule}\n{meta_line}\nPhân bổ slash: {summary_line}"
    if len(text) > MAX_PILL_DIRECTIVE_CHARS:
        text = text[: MAX_PILL_DIRECTIVE_CHARS - 1].rstrip() + "…"

    websync_line, _ = _format_websync_line(sync_badge)
    websync_reserve = (len(websync_line) + 1) if websync_line else 0

    risk_summary, _, risk_level = _resolve_pill_risk_warning(
        risk_context,
        selected_model=sel_key,
        thinking_level=think_key,
    )
    if risk_level in ("warn", "critical") and risk_summary:
        summary_clean = " ".join(risk_summary.split()).rstrip(". ")
        remaining = MAX_PILL_DIRECTIVE_CHARS - len(text) - 1 - websync_reserve
        if remaining > len("Preflight: …"):
            prefix = "Preflight: "
            mid = f". {_PREFLIGHT_ACTION_GUIDANCE}"
            preflight_line = f"{prefix}{summary_clean}{mid}"
            if len(preflight_line) > remaining:
                avail_summary = remaining - len(prefix) - len(mid)
                if avail_summary >= 12:
                    short_sum = summary_clean[: avail_summary - 1].rstrip() + "…"
                    preflight_line = f"{prefix}{short_sum}{mid}"
                else:
                    preflight_line = preflight_line[: remaining - 1].rstrip() + "…"
            text = f"{text}\n{preflight_line}"

    if websync_line:
        rem_ws = MAX_PILL_DIRECTIVE_CHARS - len(text) - 1
        if rem_ws >= len(websync_line):
            text = f"{text}\n{websync_line}"
        elif rem_ws > 24:
            text = f"{text}\n{websync_line[: rem_ws - 1].rstrip()}…"

    return {
        "label": label,
        "description": description,
        "text": text,
        "summary_line": summary_line,
    }


def get_delegation_matrix_payload(
    prefs: Optional[Dict[str, Any]] = None,
    risk_context: Optional[Dict[str, Any]] = None,
    sync_badge: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Tổng hợp payload chuẩn cho MCP Server và MCP App UI từ `prefs` hiện hành."""
    src = prefs if isinstance(prefs, dict) else {}
    sel_model = str(src.get("selected_model") or "auto").strip() or "auto"
    thinking = str(src.get("thinking_level") or "high").strip().lower()
    if thinking not in _THINKING_LABELS:
        thinking = "high"
    norm_perm = normalize_pill_permission(src.get("pill_permission"))
    clean_overrides = sanitize_command_overrides(src.get("command_overrides"))
    resolved = resolve_command_allocation(norm_perm, clean_overrides)
    directive = build_pill_directive(
        sel_model,
        thinking,
        norm_perm,
        clean_overrides,
        risk_context=risk_context,
        sync_badge=sync_badge,
    )
    signature = (
        f"{sel_model}|{thinking}|{norm_perm}|"
        f"{json.dumps(clean_overrides, sort_keys=True, ensure_ascii=False)}"
    )

    payload: Dict[str, Any] = {
        "selected_model": sel_model,
        "thinking_level": thinking,
        "pill_permission": norm_perm,
        "tier_meta": dict(TIER_META[norm_perm]),
        "command_overrides": clean_overrides,
        "commands": resolved,
        "pill_preview": directive,
        "signature": signature,
    }
    _, risk_key, risk_level = _resolve_pill_risk_warning(
        risk_context,
        selected_model=sel_model,
        thinking_level=thinking,
    )
    if risk_level in ("warn", "critical") and risk_key:
        payload["risk_key"] = risk_key
    _, sync_key = _format_websync_line(sync_badge)
    if sync_key:
        payload["sync_key"] = sync_key
    return payload
