# Hệ Thống Quản Lý Kinh Doanh Vàng Bạc Đá Quý — SevenTeen Jewellers (SE104.R11 – Nhóm 17)

Đồ án môn **Nhập môn Công nghệ Phần mềm (SE104.R11 – Trường ĐH Công nghệ Thông tin, ĐHQG-HCM)**.
Hệ thống quản lý nội bộ chuyên biệt cho cửa hàng kim hoàn **SevenTeen Jewellers**, thiết kế theo **kiến trúc 3 lớp (Presentation – Business – Data)**, đúng **21 bảng quan hệ chuẩn hóa**, phân quyền chặt chẽ theo 3 vai trò (**Quản lý**, **Nhân viên bán hàng**, **Nhân viên kho**).

---

## 1. Thành viên Nhóm 17
- **Lê Văn Viễn** (24520035)
- **Hoàng Đức Bảo** (24520153)
- **Lê Hoàng Gia Bảo** (24520159)
- **Bùi Quốc Cường** (24520235)
- **Dương Thùy Trâm** (24521802)
- **GVHD:** Đỗ Thị Thanh Tuyền

---

## 2. Công nghệ & Kiến trúc 3 lớp

- **Backend:** Python 3 + **Flask** (`gunicorn` khi deploy trên Render).
- **Cơ sở dữ liệu:** **SQLite** (21 bảng quan hệ chuẩn hóa, khóa ngoại `PRAGMA foreign_keys = ON`, tự khởi tạo và nâng cấp cấu trúc kèm sao lưu dự phòng).
- **Giao diện:** HTML5 + Jinja2 + CSS3 & JavaScript thuần (không phụ thuộc thư viện nặng, hỗ trợ in ấn chứng từ/báo cáo `@media print`, hiển thị menu đúng theo quyền người dùng).

```text
tiem-vang-nhom17/
├── config.py                      # Cấu hình đường dẫn CSDL, sao lưu & giá trị mặc định
├── run.py                         # Điểm khởi chạy ứng dụng
├── run.bat                        # Nhấp đúp chạy nhanh trên Windows
├── run_tests.bat                  # Nhấp đúp chạy kiểm thử tự động (unittest)
├── cap_nhat_github.bat            # Nhấp đúp đẩy cập nhật lên GitHub & Render
├── tests/
│   └── test_business_rules.py     # Bộ kiểm thử tự động 11 nhóm quy tắc & phân quyền RBAC
└── app/
    ├── blueprints/
    │   └── admin.py               # [Presentation] Điều khiển nghiệp vụ & phân quyền (0 dòng SQL)
    ├── auth.py                    # [Presentation] Đăng nhập, đổi mật khẩu, RBAC 3 vai trò
    ├── templates/ & static/       # [Presentation] Giao diện SevenTeen Jewellers, CSS, JS, SVG
    ├── services/                  # [Business] Luật nghiệp vụ, kiểm tra ràng buộc & giao dịch
    │   ├── catalog.py             # ĐVT (nguyên/thập phân), Loại SP, Sản phẩm, NCC, Dịch vụ
    │   ├── vouchers.py            # Lập/Sửa/Hủy Phiếu mua, Phiếu bán, Phiếu dịch vụ, Thu tiền
    │   ├── inventory.py           # Kiểm kê kho theo tồn tại ngày quá khứ & khóa kỳ nhất quán
    │   ├── reports.py             # Báo cáo tồn kho, Báo cáo doanh thu, Chốt kỳ, Lịch sử KH
    │   └── settings.py            # Quy định động (THAMSO), Tài khoản, Nhật ký, Sao lưu/Phục hồi
    ├── repositories.py            # [Data] Tập trung toàn bộ SQL tham số hóa
    ├── db.py                      # [Data] Kết nối SQLite, tự nâng cấp, Backup & Restore
    ├── schema.sql                 # [Data] Lược đồ chuẩn 21 bảng
    └── seed.py                    # [Data] Dữ liệu mẫu SevenTeen Jewellers
```

---

## 3. Phân quyền theo vai trò (Role-Based Access Control)

| Vai trò | Tên đăng nhập | Mật khẩu | Chức năng được hiển thị & truy cập |
|---|---|---|---|
| **Quản lý** (`NV001`) | `admin` | `admin123` | Toàn quyền: bán hàng, nhập kho, dịch vụ, hủy phiếu, xác nhận kiểm kê, báo cáo tồn & doanh thu, chốt/khóa kỳ, cấu hình quy định & ĐVT, tài khoản, sao lưu/phục hồi |
| **Nhân viên bán hàng** (`NV002`) | `nhanvien` | `nhanvien123` | Tổng quan bán hàng, Phiếu bán hàng (lập/sửa/tra cứu), Phiếu dịch vụ & Tình trạng dịch vụ, Khách hàng & Lịch sử giao dịch, Tra cứu tồn kho (chỉ đọc) |
| **Nhân viên kho** (`NV003`) | `kho` | `kho123` | Tổng quan kho, Phiếu mua hàng (lập/sửa/tra cứu), Tra cứu tồn kho, Kiểm kê kho, Báo cáo tồn kho, Danh sách Sản phẩm & Nhà cung cấp |

---

## 4. Hướng dẫn chạy nhanh trên Windows

- **Chạy ứng dụng:** Nhấp đúp [run.bat](run.bat) → truy cập `http://127.0.0.1:5000` (tự chuyển về màn hình đăng nhập **SevenTeen Jewellers**).
- **Chạy kiểm thử tự động:** Nhấp đúp [run_tests.bat](run_tests.bat) hoặc chạy `python -m unittest discover -s tests -v`.
- **Cập nhật GitHub / Render:** Nhấp đúp [cap_nhat_github.bat](cap_nhat_github.bat).
