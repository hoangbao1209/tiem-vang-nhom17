"""Bộ kiểm thử tự động toàn diện cho hệ thống SevenTeen Jewellers (21 bảng, kiến trúc 3 lớp,
tách bạch trách nhiệm, quy trình duyệt 4 trạng thái, cấp phát quyền động, ràng buộc nhập liệu,
tồn kho quá khứ, khóa kỳ, báo cáo doanh thu chỉ tính Đã duyệt & tra cứu mở cho cả 3 vai trò).
Chạy bằng lệnh: python -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Config
from app import create_app
from app.db import REQUIRED_TABLES, get_db
from app.permissions import resolve_user_perms
from app.services import catalog as cat_svc
from app.services import inventory as inv_svc
from app.services import reports as rep_svc
from app.services import settings as set_svc
from app.services import vouchers as vou_svc
from app.utils import BusinessError


class SevenTeenJewellersTest(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()

        class TestConfig(Config):
            TESTING = True
            DATABASE = os.path.join(self.tmpdir.name, "test.db")
            BACKUP_FOLDER = os.path.join(self.tmpdir.name, "backups")
            UPLOAD_FOLDER = os.path.join(self.tmpdir.name, "uploads")

        self.app = create_app(TestConfig)
        self.ctx = self.app.app_context()
        self.ctx.push()
        self.db = get_db()
        self.client = self.app.test_client()
        self.today = date.today().isoformat()

    def tearDown(self):
        self.ctx.pop()
        self.tmpdir.cleanup()

    def _login(self, username, password):
        return self.client.post(
            "/dang-nhap",
            data={"TenDangNhap": username, "MatKhau": password},
            follow_redirects=False,
        )

    def test_01_schema_21_tables_and_3tier_separation(self):
        """Đủ đúng 21 bảng chuẩn và tầng Presentation không chứa SQL trực tiếp."""
        tables = {
            r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        self.assertTrue(REQUIRED_TABLES.issubset(tables))
        self.assertEqual(len(REQUIRED_TABLES), 21)

        base_app = os.path.join(os.path.dirname(os.path.dirname(__file__)), "app")
        presentation_files = [
            os.path.join(base_app, "auth.py"),
            os.path.join(base_app, "permissions.py"),
        ]
        bp_dir = os.path.join(base_app, "blueprints")
        for fn in os.listdir(bp_dir):
            if fn.endswith(".py") and fn != "__init__.py":
                presentation_files.append(os.path.join(bp_dir, fn))
        for path in presentation_files:
            with open(path, encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn(".execute(", src, f"Phát hiện SQL trực tiếp trong Presentation: {path}")

    def test_02_sp003_unit_consistency_branding_and_pending_seed(self):
        """SP003 (1 lượng) dùng đúng đơn vị Lượng, giá 10x SP001, có đủ 4 phiếu chờ duyệt mẫu và Quản lý không lập phiếu."""
        sp1 = cat_svc.lay_san_pham(self.db, "SP001")
        sp3 = cat_svc.lay_san_pham(self.db, "SP003")
        self.assertEqual(sp1["TenDVT"], "Chỉ")
        self.assertEqual(sp1["ChoPhepThapPhan"], 1)
        self.assertEqual(sp3["TenDVT"], "Lượng")
        self.assertEqual(sp3["ChoPhepThapPhan"], 1)
        self.assertEqual(sp3["DonGiaMua"], sp1["DonGiaMua"] * 10)

        ts = set_svc.lay_tham_so(self.db)
        self.assertEqual(ts["TenCuaHang"], "SevenTeen Jewellers")

        counts = vou_svc.dem_phieu_cho_duyet(self.db)
        self.assertEqual(counts["ban"], 1)
        self.assertEqual(counts["mua"], 1)
        self.assertEqual(counts["dv"], 1)
        self.assertEqual(counts["kk"], 1)
        self.assertEqual(counts["tong"], 4)

        # Quản lý NV001 không đứng tên lập bất kỳ chứng từ nào trong dữ liệu mẫu
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM PHIEUMUAHANG WHERE MaNV_Lap = 'NV001'").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM PHIEUBANHANG WHERE MaNV_Lap = 'NV001'").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM PHIEUDICHVU WHERE MaNV_Lap = 'NV001'").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM PHIEUKIEMKE WHERE MaNV_KiemKe = 'NV001'").fetchone()[0], 0)

    def test_03_input_validation_negative_price_decimal_unit_and_phone(self):
        """Chặn đơn giá mua âm/0, chặn số thập phân cho Chiếc/Cặp/Viên, kiểm tra SĐT trên mọi biểu mẫu."""
        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_mua(
                self.db, "NCC001", self.today,
                [{"MaSP": "SP004", "SoLuong": 1, "DonGia": -500000}], ma_nv="NV003",
            )
        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_mua(
                self.db, "NCC001", self.today,
                [{"MaSP": "SP004", "SoLuong": 1, "DonGia": 0}], ma_nv="NV003",
            )

        for ma_sp in ("SP004", "SP011", "SP016"):
            with self.assertRaises(BusinessError):
                vou_svc.tao_phieu_mua(
                    self.db, "NCC001", self.today,
                    [{"MaSP": ma_sp, "SoLuong": 1.5, "DonGia": 5000000}], ma_nv="NV003",
                )
            with self.assertRaises(BusinessError):
                vou_svc.tao_phieu_ban(
                    self.db, {"ten": "Khách lẻ"}, [{"MaSP": ma_sp, "SoLuong": 0.5}],
                    self.today, ma_nv="NV002", pttt="Chuyển khoản",
                )
            with self.assertRaises(BusinessError):
                inv_svc.tao_phieu_kiem_ke(
                    self.db, self.today,
                    [{"MaSP": ma_sp, "TonThucTe": 1.25, "LyDoChenhLech": "Thử"}], ma_nv="NV003",
                )

        so_pm = vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today,
            [{"MaSP": "SP001", "SoLuong": 1.5, "DonGia": 8600000}, {"MaSP": "SP003", "SoLuong": 0.5, "DonGia": 86000000}],
            ma_nv="NV003",
        )
        self.assertTrue(so_pm.startswith("PM"))

        with self.assertRaises(BusinessError):
            cat_svc.luu_nha_cung_cap(self.db, None, "NCC Test ABC", "Q1", "abc-123-xyz", "Đang hợp tác")
        with self.assertRaises(BusinessError):
            cat_svc.luu_nha_cung_cap(self.db, None, "NCC Test Ngắn", "Q1", "09012", "Đang hợp tác")
        ma_ncc = cat_svc.luu_nha_cung_cap(self.db, None, "NCC Hợp Lệ", "Q1", "+84 909-888-111", "Đang hợp tác")
        self.assertEqual(cat_svc.lay_danh_sach_ncc(self.db, q="0909888111")[0]["MaNCC"], ma_ncc)

        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_ban(
                self.db, {"ten": "Khách lỗi SĐT", "sdt": "090abc1234"},
                [{"MaSP": "SP004", "SoLuong": 1}], self.today, ma_nv="NV002", pttt="Chuyển khoản",
            )
        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_dich_vu(
                self.db, {"ten": "Khách DV", "sdt": "not-a-phone"},
                [{"MaDichVu": "DV001", "SoLuong": 1, "ChiPhiRieng": 0, "TraTruoc": 30000, "NgayGiaoDuKien": self.today}],
                self.today, ma_nv="NV002",
            )

    def test_04_delete_protection_all_master_entities(self):
        """Không cho xóa vật lý sản phẩm, NCC, dịch vụ, loại SP, ĐVT, tài khoản đã phát sinh giao dịch."""
        with self.assertRaises(BusinessError):
            cat_svc.xoa_san_pham(self.db, "SP001")
        with self.assertRaises(BusinessError):
            cat_svc.xoa_nha_cung_cap(self.db, "NCC001")
        with self.assertRaises(BusinessError):
            cat_svc.xoa_dich_vu(self.db, "DV001")
        with self.assertRaises(BusinessError):
            cat_svc.xoa_loai_san_pham(self.db, "LSP01")
        with self.assertRaises(BusinessError):
            cat_svc.xoa_don_vi_tinh(self.db, "DVT01")
        with self.assertRaises(BusinessError):
            set_svc.xoa_tai_khoan(self.db, "NV002", "NV001")

        ma_moi, _ = cat_svc.luu_san_pham(self.db, None, {
            "TenSP": "Nhẫn thử nghiệm mới", "MaLoaiSP": "LSP02", "DonGiaMua": "1000000", "TinhTrang": "Đang kinh doanh"
        })
        cat_svc.xoa_san_pham(self.db, ma_moi)
        self.assertIsNone(cat_svc.lay_san_pham(self.db, ma_moi))

    def test_05_purchase_edit_cancel_approve_reject_and_negative_stock(self):
        """Phiếu mua: NV Kho lập/sửa/hủy khi Chờ duyệt (chặn tồn âm), Quản lý duyệt/từ chối (khóa sửa sau duyệt)."""
        ma_sp, _ = cat_svc.luu_san_pham(self.db, None, {
            "TenSP": "Vòng vàng test kho", "MaLoaiSP": "LSP05", "DonGiaMua": "5000000", "TinhTrang": "Đang kinh doanh"
        })
        so_pm = vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today, [{"MaSP": ma_sp, "SoLuong": 5, "DonGia": 5000000}], ma_nv="NV003"
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 5)

        vou_svc.tao_phieu_ban(
            self.db, {"ten": "Khách test"}, [{"MaSP": ma_sp, "SoLuong": 4}],
            self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 1)

        # Sửa giảm 5 -> 3 gây tồn âm -> CHẶN
        with self.assertRaises(BusinessError):
            vou_svc.sua_phieu_mua(
                self.db, so_pm, "NCC001", self.today,
                [{"MaSP": ma_sp, "SoLuong": 3, "DonGia": 5000000}], ma_nv="NV003",
            )
        # Hủy hoặc Quản lý từ chối khi đã bán 4 -> gây tồn âm -> CHẶN
        with self.assertRaises(BusinessError):
            vou_svc.huy_phieu_mua(self.db, so_pm, "Nhập sai lô", ma_nv="NV003")
        with self.assertRaises(BusinessError):
            vou_svc.tu_choi_phieu_mua(self.db, so_pm, "Sai hóa đơn NCC", ma_nv_duyet="NV001", can_approve=True)

        # Sửa tăng 5 -> 6 -> tồn 1 lên 2
        vou_svc.sua_phieu_mua(
            self.db, so_pm, "NCC001", self.today,
            [{"MaSP": ma_sp, "SoLuong": 6, "DonGia": 5200000}], ma_nv="NV003",
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 2)
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["DonGiaMua"], 5200000)

        # Quản lý duyệt -> sau khi Đã duyệt không thể sửa hay hủy nữa
        vou_svc.duyet_phieu_mua(self.db, so_pm, ma_nv_duyet="NV001", can_approve=True)
        with self.assertRaises(BusinessError):
            vou_svc.sua_phieu_mua(
                self.db, so_pm, "NCC001", self.today,
                [{"MaSP": ma_sp, "SoLuong": 7, "DonGia": 5200000}], ma_nv="NV003",
            )

        # Tạo phiếu mua 3 chiếc rồi NV Kho hủy (khi còn Chờ duyệt) -> tồn giảm 5 -> 2
        so_pm2 = vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today, [{"MaSP": ma_sp, "SoLuong": 3, "DonGia": 5500000}], ma_nv="NV003"
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 5)
        vou_svc.huy_phieu_mua(self.db, so_pm2, "Hủy phiếu nhập trùng", ma_nv="NV003")
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 2)

        # Tạo phiếu mua 2 chiếc rồi Quản lý từ chối (bắt buộc lý do) -> tồn giảm 4 -> 2
        so_pm3 = vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today, [{"MaSP": ma_sp, "SoLuong": 2, "DonGia": 5600000}], ma_nv="NV003"
        )
        with self.assertRaises(BusinessError):
            vou_svc.tu_choi_phieu_mua(self.db, so_pm3, "", ma_nv_duyet="NV001", can_approve=True)
        vou_svc.tu_choi_phieu_mua(self.db, so_pm3, "Sai báo giá hợp đồng", ma_nv_duyet="NV001", can_approve=True)
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 2)
        pm3, _ = vou_svc.lay_phieu_mua(self.db, so_pm3)
        self.assertEqual(pm3["TrangThai"], "Từ chối")

    def test_06_sale_edit_cancel_approve_reject_and_stock_reversal(self):
        """Phiếu bán: NV Bán lập/sửa/hủy khi Chờ duyệt (giữ giá cũ, chặn tồn âm), Quản lý duyệt/từ chối hoàn kho."""
        ton_dau = cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"]
        so_pb = vou_svc.tao_phieu_ban(
            self.db, {"ten": "Khách VIP", "sdt": "0905556667"},
            [{"MaSP": "SP014", "SoLuong": 1}],
            self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        pb1, lines1 = vou_svc.lay_phieu_ban(self.db, so_pb)
        self.assertEqual(pb1["TrangThai"], "Chờ duyệt")
        gia_ban_cu = lines1[0]["DonGiaBan"]
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"], ton_dau - 1)

        cat_svc.luu_loai_san_pham(self.db, "LSP05", "Lắc & Vòng tay", "DVT02", 30, "NV001")

        # Tăng vượt tồn -> CHẶN
        with self.assertRaises(BusinessError):
            vou_svc.sua_phieu_ban(
                self.db, so_pb, {"ten": "Khách VIP", "sdt": "0905556667"},
                [{"MaSP": "SP014", "SoLuong": ton_dau + 1}],
                self.today, ma_nv="NV002", pttt="Chuyển khoản",
            )

        # Tăng lên đúng ton_dau -> tồn về 0 & giữ giá cũ
        vou_svc.sua_phieu_ban(
            self.db, so_pb, {"ten": "Khách VIP", "sdt": "0905556667"},
            [{"MaSP": "SP014", "SoLuong": ton_dau}],
            self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"], 0)
        _, lines2 = vou_svc.lay_phieu_ban(self.db, so_pb)
        self.assertEqual(lines2[0]["DonGiaBan"], gia_ban_cu)

        # Quản lý từ chối -> hoàn kho đầy đủ
        vou_svc.tu_choi_phieu_ban(self.db, so_pb, "Chưa khớp chứng từ chuyển khoản", ma_nv_duyet="NV001", can_approve=True)
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"], ton_dau)

        # Không được tự duyệt phiếu mình lập
        so_pb2 = vou_svc.tao_phieu_ban(
            self.db, {"ten": "Khách mới"}, [{"MaSP": "SP014", "SoLuong": 1}],
            self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        with self.assertRaises(BusinessError):
            vou_svc.duyet_phieu_ban(self.db, so_pb2, ma_nv_duyet="NV002", can_approve=True)
        # NV Bán hủy khi còn Chờ duyệt -> hoàn kho đầy đủ
        vou_svc.huy_phieu_ban(self.db, so_pb2, ly_do_huy="Khách đổi ý tại quầy", ma_nv="NV002")
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"], ton_dau)

    def test_07_service_edit_cancel_approve_and_revenue_exclusion(self):
        """Phiếu dịch vụ: sửa/hủy trước khi duyệt & bàn giao; doanh thu chỉ tính phiếu dịch vụ Đã duyệt."""
        t = date.today()
        dt_truoc = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)["tong_dv"]

        so_dv = vou_svc.tao_phieu_dich_vu(
            self.db, {"ten": "Chị Lan", "sdt": "0909000111"},
            [{"MaDichVu": "DV003", "SoLuong": 1, "ChiPhiRieng": 20000, "TraTruoc": 60000, "NgayGiaoDuKien": self.today}],
            self.today, ma_nv="NV002",
        )
        # Khi Chờ duyệt chưa cộng vào doanh thu
        self.assertEqual(rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)["tong_dv"], dt_truoc)

        # Sửa khi Chờ duyệt & chưa bàn giao -> thành công
        vou_svc.sua_phieu_dich_vu(
            self.db, so_dv, {"ten": "Chị Lan Anh", "sdt": "0909000111"},
            [{"MaDichVu": "DV003", "SoLuong": 2, "ChiPhiRieng": 0, "TraTruoc": 100000, "NgayGiaoDuKien": self.today}],
            self.today, ma_nv="NV002",
        )
        p, lines, _rcp, _logs = vou_svc.lay_phieu_dich_vu(self.db, so_dv)
        self.assertEqual(p["TenKhachHang"], "Chị Lan Anh")
        self.assertEqual(p["TongTien"], 200000)

        # Quản lý duyệt -> doanh thu dịch vụ tăng đúng bằng DaThu (100.000)
        vou_svc.duyet_phieu_dich_vu(self.db, so_dv, ma_nv_duyet="NV001", can_approve=True)
        self.assertEqual(rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)["tong_dv"], dt_truoc + 100000)

        # Sau khi đã duyệt -> không thể sửa/hủy nữa
        with self.assertRaises(BusinessError):
            vou_svc.sua_phieu_dich_vu(
                self.db, so_dv, {"ten": "Chị Lan Anh", "sdt": "0909000111"},
                [{"MaDichVu": "DV003", "SoLuong": 1, "ChiPhiRieng": 0, "TraTruoc": 50000, "NgayGiaoDuKien": self.today}],
                self.today, ma_nv="NV002",
            )

        # Bàn giao (NV002) & Chuyển ngược (NV001 có quyền revert_service + bắt buộc lý do)
        ma_ct = lines[0]["MaChiTiet"]
        vou_svc.cap_nhat_tinh_trang_dich_vu(self.db, ma_ct, "Đã giao", ma_nv="NV002")
        with self.assertRaises(BusinessError):
            vou_svc.cap_nhat_tinh_trang_dich_vu(
                self.db, ma_ct, "Chưa giao", ma_nv="NV001", co_quyen_chuyen_nguoc=True, ly_do=""
            )
        vou_svc.cap_nhat_tinh_trang_dich_vu(
            self.db, ma_ct, "Chưa giao", ma_nv="NV001", co_quyen_chuyen_nguoc=True, ly_do="Khách yêu cầu chỉnh lại"
        )

    def test_08_historical_stocktake_approval_and_period_lock(self):
        """Kiểm kê quá khứ dùng đúng tồn ngày đó; Quản lý duyệt/từ chối; khóa kỳ chặn cả lập & duyệt."""
        past_day = (date.today() - timedelta(days=5)).isoformat()
        ton_map_past = {r["MaSP"]: r["TonTaiNgay"] for r in inv_svc.lay_ton_kho_tai_ngay(self.db, past_day)}
        ton_sp1_past = ton_map_past["SP001"]

        vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today, [{"MaSP": "SP001", "SoLuong": 7, "DonGia": 8600000}], ma_nv="NV003"
        )
        ton_sp1_now = cat_svc.lay_san_pham(self.db, "SP001")["SoLuongTon"]
        self.assertEqual(ton_sp1_now, ton_sp1_past + 7)

        so_kk = inv_svc.tao_phieu_kiem_ke(
            self.db, past_day,
            [{"MaSP": "SP001", "TonThucTe": ton_sp1_past, "LyDoChenhLech": ""}],
            ma_nv="NV003",
        )
        _, kk_lines = inv_svc.lay_phieu_kiem_ke(self.db, so_kk)
        self.assertEqual(kk_lines[0]["TonHeThong"], ton_sp1_past)
        self.assertEqual(kk_lines[0]["ChenhLech"], 0)
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP001")["SoLuongTon"], ton_sp1_now)

        # Từ chối kiểm kê đòi lý do & ghi trạng thái Từ chối
        with self.assertRaises(BusinessError):
            inv_svc.tu_choi_phieu_kiem_ke(self.db, so_kk, "", "NV001", can_approve=True)
        inv_svc.tu_choi_phieu_kiem_ke(self.db, so_kk, "Thiếu đối chiếu vàng 24K", "NV001", can_approve=True)
        kk_p, _ = inv_svc.lay_phieu_kiem_ke(self.db, so_kk)
        self.assertEqual(kk_p["TrangThaiXacNhan"], "Từ chối")

        # Sao lưu, Chốt kỳ & Khóa kỳ tháng hiện tại
        bak_name, _ = set_svc.tao_ban_sao_luu()
        t = date.today()
        rep_svc.chot_ky_bao_cao(self.db, t.month, t.year, "NV001")
        rep_svc.khoa_ky_bao_cao(self.db, t.month, t.year)

        with self.assertRaises(BusinessError):
            inv_svc.tao_phieu_kiem_ke(
                self.db, self.today,
                [{"MaSP": "SP001", "TonThucTe": ton_sp1_now, "LyDoChenhLech": ""}],
                ma_nv="NV003",
            )
        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_ban(
                self.db, {"ten": "Khách khóa kỳ"}, [{"MaSP": "SP001", "SoLuong": 1}],
                self.today, ma_nv="NV002", pttt="Chuyển khoản",
            )

        # Phục hồi bản sao lưu -> kỳ mở lại
        set_svc.phuc_hoi_tu_file_tren_server(self.app.config["BACKUP_FOLDER"], bak_name)
        self.db = get_db()
        _, ky = rep_svc.bao_cao_ton_kho(self.db, t.month, t.year)
        self.assertIsNone(ky)

    def test_09_revenue_strictly_sums_approved_only(self):
        """Báo cáo doanh thu CHỈ cộng phiếu bán Đã duyệt, loại trừ Chờ duyệt, Từ chối và Đã hủy."""
        t = date.today()
        dt_base = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)["tong_ban"]

        so_cho = vou_svc.tao_phieu_ban(
            self.db, {"ten": "Đơn chờ duyệt", "sdt": "0903334445"},
            [{"MaSP": "SP018", "SoLuong": 1}], self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        so_tc = vou_svc.tao_phieu_ban(
            self.db, {"ten": "Đơn từ chối", "sdt": "0903334446"},
            [{"MaSP": "SP018", "SoLuong": 1}], self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        vou_svc.tu_choi_phieu_ban(self.db, so_tc, "Test từ chối", ma_nv_duyet="NV001", can_approve=True)

        so_huy = vou_svc.tao_phieu_ban(
            self.db, {"ten": "Đơn bị hủy", "sdt": "0903334447"},
            [{"MaSP": "SP018", "SoLuong": 1}], self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        vou_svc.huy_phieu_ban(self.db, so_huy, ly_do_huy="Test hủy", ma_nv="NV002")

        rep = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)
        self.assertEqual(rep["tong_ban"], dt_base)
        self.assertGreaterEqual(rep["status_summary"]["Chờ duyệt"]["SoPhieu"], 1)
        self.assertGreaterEqual(rep["status_summary"]["Từ chối"]["SoPhieu"], 1)
        self.assertGreaterEqual(rep["status_summary"]["Đã hủy"]["SoPhieu"], 1)

        pb_cho, _ = vou_svc.lay_phieu_ban(self.db, so_cho)
        vou_svc.duyet_phieu_ban(self.db, so_cho, "NV001", can_approve=True)
        rep2 = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)
        self.assertEqual(rep2["tong_ban"], dt_base + pb_cho["TongTien"])

    def test_10_phone_search_and_customer_activity_history(self):
        """Tìm phiếu bán theo SĐT chuẩn hóa (dấu cách, gạch ngang, +84) và xem lịch sử khách hàng."""
        for query in ("0901111222", "0901 111 222", "0901-111-222", "+84901111222"):
            rows, _ = vou_svc.lay_danh_sach_phieu_ban(self.db, q=query)
            self.assertGreaterEqual(len(rows), 1, f"Tìm phiếu bán theo SĐT '{query}' không ra kết quả")
            self.assertEqual(rows[0]["SoDienThoai"], "0901111222")

        hist = rep_svc.lay_lich_su_khach_hang(self.db, ten_kh="Nguyễn Văn An", sdt="0901111222")
        self.assertGreaterEqual(len(hist["sales"]), 1)
        self.assertGreaterEqual(len(hist["services"]), 1)

    def test_11_segregation_of_duties_and_strict_rbac_http(self):
        """Tách bạch trách nhiệm tuyệt đối: Quản lý bị chặn 403 lập/sửa/hủy phiếu; Tra cứu mở cho cả 3 vai trò."""
        # Không còn trang khách hàng
        res_root = self.client.get("/", follow_redirects=False)
        self.assertEqual(res_root.status_code, 302)
        self.assertIn("/dang-nhap", res_root.location)
        self.assertEqual(self.client.get("/san-pham").status_code, 404)

        # Business layer chặn Quản lý NV001 lập trực tiếp 4 loại chứng từ
        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_ban(self.db, {"ten": "Test"}, [{"MaSP": "SP018", "SoLuong": 1}], self.today, ma_nv="NV001")
        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_mua(self.db, "NCC001", self.today, [{"MaSP": "SP018", "SoLuong": 1, "DonGia": 450000}], ma_nv="NV001")
        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_dich_vu(
                self.db, {"ten": "Test", "sdt": "0901234567"},
                [{"MaDichVu": "DV001", "SoLuong": 1, "ChiPhiRieng": 0, "TraTruoc": 30000, "NgayGiaoDuKien": self.today}],
                self.today, ma_nv="NV001",
            )
        with self.assertRaises(BusinessError):
            inv_svc.tao_phieu_kiem_ke(self.db, self.today, [{"MaSP": "SP001", "TonThucTe": 1, "LyDoChenhLech": "x"}], ma_nv="NV001")

        # 1. Quản lý (admin): HTTP 403 trên mọi route lập/sửa/hủy phiếu; 200 trên Duyệt, Phân quyền, Báo cáo & Tra cứu
        self._login("admin", "admin123")
        r_dash_ql = self.client.get("/quan-ly/")
        self.assertEqual(r_dash_ql.status_code, 200)
        html_ql = r_dash_ql.get_data(as_text=True)
        self.assertIn("SevenTeen Jewellers", html_ql)
        self.assertIn("/quan-ly/duyet-phieu", html_ql)
        self.assertIn("/quan-ly/phan-quyen", html_ql)
        self.assertNotIn("/quan-ly/phieu-ban/lap", html_ql)
        self.assertNotIn("/quan-ly/phieu-mua/lap", html_ql)
        self.assertNotIn("/quan-ly/phieu-dich-vu/lap", html_ql)
        self.assertNotIn("/quan-ly/kiem-ke/lap", html_ql)

        self.assertEqual(self.client.get("/quan-ly/phieu-ban/lap").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/phieu-mua/lap").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/phieu-dich-vu/lap").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/kiem-ke/lap").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/duyet-phieu").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phan-quyen").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/quy-dinh").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/bao-cao-doanh-thu").status_code, 200)
        self.client.get("/dang-xuat")

        # 2. NV Bán hàng: lập Bán & DV = 200; Tra cứu TẤT CẢ (kể cả Mua & Kiểm kê & SP) = 200; lập Mua/KK/Duyệt/Phân quyền = 403
        self._login("nhanvien", "nhanvien123")
        self.assertEqual(self.client.get("/quan-ly/phieu-ban/lap").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phieu-dich-vu/lap").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phieu-mua").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/kiem-ke").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/ton-kho").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/khach-hang/lich-su?sdt=0901111222").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/san-pham").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phieu-mua/lap").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/kiem-ke/lap").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/duyet-phieu").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/phan-quyen").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/bao-cao-doanh-thu").status_code, 403)
        self.client.get("/dang-xuat")

        # 3. NV Kho: lập Mua & Kiểm kê = 200; Tra cứu TẤT CẢ (kể cả Bán & DV & KH) = 200; lập Bán/DV/Duyệt/Phân quyền = 403
        self._login("kho", "kho123")
        self.assertEqual(self.client.get("/quan-ly/phieu-mua/lap").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/kiem-ke/lap").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phieu-ban").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phieu-dich-vu").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/khach-hang").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/ton-kho").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phieu-ban/lap").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/phieu-dich-vu/lap").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/duyet-phieu").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/phan-quyen").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/bao-cao-doanh-thu").status_code, 403)
        self.client.get("/dang-xuat")

    def test_12_dynamic_permission_delegation_and_rules(self):
        """Quản lý cấp phát quyền động có hiệu lực ngay; 4 quyền lập phiếu của Quản lý luôn bị khóa cứng."""
        self._login("admin", "admin123")

        # Cố tình gửi perm_create_sale=1 cho NV001 (QuanLy) -> hệ thống vẫn khóa cứng về False
        self.client.post("/quan-ly/phan-quyen", data={
            "action": "save_perms",
            "MaNV": "NV001",
            "VaiTro": "QuanLy",
            "perm_create_sale": "1",
            "perm_approve_vouchers": "1",
            "perm_manage_users": "1",
            "perm_manage_settings": "1",
            "perm_view_reports": "1",
            "perm_manage_catalog": "1",
            "perm_revert_service": "1",
        }, follow_redirects=True)
        u_ql = set_svc.lay_nguoi_dung(self.db, "NV001")
        self.assertFalse(resolve_user_perms(u_ql)["create_sale"])

        # Quản lý cấp thêm quyền view_reports cho NV002 (NV Bán hàng) -> NV002 mở được báo cáo doanh thu ngay!
        self.client.post("/quan-ly/phan-quyen", data={
            "action": "save_perms",
            "MaNV": "NV002",
            "VaiTro": "NhanVienBanHang",
            "perm_create_sale": "1",
            "perm_create_service": "1",
            "perm_view_reports": "1",
            "perm_revert_service": "1",
        }, follow_redirects=True)

        # Đồng thời tắt công tắc ChoPhepNVBanSuaPhieu trong THAMSO
        self.client.post("/quan-ly/quy-dinh", data={
            "action": "save_thamso",
            "TiLeTraTruoc": "40",
            "NguongCanhBaoTon": "5",
            "TenCuaHang": "SevenTeen Jewellers",
            "DiaChi": "123 Lê Lợi, Q.1, TP.HCM",
            "SoDienThoai": "0909171717",
            "Email": "lienhe@seventeenjewellers.vn",
            "ChoPhepNVBanSuaPhieu": "0",
            "ChoPhepNVKhoSuaPhieuMua": "1",
            "GhiChu": "Khóa tạm quyền tự sửa phiếu bán",
        }, follow_redirects=True)
        self.client.get("/dang-xuat")

        self._login("nhanvien", "nhanvien123")
        self.assertEqual(self.client.get("/quan-ly/bao-cao-doanh-thu").status_code, 200)
        pending_sales, _ = vou_svc.lay_danh_sach_phieu_ban(self.db, trang_thai="Chờ duyệt")
        self.assertGreaterEqual(len(pending_sales), 1)
        self.assertEqual(self.client.get(f"/quan-ly/phieu-ban/{pending_sales[0]['SoPhieuBan']}/sua").status_code, 403)


if __name__ == "__main__":
    unittest.main()
