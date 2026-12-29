# gemini-web-mcp-bridge

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-brightgreen.svg)](https://www.python.org/)
[![MCP App UI](https://img.shields.io/badge/MCP%20App-Offline%20UI%20Panel-purple.svg)](gemini2anti/ui_panel.html)
[![Gemini Web](https://img.shields.io/badge/Gemini%20Web-Live%20Streaming-orange.svg)](https://gemini.google.com/app)

Cầu nối mã nguồn mở (**MCP Server + Giao diện Panel bản địa**) kết nối trực tiếp **Google Gemini Web** ([gemini.google.com/app](https://gemini.google.com/app)) với **Google Antigravity** (App, IDE, CLI `agy`) và mọi MCP Client tương thích.

> **Tương thích ngược:** Repository giữ nguyên tên package Python `gemini2anti` và toàn bộ điểm khởi chạy cũ (`run_mcp.py`, `run_proxy.py`, `gemini2anti.py`, `install_gemini_antigravity.py`, `ket_noi_gemini_antigravity.bat/.sh`) từ **`McpGemini2Antigravity`** để các cấu hình hiện hữu không bị gãy.

---

## English Summary

**`gemini-web-mcp-bridge`** turns your authenticated [Google Gemini Web](https://gemini.google.com/app) session into a local **Model Context Protocol (MCP)** server with an offline, strict-CSP **MCP App UI Panel** (`gemini2anti/ui_panel.html`).

- **Strict per-session isolation (read-only):** Reads only the pinned Antigravity conversation's `transcript.jsonl`, artifacts, step outputs, workspace files, and git status/diff — with secret redaction and sandbox protections.
- **Unbounded live thinking & streaming:** Streams `Thinking Xs`, read-only tool badges, and Markdown prose in real time via async start/poll/cancel MCP jobs (`0.9s` polling, idempotency keys, circuit breaker fallback for stalled upstream models).
- **Web-native chat controls:** Per-message **Undo (`↶`)**, **Inline Edit & Resend (`✎`)**, **Retry (`↻`)** with exact `ChatSession` checkpoint rollback, **`+ New`** thread archiving, and a **History Drawer** with local multi-thread + remote `gemini.google.com/app` read/delete sync.
- **Zero-secret onboarding:** Run `python scripts/doctor.py` to check Python, dependencies, UI bundle CSP, and cookie readiness without printing any secret.
- **Built-in OpenAI-Compatible 0-Token Bridge (`v0.2.0+`):** Automatically serves `http://127.0.0.1:8781/v1` (`/health`, `/v1/models`, `/v1/chat/completions` with streaming thinking deltas & tool calls) alongside the MCP server — or standalone via `python -m gemini2anti.openai_server` — so [`antigravity-add-model`](https://github.com/tanvse161507/antigravity-add-model) (`v2.3.0+`) can pick Gemini Web models directly inside Antigravity's native model picker with zero API fees! (Set `GEMINI_WEB_OPENAI_BRIDGE=0` to disable auto-start, or `GEMINI_WEB_OPENAI_TOKEN` to require bearer auth.)
- **Confirm-First New-Session Handover Context Guard (`v0.3.2+`):** Tracks active context usage since the last `SYSTEM:CHECKPOINT` (hybrid exact `input_tokens + cache_read_tokens` plus delta), displays a live `Ngữ cảnh AGY: XX%` pill in the panel, and offers a confirm-first **1-click handover to a fresh 0%-bloat conversation** via `_meta: {"com.google.antigravity/message": {"target": "new"}}`, deep-cloning `summary_state` + workspace roots so continuity survives even after deleting the old Antigravity session.
- **Gemini Web Pill Permission Tiers & Compact Pill Mode:** Controls how reasoning ("Brain") and execution ("Hands") are split across `low` (Advisory), `medium` (Balanced Co-Reasoning), and `high` (Web-Leads-Reasoning) with a 10-command Slash-Command Allocation Matrix, hard capability locks, and **Compact Pill Mode** cutting passive Antigravity Pill tokens by ~40–50% while preserving full reasoning quality.
- **Shared Memory Store + Monotonic `rev` + Lazy Delta Pull (`gemini_web_sync_memory`):** Enables true two-way coordination between Gemini Web Panel and Antigravity with zero wasted Antigravity tokens — 0 extra Pill characters when synced, a ~15–22 token `[WebSync]` signal only when unread Panel turns exist, on-demand `delta` / `full_turn` / `search` pulling, echo suppression, and automatic inheritance across handover or `conversation://<old_cid>` references.
- **Second-Brain Runtime Awareness & Antigravity-First Quota Optimization:** Feeds Gemini Web real verified local Antigravity runtime telemetry (Step-0 `<USER_SETTINGS_CHANGE>` & `PLANNER_RESPONSE.model`, `conversation_summaries.db` `RUNNING`/`IDLE` state, exact context window remaining, and session token consumption without fabricating hidden account quotas), keeping full reasoning power on Gemini Web while recommending Antigravity host downgrade (`Gemini Helium Medium` / `Hydrogen Medium`) when heavy AGY models are unnecessary.

---

## Kiến trúc hệ thống

```mermaid
flowchart LR
    AG["Antigravity Host (IDE / App / CLI)"] <-->|"MCP stdio + MCP App ui://"| MCP["gemini2anti/mcp_server.py"]
    UI["Panel UI (gemini2anti/ui_panel.html)\nCSP strict: connect-src 'none'"] <-->|"App-only tools (0 external requests)"| MCP
    MCP --> CTX["session_context.py + transcript_reader.py\n(Chỉ-đọc, cách ly từng phiên, ẩn secret)"]
    MCP --> SYNC["host_sync.py\n(Gợi ý model/sidebar 1 chiều)"]
    MCP --> CL["gemini2anti/client.py\n(Circuit Breaker, Live Stream, Checkpoints, History)"]
    CFG["gemini2anti/config.py\n(Tự nạp cookie Firefox / .env)"] --> CL
    CL <-->|"HTTPS StreamGenerate / batchexecute"| GWEB["gemini.google.com/app"]
```

| Thành phần | Vai trò chính |
| :--- | :--- |
| `gemini2anti/mcp_server.py` | MCP Server stdio: cung cấp công cụ cho model (`gemini_web_ask`, `gemini_web_chat`, `gemini_web_sync_memory`, `gemini_web_deep_research`, `gemini_web_account_info`, `gemini_web_reset_session`) và các tool nội bộ cho Panel UI (`app_start_direct_chat`, `app_poll_direct_chat`, `app_cancel_direct_chat`, `app_revert_chat`, `app_new_chat_thread`, `app_select_chat_thread`, `app_delete_chat_thread`, `app_clear_chat_history`, `app_remote_history`, `app_copy_clipboard`, ...). |
| `gemini2anti/web_context_budget.py` | Kiến trúc 5 lớp ngữ cảnh: tách nháp JSON công cụ, nén echo lặp, cuộn Epoch 75%, sổ tay phiên chung và **Shared Memory Store** (`panel_shared_memory.json`) với con trỏ `rev` tăng đơn điệu + Lazy Delta Pull (`delta`/`full_turn`/`search`), clone độc lập khi Handover/xóa phiên cũ. |
| `gemini2anti/client.py` | Quản lý `GeminiClient`, circuit breaker theo `(account_hash, model)`, streaming không cắt timeout suy nghĩ, cô lập metadata theo từng lần thử, checkpoint `[cid, rid, rcid]`, lưu tùy chọn phân quyền Pill (`pill_permission`, `command_overrides`), lịch sử đa luồng (`panel_chats_history.json`) và đồng bộ xóa trên `gemini.google.com/app`. |
| `gemini2anti/delegation_policy.py` | Chính sách phân quyền Pill 3 cấp (`low`/`medium`/`high`), ma trận phân bổ 10 lệnh slash, khóa năng lực thực tế và sinh **Compact Pill** kèm tín hiệu `[WebSync: ...]` siêu gọn (`<= 1200` ký tự, 0 token thêm khi đã đồng bộ). |
| `gemini2anti/config.py` | Tự động trích xuất cookie trình duyệt qua `rookiepy` (ưu tiên Firefox trên Windows 10/11) hoặc biến môi trường `.env`. |
| `gemini2anti/session_context.py` | Hộp cát chỉ-đọc (`SafeSessionReader`) cho artifact, step log, file workspace, tìm kiếm văn bản và `git status/diff`, tự chặn `.env`/key/`panel_*.json`/symlink thoát workspace. |
| `gemini2anti/transcript_reader.py` | Đọc `transcript.jsonl` theo đúng `conversation_id`, từ chối subagent, nén echo cho `gemini_web_ask`/`chat`/`sync_memory` và tự ẩn token nhạy cảm (`redact_secrets`). |
| `gemini2anti/host_sync.py` | Đồng bộ chỉ-đọc trạng thái thời gian thực cho **Bộ não thứ 2**: nhận diện model từ `PLANNER_RESPONSE` & Step-0 `<USER_SETTINGS_CHANGE>`, trạng thái `RUNNING`/`IDLE` từ `conversation_summaries.db`, đo ngữ cảnh chuẩn `exact_plus_delta` và cây sidebar Projects/Conversations. |
| `ui_src/` → `gemini2anti/ui_panel.html` | Giao diện MCP App đóng gói thành 1 file HTML duy nhất bằng `esbuild` (`connect-src 'none'`, 0 tải mạng ngoài, tự ăn theme sáng/tối của Antigravity). |
| `scripts/doctor.py` | Kiểm tra nhanh Python, thư viện, bundle UI, cookie (chỉ báo `True/False`, không lộ bí mật) và in mẫu `mcpServers`. |

---

## 1. Tải về

### Cách A — Clone bằng Git (khuyến nghị)
```bash
git clone https://github.com/tanvse161507/gemini-web-mcp-bridge.git
cd gemini-web-mcp-bridge
```

### Cách B — Tải file ZIP
Nhấn **Code → Download ZIP** trên GitHub, giải nén vào thư mục bất kỳ (ví dụ `C:\Tools\gemini-web-mcp-bridge` trên Windows hoặc `~/tools/gemini-web-mcp-bridge` trên macOS/Linux).

> **Bắt đầu nhanh trong 5 phút:** Xem [docs/QUICKSTART.md](docs/QUICKSTART.md).

---

## 2. Cài đặt từng bước (dành cho người mới)

### Yêu cầu
- **Python 3.12** (khuyến nghị; hỗ trợ `3.11+`, tránh `3.14+` vì một số wheel `rookiepy`/`curl_cffi` có thể chưa sẵn sàng).
- **Mozilla Firefox** đã đăng nhập [https://gemini.google.com/app](https://gemini.google.com/app) *(trên Windows 10/11, Chrome/Edge v130+ bật App-Bound Encryption khóa đọc cookie tự động nên Firefox ổn định nhất)*.
- *(Tùy chọn, chỉ khi tự sửa giao diện `ui_src/`)*: Node.js 18+.

### Windows (PowerShell)
```powershell
# 1. Tạo môi trường ảo Python 3.12 (dùng uv hoặc py -3.12)
py -3.12 -m venv .venv
# hoặc nếu dùng uv:
# uv venv --python 3.12 .venv

# 2. Cài đặt thư viện
.\.venv\Scripts\python.exe -m pip install -U pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# 3. Kiểm tra môi trường (không lộ cookie/token)
.\.venv\Scripts\python.exe scripts\doctor.py
```

### macOS / Linux
```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -U pip
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/doctor.py
```

### (Tùy chọn) Bộ cài 1-Click kế thừa
- **Windows:** chạy đúp `ket_noi_gemini_antigravity.bat`
- **macOS / Linux:** `chmod +x ket_noi_gemini_antigravity.sh && ./ket_noi_gemini_antigravity.sh`

---

## 3. Kích hoạt, đồng bộ Cookie & kết nối Antigravity

### Bước 1: Đăng nhập Gemini Web
Mở **Firefox**, đăng nhập [https://gemini.google.com/app](https://gemini.google.com/app) bằng **tài khoản Google phụ** (xem mục Khuyến nghị an toàn bên dưới) và gửi thử 1 tin nhắn để Google cấp đủ cookie `__Secure-1PSID` và `__Secure-1PSIDTS`.

*(Tùy chọn)* Sao chép `.env.example` thành `.env` nếu bạn muốn tùy chỉnh trình duyệt ưu tiên, model mặc định hoặc proxy mạng. Tuyệt đối **không commit** file `.env`.

### Bước 2: Chạy kiểm tra & lấy JSON cấu hình
Chạy `scripts/doctor.py` — ở mục `[5]`, script sẽ in sẵn đoạn JSON `mcpServers` đã điền đúng đường dẫn máy bạn:
```json
{
  "mcpServers": {
    "gemini-web": {
      "command": "<PATH_TO_REPO>/.venv/Scripts/python.exe",
      "args": ["<PATH_TO_REPO>/run_mcp.py"],
      "env": {
        "PYTHONIOENCODING": "utf-8"
      }
    }
  }
}
```
*(Mẫu tham khảo đầy đủ có chú thích nằm trong [mcp_config.example.json](mcp_config.example.json)).*

### Bước 3: Dán vào Antigravity & mở Panel
1. Mở **Antigravity** → **`...` (Additional Options) → `MCP Servers` → `Manage MCP Servers`** → dán khối `"gemini-web"` ở trên rồi lưu.
2. Bấm **Refresh / Restart `gemini-web`**.
3. Mở bảng **Gemini Web** ở Side Pane (bấm dấu **`+`** → chọn **Gemini Web**) hoặc ở thanh Sidebar bên trái.
4. *(Tùy chọn)* Trong khung chat Antigravity chính, dùng lệnh **`/kg4 <câu hỏi>`** để Agent gọi `gemini_web_ask` theo ngữ cảnh phiên hiện tại.

---

## 4. Hướng dẫn sử dụng Giao diện Gemini Web Panel

- **Ghim phiên & cách ly dữ liệu:** Thanh `#short_id` trên cùng hiển thị đúng phiên Antigravity đang liên kết. Gemini Web chỉ đọc chỉ-đọc transcript, artifact và workspace của phiên đó. Bấm biểu tượng thư mục để mở **Context Inspector** hoặc gõ **`@`** trong ô nhập để đính kèm file/artifact/step.
- **Suy luận trực tiếp giống Antigravity:** Khi gửi câu hỏi, panel hiển thị khối **`Thinking Xs`** (giữ nguyên trạng thái đóng/mở), chip các nguồn chỉ-đọc đã tra cứu và Markdown stream sống — **không cắt timeout 45s**. Có nút **Dừng** để ngắt ngay giữa chừng.
- **Hoàn tác / Sửa / Thử lại từng tin nhắn:** Dưới mỗi tin nhắn bạn gửi có **`↶ Hoàn tác`** (cắt từ tin đó và đưa nguyên văn + `@` đính kèm về ô nhập) và **`✎ Sửa`** (chỉnh sửa trực tiếp tại chỗ rồi gửi lại); dưới mỗi phản hồi của Gemini có **`↻ Thử lại`**.
- **`+ Mới` & `Lịch sử` (thay cho `/compact`):**
  - Bấm **`+ Mới`** để lưu đoạn chat hiện tại vào Lịch sử và bắt đầu đoạn mới gọn nhẹ (vẫn giữ kết nối với phiên Antigravity).
  - Bấm biểu tượng **Lịch sử** để mở 2 tab:
    - **`Phiên hiện tại`:** tìm kiếm, mở lại đoạn chat cũ (khôi phục cả checkpoint `[cid, rid, rcid]`), xóa lẻ hoặc xóa toàn bộ (xác nhận **2 lần bấm** an toàn, tùy chọn xóa đồng bộ trên `gemini.google.com/app`).
    - **`Trên Gemini Web`:** tải danh sách, xem trước (ẩn secret) và xóa lẻ/hàng loạt cuộc trò chuyện trực tiếp trên tài khoản Google Web.
- **Sao chép & Chuyển Agent:** Nút **Copy** có fallback qua clipboard hệ điều hành (vượt chặn sandbox iframe), nút **Gửi Agent ghi file** đẩy thẳng kết quả về Agent chính để áp dụng vào dự án.
- **Gắn Pill vào ô chat & Phân quyền Brain / Hands (`#settingsPopover`):**
  - Mở **Cài đặt** (biểu tượng thanh trượt trên thanh trên cùng) → bật **Gắn pill Gemini Web vào ô chat** để đồng bộ chỉ thị vào khung chat chính của Antigravity (thanh trên cùng sẽ hiện huy hiệu **`Pill: Thấp` / `Pill: Trung` / `Pill: Cao`**).
  - **3 cấp quyền Pill (`pill_permission`):**
    1. **`low` (`Thấp · Tư vấn`):** Antigravity chủ trì đọc repo, lập kế hoạch, sửa file, gỡ lỗi và chạy test; chỉ gọi `gemini_web_ask(..., model="panel")` hoặc `gemini_web_deep_research` khi người dùng yêu cầu, cần nghiên cứu ngoài hoặc lấy ý kiến thứ 2 (riêng `/kg4` luôn chạy trên Web).
    2. **`medium` (`Trung bình · Đồng dẫn`, mặc định):** Phối hợp theo thế mạnh — Gemini Web xử lý kiến trúc, kế hoạch, code dài và gỡ lỗi khó qua `model="panel"`; Antigravity gom ngữ cảnh, sửa file, chạy shell/test và kiểm chứng. Sửa nhỏ 1 dòng làm trực tiếp trên Antigravity.
    3. **`high` (`Cao · Web chủ trì`):** Gemini Web là **Brain** (chủ trì toàn bộ suy luận, thiết kế, chẩn đoán không tầm thường); Antigravity là **Hands** (chỉ đọc dữ liệu thô còn thiếu để cung cấp sự thật nền, áp dụng đúng patch/bước Web trả về, bắt buộc chạy build/test kiểm chứng và gửi lại lỗi thô cho Web nếu thất bại).
  - **Ranh giới năng lực thực tế (Brain vs Hands):** Gemini Web chỉ có năng lực suy luận, nghiên cứu và đọc **chỉ-đọc** ngữ cảnh phiên (`SafeSessionReader`); Gemini Web **không** thể ghi/sửa/xóa file, chạy lệnh terminal/build/test, điều khiển trình duyệt/DevTools, sinh subagent, đặt cron/timer hay lưu rule/memory của host — mọi quyền thực thi đó thuộc về Antigravity.
  - **Ma trận phân bổ lệnh Slash (`#slashAllocSection` trong `#settingsPopover`):**
    - Mặc định thu gọn dưới tiêu đề **Phân bổ lệnh Slash (10 lệnh)**; bấm để mở rộng xem vai trò từng lệnh theo 5 chế độ: `web_only` (**Web trực tiếp**), `web_lead` (**Web chủ trì**), `hybrid` (**Song song**), `antigravity_lead` (**AGY chủ trì**), `antigravity_only` (**AGY độc quyền**).
    - **Ưu tiên model:** Pill thông thường gọi `gemini_web_ask` / `gemini_web_chat` với `model="panel"`; riêng `/kg4` (`/g4`, `kg4:`, `g4:`) luôn giữ `model="gemini-4", extended_thinking=True`.
    - **Tùy chỉnh từng lệnh & Đặt lại:** Các lệnh linh hoạt có `<select>` chọn chế độ hợp lệ hoặc **Mặc định (theo cấp quyền)** (lưu vào `command_overrides` trong `panel_state.json`, giữ nguyên khi đổi cấp quyền cho tới khi chọn lại mặc định hoặc bấm **Đặt lại mặc định**).
    - **Khóa theo năng lực (Capability Locks):** `/browser`, `/schedule`, `/compact` luôn khóa ở `antigravity_only` (không thể ghi đè sang Web); `/teamwork` và `/goal` không thể chuyển sang `web_only`/`web_lead` vì Antigravity cần giữ runtime điều phối subagent và vòng lặp kiểm chứng.

| Lệnh Slash | Chế độ `low` | Chế độ `medium` (Mặc định) | Chế độ `high` | Quyền ghi đè hợp lệ (`allowed_modes`) |
| :--- | :--- | :--- | :--- | :--- |
| `/kg4` (`/g4`, `kg4:`, `g4:`) | `web_only` | `web_only` | `web_only` | `web_only`, `web_lead` *(luôn `model="gemini-4"`)* |
| `/plan` | `antigravity_lead` | `hybrid` | `web_lead` | `web_lead`, `hybrid`, `antigravity_lead` |
| `/grill-me` | `antigravity_lead` | `hybrid` | `web_lead` | `web_lead`, `hybrid`, `antigravity_lead` |
| `/boost` | `antigravity_lead` | `hybrid` | `web_lead` | `web_lead`, `hybrid`, `antigravity_lead` |
| `/teamwork` | `antigravity_only` | `hybrid` | `hybrid` | `hybrid`, `antigravity_lead`, `antigravity_only` |
| `/goal` | `antigravity_only` | `hybrid` | `hybrid` | `hybrid`, `antigravity_lead`, `antigravity_only` |
| `/learn` | `antigravity_only` | `antigravity_lead` | `hybrid` | `hybrid`, `antigravity_lead`, `antigravity_only` |
| `/browser` | `antigravity_only` | `antigravity_only` | `antigravity_only` | `antigravity_only` *(Khóa theo năng lực)* |
| `/schedule` | `antigravity_only` | `antigravity_only` | `antigravity_only` | `antigravity_only` *(Khóa theo năng lực)* |
| `/compact` | `antigravity_only` | `antigravity_only` | `antigravity_only` | `antigravity_only` *(Khóa theo năng lực)* |

---

## 5. Kiểm thử & Khắc phục lỗi thường gặp (FAQ)

### Chạy bộ kiểm thử tự động
```powershell
# Windows PowerShell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# macOS / Linux
.venv/bin/python -m unittest discover -s tests -v
```

### Rebuild giao diện `ui_panel.html` (chỉ khi sửa `ui_src/`)
```bash
cd ui_src
npm install
node build.mjs
```

### Câu hỏi & lỗi thường gặp
| Vấn đề | Nguyên nhân & cách xử lý |
| :--- | :--- |
| **`Không tìm thấy Cookie đăng nhập Gemini`** | Trên Windows, Chrome/Edge v130+ khóa cookie bằng App-Bound Encryption. Hãy đăng nhập `gemini.google.com/app` trên **Firefox**, gửi thử 1 câu hỏi rồi chạy lại `doctor.py`. |
| **`Request timed out` hoặc giao diện cũ** | Sau khi cập nhật code, vào **`...` → `MCP Servers` → Refresh `gemini-web`**, sau đó đóng/mở lại tab **Gemini Web** để nạp bundle `ui_panel.html` mới. |
| **Model `Neon` phản hồi chậm / báo nghẽn upstream** | Khi Google Web tạm treo model `Neon`, circuit breaker sẽ tự chuyển sang **Tự động (`auto`)** + Extended Thinking để không kẹt phiên chat. |
| **Gõ `python` trên Windows mở Microsoft Store** | Không dùng `python` trần — luôn gọi `.\.venv\Scripts\python.exe` hoặc `py -3.12`. |
| **Đổi tên thư mục repo sau khi đã kết nối** | Cập nhật lại đường dẫn `command` và `args` trong cấu hình MCP của Antigravity (chạy lại `doctor.py` để lấy snippet mới). |

### Các lệnh CLI bổ trợ (`gemini2anti.py`)
| Lệnh | Mô tả |
| :--- | :--- |
| `python gemini2anti.py check` | Kiểm tra cookie, quota và kết nối thực tế tới Gemini Web |
| `python gemini2anti.py export-env` | Xuất cookie trình duyệt ra file `.env` cục bộ |
| `python gemini2anti.py install-mcp` | Đăng ký nhanh MCP Server vào Antigravity |
| `python gemini2anti.py chat` | Chat trực tiếp với Gemini Web trên Terminal |
| `python gemini2anti.py serve --port 8000` | Chạy OpenAI-compatible Proxy tại `http://127.0.0.1:8000/v1` |

---

## 6. Bảo mật, Lưu ý Điều khoản Google & Giấy phép

- **Bảo mật dữ liệu:** Dự án không lưu mật khẩu Google. Các file nhạy cảm và dữ liệu phiên cục bộ (`.env`, `cookies*`, `*.har`, `panel_*.json`) đều được loại khỏi Git qua `.gitignore`.
- **Lưu ý Điều khoản Dịch vụ (Disclaimer):** `gemini-web-mcp-bridge` là công cụ không chính thức dựa trên phiên đăng nhập web của người dùng. Với mục đích tự động hóa thương mại/sản xuất, hãy dùng API chính thức từ **Google AI Studio** hoặc **Vertex AI**. Khi dùng cá nhân, khuyến nghị **sử dụng tài khoản Google phụ** và tránh spam request dồn dập.
- **Đóng góp:** Xem [CONTRIBUTING.md](CONTRIBUTING.md).
- **Bản quyền & Giấy phép:** Copyright (c) 2026 **Tuấn Anh Nguyễn Văn** — phát hành theo giấy phép **[MIT License](LICENSE)**.
