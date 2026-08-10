# ORCAS VIDEO — Tài liệu bàn giao hệ thống đang vận hành

Cập nhật: 2026-08-10

Tài liệu này dành cho kỹ thuật viên hoặc DevOps tiếp quản ORCAS VIDEO trên máy Windows mới. Nội dung chỉ mô tả các thành phần và chức năng đang được sử dụng trong production.

## 1. Phạm vi bàn giao

Hệ thống production gồm:

1. ORCAS VIDEO frontend
   - React và Vite.
   - Địa chỉ production: https://orcas-video.vercel.app
   - Có thể tiếp tục chạy trên Vercel hoặc build thành frontend Nginx self-host.
2. ORCAS VIDEO backend
   - FastAPI.
   - Xác thực JWT và phân quyền theo tài khoản.
   - Cung cấp dữ liệu Dashboard, Trending, Alerts, Predict, Database, Report, Videos, Orders và Manage.
3. PostgreSQL
   - Lưu dữ liệu báo cáo, tài khoản, phân quyền, prediction, alert, media và lịch sử Trending.
4. TikTok Scraper API
   - Node.js, Express, Puppeteer và Chromium.
   - Dùng proxy US và phiên cookie TikTok.
   - Thu thập kênh, video, thumbnail, link video và số liệu tương tác công khai.
5. Cloudflare Tunnel
   - Public backend HTTPS để frontend gọi tới máy self-host.

## 2. Trạng thái production đã xác minh

Trạng thái được kiểm tra trực tiếp ngày 2026-08-10:

| Thành phần | Trạng thái |
|---|---|
| Frontend Vercel | HTTP 200 |
| ORCAS backend | Healthy |
| PostgreSQL | Healthy |
| Predict snapshot | Ready |
| Trending scheduler | Running |
| TikTok Scraper browser | Ready |
| Proxy scraper | Configured |
| CAPTCHA hiện tại | Không bị chặn |
| Số kênh Trending đang quản lý | 92 |
| Số kênh đã quét trong 24 giờ | 92 |

Địa chỉ kiểm tra tại máy chủ:

    http://127.0.0.1:8000/healthz
    http://127.0.0.1:3000/healthz
    https://orcas-video.vercel.app

## 3. Kiến trúc đang chạy

    Người dùng
        |
        v
    ORCAS frontend
        |
        | HTTPS + JWT
        v
    Cloudflare Tunnel
        |
        v
    ORCAS backend :8000
        |                         |
        | SQL                     | API key, Docker network
        v                         v
    PostgreSQL :5432          TikTok Scraper :3000
                                  |
                                  | Proxy US + cookie
                                  v
                               TikTok

Tên container production:

| Container | Vai trò |
|---|---|
| orcas-postgres | PostgreSQL 17 |
| orcas-backend | FastAPI và scheduler |
| tiktok-scraper-api | Puppeteer scraper |
| orcas-cloudflare-tunnel | Public backend HTTPS |

Các container production dùng restart policy unless-stopped.

## 4. Vị trí source hiện tại

| Thành phần | Đường dẫn |
|---|---|
| ORCAS VIDEO | E:\src\ORCAS VIDEO |
| TikTok Scraper | C:\Users\ADMIN\.gemini\antigravity\scratch\tiktok-scraper |
| Dữ liệu phiên scraper khi cài bằng script | ORCAS VIDEO\.runtime\tiktok-scraper-data |
| Script vận hành | ORCAS VIDEO\scripts |

Cấu trúc đề nghị trên máy tiếp quản:

    D:\ORCAS-HANDOVER\
      ORCAS VIDEO\
      tiktok-scraper\
      backups\

Hai thư mục ORCAS VIDEO và tiktok-scraper nên đặt cùng cấp để script setup tự nhận diện đúng đường dẫn.

## 5. Chức năng người dùng đang hoạt động

### 5.1 Đăng nhập và phân quyền

