# Khôi phục bản sao lưu ORCAS VIDEO

Repo này chứa mã nguồn Git bình thường và một gói dữ liệu riêng tư đã mã hóa bằng
AES-256-CBC/PBKDF2:

`private-backup/orcas-sensitive-data-20260723.tar.gz.enc`

## Các bước khôi phục

1. Cài Git và Git LFS, sau đó clone repo private này.
2. Chạy `git lfs pull` để tải gói dữ liệu mã hóa.
3. Cài OpenSSL (bản đi kèm Git for Windows cũng dùng được).
4. Chạy:

   ```powershell
   .\scripts\restore-private-backup.ps1 `
     -Archive .\private-backup\orcas-sensitive-data-20260723.tar.gz.enc `
     -Destination 'C:\src\ORCAS VIDEO'
   ```

5. Nhập mật khẩu backup khi OpenSSL yêu cầu.

Gói mã hóa chứa các file `.env`, metadata triển khai cục bộ, các file dump
PostgreSQL, dữ liệu Excel/SQLite, log, và dữ liệu runtime không thể tái tạo.
Các thư mục dependency/cache có thể cài lại (`node_modules`, virtualenv,
`__pycache__`, `.pytest_cache`) không nằm trong gói.
