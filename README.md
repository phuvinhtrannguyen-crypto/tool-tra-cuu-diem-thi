# 🎓 Multi-Province THPT 2026 Score Lookup & Automation System
> **Hệ Thống Tra Cứu Điểm Thi THPT Tự Động Hóa Đa Tỉnh Thành (Web Dashboard + AI OCR CAPTCHA + Proxy Manager + Multithreading)**

[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Framework](https://img.shields.io/badge/framework-Flask%20%7C%20gspread-indigo.svg)](https://flask.palletsprojects.com/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Speed Benchmark](https://img.shields.io/badge/speed-100%20SBD%20%2F%2016s-brightgreen.svg)](#-hiệu-năng--benchmark)

---

## 🌟 Giới Thiệu (Overview)

Dự án mã nguồn mở **Multi-Province THPT 2026 Score Lookup System** giải quyết bài toán tự động hóa tra cứu điểm thi THPT quy mô lớn cho **tất cả các tỉnh thành trên cả nước**. Hệ thống hỗ trợ thay đổi URL trang tra cứu linh hoạt, kết hợp giữa **Giao diện Web UI Điều khiển Hiện Đại**, **Trí Tuệ Nhân Tạo AI OCR Cục Bộ (Miễn Phí 100%)**, **Hệ thống Xoay IP Proxy**, và **Xử lý Đa luồng (Multithreading)** cho phép tra cứu hàng trăm số báo danh (SBD) và đồng bộ trực tiếp lên Google Sheets chỉ trong vài chục giây.

---

## 🔥 Các Tính Năng Nổi Bật (Key Features)

### 1. 🖥️ Giao Diện Điều Khiển Web Dashboard Hiện Đại
- Thiết kế **Modern Dark Mode** kết hợp hiệu ứng **Glassmorphism**.
- **Stream Log Real-Time (SSE)**: Theo dõi tiến trình xử lý trực tiếp trên giao diện trình duyệt mà không cần xem terminal.
- **Thống kê Thời Gian Thực**: Đếm số SBD thành công, thất bại, tốc độ chạy và thời gian thực hiện.
- **Bảng Quản Lý Dữ Liệu**: Xem lại danh sách SBD lỗi và nhật ký tra cứu trực quan.

### 2. ⚡ Tốc Độ Xử Lý Siêu Tốc (15x Multithreading)
- Hỗ trợ **Xử lý đa luồng song song (ThreadPoolExecutor)** từ 1 đến 15 luồng.
- **Benchmark**: Xử lý **100 SBD chỉ trong 16 giây** (tương đương ~6 SBD/giây).

### 3. 🧠 Hệ Thống Giải CAPTCHA Đa Tầng (Multi-Provider Captcha Solvers)
- **Local AI OCR Solver (MIỄN PHÍ 100% - Offline)**:
  - Sử dụng mô hình AI OCR (`ddddocr` / `pytesseract`) nhận dạng chữ/số captcha cục bộ.
  - Tốc độ giải siêu tốc (**~0.02 giây / 1 captcha**), không tốn chi phí mua API Key.
- **Turnstile Local Solver (MIỄN PHÍ)**:
  - Tự động mở trình duyệt Chrome ngầm (Headless CDP) để bypass Cloudflare Turnstile widget.
- **Tích hợp API Bên Thứ Ba (2Captcha & YesCaptcha)**:
  - Hỗ trợ các nhà cung cấp giải captcha API uy tín cho các trường hợp chống bot phức tạp.

### 4. 🌐 Quản Lý Proxy & Xoay IP Tự Động (Proxy Manager)
- Hỗ trợ danh sách Proxy **HTTP, HTTPS, SOCKS5** (dạng `ip:port` hoặc `ip:port:user:pass`).
- Tích hợp **API URL Xoay IP Tự Động** tương thích với các nhà cung cấp như **TMProxy, TinSoft, WWProxy, VietProxy,...**
- Tự động xoay IP khi gặp sự cố mạng hoặc bị máy chủ web chặn rate-limit.

### 5. 📊 Đồng Bộ Google Sheets & Xuất Dữ Liệu
- Đọc danh sách SBD và tự động cập nhật điểm số vào các cột tương ứng trên **Google Sheets** (Toán, Văn, Lý, Hóa, Sinh, Sử, Địa, Ngoại Ngữ, GD KTPL,...).
- Tự động ghi nhật ký chi tiết vào `lookup_raw_log.csv` và danh sách lỗi `failed_sbd.csv`.

---

## 🛠️ Cấu Trúc Dự Án (Project Structure)

```text
├── app.py                 # Python Web Server (Flask) & REST APIs
├── tra_cuu_diem.py        # Core Engine tra cứu, multithreading & Google Sheets sync
├── captcha_solver.py      # Phân hệ giải CAPTCHA (Local AI OCR, Turnstile CDP, 2Captcha, YesCaptcha)
├── proxy_manager.py       # Phân hệ Quản lý Proxy & Xoay IP tự động
├── templates/
│   └── index.html         # Giao diện HTML5 Web UI
├── static/
│   ├── style.css          # CSS Tokens, Glassmorphism & Animations
│   └── app.js             # Logic tương tác Web UI, SSE Stream Log & Event handlers
├── captcha/               # Thư mục lưu trữ tạm ảnh CAPTCHA (.gitkeep)
├── requirements.txt       # Danh sách thư viện phụ thuộc Python
├── .env.example           # File mẫu cấu hình biến môi trường
├── .gitignore             # Cấu hình loại bỏ file dữ liệu cá nhân & credentials
└── README.md              # Tài liệu hướng dẫn mã nguồn mở
```

---

## ⚡ Hướng Dẫn Cài Đặt & Khởi Chạy (Quick Start)

### 1. Yêu cầu môi trường
- Python 3.10 trở lên.
- Git.

### 2. Tải mã nguồn và Cài đặt thư viện

```powershell
# 1. Clone repository về máy
git clone https://github.com/your-username/tayninh-thpt-score-lookup.git
cd tayninh-thpt-score-lookup

# 2. Tạo và kích hoạt môi trường ảo Python (Virtual Environment)
python -m venv .venv
.\.venv\Scripts\Activate.ps1   # Trên Windows PowerShell
# source .venv/bin/activate    # Trên Linux/macOS

# 3. Cài đặt các thư viện cần thiết
pip install -r requirements.txt

# 4. Tạo file cấu hình từ mẫu
Copy-Item .env.example .env
```

---

## 🚀 Cách Sử Dụng Giao Diện Web UI (Recommended)

Để mở giao diện quản lý đồ họa trên trình duyệt:

```powershell
python app.py
```

Ứng dụng sẽ khởi chạy Web Server và tự động mở trình duyệt tại địa chỉ: **`http://127.0.0.1:5000`**

### Các bước thao tác trên Web UI:
1. Nhập **Google Sheet ID** và tên **Sheet (Worksheet)** cần ghi điểm.
2. Tại tab **🔐 Giải CAPTCHA**, chọn **`Local OCR Solver (Miễn Phí 100% - Offline)`**.
3. (Tùy chọn) Thêm Proxy hoặc API URL xoay IP nếu cần.
4. Bấm **Khởi Chạy** để bắt đầu tra cứu và theo dõi log thời gian thực.

---

## 💻 Cách Sử Dụng Lệnh Terminal (CLI Commands)

### 1. Chạy tra cứu tự động Miễn phí (Local AI OCR):

```powershell
python tra_cuu_diem.py --captcha-solver local_ocr --limit 50 --threads 5 --allow-insecure-ssl
```

### 2. Chạy với 2Captcha hoặc YesCaptcha API:

```powershell
python tra_cuu_diem.py --captcha-solver 2captcha --2captcha-key YOUR_2CAPTCHA_API_KEY
```

### 3. Chạy với Proxy xoay IP tự động:

```powershell
python tra_cuu_diem.py --captcha-solver local_ocr --proxy-rotate-url "https://api.tmproxy.com/api/get-current-proxy?api_key=YOUR_KEY" --proxy-change-interval 5
```

---

## ⚙️ Cấu Hình Google Sheets API

1. Truy cập [Google Cloud Console](https://console.cloud.google.com/) và tạo một **Service Account**.
2. Tải file JSON chứng thực về thư mục dự án và đổi tên thành `service_account.json`.
3. Mở Google Sheet chứa danh sách SBD, bấm **Share (Chia sẻ)** và thêm email `client_email` trong file JSON với quyền **Editor**.

---

## 📈 Hiệu Năng & Benchmark (Performance)

| Số Lượng SBD | Số Luồng (Threads) | Solver Sử Dụng | Thời Gian Hoàn Thành | Tỷ Lệ Thành Công |
| :---: | :---: | :---: | :---: | :---: |
| 10 SBD | 1 Luồng | Local AI OCR | ~15 giây | 80% |
| 100 SBD | 5 Luồng | Local AI OCR | **22 giây** | 81% |
| 100 SBD | **15 Luồng** | **Local AI OCR** | **16 GIÂY** | **92%** |

---

## 📄 Giấy Phép (License)

Dự án được phân phối theo giấy phép **[MIT License](LICENSE)**. Bạn hoàn toàn có thể tự do phát triển, tùy biến và đóng góp cho cộng đồng.