- Đăng ký, đăng nhập và đổi mật khẩu.
- JWT được backend xác thực cho các API nghiệp vụ.
- Admin quản lý tài khoản, seller, shop, creator và quyền truy cập.
- Lead xem và quản lý dữ liệu thuộc nhóm được gán.
- User xem dữ liệu thuộc seller hoặc shop được gán.
- Tài khoản mới được admin phê duyệt trước khi sử dụng dữ liệu production.
- PostgreSQL áp dụng phạm vi dữ liệu theo người dùng.

SECRET_KEY trong file .env phải được giữ nguyên khi chuyển máy để phiên đăng nhập và cơ chế xác thực hoạt động ổn định.

### 5.2 Dashboard

- Hiển thị KPI tổng quan theo khoảng thời gian.
- Tổng hợp hiệu suất seller, shop, creator, product và video.
- Hiển thị dữ liệu video, đơn hàng và xu hướng theo kỳ.
- Hiển thị các cảnh báo cần chú ý.
- Có Daily Insight, Weekly Insight và AI Partner dựa trên dữ liệu ORCAS.

### 5.3 Trending View

- Quản lý danh sách kênh theo nhóm ORCAS, JAGUAR và VIPER.
- Thêm, sửa, bật hoặc tắt kênh theo dõi.
- Quét video mới của từng kênh theo lịch.
- Lưu video ID, tiêu đề, thời gian đăng, product ID, tên sản phẩm và tên kênh.
- Lưu view, like, comment và share tại từng thời điểm quét.
- Hiển thị thumbnail video và mở video TikTok.
- Copy link video.
- Copy tên sản phẩm và link sản phẩm.
- Lọc theo thời gian, nhóm, kênh, từ khóa, video bán hàng và kênh lớn.
- Sắp xếp tăng hoặc giảm theo các cột dữ liệu.
- Phân trang 10, 20, 50 hoặc 100 video.
- Ranking mặc định theo view tăng trong khoảng thời gian đã chọn.
- Mở biểu đồ tăng trưởng riêng cho từng video.

Quy tắc tính view:

- Today dùng cửa sổ 24 giờ gần nhất.
- Các khoảng ngày dùng snapshot đầu kỳ và snapshot cuối kỳ.
- View tăng bằng view cuối kỳ trừ view đầu kỳ.
- Biểu đồ 24 giờ dùng các mốc theo giờ.
- Biểu đồ 7, 14 và 30 ngày dùng một mốc đại diện cho từng ngày theo US GMT-7.
- Tổng view hiện tại và phần view tăng được lưu tách biệt để tránh nhầm giữa tổng tích lũy và tăng trưởng trong kỳ.

### 5.4 Alerts

- Tổng hợp cảnh báo từ dữ liệu seller, shop và creator.
- Lọc theo loại cảnh báo, mức độ và trạng thái.
- Theo dõi trạng thái active, resolved và dismissed.
- Hiển thị thời hạn xử lý và countdown.
- Quyền thao tác được giới hạn theo vai trò tài khoản.

### 5.5 Predict

- Tạo prediction Push, Test hoặc Ignore từ dữ liệu video.
- Lọc theo seller, shop, creator, ngày và bottleneck.
- Lưu snapshot kết quả prediction trong PostgreSQL.
- Admin có thể refresh prediction.
- Trạng thái model và phiên bản dữ liệu có trong health check.

### 5.6 Database

- Import báo cáo video TikTok.
- Kiểm tra shop và ngày đã có dữ liệu trước khi import.
- Theo dõi tình trạng dữ liệu theo ngày, shop và creator.
- Xem dữ liệu gốc đã import.
- Admin có thể xóa dữ liệu theo phạm vi được chọn.

### 5.7 Report

- KPI tổng hợp theo seller, shop, creator và khoảng ngày.
- Danh sách chi tiết product và video.
- Copy tên sản phẩm không kèm product ID.
- Copy link sản phẩm và link video.
- Xem analytics của product hoặc video.
- Xem biểu đồ tăng trưởng từ dữ liệu lịch sử.
- Export báo cáo Excel.

