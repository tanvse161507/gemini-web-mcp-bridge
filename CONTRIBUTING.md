# Đóng góp cho `gemini-web-mcp-bridge`

Cảm ơn bạn đã quan tâm và đóng góp cho dự án!

## 1. Cấu trúc chính
- `gemini2anti/` — mã nguồn Python cốt lõi (`mcp_server.py`, `client.py`, `config.py`, `session_context.py`, `transcript_reader.py`, `host_sync.py`, `ui_panel.html`).
- `ui_src/` — mã nguồn giao diện MCP App (`app.js`, `template.html`, `build.mjs`). Sau khi sửa `ui_src/*`, luôn chạy `node build.mjs` để cập nhật bundle `gemini2anti/ui_panel.html`.
- `scripts/doctor.py` — công cụ chẩn đoán môi trường không lộ bí mật cho người mới.
- `tests/` — bộ kiểm thử unit/integration (`unittest`).

## 2. Quy tắc bảo mật bắt buộc trước khi tạo PR
- **Không commit bí mật hoặc dữ liệu cá nhân:** tuyệt đối không đưa `.env`, cookie Google (`__Secure-1PSID*`, `g.a000...`, `sidts-...`), API key, `panel_*.json`, hoặc đường dẫn chứa tên tài khoản cá nhân vào code/tài liệu/test.
- **Fixture giả rõ ràng trong test:** nếu cần kiểm tra regex ẩn secret, dùng chuỗi giả ngắn/dễ nhận biết (ví dụ `fake_secret_token`).
- **Giữ nguyên CSP strict cho UI Panel:** `gemini2anti/ui_panel.html` phải giữ `default-src 'none'`, `connect-src 'none'`, **không** thêm `fetch()`, `XMLHttpRequest`, `<script src=...>`, hoặc CDN ngoài.
- **Cách ly theo phiên:** mọi thao tác đọc transcript/workspace/lịch sử phải khóa đúng `conversation_id`, không fallback chéo sang phiên khác.

## 3. Kiểm tra bắt buộc trước khi gửi Pull Request
```bash
# 1. Nếu có sửa ui_src/, rebuild bundle giao diện
cd ui_src && node build.mjs && cd ..

# 2. Chạy kiểm tra môi trường offline (không lộ bí mật)
.venv/bin/python scripts/doctor.py --offline

# 3. Chạy toàn bộ test suite
.venv/bin/python -m unittest discover -s tests -v
```
*(Trên Windows PowerShell, thay `.venv/bin/python` bằng `.\.venv\Scripts\python.exe` và dùng dấu `;` thay cho `&&`.)*

## 4. Quy ước Commit
Dùng Conventional Commits ngắn gọn: `feat(...)`, `fix(...)`, `docs(...)`, `test(...)`, `chore(...)`.
