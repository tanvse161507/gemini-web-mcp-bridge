# Hướng Dẫn Tích Hợp Model Gemini 4 Cho Antigravity

Dự án này tích hợp trực tiếp mô hình **Gemini 4 High (Gemini 4 Argon kèm Extended Thinking)** từ Google Gemini Web ([gemini.google.com/app](https://gemini.google.com/app)) vào Antigravity IDE và Antigravity CLI (`agy`).

## ⚠️ Nguyên Tắc Hoạt Động (Mandatory Rule)
1. **Phân biệt 2 tầng model:**
   - **Primary Model (Cửa sổ chat IDE):** Là model được chọn trên giao diện Antigravity (như Gemini 3.8 Flash, Claude Sonnet 4.6) - đóng vai trò điều phối tác vụ và gọi công cụ.
   - **Gemini 4 High Model (Web Engine):** Là mô hình chuyên gia thế hệ mới nhất từ tài khoản Google Gemini Web với suy luận sâu mở rộng (Extended Thinking), hoạt động qua MCP Server `gemini-web`.
2. **Tự động ủy quyền cho Gemini 4 High & Ghim cứng đúng phiên làm việc:**
   - Khi người dùng hỏi ý kiến, yêu cầu giải quyết bài toán phức tạp, mở bảng Gemini Web, hoặc muốn có phản hồi từ Gemini 4 / Gemini Web, Agent **BẮT BUỘC** truyền `conversation_id="<current-conversation-id>"` (lấy từ `<user_information>` của phiên hiện tại) và `workspace_dir` (nếu đang mở workspace) vào `gemini_web_panel`, `gemini_web_ask`, hoặc `gemini_web_chat`.
   - Việc truyền đúng `conversation_id` giúp Gemini Web đọc hiểu chính xác `transcript.jsonl`, artifacts, steps và workspace của **riêng phiên đó** ở chế độ **chỉ-đọc (read-only)**, tuyệt đối không đọc nhầm phiên khác.
3. **Lệnh Rút Gọn `/kg4` và `/g4` (Slash Command):**
   - Khi prompt người dùng bắt đầu bằng `/kg4`, `/g4`, `"""/kg4"""`, `"""/g4"""`, hoặc `kg4:`, `g4:` (ví dụ `/kg4 giải bài toán này...`), Agent **BẮT BUỘC** trích xuất toàn bộ câu hỏi đằng sau, lập tức gọi `gemini_web_ask(prompt=query, model="gemini-4", extended_thinking=True, conversation_id="<current-conversation-id>", workspace_dir="<active-workspace-if-any>")` (Gemini 4 High) và trả về kết quả trực tiếp từ Gemini 4 mà không cần câu dẫn rườm rà (không cần giải thích việc chuyển tiếp).

## Các công cụ AI sẵn có:
- **MCP Server `gemini-web`**:
  - `gemini_web_panel(conversation_id, workspace_dir)`: Mở bảng điều khiển & khung chat phụ Gemini Web (ghim cứng đúng phiên Antigravity hiện tại).
  - `gemini_web_ask(prompt, conversation_id, workspace_dir)`: Hỏi đáp trực tiếp với **Gemini 4 High** (mặc định `model="gemini-4"`, `extended_thinking=True`, kèm quyền đọc hiểu chỉ-đọc đúng phiên).
  - `gemini_web_chat(message, session_id, conversation_id, workspace_dir)`: Trò chuyện nhiều lượt có lưu trạng thái cô lập theo phiên với **Gemini 4 High** (`extended_thinking=True`).
  - `gemini_web_deep_research(topic)`: Khởi chạy nghiên cứu chuyên sâu đa nguồn.
  - `gemini_web_account_info()`: Kiểm tra quota và tình trạng tài khoản.
  - `gemini_web_reset_session(session_id, conversation_id)`: Xóa lịch sử phiên chat theo đúng scope.
- **OpenAI Proxy Server**: `http://127.0.0.1:8000/v1` (Model: `gemini-4`, mặc định bật Extended Thinking).