### 5.8 Videos và Orders

- Xem Detail và Total.
- Nhóm dữ liệu theo ngày, shop và creator.
- Tìm kiếm, lọc và sắp xếp dữ liệu.
- Xem số liệu video và đơn hàng đã import.

### 5.9 Manage

- Quản lý shop.
- Quản lý creator hoặc account.
- Quản lý user.
- Gán seller và thành viên nhóm.
- Cập nhật trạng thái active hoặc die.
- Phê duyệt tài khoản.

### 5.10 AI Partner

- Chat với dữ liệu ORCAS ngay trong giao diện.
- Nhận câu hỏi được chuyển từ Dashboard và các panel analytics.
- Daily Insight và Weekly Insight được dùng lại trong ngày để giữ kết quả ổn định.

## 6. Cơ chế thu thập TikTok

### 6.1 Trending scheduler

- Scheduler nằm trong ORCAS backend.
- TRENDING_BOT_ENABLED bật lịch quét.
- Chu kỳ mặc định là 900 giây.
- Mỗi lượt xử lý tối đa 24 kênh.
- Với 92 kênh hiện tại, hệ thống hoàn thành một vòng lấy mẫu trong khoảng một giờ.
- Mỗi video được ghi snapshot view, like, comment và share vào PostgreSQL.
- Backfill lịch sử kênh chạy dần và tiếp tục qua các lượt quét.

Chỉ ORCAS backend chạy scheduler kênh. Trong TikTok Scraper giữ:

    TIKTOK_CHANNEL_SCHEDULER_ENABLED=false

### 6.2 Bảo vệ proxy và cookie

- Backend gửi tối đa 3 tác vụ scraper trong một batch.
- Delay giữa các batch là 2 đến 3 giây.
- Khi scraper phát hiện CAPTCHA, batch hiện tại dừng để bảo vệ cookie.
- Proxy, cookie và browser session được giữ trong scraper.
- Cookies được lưu bền vững tại thư mục gắn vào /data.

### 6.3 Video và thumbnail

- Scraper lấy title, coverUrl và videoUrl.
- Thumbnail video được hiển thị trong Trending, Report và danh sách video.
- Video có thể được chuẩn bị trước bằng hàng đợi prefetch.
- Media đã lấy thành công được backend lưu cache để giảm số request tới TikTok.

## 7. Dữ liệu được lưu

Các nhóm dữ liệu chính trong PostgreSQL:

- tiktok_videos: dữ liệu báo cáo video đã import.
- shops, sellers và creators.
- users, lead_members và dữ liệu xác thực.
- prediction_state và prediction_results.
- trending_channels.
- trending_videos.
- trending_video_snapshots.
- media_assets.
- alert_events và trạng thái cảnh báo của người dùng.
- audit_logs.
- dữ liệu AI insight và feedback.

Dữ liệu lịch sử Trending nằm trong trending_video_snapshots. Khi chuyển máy phải khôi phục PostgreSQL dump để giữ nguyên lịch sử tăng trưởng video.

## 8. Port production

| Port host | Service | Cách dùng |
|---|---|---|
| 5433 | PostgreSQL | Quản trị tại máy chủ |
| 8000 | ORCAS backend | Local; public qua Cloudflare Tunnel |
| 3000 | TikTok Scraper | Chỉ 127.0.0.1 và Docker network |
| 8080 | Frontend Nginx | Dùng khi chọn full self-host |

Không mở trực tiếp port 3000 hoặc 5433 ra Internet.

## 9. Gói dữ liệu phải chuyển giao

### Source

- Thư mục ORCAS VIDEO.
- Thư mục tiktok-scraper.
- Private repository tương ứng nếu công ty dùng Git.

### Dữ liệu

- PostgreSQL dump định dạng custom.
- Thư mục ORCAS VIDEO\.runtime\tiktok-scraper-data.
- File cookies.json hiện hành.
- Dữ liệu channel-history trong thư mục scraper data.

