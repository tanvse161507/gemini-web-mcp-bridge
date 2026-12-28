# Hướng Dẫn Tích Hợp Model Gemini 4 Cho Antigravity

Dự án này tích hợp trực tiếp mô hình **Gemini 4 High (Gemini 4 Argon kèm Extended Thinking)** từ Google Gemini Web ([gemini.google.com/app](https://gemini.google.com/app)) vào Antigravity IDE và Antigravity CLI (`agy`).

## ⚠️ Nguyên Tắc Hoạt Động (Mandatory Rule)
1. **Phân biệt 2 tầng model:**
   - **Primary Model (Cửa sổ chat IDE):** Là model được chọn trên giao diện Antigravity (như Gemini 3.8 Flash, Claude Sonnet 4.6) - đóng vai trò điều phối tác vụ và gọi công cụ.
   - **Gemini 4 High Model (Web Engine):** Là mô hình chuyên gia thế hệ mới nhất từ tài khoản Google Gemini Web với suy luận sâu mở rộng (Extended Thinking), hoạt động qua MCP Server `gemini-web`.
2. **Tự động ủy quyền cho Gemini 4 High & Ghim cứng đúng phiên làm việc:**
   - Khi người dùng hỏi ý kiến, yêu cầu giải quyết bài toán phức tạp, mở bảng Gemini Web, hoặc muốn có phản hồi từ Gemini 4 / Gemini Web, Agent **BẮT BUỘC** truyền `conversation_id="<current-conversation-id>"` (lấy từ `<user_information>` của phiên hiện tại) và `workspace_dir` (nếu đang mở workspace) vào `gemini_web_panel`, `gemini_web_ask`, hoặc `gemini_web_chat`.
   - Việc truyền đúng `conversation_id` giúp Gemini Web đọc hiểu chính xác `transcript.jsonl`, artifacts, steps và workspace của **riêng phiên đó** ở chế độ **chỉ-đọc (read-only)**, tuyệt đối không đọc nhầm phiên khác.
3. **Lệnh Rút Gọn `/kg4` và `/g4` (Slash Command — Ưu tiên cố định):**
   - Khi prompt người dùng bắt đầu bằng `/kg4`, `/g4`, `"""/kg4"""`, `"""/g4"""`, hoặc `kg4:`, `g4:` (ví dụ `/kg4 giải bài toán này...`), Agent **BẮT BUỘC** trích xuất toàn bộ câu hỏi đằng sau, lập tức gọi `gemini_web_ask(prompt=query, model="gemini-4", extended_thinking=True, conversation_id="<current-conversation-id>", workspace_dir="<active-workspace-if-any>")` (Gemini 4 High) và trả về kết quả trực tiếp từ Gemini 4 mà không cần câu dẫn rườm rà (kể cả khi Pill đang chọn model khác).
4. **Quyền Pill Gemini Web (`pill_permission`) & Ma trận phân bổ lệnh Slash (khi Pill đang bật):**
   - Các lệnh Pill thông thường luôn dùng `model="panel"` (đọc theo cấu hình Panel hiện hành) kèm `conversation_id` và `workspace_dir`; **chỉ `/kg4` giữ `model="gemini-4", extended_thinking=True`**.
   - **3 cấp quyền Pill:**
     - `low` (**Thấp · Tư vấn**): Antigravity chủ trì đọc repo, lập kế hoạch, sửa file, gỡ lỗi và chạy test; chỉ gọi `gemini_web_ask(model="panel")` / `gemini_web_deep_research` khi người dùng yêu cầu, cần nghiên cứu ngoài hoặc lấy ý kiến thứ 2.
     - `medium` (**Trung bình · Đồng dẫn**, mặc định): Với kiến trúc, kế hoạch, refactor nhiều file, gỡ lỗi khó (`/plan`, `/grill-me`, `/boost`), gọi `gemini_web_ask`/`gemini_web_chat` (`model="panel"`) trước khi chốt/sửa file; sửa nhỏ 1 dòng làm trực tiếp.
     - `high` (**Cao · Web chủ trì**): Gemini Web là **Brain**, Antigravity là **Hands**. Không tự suy luận/thiết kế cục bộ cho tác vụ không tầm thường: chỉ đọc dữ liệu thô còn thiếu để cấp sự thật nền, gọi `gemini_web_ask`/`gemini_web_chat` (`model="panel"`), áp dụng đúng patch/bước Web trả về, bắt buộc chạy build/test thật kiểm chứng và gửi lại lỗi thô cho Web nếu thất bại.
   - **Ranh giới năng lực & Ma trận Slash (`command_overrides` trong Pill):**
     - Gemini Web chỉ suy luận, nghiên cứu và đọc **chỉ-đọc** (`SafeSessionReader`); Antigravity giữ toàn quyền ghi/sửa file, chạy shell/build/test và các năng lực host.
     - Tuân theo chế độ phân bổ trong Pill directive (`web_only`, `web_lead`, `hybrid`, `antigravity_lead`, `antigravity_only`):
       - `/kg4`: mặc định `web_only` ở cả 3 cấp (`model="gemini-4"`).
       - `/plan`, `/grill-me`, `/boost`: `low` → `antigravity_lead`, `medium` → `hybrid`, `high` → `web_lead`.
       - `/teamwork`, `/goal`: `low` → `antigravity_only`, `medium`/`high` → `hybrid` (AGY luôn giữ `invoke_subagent`, `send_message`, vòng lặp kiểm chứng).
       - `/learn`: `low` → `antigravity_only`, `medium` → `antigravity_lead`, `high` → `hybrid` (AGY luôn giữ quyền ghi file rule/skill/memory).
       - `/browser`, `/schedule`, `/compact`: **luôn khóa `antigravity_only`** trên mọi cấp quyền.

## Các công cụ AI sẵn có:
- **MCP Server `gemini-web`**:
  - `gemini_web_panel(conversation_id, workspace_dir)`: Mở bảng điều khiển & khung chat phụ Gemini Web (ghim cứng đúng phiên Antigravity hiện tại).
  - `gemini_web_ask(prompt, conversation_id, workspace_dir)`: Hỏi đáp trực tiếp với **Gemini 4 High** (mặc định `model="gemini-4"`, `extended_thinking=True`, kèm quyền đọc hiểu chỉ-đọc đúng phiên).
  - `gemini_web_chat(message, session_id, conversation_id, workspace_dir)`: Trò chuyện nhiều lượt có lưu trạng thái cô lập theo phiên với **Gemini 4 High** (`extended_thinking=True`).
  - `gemini_web_deep_research(topic)`: Khởi chạy nghiên cứu chuyên sâu đa nguồn.
  - `gemini_web_account_info()`: Kiểm tra quota và tình trạng tài khoản.
  - `gemini_web_reset_session(session_id, conversation_id)`: Xóa lịch sử phiên chat theo đúng scope.
- **OpenAI Proxy Server**: `http://127.0.0.1:8000/v1` (Model: `gemini-4`, mặc định bật Extended Thinking).

