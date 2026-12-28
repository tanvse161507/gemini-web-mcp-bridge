"""
Quản lý cấu hình và bóc tách Cookie cho Gemini Web (gemini.google.com/app).
Hỗ trợ cả trích xuất tự động từ trình duyệt (Edge, Chrome, Firefox, Brave...) và cấu hình thủ công.
"""

import os
import sys
import time
from pathlib import Path
from typing import Dict, Optional, Tuple
from dotenv import load_dotenv

ALLOWED_GOOGLE_AUTH_DOMAINS = frozenset({
    ".google.com",
    "google.com",
    "accounts.google.com",
    ".accounts.google.com",
})
PRIMARY_PSID_DOMAINS = frozenset({".google.com", "google.com"})
SUPPORTED_BROWSERS = ("edge", "firefox", "chrome", "brave", "opera", "vivaldi")

# Tải cấu hình từ .env tại thư mục gốc dự án trước, sau đó mới tới thư mục làm việc
_REPO_ENV = Path(__file__).resolve().parent.parent / ".env"
if _REPO_ENV.exists():
    load_dotenv(_REPO_ENV, override=False)
load_dotenv(override=False)

try:
    import rookiepy
    HAS_ROOKIEPY = True
except ImportError:
    HAS_ROOKIEPY = False


def extract_full_cookies_from_browser(browser_name: str = "edge") -> list:
    """
    Trích xuất toàn bộ danh sách cookies của google.com từ trình duyệt được chỉ định.
    Hỗ trợ: edge, chrome, firefox, brave, opera, vivaldi.
    """
    if not HAS_ROOKIEPY:
        return []

    browser_map = {
        "edge": rookiepy.edge,
        "chrome": rookiepy.chrome,
        "firefox": rookiepy.firefox,
        "brave": rookiepy.brave,
        "opera": rookiepy.opera,
        "vivaldi": rookiepy.vivaldi,
    }

    getter = browser_map.get(browser_name.lower())
    if not getter:
        return []

    try:
        return list(getter(["google.com"]))
    except Exception:
        return []


def _is_cookie_expired(cookie: dict, now_sec: float) -> bool:
    exp = cookie.get("expires")
    if not isinstance(exp, (int, float)) or isinstance(exp, bool) or exp <= 0:
        return False
    if exp < 10_000_000_000:
        return exp < now_sec
    if exp < 10_000_000_000_000:
        return (exp / 1000.0) < now_sec
    return False


def filter_google_auth_cookies(raw_cookies: list) -> list:
    """
    Chỉ giữ cookie xác thực trên miền .google.com và accounts.google.com.
    Loại bỏ cookie .google.com.vn và cookie ứng dụng cũ trên gemini.google.com
    (OSID/__Secure-OSID/COMPASS) vốn gây chuyển hướng CookieMismatch.
    """
    now_sec = time.time()
    filtered: list = []
    for c in raw_cookies or []:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()
        value = c.get("value")
        if not name or not value:
            continue
        dom = str(c.get("domain") or "").strip().lower()
        if not dom:
            dom = ".google.com"
        if dom not in ALLOWED_GOOGLE_AUTH_DOMAINS:
            continue
        if _is_cookie_expired(c, now_sec):
            continue
        filtered.append(c)
    return filtered


def extract_psid_credentials_from_cookie_list(cookies: list) -> Dict[str, str]:
    """Ưu tiên trích xuất __Secure-1PSID/TS/CC từ .google.com (fallback sang miền còn lại nếu thiếu)."""
    target_names = ("__Secure-1PSID", "__Secure-1PSIDTS", "__Secure-1PSIDCC")
    res: Dict[str, str] = {}
    for c in cookies or []:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()
        value = c.get("value")
        if name not in target_names or not value or name in res:
            continue
        dom = str(c.get("domain") or "").strip().lower()
        if not dom or dom in PRIMARY_PSID_DOMAINS:
            res[name] = value
    for c in cookies or []:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()
        value = c.get("value")
        if name not in target_names or not value or name in res:
            continue
        res[name] = value
    return res


def get_browser_cookie_list() -> Tuple[list, str]:
    """
    Lấy danh sách cookie xác thực google.com (đã lọc miền an toàn) từ trình duyệt đầu tiên
    có đủ __Secure-1PSID và __Secure-1PSIDTS.
    Trả về tuple: (raw_cookies, source_description).
    """
    auto_enabled = os.getenv("GEMINI_AUTO_BROWSER_COOKIES", "true").lower() in ["1", "true", "yes"]
    preferred_browser = os.getenv("GEMINI_PREFERRED_BROWSER", "edge").lower()

    if auto_enabled and HAS_ROOKIEPY:
        browsers_to_try = (
            ([preferred_browser] if preferred_browser in SUPPORTED_BROWSERS else [])
            + [b for b in SUPPORTED_BROWSERS if b != preferred_browser]
        )
        for b in browsers_to_try:
            raw_cookies = extract_full_cookies_from_browser(b)
            filtered = filter_google_auth_cookies(raw_cookies)
            creds = extract_psid_credentials_from_cookie_list(filtered)
            if creds.get("__Secure-1PSID") and creds.get("__Secure-1PSIDTS"):
                return filtered, f"Tự động trích xuất từ trình duyệt {b.upper()}"

    return [], ""