### Tài khoản và secrets

Chuyển riêng bằng password manager hoặc secret vault:

- File ORCAS VIDEO\.env.
- File tiktok-scraper\.env.
- Tài khoản hoặc quyền Vercel project orcas-video.
- Tài khoản hoặc quyền Cloudflare.
- Proxy host, port, username và password.
- TIKTOK_SCRAPER_API_KEY.
- PostgreSQL password và app database password.
- SECRET_KEY.
- GEMINI_API_KEY đang sử dụng.
- Tài khoản admin ORCAS.

Không đưa file .env, cookies.json hoặc database dump vào repository public.

## 10. Chuẩn bị máy Windows mới

Cài đặt:

1. Windows 10 hoặc 11 64-bit.
2. Docker Desktop với WSL2.
3. Git.
4. PowerShell 5.1 trở lên.
5. Node.js khi tiếp tục deploy frontend lên Vercel.

Kiểm tra Docker:

    docker version
    docker compose version
    docker info

## 11. Thiết lập file môi trường

### 11.1 ORCAS VIDEO\.env

Các giá trị phải có:

- COMPOSE_PROJECT_NAME=orcasvideo
- POSTGRES_USER
- POSTGRES_PASSWORD
- POSTGRES_DB
- APP_DB_USER
- APP_DB_PASSWORD
- SECRET_KEY
- FRONTEND_BASE_URL
- CORS_ORIGINS
- CLOUDFLARE_PUBLIC_URL
- ORCAS_BACKUP_DIR
- TIKTOK_SCRAPER_BASE_URL=http://tiktok-scraper-api:3000
- TIKTOK_SCRAPER_API_KEY
- TRENDING_BOT_ENABLED=1

Giữ nguyên:

    MEDIA_CRAWLER_MAX_CONCURRENCY=3
    MEDIA_CRAWLER_BATCH_SIZE=3
    MEDIA_CRAWLER_BATCH_DELAY_MIN_SECONDS=2
    MEDIA_CRAWLER_BATCH_DELAY_MAX_SECONDS=3

### 11.2 tiktok-scraper\.env

Các giá trị phải có:

- API_KEY
- TIKTOK_PROXY_HOST
- TIKTOK_PROXY_PORT
- TIKTOK_PROXY_USERNAME
- TIKTOK_PROXY_PASSWORD
- TIKTOK_CHANNEL_SCHEDULER_ENABLED=false

API_KEY của scraper phải giống hoàn toàn TIKTOK_SCRAPER_API_KEY của ORCAS.

## 12. Cài đặt trên máy mới

### 12.1 Chép source

    D:\ORCAS-HANDOVER\ORCAS VIDEO
    D:\ORCAS-HANDOVER\tiktok-scraper
    D:\ORCAS-HANDOVER\backups\orcas-latest.dump

### 12.2 Chép phiên TikTok

Chép dữ liệu phiên vào:

    D:\ORCAS-HANDOVER\ORCAS VIDEO\.runtime\tiktok-scraper-data

File cookie được đặt tại:

    D:\ORCAS-HANDOVER\ORCAS VIDEO\.runtime\tiktok-scraper-data\cookies.json

### 12.3 Chạy setup lần đầu

Mở PowerShell tại thư mục ORCAS VIDEO:

    cd "D:\ORCAS-HANDOVER\ORCAS VIDEO"

Nếu chưa có .env, script tạo file từ .env.example và dừng để người vận hành điền secrets:

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\setup-selfhost-handover.ps1" -Mode Install -TikTokScraperPath "D:\ORCAS-HANDOVER\tiktok-scraper"

Điền đầy đủ hai file .env rồi chạy lệnh cài đặt có restore database.

### 12.4 Tiếp tục dùng frontend Vercel

Đăng nhập và link đúng project:

    cd "D:\ORCAS-HANDOVER\ORCAS VIDEO\frontend"
    npx vercel login
    npx vercel link --project orcas-video

