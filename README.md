# Hướng Dẫn Cài Đặt và Chạy Ứng Dụng TikTok Manager

Dưới đây là hướng dẫn chi tiết để cài đặt và chạy ứng dụng này trên máy tính của bạn (Localhost).

Hệ thống bao gồm 2 phần:
- **Backend:** Python (FastAPI)
- **Frontend:** React (Vite)

---

## 1. Yêu cầu hệ thống

Trước khi bắt đầu, hãy đảm bảo bạn đã cài đặt các công cụ sau:
- **Python** (phiên bản 3.10 trở lên): [Tải về tại đây](https://www.python.org/downloads/)
- **Node.js** (phiên bản 18 trở lên): [Tải về tại đây](https://nodejs.org/)
- **Git** (nếu cần clone code): [Tải về tại đây](https://git-scm.com/)

---

## 2. Cài đặt Backend

Backend chịu trách nhiệm xử lý logic và kết nối cơ sở dữ liệu.

1.  Mở Command Prompt (cmd) hoặc PowerShell và di chuyển vào thư mục `backend`:
    ```bash
    cd "c:\APP TIKTOK\app\backend"
    ```

2.  Tạo môi trường ảo (Virtual Environment) để quản lý thư viện:
    ```bash
    python -m venv venv
    ```

3.  Kích hoạt môi trường ảo:
    - **Windows (PowerShell):**
      ```bash
      .\venv\Scripts\Activate
      ```
    - **Windows (CMD):**
      ```bash
      venv\Scripts\activate.bat
      ```
    *(Nếu gặp lỗi trên PowerShell, hãy chạy lệnh `Set-ExecutionPolicy Unrestricted -Scope Process` rồi thử lại)*

4.  Cài đặt các thư viện cần thiết:
    ```bash
    pip install -r requirements.txt
    ```

5.  Chạy server backend:
    ```bash
    uvicorn app:app --reload
    ```
    Lúc này backend sẽ chạy tại: `http://127.0.0.1:8000`

---

## 3. Cài đặt Frontend

Frontend là giao diện người dùng.

1.  Mở một cửa sổ Command Prompt/PowerShell **MỚI** (để backend vẫn chạy bên kia) và di chuyển vào thư mục `frontend`:
    ```bash
    cd "c:\APP TIKTOK\app\frontend"
    ```

2.  Điều chỉnh cấu hình API để kết nối với Backend chạy local:
    - Mở file `frontend/App.jsx` bằng Text Editor (Notepad, VS Code...).
    - Tìm dòng 3 và 4:
      ```javascript
      // const API_BASE = "http://127.0.0.1:8000";
      const API_BASE = "https://app-production-3697.up.railway.app";
      ```
    - **Đổi thành:**
      ```javascript
      const API_BASE = "http://127.0.0.1:8000";
      // const API_BASE = "https://app-production-3697.up.railway.app";
      ```
    *(Bước này quan trọng để Frontend gọi đúng Backend trên máy bạn thay vì gọi lên Server online)*

3.  Cài đặt các thư viện:
    ```bash
    npm install
    ```

4.  Chạy ứng dụng frontend:
    ```bash
    npm run dev
    ```

---

## 4. Sử dụng

Sau khi khởi chạy thành công cả 2 cửa sổ (Backend và Frontend):
- Truy cập trình duyệt tại địa chỉ hiển thị trong cửa sổ Frontend (thường là): `http://localhost:5173`
- Bạn có thể bắt đầu sử dụng ứng dụng.

**Lưu ý:**
- Backend hiện tại được cấu hình để kết nối tới database trên đám mây (Railway) theo file `backend/database.py`. Nếu bạn muốn chạy database riêng dưới máy (Local), bạn cần cài PostgreSQL và sửa lại đường dẫn `DATABASE_URL` trong file đó.
