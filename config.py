"""Cấu hình hệ thống quản lý kinh doanh cửa hàng vàng bạc đá quý SevenTeen Jewellers."""
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "nhom17-se104-seventeen-jewellers-secret-key")
    DATABASE = os.path.join(BASE_DIR, "instance", "tiemvang.db")
    BACKUP_FOLDER = os.path.join(BASE_DIR, "instance", "backups")
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "app", "static", "uploads")
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024  # tối đa 8MB (ảnh hoặc file sao lưu .db)
    ALLOWED_IMAGE_EXT = {"png", "jpg", "jpeg", "gif", "webp"}

    # Giá trị mặc định cho thông tin thương hiệu (được đồng bộ và điều chỉnh trong bảng THAMSO)
    STORE_INFO = {
        "TenCuaHang": "SevenTeen Jewellers",
        "KhauHieu": "Tinh Hoa Kim Hoàn — Chuẩn Tuổi Vàng & Chế Tác Đẳng Cấp",
        "DiaChi": "123 Lê Lợi, Phường Bến Thành, Quận 1, TP. Hồ Chí Minh",
        "SoDienThoai": "0909171717",
        "Email": "lienhe@seventeenjewellers.vn",
        "GioMoCua": "08:30 – 20:30 (Tất cả các ngày trong tuần)",
        "NguongCanhBaoTon": 2,
    }