Sau đó cài backend, scraper, database và automation:

    cd "D:\ORCAS-HANDOVER\ORCAS VIDEO"
    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\setup-selfhost-handover.ps1" -Mode Install -TikTokScraperPath "D:\ORCAS-HANDOVER\tiktok-scraper" -RestoreDump "D:\ORCAS-HANDOVER\backups\orcas-latest.dump" -ForceRestore -FrontendMode Vercel -RegisterAutomation

Khởi động public backend và đồng bộ Vercel:

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\start-production-stack.ps1"

### 12.5 Full self-host frontend

Chuẩn bị domain HTTPS cho backend, sau đó chạy:

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\setup-selfhost-handover.ps1" -Mode Install -TikTokScraperPath "D:\ORCAS-HANDOVER\tiktok-scraper" -RestoreDump "D:\ORCAS-HANDOVER\backups\orcas-latest.dump" -ForceRestore -FrontendMode SelfHost -PublicApiUrl "https://api.company-domain.com"

Frontend Nginx chạy tại:

    http://127.0.0.1:8080

Cloudflare Tunnel có thể public frontend và backend bằng hai hostname của công ty.

## 13. Lệnh vận hành

### Xem trạng thái

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\setup-selfhost-handover.ps1" -Mode Status

### Khởi động

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\setup-selfhost-handover.ps1" -Mode Start

Với frontend Vercel và Cloudflare recovery:

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\start-production-stack.ps1"

### Dừng an toàn

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\setup-selfhost-handover.ps1" -Mode Stop

Lệnh Stop chỉ dừng container, không xóa volume PostgreSQL.

### Xem container

    docker ps

### Xem log

    docker logs --tail 200 orcas-backend
    docker logs --tail 200 tiktok-scraper-api
    docker logs --tail 200 orcas-postgres
    docker logs --tail 200 orcas-cloudflare-tunnel

## 14. Backup và restore

### Tạo backup

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\backup-prod.ps1"

Script:

- Dùng pg_dump định dạng custom.
- Kiểm tra dump bằng pg_restore --list.
- Lưu ngoài Git working tree.
- Giữ backup theo số ngày cấu hình.

Biến môi trường:

    ORCAS_BACKUP_DIR=D:\ORCAS-HANDOVER\backups
    ORCAS_BACKUP_RETENTION_DAYS=14

### Restore

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\restore-prod.ps1" -DumpPath "D:\ORCAS-HANDOVER\backups\orcas-latest.dump" -Force

Sau restore:

    powershell.exe -ExecutionPolicy Bypass -File ".\scripts\setup-selfhost-handover.ps1" -Mode Start

## 15. Deploy frontend Vercel

Tại thư mục frontend:

    npm ci
    npm run build
    npx vercel deploy --prod --yes

URL production:

    https://orcas-video.vercel.app

Sau deploy kiểm tra:

1. Đăng nhập.
2. Mở Dashboard.
3. Mở Trending View.
4. Đổi số dòng 10 sang 20 rồi về 10.
5. Mở biểu đồ tăng trưởng một video.
6. Mở Report và copy tên hoặc link sản phẩm.

## 16. API vận hành chính

### ORCAS backend

| Method | Path | Chức năng |
|---|---|---|
| GET | /healthz | Trạng thái toàn hệ thống |
| POST | /auth/login | Đăng nhập |
| GET | /auth/me | Tài khoản hiện tại |
| POST | /videos/import | Import báo cáo |
| GET | /videos/original-summary | Tổng hợp dữ liệu gốc |
| GET | /reports/summary | Report tổng hợp |
| GET | /reports/entity-analytics | Lịch sử entity |
| GET | /reports/export | Export Excel |
| GET | /predict/status | Trạng thái prediction |
| GET | /predict/by-creator | Kết quả prediction |
| GET | /trending/feed | Feed Trending |
| GET | /trending/status | Trạng thái scheduler |
| GET | /trending/videos/{video_id}/history | Lịch sử video |
| GET | /trending/channels | Danh sách kênh |
| POST | /trending/scan | Chạy lượt quét |
| GET | /alerts | Danh sách cảnh báo |
| GET | /ai/insights/daily | Daily hoặc Weekly Insight |
| POST | /ai/chat | AI Partner |

