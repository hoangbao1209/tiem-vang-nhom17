"""Tầng Nghiệp vụ (Business Layer): Lập & xác nhận Phiếu kiểm kê kho.
- Kiểm tra khóa kỳ kế toán nhất quán trước khi lập và xác nhận kiểm kê.
- Xác định đúng tồn kho hệ thống TẠI NGÀY kiểm kê (kể cả khi chọn ngày quá khứ).
- Kiểm tra số lượng thực tế theo đơn vị tính (nguyên / thập phân).
- Không bao giờ làm thay đổi SANPHAM.SoLuongTon khi lưu/xác nhận kiểm kê.
"""
from datetime import datetime

from .. import repositories as repo
from ..utils import BusinessError, parse_date, validate_ngay_lap, validate_quantity_by_unit
from .vouchers import _check_not_locked_period


def lay_ton_kho_tai_ngay(conn, ngay_kiem_ke):
    """Trả về tồn kho hệ thống của tất cả sản phẩm tính đến cuối ngày ngay_kiem_ke."""
    ngay = parse_date(ngay_kiem_ke, "Ngày kiểm kê")
    rows = repo.query_stock_as_of_date(conn, ngay)
    result = []
    for r in rows:
        d = dict(r)
        val = round(float(d["TonTaiNgay"]), 3)
        if abs(val) < 1e-9:
            val = 0.0
        d["TonTaiNgay"] = max(val, 0.0) if val < 0 and abs(val) < 1e-6 else val
        result.append(d)
    return result


def kiem_tra_ky_khoa_ngay(conn, ngay_str):
    """Kiểm tra xem ngày chọn có rơi vào kỳ kế toán đã khóa hay không (dùng cảnh báo UI)."""
    d = parse_date(ngay_str, "Ngày kiểm kê")
    nam, thang = int(d[:4]), int(d[5:7])
    ky = repo.get_period(conn, thang, nam)
    return ky is not None and ky["TrangThai"] == "Đã khóa"


def tao_phieu_kiem_ke(conn, ngay_kiem_ke, items, ma_nv, ghi_chu=None):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin người thực hiện kiểm kê.")
    ngay = validate_ngay_lap(ngay_kiem_ke, "Ngày kiểm kê")
    _check_not_locked_period(conn, ngay)

    # Xác định tồn hệ thống chính xác tại ngày kiểm kê (không dùng tồn hiện tại nếu kiểm kê quá khứ)
    ton_map = {r["MaSP"]: r for r in lay_ton_kho_tai_ngay(conn, ngay)}

    seen = set()
    lines = []
    for it in items:
        ma_sp = (it.get("MaSP") or "").strip()
        if not ma_sp or ma_sp in seen:
            continue
        seen.add(ma_sp)
        sp_info = ton_map.get(ma_sp)
        if sp_info is None:
            raise BusinessError(f"Sản phẩm mã “{ma_sp}” không tồn tại.")

        thuc_te = validate_quantity_by_unit(
            it.get("TonThucTe"),
            sp_info["TenSP"],
            sp_info["TenDVT"],
            sp_info["ChoPhepThapPhan"],
            allow_zero=True,
            label="Số lượng tồn thực tế",
        )
        he_thong = round(float(sp_info["TonTaiNgay"]), 3)
        if he_thong < 0:
            raise BusinessError(
                f"Tồn hệ thống của “{sp_info['TenSP']}” tại ngày {ngay} không hợp lệ ({he_thong:g})."
            )
        chenh_lech = round(thuc_te - he_thong, 3)
        if abs(chenh_lech) < 1e-9:
            chenh_lech = 0.0
        ly_do = (it.get("LyDoChenhLech") or "").strip()
        if abs(chenh_lech) > 1e-9 and not ly_do:
            raise BusinessError(
                f"“{sp_info['TenSP']}” có chênh lệch ({chenh_lech:+g} {sp_info['TenDVT']}), "
                "bắt buộc phải nhập lý do chênh lệch."
            )
        lines.append((ma_sp, he_thong, thuc_te, chenh_lech, ly_do or None))

    if not lines:
        raise BusinessError("Phiếu kiểm kê phải có ít nhất một sản phẩm.")

    try:
        prefix = f"KK{ngay[:4]}{ngay[5:7]}"
        so_phieu = repo.next_code(conn, "PHIEUKIEMKE", "SoPhieuKK", prefix, width=3)
        repo.insert_stocktake(conn, so_phieu, ngay, ma_nv, (ghi_chu or "").strip() or None)
        for ln in lines:
            repo.insert_stocktake_line(conn, so_phieu, *ln)
        conn.commit()
        return so_phieu
    except Exception:
        conn.rollback()
        raise


def xac_nhan_kiem_ke(conn, so_phieu_kk, ma_nv_xac_nhan, is_manager=False):
    p, _ = repo.get_stocktake(conn, so_phieu_kk)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu kiểm kê kho.")
    if p["TrangThaiXacNhan"] == "Đã xác nhận":
        raise BusinessError("Phiếu kiểm kê này đã được xác nhận trước đó.")
    if not is_manager:
        raise BusinessError("Chỉ Quản lý mới có quyền xác nhận phiếu kiểm kê kho.")
    if p["MaNV_KiemKe"] == ma_nv_xac_nhan:
        raise BusinessError("Người xác nhận phiếu kiểm kê phải khác nhân viên thực hiện kiểm kê.")
    _check_not_locked_period(conn, p["NgayKiemKe"])
    repo.confirm_stocktake(conn, so_phieu_kk, ma_nv_xac_nhan, datetime.now().strftime("%Y-%m-%d %H:%M"))
    conn.commit()


def lay_danh_sach_kiem_ke(conn):
    return repo.list_stocktakes(conn)


def lay_phieu_kiem_ke(conn, so_phieu_kk):
    return repo.get_stocktake(conn, so_phieu_kk)
