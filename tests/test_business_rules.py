"""Bộ kiểm thử tự động toàn diện cho hệ thống SevenTeen Jewellers (21 bảng, kiến trúc 3 lớp,
ràng buộc nhập liệu, sửa/hủy chứng từ, tồn kho quá khứ, khóa kỳ, báo cáo doanh thu, tra cứu & phân quyền RBAC).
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
        presentation_files = [os.path.join(base_app, "auth.py")]
        bp_dir = os.path.join(base_app, "blueprints")
        for fn in os.listdir(bp_dir):
            if fn.endswith(".py") and fn != "__init__.py":
                presentation_files.append(os.path.join(bp_dir, fn))
        for path in presentation_files:
            with open(path, encoding="utf-8") as f:
                src = f.read()
            self.assertNotIn(".execute(", src, f"Phát hiện SQL trực tiếp trong Presentation: {path}")

    def test_02_sp003_unit_consistency_and_branding(self):
        """SP003 (1 lượng) dùng đúng đơn vị Lượng (cho phép thập phân) và giá nhất quán 10x SP001 (1 chỉ)."""
        sp1 = cat_svc.lay_san_pham(self.db, "SP001")
        sp3 = cat_svc.lay_san_pham(self.db, "SP003")
        self.assertEqual(sp1["TenDVT"], "Chỉ")
        self.assertEqual(sp1["ChoPhepThapPhan"], 1)
        self.assertEqual(sp3["TenDVT"], "Lượng")
        self.assertEqual(sp3["ChoPhepThapPhan"], 1)
        self.assertEqual(sp3["DonGiaMua"], sp1["DonGiaMua"] * 10)

        ts = set_svc.lay_tham_so(self.db)
        self.assertEqual(ts["TenCuaHang"], "SevenTeen Jewellers")

    def test_03_input_validation_negative_price_decimal_unit_and_phone(self):
        """Chặn đơn giá mua âm/0, chặn số thập phân cho Chiếc/Cặp/Viên, kiểm tra SĐT trên mọi biểu mẫu."""
        # 1. Đơn giá mua âm hoặc bằng 0 -> lỗi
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

        # 2. Số lượng thập phân cho Chiếc (SP004), Cặp (SP011), Viên (SP016) -> bị chặn trên Mua, Bán, Kiểm kê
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

        # 3. Số lượng thập phân cho Chỉ (SP001) & Lượng (SP003) -> được phép
        so_pm = vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today,
            [{"MaSP": "SP001", "SoLuong": 1.5, "DonGia": 8600000}, {"MaSP": "SP003", "SoLuong": 0.5, "DonGia": 86000000}],
            ma_nv="NV003",
        )
        self.assertTrue(so_pm.startswith("PM"))

        # 4. Kiểm tra định dạng số điện thoại (Nhà cung cấp, Phiếu bán, Phiếu dịch vụ)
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

        # Sản phẩm mới chưa phát sinh -> xóa vật lý được
        ma_moi, _ = cat_svc.luu_san_pham(self.db, None, {
            "TenSP": "Nhẫn thử nghiệm mới", "MaLoaiSP": "LSP02", "DonGiaMua": "1000000", "TinhTrang": "Đang kinh doanh"
        })
        cat_svc.xoa_san_pham(self.db, ma_moi)
        self.assertIsNone(cat_svc.lay_san_pham(self.db, ma_moi))

    def test_05_purchase_edit_cancel_and_negative_stock_prevention(self):
        """Sửa/hủy phiếu mua hàng tính lại tồn kho chính xác và chặn nếu gây tồn kho âm."""
        # Tạo sản phẩm mới với tồn = 0
        ma_sp, _ = cat_svc.luu_san_pham(self.db, None, {
            "TenSP": "Vòng vàng test kho", "MaLoaiSP": "LSP05", "DonGiaMua": "5000000", "TinhTrang": "Đang kinh doanh"
        })
        so_pm = vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today, [{"MaSP": ma_sp, "SoLuong": 5, "DonGia": 5000000}], ma_nv="NV003"
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 5)

        # Bán ra 4 chiếc -> còn 1 chiếc trong kho
        vou_svc.tao_phieu_ban(
            self.db, {"ten": "Khách test"}, [{"MaSP": ma_sp, "SoLuong": 4}],
            self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 1)

        # Sửa phiếu mua giảm từ 5 xuống 3 -> sẽ gây tồn = 1 - 2 = -1 -> PHẢI CHẶN
        with self.assertRaises(BusinessError):
            vou_svc.sua_phieu_mua(
                self.db, so_pm, "NCC001", self.today,
                [{"MaSP": ma_sp, "SoLuong": 3, "DonGia": 5000000}], ma_nv="NV003", is_manager=False,
            )
        # Hủy phiếu mua khi đã bán 4 -> sẽ gây tồn âm -> PHẢI CHẶN
        with self.assertRaises(BusinessError):
            vou_svc.huy_phieu_mua(self.db, so_pm, "Nhập sai lô", ma_nv="NV001", is_manager=True)

        # Sửa phiếu mua tăng từ 5 lên 6 -> tồn tăng từ 1 lên 2
        vou_svc.sua_phieu_mua(
            self.db, so_pm, "NCC001", self.today,
            [{"MaSP": ma_sp, "SoLuong": 6, "DonGia": 5200000}], ma_nv="NV003", is_manager=False,
        )
        sp_sau = cat_svc.lay_san_pham(self.db, ma_sp)
        self.assertEqual(sp_sau["SoLuongTon"], 2)
        self.assertEqual(sp_sau["DonGiaMua"], 5200000)

        # Tạo thêm 1 phiếu mua 3 chiếc rồi hủy phiếu đó (tồn 5 - 3 = 2 >= 0 -> hợp lệ)
        so_pm2 = vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today, [{"MaSP": ma_sp, "SoLuong": 3, "DonGia": 5500000}], ma_nv="NV003"
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 5)
        vou_svc.huy_phieu_mua(self.db, so_pm2, "Hủy phiếu nhập trùng", ma_nv="NV001", is_manager=True)
        self.assertEqual(cat_svc.lay_san_pham(self.db, ma_sp)["SoLuongTon"], 2)
        pm2, _ = vou_svc.lay_phieu_mua(self.db, so_pm2)
        self.assertEqual(pm2["TrangThai"], "Đã hủy")
        self.assertEqual(pm2["LyDoHuy"], "Hủy phiếu nhập trùng")

    def test_06_sale_edit_cancel_pricing_and_negative_stock_prevention(self):
        """Sửa/hủy phiếu bán hàng tính lại tồn kho, giữ nguyên giá cũ khi đổi % LN, chặn tồn âm."""
        ton_dau = cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"]  # tồn = 2
        so_pb = vou_svc.tao_phieu_ban(
            self.db, {"ten": "Khách VIP", "sdt": "0905556667"},
            [{"MaSP": "SP014", "SoLuong": 1}],
            self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        pb1, lines1 = vou_svc.lay_phieu_ban(self.db, so_pb)
        gia_ban_cu = lines1[0]["DonGiaBan"]
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"], ton_dau - 1)

        # Đổi % lợi nhuận LSP05 -> sửa số lượng trên phiếu cũ vẫn giữ nguyên giá bán lịch sử của phiếu
        cat_svc.luu_loai_san_pham(self.db, "LSP05", "Lắc & Vòng tay", "DVT02", 30, "NV001")

        # Tăng số lượng bán vượt quá tổng tồn khả dụng (ton_dau + 1) -> PHẢI CHẶN
        with self.assertRaises(BusinessError):
            vou_svc.sua_phieu_ban(
                self.db, so_pb, {"ten": "Khách VIP", "sdt": "0905556667"},
                [{"MaSP": "SP014", "SoLuong": ton_dau + 1}],
                self.today, ma_nv="NV002", pttt="Chuyển khoản", is_manager=False,
            )

        # Tăng số lượng bán lên đúng ton_dau (tồn về 0) -> hợp lệ & giữ giá cũ
        vou_svc.sua_phieu_ban(
            self.db, so_pb, {"ten": "Khách VIP", "sdt": "0905556667"},
            [{"MaSP": "SP014", "SoLuong": ton_dau}],
            self.today, ma_nv="NV002", pttt="Chuyển khoản", is_manager=False,
        )
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"], 0)
        _, lines2 = vou_svc.lay_phieu_ban(self.db, so_pb)
        self.assertEqual(lines2[0]["DonGiaBan"], gia_ban_cu)

        # Nhân viên không có quyền hủy phiếu bán
        with self.assertRaises(BusinessError):
            vou_svc.huy_phieu_ban(self.db, so_pb, ly_do_huy="Khách đổi ý", ma_nv="NV002", is_manager=False)

        # Quản lý hủy phiếu bán (bắt buộc lý do) -> hoàn kho đầy đủ
        vou_svc.huy_phieu_ban(self.db, so_pb, ly_do_huy="Khách đổi ý tại quầy", ma_nv="NV001", is_manager=True)
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP014")["SoLuongTon"], ton_dau)

    def test_07_service_edit_cancel_status_and_revenue_exclusion(self):
        """Phiếu dịch vụ: sửa trước bàn giao, chặn sửa/hủy sau khi đã giao, hủy loại khỏi doanh thu."""
        so_dv = vou_svc.tao_phieu_dich_vu(
            self.db, {"ten": "Chị Lan", "sdt": "0909000111"},
            [{"MaDichVu": "DV003", "SoLuong": 1, "ChiPhiRieng": 20000, "TraTruoc": 60000, "NgayGiaoDuKien": self.today}],
            self.today, ma_nv="NV002",
        )
        # Sửa phiếu dịch vụ khi chưa giao -> cập nhật thành công
        vou_svc.sua_phieu_dich_vu(
            self.db, so_dv, {"ten": "Chị Lan Anh", "sdt": "0909000111"},
            [{"MaDichVu": "DV003", "SoLuong": 2, "ChiPhiRieng": 0, "TraTruoc": 100000, "NgayGiaoDuKien": self.today}],
            self.today, ma_nv="NV002", is_manager=False,
        )
        p, lines, _rcp, _logs = vou_svc.lay_phieu_dich_vu(self.db, so_dv)
        self.assertEqual(p["TenKhachHang"], "Chị Lan Anh")
        self.assertEqual(p["TongTien"], 200000)
        self.assertEqual(p["DaThu"], 100000)

        # Bàn giao -> chặn sửa & chặn hủy
        ma_ct = lines[0]["MaChiTiet"]
        vou_svc.cap_nhat_tinh_trang_dich_vu(self.db, ma_ct, "Đã giao", ma_nv="NV002")
        with self.assertRaises(BusinessError):
            vou_svc.sua_phieu_dich_vu(
                self.db, so_dv, {"ten": "Chị Lan Anh", "sdt": "0909000111"},
                [{"MaDichVu": "DV003", "SoLuong": 1, "ChiPhiRieng": 0, "TraTruoc": 50000, "NgayGiaoDuKien": self.today}],
                self.today, ma_nv="NV001", is_manager=True,
            )
        with self.assertRaises(BusinessError):
            vou_svc.huy_phieu_dich_vu(self.db, so_dv, "Hủy nhầm", ma_nv="NV001", is_manager=True)

        # Quản lý chuyển ngược về Chưa giao rồi hủy -> doanh thu dịch vụ không còn tính phiếu hủy
        vou_svc.cap_nhat_tinh_trang_dich_vu(
            self.db, ma_ct, "Chưa giao", ma_nv="NV001", co_quyen_chuyen_nguoc=True, ly_do="Khách yêu cầu hủy dịch vụ"
        )
        t = date.today()
        dt_truoc = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)["tong_dv"]
        vou_svc.huy_phieu_dich_vu(self.db, so_dv, "Khách không làm nữa", ma_nv="NV001", is_manager=True)
        dt_sau = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)["tong_dv"]
        self.assertEqual(dt_truoc - dt_sau, 100000)

    def test_08_historical_stocktake_and_consistent_period_lock(self):
        """Kiểm kê ngày quá khứ phải dùng đúng tồn tại ngày đó; khóa kỳ phải chặn CẢ kiểm kê và mọi sửa/hủy."""
        past_day = (date.today() - timedelta(days=5)).isoformat()
        ton_map_past = {r["MaSP"]: r["TonTaiNgay"] for r in inv_svc.lay_ton_kho_tai_ngay(self.db, past_day)}
        ton_sp1_past = ton_map_past["SP001"]

        # Phát sinh nhập thêm 7 chỉ SP001 vào HÔM NAY (sau past_day)
        vou_svc.tao_phieu_mua(
            self.db, "NCC001", self.today, [{"MaSP": "SP001", "SoLuong": 7, "DonGia": 8600000}], ma_nv="NV003"
        )
        ton_sp1_now = cat_svc.lay_san_pham(self.db, "SP001")["SoLuongTon"]
        self.assertEqual(ton_sp1_now, ton_sp1_past + 7)

        # Kiểm kê tại past_day với TonThucTe = ton_sp1_past (khớp số tồn quá khứ, KHÔNG phải tồn hôm nay!)
        so_kk = inv_svc.tao_phieu_kiem_ke(
            self.db, past_day,
            [{"MaSP": "SP001", "TonThucTe": ton_sp1_past, "LyDoChenhLech": ""}],
            ma_nv="NV003",
        )
        _, kk_lines = inv_svc.lay_phieu_kiem_ke(self.db, so_kk)
        self.assertEqual(kk_lines[0]["TonHeThong"], ton_sp1_past)
        self.assertEqual(kk_lines[0]["ChenhLech"], 0)
        # Kiểm kê không làm đổi tồn kho hiện tại
        self.assertEqual(cat_svc.lay_san_pham(self.db, "SP001")["SoLuongTon"], ton_sp1_now)

        # Sao lưu, Chốt kỳ & Khóa kỳ tháng hiện tại
        bak_name, _ = set_svc.tao_ban_sao_luu()
        t = date.today()
        rep_svc.chot_ky_bao_cao(self.db, t.month, t.year, "NV001")
        rep_svc.khoa_ky_bao_cao(self.db, t.month, t.year)

        # Sau khi khóa kỳ -> PHẢI CHẶN cả phiếu kiểm kê mới, xác nhận kiểm kê, phiếu bán, phiếu mua!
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
        with self.assertRaises(BusinessError):
            vou_svc.tao_phieu_mua(
                self.db, "NCC001", self.today, [{"MaSP": "SP001", "SoLuong": 1, "DonGia": 8600000}], ma_nv="NV003"
            )

        # Phục hồi bản sao lưu -> kỳ mở lại
        set_svc.phuc_hoi_tu_file_tren_server(self.app.config["BACKUP_FOLDER"], bak_name)
        self.db = get_db()
        _, ky = rep_svc.bao_cao_ton_kho(self.db, t.month, t.year)
        self.assertIsNone(ky)

    def test_09_revenue_excludes_pending_and_cancelled_sales(self):
        """Báo cáo doanh thu CHỈ cộng phiếu bán Hoàn tất, tuyệt đối loại trừ Chờ xử lý và Đã hủy."""
        t = date.today()
        dt_base = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)["tong_ban"]

        # Tạo 1 đơn đang 'Chờ xử lý'
        so_cho = vou_svc.tao_phieu_ban(
            self.db, {"ten": "Đơn chờ xác nhận", "sdt": "0903334445"},
            [{"MaSP": "SP018", "SoLuong": 1}], self.today,
            nguon=vou_svc.NGUON_ONLINE, trang_thai=vou_svc.TT_CHO, ma_nv="NV002", pttt="Chuyển khoản",
        )
        # Tạo 1 đơn 'Hoàn tất' rồi hủy
        so_huy = vou_svc.tao_phieu_ban(
            self.db, {"ten": "Đơn bị hủy", "sdt": "0903334446"},
            [{"MaSP": "SP018", "SoLuong": 1}], self.today, ma_nv="NV002", pttt="Chuyển khoản",
        )
        vou_svc.huy_phieu_ban(self.db, so_huy, ly_do_huy="Test báo cáo", ma_nv="NV001", is_manager=True)

        rep = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)
        self.assertEqual(rep["tong_ban"], dt_base)
        self.assertGreaterEqual(rep["status_summary"]["Chờ xử lý"]["SoPhieu"], 1)
        self.assertGreaterEqual(rep["status_summary"]["Đã hủy"]["SoPhieu"], 1)

        # Khi xác nhận hoàn tất đơn chờ -> doanh thu mới tăng đúng bằng TongTien đơn đó
        pb_cho, _ = vou_svc.lay_phieu_ban(self.db, so_cho)
        vou_svc.hoan_tat_phieu_ban(self.db, so_cho, "NV002")
        rep2 = rep_svc.bao_cao_doanh_thu(self.db, t.month, t.year)
        self.assertEqual(rep2["tong_ban"], dt_base + pb_cho["TongTien"])

    def test_10_phone_search_and_customer_activity_history(self):
        """Tìm phiếu bán theo số điện thoại (có/không dấu cách, gạch ngang, +84) và xem lịch sử khách hàng."""
        for query in ("0901111222", "0901 111 222", "0901-111-222", "+84901111222"):
            rows, _ = vou_svc.lay_danh_sach_phieu_ban(self.db, q=query)
            self.assertGreaterEqual(len(rows), 1, f"Tìm phiếu bán theo SĐT '{query}' không ra kết quả")
            self.assertEqual(rows[0]["SoDienThoai"], "0901111222")

        hist = rep_svc.lay_lich_su_khach_hang(self.db, ten_kh="Nguyễn Văn An", sdt="0901111222")
        self.assertGreaterEqual(len(hist["sales"]), 1)
        self.assertGreaterEqual(len(hist["services"]), 1)

    def test_11_strict_rbac_and_dynamic_rules_http(self):
        """Kiểm tra bỏ trang khách hàng, phân quyền 3 vai trò chặt chẽ (menu + HTTP 403) và quy định động."""
        # Không còn trang khách hàng: / chuyển sang /dang-nhap, /san-pham trả về 404
        res_root = self.client.get("/", follow_redirects=False)
        self.assertEqual(res_root.status_code, 302)
        self.assertIn("/dang-nhap", res_root.location)
        self.assertEqual(self.client.get("/san-pham").status_code, 404)

        # 1. Nhân viên kho: CHỈ thấy & truy cập chức năng kho; bị 403 ở bán hàng, dịch vụ, doanh thu, quy định
        self._login("kho", "kho123")
        r_dash_kho = self.client.get("/quan-ly/")
        self.assertEqual(r_dash_kho.status_code, 200)
        html_kho = r_dash_kho.get_data(as_text=True)
        self.assertIn("SevenTeen Jewellers", html_kho)
        self.assertIn("/quan-ly/kiem-ke", html_kho)
        self.assertIn("/quan-ly/phieu-mua", html_kho)
        self.assertNotIn("/quan-ly/phieu-ban", html_kho)
        self.assertNotIn("/quan-ly/phieu-dich-vu", html_kho)
        self.assertNotIn("/quan-ly/quy-dinh", html_kho)

        self.assertEqual(self.client.get("/quan-ly/phieu-mua").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/kiem-ke").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/ton-kho").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phieu-ban").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/phieu-dich-vu").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/khach-hang").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/bao-cao-doanh-thu").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/quy-dinh").status_code, 403)
        self.client.get("/dang-xuat")

        # 2. Nhân viên bán hàng: CHỈ thấy & truy cập bán hàng, dịch vụ, khách, tra tồn; bị 403 ở mua, kiểm kê, báo cáo, quy định
        self._login("nhanvien", "nhanvien123")
        r_dash_nv = self.client.get("/quan-ly/")
        self.assertEqual(r_dash_nv.status_code, 200)
        html_nv = r_dash_nv.get_data(as_text=True)
        self.assertIn("/quan-ly/phieu-ban", html_nv)
        self.assertIn("/quan-ly/phieu-dich-vu", html_nv)
        self.assertIn("/quan-ly/khach-hang", html_nv)
        self.assertNotIn("/quan-ly/phieu-mua", html_nv)
        self.assertNotIn("/quan-ly/kiem-ke", html_nv)
        self.assertNotIn("/quan-ly/quy-dinh", html_nv)

        self.assertEqual(self.client.get("/quan-ly/phieu-ban").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/khach-hang/lich-su?sdt=0901111222").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/phieu-mua").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/kiem-ke").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/bao-cao-doanh-thu").status_code, 403)
        self.assertEqual(self.client.get("/quan-ly/quy-dinh").status_code, 403)
        self.client.get("/dang-xuat")

        # 3. Quản lý: toàn quyền & thay đổi quy định động có hiệu lực ngay
        self._login("admin", "admin123")
        self.assertEqual(self.client.get("/quan-ly/quy-dinh").status_code, 200)
        self.assertEqual(self.client.get("/quan-ly/bao-cao-doanh-thu").status_code, 200)
        res_save = self.client.post("/quan-ly/quy-dinh", data={
            "action": "save_thamso",
            "TiLeTraTruoc": "40",
            "NguongCanhBaoTon": "5",
            "TenCuaHang": "SevenTeen Jewellers",
            "DiaChi": "123 Lê Lợi, Q.1, TP.HCM",
            "SoDienThoai": "0909171717",
            "Email": "lienhe@seventeenjewellers.vn",
            "ChoPhepNVBanSuaPhieu": "0",
            "ChoPhepNVKhoSuaPhieuMua": "1",
            "GhiChu": "Tạm khóa quyền nhân viên bán tự sửa phiếu",
        }, follow_redirects=True)
        self.assertEqual(res_save.status_code, 200)
        self.client.get("/dang-xuat")

        # Sau khi Quản lý tắt ChoPhepNVBanSuaPhieu -> NV bán truy cập route sửa phiếu bán bị 403 ngay lập tức!
        self._login("nhanvien", "nhanvien123")
        sales, _ = vou_svc.lay_danh_sach_phieu_ban(self.db)
        self.assertEqual(self.client.get(f"/quan-ly/phieu-ban/{sales[0]['SoPhieuBan']}/sua").status_code, 403)


if __name__ == "__main__":
    unittest.main()