### TikTok Scraper

Các endpoint API dùng X-API-Key:

| Method | Path | Chức năng |
|---|---|---|
| GET | /healthz | Browser, proxy, CAPTCHA và queue |
| GET | /api/video | Title, coverUrl và videoUrl |
| GET | /api/channel | Danh sách video và chỉ số kênh |
| GET | /api/channel/history | Snapshot lịch sử scraper |
| GET | /api/video-file | Phát file video đã cache |
| POST | /api/video-prefetch | Chuẩn bị video |
| GET | /api/video-prefetch/status | Trạng thái prefetch |

## 17. Kiểm tra sau mỗi lần khởi động

1. docker ps hiển thị orcas-postgres, orcas-backend và tiktok-scraper-api đang Up.
2. Backend health trả status ok.
3. Scraper health trả status ok, browserReady true và proxyConfigured true.
4. Frontend mở được trang đăng nhập.
5. Đăng nhập bằng tài khoản admin.
6. Dashboard tải dữ liệu.
7. Trending hiển thị kênh, video, thumbnail và ranking.
8. Predict status là ready.
9. Tạo một database backup mới.

## 18. Lịch bảo trì

Hằng ngày:

- Kiểm tra frontend và hai health endpoint.
- Kiểm tra trạng thái Trending scheduler.
- Kiểm tra backup mới nhất.

Hằng tuần:

- Kiểm tra dung lượng ổ đĩa và Docker.
- Kiểm tra log backend và scraper.
- Kiểm tra tuổi cookie và proxy.
- Thử restore một dump trên môi trường kiểm tra.

Khi thay proxy hoặc cookie:

1. Cập nhật tiktok-scraper\.env hoặc cookies.json.
2. Khởi động lại tiktok-scraper-api.
3. Kiểm tra /healthz.
4. Kiểm tra Trending View sau một lượt scheduler.

## 19. Checklist chuyển quyền sở hữu

- [ ] Source ORCAS VIDEO đã chuyển.
- [ ] Source TikTok Scraper đã chuyển.
- [ ] PostgreSQL dump mới nhất đã kiểm tra.
- [ ] Thư mục scraper data và cookies.json đã chuyển.
- [ ] Hai file .env đã chuyển bằng kênh bảo mật.
- [ ] Proxy đã chuyển quyền.
- [ ] Vercel project orcas-video đã thêm người tiếp quản.
- [ ] Cloudflare đã thêm người tiếp quản.
- [ ] Tài khoản admin ORCAS đã bàn giao.
- [ ] Máy mới chạy được health check.
- [ ] Trending scheduler đang chạy.
- [ ] Backup tự động đã đăng ký.
- [ ] Người tiếp quản đã thử deploy frontend.
- [ ] Người tiếp quản đã thử backup và restore.

## 20. File vận hành quan trọng

| File | Mục đích |
|---|---|
| docker-compose.yml | PostgreSQL và backend |
| .env.example | Mẫu cấu hình ORCAS |
| scripts\setup-selfhost-handover.ps1 | Install, Start, Stop và Status |
| scripts\start-production-stack.ps1 | Khởi động production, tunnel và đồng bộ Vercel |
| scripts\backup-prod.ps1 | Backup PostgreSQL |
| scripts\restore-prod.ps1 | Restore PostgreSQL |
| scripts\register-database-backup.ps1 | Đăng ký backup tự động |
| scripts\register-production-auto-start.ps1 | Tự khởi động production |
| scripts\register-production-watchdog.ps1 | Theo dõi production |

Đây là tài liệu chính để người tiếp quản cài đặt và vận hành ORCAS VIDEO trên máy mới.
