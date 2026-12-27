# Quickstart 5 Phút — `gemini-web-mcp-bridge`

Lộ trình ngắn gọn nhất để chạy **Gemini Web MCP + Panel UI** bên trong Google Antigravity.

## Bước 1 (1 phút): Đăng nhập Gemini Web trên Firefox
1. Mở **Mozilla Firefox** *(trên Windows 10/11, ưu tiên Firefox vì Chrome/Edge v130+ khóa đọc cookie tự động)*.
2. Truy cập [https://gemini.google.com/app](https://gemini.google.com/app) và đăng nhập (khuyến nghị dùng **tài khoản Google phụ**).
3. Gửi thử 1 tin nhắn bất kỳ để Google cấp đầy đủ cookie phiên (`__Secure-1PSID`, `__Secure-1PSIDTS`).

## Bước 2 (2 phút): Tạo môi trường ảo Python 3.12 & cài thư viện

### Windows (PowerShell)
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

### macOS / Linux
```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -U pip
.venv/bin/python -m pip install -r requirements.txt
```

## Bước 3 (30 giây): Chạy kiểm tra môi trường
```powershell
# Windows
.\.venv\Scripts\python.exe scripts\doctor.py

# macOS / Linux
.venv/bin/python scripts/doctor.py
```
Kiểm tra cả 4 mục đầu không có `[FAIL]` (và mục `[4] Cookie/Auth` báo `found=True`). Script sẽ in sẵn đoạn JSON `mcpServers` đúng với đường dẫn trên máy bạn.

## Bước 4 (1 phút): Kết nối vào Antigravity & mở Panel
1. Trong Antigravity, mở **`...` → `MCP Servers` → `Manage MCP Servers`**.
2. Dán khối `"gemini-web"` vừa in ở Bước 3 (tham khảo [mcp_config.example.json](../mcp_config.example.json)) rồi lưu.
3. Nhấn **Refresh `gemini-web`**.
4. Mở bảng **Gemini Web** từ dấu **`+`** ở Side Pane (hoặc thanh Sidebar bên trái) — xong!

## Lệnh kiểm tra nhanh khi gặp lỗi
- **Kiểm tra unit tests:** `.\.venv\Scripts\python.exe -m unittest discover -s tests -v`
- **Kiểm tra cookie & quota thực tế:** `.\.venv\Scripts\python.exe gemini2anti.py check`
- **Xem hướng dẫn chi tiết & FAQ:** quay lại [README.md](../README.md).
