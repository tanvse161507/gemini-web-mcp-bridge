#!/usr/bin/env python3
"""
Công cụ chẩn đoán môi trường không lộ bí mật cho gemini-web-mcp-bridge.

Kiểm tra:
  1. Phiên bản Python (khuyến nghị 3.12, tối thiểu 3.11; cảnh báo >=3.14).
  2. Các thư viện Python bắt buộc đã cài trong môi trường hiện tại.
  3. Tính toàn vẹn của bundle giao diện `gemini2anti/ui_panel.html` và CSP `connect-src 'none'`.
  4. Trạng thái sẵn sàng của cookie trình duyệt/biến môi trường (CHỈ báo True/False + tên nguồn,
     TUYỆT ĐỐI không in giá trị, tiền tố hay hậu tố cookie).
  5. Đoạn cấu hình JSON `mcpServers` tính động theo thư mục repo hiện tại.

Cách dùng:
  python scripts/doctor.py
  python scripts/doctor.py --offline
  python scripts/doctor.py --json
  python scripts/doctor.py --strict-auth
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

REQUIRED_MODULES = [
    ("gemini_webapi", "gemini-webapi>=2.1.1"),
    ("curl_cffi", "curl_cffi"),
    ("rookiepy", "rookiepy>=0.5.6"),
    ("mcp", "mcp>=1.0.0"),
    ("dotenv", "python-dotenv>=1.0.0"),
    ("pydantic", "pydantic>=2.0.0"),
    ("fastapi", "fastapi>=0.110.0"),
    ("uvicorn", "uvicorn>=0.28.0"),
    ("httpx", "httpx>=0.27.0"),
]


def _check_python() -> Dict[str, Any]:
    ver = sys.version_info
    ver_str = f"{ver.major}.{ver.minor}.{ver.micro}"
    in_venv = (
        hasattr(sys, "real_prefix")
        or (getattr(sys, "base_prefix", sys.prefix) != sys.prefix)
    )
    ok = (ver.major, ver.minor) >= (3, 11)
    warning = ""
    if (ver.major, ver.minor) >= (3, 14):
        warning = "Python 3.14+ có thể thiếu wheel cho rookiepy/curl_cffi — khuyến nghị dùng Python 3.12."
    elif (ver.major, ver.minor) == (3, 11):
        warning = "Python 3.11 tương thích tốt; Python 3.12 là phiên bản khuyến nghị."
    return {
        "ok": ok,
        "version": ver_str,
        "executable": sys.executable,
        "in_venv": in_venv,
        "recommended": (ver.major, ver.minor) == (3, 12),
        "warning": warning,
    }


def _check_packages() -> Dict[str, Any]:
    missing: List[str] = []
    installed: List[str] = []
    for mod_name, pkg_spec in REQUIRED_MODULES:
        if importlib.util.find_spec(mod_name) is not None:
            installed.append(mod_name)
        else:
            missing.append(pkg_spec)
    return {
        "ok": len(missing) == 0,
        "installed_count": len(installed),
        "total_count": len(REQUIRED_MODULES),
        "missing": missing,
    }


def _check_ui_bundle() -> Dict[str, Any]:
    panel_path = REPO_ROOT / "gemini2anti" / "ui_panel.html"
    if not panel_path.is_file():
        return {
            "ok": False,
            "exists": False,
            "size_bytes": 0,
            "csp_ok": False,
            "error": "Không tìm thấy gemini2anti/ui_panel.html (hãy chạy: cd ui_src && npm install && node build.mjs).",
        }
    raw = panel_path.read_text(encoding="utf-8", errors="replace")
    csp_match = re.search(
        r'<meta\s+http-equiv="Content-Security-Policy"\s+content="([^"]+)"',
        raw,
        re.IGNORECASE,
    )
    csp_val = csp_match.group(1) if csp_match else ""
    csp_ok = ("default-src 'none'" in csp_val) and ("connect-src 'none'" in csp_val)
    return {
        "ok": len(raw) > 50_000 and csp_ok,
        "exists": True,
        "size_bytes": panel_path.stat().st_size,
        "csp_ok": csp_ok,
        "error": "" if csp_ok else "Thiếu CSP strict ('default-src none' / 'connect-src none') trong ui_panel.html.",
    }


def _check_auth_boolean_only(offline: bool = False) -> Dict[str, Any]:
    """CHỈ trả về trạng thái Boolean và tên nguồn; tuyệt đối không lộ giá trị cookie."""
    env_file = REPO_ROOT / ".env"
    if offline:
        has_env_var = bool(os.getenv("GEMINI_SECURE_1PSID", "").strip())
        return {
            "checked": False,
            "found": has_env_var,
            "source": "offline-mode (bỏ qua quét trình duyệt)",
            "env_file_exists": env_file.is_file(),
            "has_psidts": bool(os.getenv("GEMINI_SECURE_1PSIDTS", "").strip()),
        }
    try:
        from gemini2anti.config import get_gemini_credentials

        psid, psidts, _psidcc, source = get_gemini_credentials()
        return {
            "checked": True,
            "found": bool(psid),
            "source": str(source or ""),
            "env_file_exists": env_file.is_file(),
            "has_psidts": bool(psidts),
        }
    except Exception as exc:
        return {
            "checked": True,
            "found": False,
            "source": f"Lỗi khi kiểm tra nguồn cookie ({type(exc).__name__})",
            "env_file_exists": env_file.is_file(),
            "has_psidts": False,
        }


def _build_mcp_snippet() -> Dict[str, Any]:
    venv_win = REPO_ROOT / ".venv" / "Scripts" / "python.exe"
    venv_posix = REPO_ROOT / ".venv" / "bin" / "python"
    if venv_win.is_file():
        cmd = str(venv_win)
    elif venv_posix.is_file():
        cmd = str(venv_posix)
    else:
        cmd = sys.executable
    return {
        "mcpServers": {
            "gemini-web": {
                "command": cmd,
                "args": [str(REPO_ROOT / "run_mcp.py")],
                "env": {"PYTHONIOENCODING": "utf-8"},
            }
        }
    }


def run_doctor(offline: bool = False, strict_auth: bool = False) -> Dict[str, Any]:
    py_info = _check_python()
    pkg_info = _check_packages()
    ui_info = _check_ui_bundle()
    auth_info = _check_auth_boolean_only(offline=offline)
    snippet = _build_mcp_snippet()

    overall_ok = bool(py_info["ok"] and pkg_info["ok"] and ui_info["ok"])
    if strict_auth:
        overall_ok = overall_ok and bool(auth_info["found"])

    return {
        "ok": overall_ok,
        "repo_root": str(REPO_ROOT),
        "python": py_info,
        "packages": pkg_info,
        "ui_bundle": ui_info,
        "auth": auth_info,
        "mcp_config_snippet": snippet,
    }


def _print_human_report(report: Dict[str, Any]) -> None:
    print("=" * 68)
    print("  gemini-web-mcp-bridge — Setup & Health Check (Zero-Secret)")
    print("=" * 68)

    py = report["python"]
    py_mark = "OK" if py["ok"] else "FAIL"
    print(f"\n[1] Python      : [{py_mark}] {py['version']} | venv={py['in_venv']}")
    if py["warning"]:
        print(f"    Lưu ý       : {py['warning']}")

    pkg = report["packages"]
    pkg_mark = "OK" if pkg["ok"] else "FAIL"
    print(f"[2] Thư viện    : [{pkg_mark}] {pkg['installed_count']}/{pkg['total_count']} đã cài")
    if pkg["missing"]:
        print(f"    Thiếu       : {', '.join(pkg['missing'])}")
        print("    Cài bù      : pip install -r requirements.txt")

    ui = report["ui_bundle"]
    ui_mark = "OK" if ui["ok"] else "FAIL"
    size_kb = round(ui["size_bytes"] / 1024.0, 1) if ui["size_bytes"] else 0.0
    print(f"[3] UI Bundle   : [{ui_mark}] ui_panel.html ({size_kb} KiB) | CSP strict={ui['csp_ok']}")
    if ui["error"]:
        print(f"    Lỗi         : {ui['error']}")

    auth = report["auth"]
    if not auth["checked"]:
        print(f"[4] Cookie/Auth : [SKIP] {auth['source']}")
    else:
        auth_mark = "OK" if auth["found"] else "WARN"
        print(
            f"[4] Cookie/Auth : [{auth_mark}] found={auth['found']} | "
            f"has_1psidts={auth['has_psidts']} | nguồn={auth['source']}"
        )
        if not auth["found"]:
            print("    Gợi ý       : Đăng nhập https://gemini.google.com/app trên Firefox rồi chạy lại doctor.py.")

    print("\n[5] Mẫu cấu hình mcpServers (dán vào cấu hình MCP của Antigravity):")
    print(json.dumps(report["mcp_config_snippet"], ensure_ascii=False, indent=2))
    print("\n" + ("✅ Môi trường sẵn sàng!" if report["ok"] else "⚠️ Cần khắc phục các mục [FAIL] ở trên."))


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Kiểm tra môi trường gemini-web-mcp-bridge (không lộ bí mật).")
    parser.add_argument("--offline", action="store_true", help="Bỏ qua quét cookie trình duyệt.")
    parser.add_argument("--json", action="store_true", help="Xuất kết quả định dạng JSON.")
    parser.add_argument("--strict-auth", action="store_true", help="Trả mã lỗi 1 nếu chưa tìm thấy cookie.")
    args = parser.parse_args(argv)

    # Đảm bảo console Windows hiển thị UTF-8 không lỗi cp1252
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    report = run_doctor(offline=args.offline, strict_auth=args.strict_auth)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        _print_human_report(report)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