def extract_cookies_from_browser(browser_name: str = "edge") -> Dict[str, str]:
    """
    Trích xuất cookies của Google từ trình duyệt được chỉ định.
    Hỗ trợ: edge, chrome, firefox, brave, opera, vivaldi.
    """
    if not HAS_ROOKIEPY:
        return {}

    browser_map = {
        "edge": rookiepy.edge,
        "chrome": rookiepy.chrome,
        "firefox": rookiepy.firefox,
        "brave": rookiepy.brave,
        "opera": rookiepy.opera,
        "vivaldi": rookiepy.vivaldi,
    }

    getter = browser_map.get(browser_name.lower())
    if not getter:
        return {}

    try:
        cookies = getter(["google.com"])
        return extract_psid_credentials_from_cookie_list(filter_google_auth_cookies(list(cookies)))
    except Exception:
        return {}


def get_gemini_credentials() -> Tuple[Optional[str], Optional[str], Optional[str], str]:
    """
    Lấy thông tin đăng nhập Gemini Web theo thứ tự ưu tiên an toàn:
    1. Tự động trích xuất cookie tươi từ trình duyệt (edge, firefox, chrome, brave, opera, vivaldi)
       khi `GEMINI_AUTO_BROWSER_COOKIES=true` (mặc định).
    2. Dự phòng: Biến môi trường (.env hoặc OS environment:
       `GEMINI_SECURE_1PSID`, `GEMINI_SECURE_1PSIDTS`, `GEMINI_SECURE_1PSIDCC`)
       khi không tìm thấy cookie trình duyệt hoặc đặt `GEMINI_AUTO_BROWSER_COOKIES=false`.

    Trả về tuple: (psid, psidts, psidcc, source_description)
    """
    # 1. Tự động quét trình duyệt nếu bật GEMINI_AUTO_BROWSER_COOKIES (mặc định là True)
    auto_enabled = os.getenv("GEMINI_AUTO_BROWSER_COOKIES", "true").lower() in ["1", "true", "yes"]
    preferred_browser = os.getenv("GEMINI_PREFERRED_BROWSER", "edge").lower()

    if auto_enabled and HAS_ROOKIEPY:
        browsers_to_try = (
            ([preferred_browser] if preferred_browser in SUPPORTED_BROWSERS else [])
            + [b for b in SUPPORTED_BROWSERS if b != preferred_browser]
        )
        for b in browsers_to_try:
            cookies = extract_cookies_from_browser(b)
            psid = cookies.get("__Secure-1PSID")
            psidts = cookies.get("__Secure-1PSIDTS")
            psidcc = cookies.get("__Secure-1PSIDCC")
            if psid and psidts:
                return psid, psidts, psidcc, f"Tự động trích xuất từ trình duyệt {b.upper()}"

    # 2. Dự phòng: Kiểm tra biến môi trường (.env hoặc OS environment)
    env_psid = os.getenv("GEMINI_SECURE_1PSID", "").strip()
    env_psidts = os.getenv("GEMINI_SECURE_1PSIDTS", "").strip()
    env_psidcc = os.getenv("GEMINI_SECURE_1PSIDCC", "").strip()

    if env_psid:
        return env_psid, env_psidts or None, env_psidcc or None, "Cấu hình thủ công (.env/Environment Variables)"

    return None, None, None, "Không tìm thấy Cookie đăng nhập Gemini"


def get_default_model() -> str:
    """Trả về model mặc định được cấu hình."""
    return os.getenv("GEMINI_DEFAULT_MODEL", "gemini-4")


def get_default_extended_thinking() -> bool:
    """
    Trả về chế độ suy nghĩ mở rộng mặc định (Extended Thinking / High reasoning).
    Mặc định luôn là True (Gemini 4 High).
    """
    val = os.getenv("GEMINI_EXTENDED_THINKING", "true").lower()
    return val in ["1", "true", "yes", "high", "on"]


def get_proxy() -> Optional[str]:
    """Trả về proxy nếu có."""
    proxy = os.getenv("GEMINI_PROXY", "").strip()
    return proxy if proxy else None

