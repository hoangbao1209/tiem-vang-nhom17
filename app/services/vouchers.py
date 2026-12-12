"""Tầng Nghiệp vụ (Business Layer): Phiếu mua hàng, Phiếu bán hàng, Phiếu dịch vụ,
Thu tiền dịch vụ & Quản lý tình trạng với quy trình duyệt 4 trạng thái & tách bạch trách nhiệm:
  - Trạng thái chứng từ: Chờ duyệt -> Đã duyệt / Từ chối / Đã hủy.
  - Quản lý: KHÔNG được lập, sửa hay hủy chứng từ; CHỈ được Duyệt / Từ chối (khác người lập).
  - NV Bán hàng: lập, sửa (khi Chờ duyệt & quy định cho phép), hủy (khi Chờ duyệt) Phiếu bán & Dịch vụ.
  - NV Kho: lập, sửa (khi Chờ duyệt & quy định cho phép), hủy (khi Chờ duyệt) Phiếu mua hàng.
"""
from datetime import datetime

from .. import repositories as repo
from ..utils import (
    BusinessError,
    format_vnd,
    parse_date,
    to_int,
    validate_ngay_lap,
    validate_phone,
    validate_price,
    validate_quantity_by_unit,
)

TT_CHO_DUYET = "Chờ duyệt"
TT_DA_DUYET = "Đã duyệt"
TT_TU_CHOI = "Từ chối"
TT_DA_HUY = "Đã hủy"
NGUON_QUAY = "Tại quầy"

DV_CHUA_GIAO = "Chưa giao"
DV_DA_GIAO = "Đã giao"


def _now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _check_not_locked_period(conn, ngay_str):
    """Chặn lập, sửa, hủy, duyệt hoặc từ chối chứng từ nếu kỳ kế toán tương ứng đã khóa sổ."""
    d = parse_date(ngay_str, "Ngày chứng từ")
    nam, thang = int(d[:4]), int(d[5:7])
    ky = repo.get_period(conn, thang, nam)
    if ky is not None and ky["TrangThai"] == "Đã khóa":
        raise BusinessError(
            f"Kỳ kế toán tháng {thang:02d}/{nam} đã khóa sổ, không được phép lập, sửa, hủy hay duyệt chứng từ trong kỳ này."
        )


def _assert_not_manager_voucher_actor(conn, ma_nv, action_desc="thao tác chứng từ"):
    """Nguyên tắc tách bạch trách nhiệm: Quản lý không bao giờ được trực tiếp lập/sửa/hủy chứng từ."""
    u = repo.get_user_by_id(conn, ma_nv)
    if u is None:
        raise BusinessError("Không tìm thấy thông tin nhân viên thực hiện.")
    if u["VaiTro"] == "QuanLy":
        raise BusinessError(
            f"Quản lý không được phép {action_desc} trực tiếp để đảm bảo tách bạch trách nhiệm "
            "(Quản lý chỉ được xem, tra cứu và duyệt/từ chối phiếu của nhân viên)."
        )
    return u


def _voucher_prefix(tag, ngay_str):
    d = parse_date(ngay_str, "Ngày chứng từ")
    return f"{tag}{d[:4]}{d[5:7]}"


def _refresh_purchase_prices(conn, ma_sp_set):
    """Đồng bộ lại SANPHAM.DonGiaMua theo phiếu mua hàng còn hiệu lực gần nhất sau khi sửa/hủy/từ chối."""
    for ma_sp in ma_sp_set:
        latest = repo.get_latest_active_purchase_price(conn, ma_sp)
        if latest is not None:
            repo.update_product_buy_price(conn, ma_sp, latest)


# ------------------------------------------------------------------ HÀNG ĐỢI DUYỆT CHỨNG TỪ
def dem_phieu_cho_duyet(conn):
    return repo.count_pending_approvals(conn)


def lay_hang_doi_duyet(conn, loai="", trang_thai=TT_CHO_DUYET, q=""):
    return repo.list_approval_queue(conn, loai=loai, trang_thai=trang_thai, q=q)


# ------------------------------------------------------------------ PHIẾU MUA HÀNG
def _parse_purchase_lines(conn, items, existing_ma_sps=None):
    existing_ma_sps = existing_ma_sps or set()
    lines = []
    seen = set()
    for row_idx, it in enumerate(items, start=1):
        ma_sp = (it.get("MaSP") or "").strip()
        if not ma_sp:
            continue
        sp = repo.get_product(conn, ma_sp)
        if sp is None:
            raise BusinessError(f"Dòng {row_idx}: Sản phẩm mã “{ma_sp}” không tồn tại.")
        if ma_sp in seen:
            raise BusinessError(
                f"Dòng {row_idx}: Sản phẩm “{sp['TenSP']}” bị trùng lặp trong cùng phiếu mua hàng. "
                "Vui lòng gộp số lượng vào một dòng."
            )
        seen.add(ma_sp)
        if sp["TinhTrang"] != "Đang kinh doanh" and ma_sp not in existing_ma_sps:
            raise BusinessError(f"Dòng {row_idx}: Sản phẩm “{sp['TenSP']}” hiện đã ngừng kinh doanh.")

        sl = validate_quantity_by_unit(
            it.get("SoLuong"), sp["TenSP"], sp["TenDVT"], sp["ChoPhepThapPhan"],
            allow_zero=False, label="Số lượng mua",
        )
        dg = validate_price(
            it.get("DonGia"), label=f"Dòng {row_idx} (“{sp['TenSP']}”) – Đơn giá mua", allow_zero=False
        )
        lines.append((ma_sp, sl, dg))

    if not lines:
        raise BusinessError("Phiếu mua hàng phải có ít nhất một dòng sản phẩm hợp lệ.")
    return lines


def tao_phieu_mua(conn, ma_ncc, ngay_lap, items, ghi_chu=None, ma_nv=None):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên lập phiếu.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "lập phiếu mua hàng")
    ncc = repo.get_supplier(conn, (ma_ncc or "").strip())
    if ncc is None:
        raise BusinessError("Trường “Nhà cung cấp” là bắt buộc, vui lòng chọn nhà cung cấp.")
    if ncc["TinhTrang"] != "Đang hợp tác":
        raise BusinessError(f"Nhà cung cấp “{ncc['TenNCC']}” đã ngừng hợp tác, không thể lập phiếu mua.")
    ngay_chuan = validate_ngay_lap(ngay_lap, "Ngày lập phiếu mua")
    _check_not_locked_period(conn, ngay_chuan)

    lines = _parse_purchase_lines(conn, items)

    try:
        so_phieu = repo.next_code(conn, "PHIEUMUAHANG", "SoPhieuMua", _voucher_prefix("PM", ngay_chuan), width=3)
        repo.insert_purchase(
            conn, so_phieu, ngay_chuan, ncc["MaNCC"], ma_nv, (ghi_chu or "").strip() or None, trang_thai=TT_CHO_DUYET
        )
        for idx, (ma_sp, sl, dg) in enumerate(lines, start=1):
            repo.insert_purchase_line(conn, so_phieu, idx, ma_sp, sl, dg)
            repo.increase_stock_on_purchase(conn, ma_sp, sl, dg)
        conn.commit()
        return so_phieu
    except Exception:
        conn.rollback()
        raise


def sua_phieu_mua(conn, so_phieu, ma_ncc, ngay_lap, items, ghi_chu=None, ma_nv=None):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên thực hiện sửa phiếu.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "sửa phiếu mua hàng")
    p, old_lines = repo.get_purchase(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu mua hàng cần sửa.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(
            f"Phiếu mua hàng đang ở trạng thái “{p['TrangThai']}”. Chỉ được chỉnh sửa khi phiếu còn ở trạng thái “Chờ duyệt”."
        )
    if not bool(repo.get_tham_so(conn)["ChoPhepNVKhoSuaPhieuMua"]):
        raise BusinessError("Quy định hệ thống hiện không cho phép sửa phiếu mua hàng.")

    ngay_chuan = validate_ngay_lap(ngay_lap, "Ngày lập phiếu mua")
    _check_not_locked_period(conn, p["NgayLap"])
    _check_not_locked_period(conn, ngay_chuan)

    ncc = repo.get_supplier(conn, (ma_ncc or "").strip())
    if ncc is None:
        raise BusinessError("Trường “Nhà cung cấp” là bắt buộc, vui lòng chọn nhà cung cấp.")
    if ncc["MaNCC"] != p["MaNCC"] and ncc["TinhTrang"] != "Đang hợp tác":
        raise BusinessError(f"Nhà cung cấp “{ncc['TenNCC']}” đã ngừng hợp tác.")

    old_qty_map = {ln["MaSP"]: round(float(ln["SoLuong"]), 3) for ln in old_lines}
    new_lines = _parse_purchase_lines(conn, items, existing_ma_sps=set(old_qty_map.keys()))
    new_qty_map = {ma_sp: sl for ma_sp, sl, _dg in new_lines}
    affected = set(old_qty_map.keys()) | set(new_qty_map.keys())

    # Kiểm tra trước toàn bộ chênh lệch tồn kho để chặn tồn kho âm
    deltas = {}
    for ma_sp in affected:
        delta = round(new_qty_map.get(ma_sp, 0.0) - old_qty_map.get(ma_sp, 0.0), 3)
        deltas[ma_sp] = delta
        if delta < -1e-9:
            sp = repo.get_product(conn, ma_sp)
            sau_sua = round(float(sp["SoLuongTon"]) + delta, 3)
            if sau_sua < -1e-9:
                raise BusinessError(
                    f"Không thể sửa phiếu mua: sản phẩm “{sp['TenSP']}” hiện chỉ còn "
                    f"{sp['SoLuongTon']:g} {sp['TenDVT']} trong kho; giảm {abs(delta):g} {sp['TenDVT']} "
                    f"sẽ làm tồn kho âm ({sau_sua:g})."
                )

    old_total = float(p["TongTien"])
    new_total = round(sum(round(sl * dg, 2) for _, sl, dg in new_lines), 2)

    try:
        now = _now_str()
        for ma_sp, delta in deltas.items():
            if abs(delta) > 1e-9:
                if not repo.adjust_stock_atomic(conn, ma_sp, delta):
                    sp = repo.get_product(conn, ma_sp)
                    raise BusinessError(
                        f"Tồn kho của “{sp['TenSP']}” vừa thay đổi, không đủ để giảm số lượng mua."
                    )
        repo.update_purchase_header(conn, so_phieu, ngay_chuan, ncc["MaNCC"], (ghi_chu or "").strip() or None, now)
        repo.delete_purchase_lines(conn, so_phieu)
        for idx, (ma_sp, sl, dg) in enumerate(new_lines, start=1):
            repo.insert_purchase_line(conn, so_phieu, idx, ma_sp, sl, dg)
        _refresh_purchase_prices(conn, affected)
        repo.insert_rule_log(
            conn, "Sửa phiếu mua hàng", so_phieu,
            f"Tổng: {format_vnd(old_total)}", f"Tổng: {format_vnd(new_total)}",
            now, ma_nv, "Cập nhật nội dung phiếu mua và tính lại tồn kho",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def huy_phieu_mua(conn, so_phieu, ly_do_huy, ma_nv):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên hủy phiếu.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "hủy phiếu mua hàng")
    ly_do = (ly_do_huy or "").strip()
    if not ly_do:
        raise BusinessError("Vui lòng nhập lý do hủy phiếu mua hàng.")
    p, lines = repo.get_purchase(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu mua hàng.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(
            f"Phiếu mua hàng đang ở trạng thái “{p['TrangThai']}”. Chỉ được hủy khi phiếu còn “Chờ duyệt”."
        )
    _check_not_locked_period(conn, p["NgayLap"])

    for ct in lines:
        sp = repo.get_product(conn, ct["MaSP"])
        sau_huy = round(float(sp["SoLuongTon"]) - float(ct["SoLuong"]), 3)
        if sau_huy < -1e-9:
            raise BusinessError(
                f"Không thể hủy phiếu mua {so_phieu}: sản phẩm “{sp['TenSP']}” hiện chỉ còn "
                f"{sp['SoLuongTon']:g} {sp['TenDVT']} trong kho (nhỏ hơn số lượng nhập {ct['SoLuong']:g} {sp['TenDVT']}), "
                "hủy phiếu sẽ gây tồn kho âm."
            )

    try:
        now = _now_str()
        affected = set()
        for ct in lines:
            affected.add(ct["MaSP"])
            if not repo.adjust_stock_atomic(conn, ct["MaSP"], -float(ct["SoLuong"])):
                raise BusinessError("Tồn kho vừa thay đổi, không thể trừ tồn để hủy phiếu mua.")
        repo.cancel_purchase(conn, so_phieu, ly_do, now)
        _refresh_purchase_prices(conn, affected)
        repo.insert_rule_log(
            conn, "Hủy phiếu mua hàng", so_phieu, TT_CHO_DUYET, TT_DA_HUY, now, ma_nv, ly_do
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def duyet_phieu_mua(conn, so_phieu, ma_nv_duyet, can_approve=False):
    if not can_approve:
        raise BusinessError("Bạn không có quyền duyệt phiếu mua hàng.")
    p, _lines = repo.get_purchase(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu mua hàng.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(f"Phiếu mua hàng hiện ở trạng thái “{p['TrangThai']}”, không thể duyệt lại.")
    if p["MaNV_Lap"] == ma_nv_duyet:
        raise BusinessError("Người duyệt phiếu mua hàng phải khác nhân viên lập phiếu (không được tự duyệt).")
    _check_not_locked_period(conn, p["NgayLap"])

    now = _now_str()
    repo.approve_purchase(conn, so_phieu, ma_nv_duyet, now)
    repo.insert_rule_log(
        conn, "Duyệt phiếu mua hàng", so_phieu, TT_CHO_DUYET, TT_DA_DUYET, now, ma_nv_duyet,
        f"Phê duyệt phiếu mua từ {p['TenNCC']}",
    )
    conn.commit()


def tu_choi_phieu_mua(conn, so_phieu, ly_do_tu_choi, ma_nv_duyet, can_approve=False):
    if not can_approve:
        raise BusinessError("Bạn không có quyền từ chối phiếu mua hàng.")
    ly_do = (ly_do_tu_choi or "").strip()
    if not ly_do:
        raise BusinessError("Bắt buộc nhập lý do khi từ chối phiếu mua hàng.")
    p, lines = repo.get_purchase(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu mua hàng.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(f"Phiếu mua hàng hiện ở trạng thái “{p['TrangThai']}”, không thể từ chối.")
    if p["MaNV_Lap"] == ma_nv_duyet:
        raise BusinessError("Người từ chối phiếu mua hàng phải khác nhân viên lập phiếu.")
    _check_not_locked_period(conn, p["NgayLap"])

    for ct in lines:
        sp = repo.get_product(conn, ct["MaSP"])
        sau = round(float(sp["SoLuongTon"]) - float(ct["SoLuong"]), 3)
        if sau < -1e-9:
            raise BusinessError(
                f"Không thể từ chối phiếu mua {so_phieu}: sản phẩm “{sp['TenSP']}” hiện chỉ còn "
                f"{sp['SoLuongTon']:g} {sp['TenDVT']} (đã xuất bán một phần), trừ lại sẽ gây tồn kho âm."
            )

    try:
        now = _now_str()
        affected = set()
        for ct in lines:
            affected.add(ct["MaSP"])
            if not repo.adjust_stock_atomic(conn, ct["MaSP"], -float(ct["SoLuong"])):
                raise BusinessError("Tồn kho vừa thay đổi, không thể trừ lại tồn kho khi từ chối phiếu mua.")
        repo.reject_purchase(conn, so_phieu, ma_nv_duyet, now, ly_do)
        _refresh_purchase_prices(conn, affected)
        repo.insert_rule_log(
            conn, "Từ chối phiếu mua hàng", so_phieu, TT_CHO_DUYET, TT_TU_CHOI, now, ma_nv_duyet, ly_do
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def lay_danh_sach_phieu_mua(conn, q="", ma_ncc="", trang_thai="", tu_ngay="", den_ngay=""):
    rows = repo.list_purchases(
        conn, q=q, ma_ncc=ma_ncc, trang_thai=trang_thai, tu_ngay=tu_ngay, den_ngay=den_ngay
    )
    tong = sum(r["TongTien"] for r in rows if r["TrangThai"] == TT_DA_DUYET)
    return rows, tong


def lay_phieu_mua(conn, so_phieu):
    return repo.get_purchase(conn, so_phieu)


# ------------------------------------------------------------------ PHIẾU BÁN HÀNG
def tao_phieu_ban(
    conn,
    khach,
    items,
    ngay_lap,
    ghi_chu=None,
    ma_nv=None,
    pttt="Tiền mặt",
    so_tien_nhan=None,
):
    if pttt not in ("Tiền mặt", "Chuyển khoản"):
        raise BusinessError("Phương thức thanh toán phải là Tiền mặt hoặc Chuyển khoản.")
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên lập phiếu bán hàng.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "lập phiếu bán hàng")

    ngay_chuan = validate_ngay_lap(ngay_lap, "Ngày lập phiếu bán")
    _check_not_locked_period(conn, ngay_chuan)
    ngay_luu = ngay_lap.strip() if len(str(ngay_lap).strip()) > 10 else ngay_chuan

    ten_kh = ((khach or {}).get("ten") or "").strip() or "Khách lẻ"
    sdt = validate_phone((khach or {}).get("sdt"), required=False, label="Số điện thoại khách hàng")
    dia_chi = ((khach or {}).get("dia_chi") or "").strip() or None

    gop = {}
    for row_idx, it in enumerate(items, start=1):
        ma_sp = (it.get("MaSP") or "").strip()
        if not ma_sp:
            continue
        sp = repo.get_product(conn, ma_sp)
        if sp is None:
            raise BusinessError(f"Dòng {row_idx}: Sản phẩm mã “{ma_sp}” không tồn tại.")
        sl = validate_quantity_by_unit(
            it.get("SoLuong"), sp["TenSP"], sp["TenDVT"], sp["ChoPhepThapPhan"],
            allow_zero=False, label="Số lượng bán",
        )
        gop[ma_sp] = round(gop.get(ma_sp, 0.0) + sl, 3)

    if not gop:
        raise BusinessError("Phiếu bán hàng phải có ít nhất một sản phẩm hợp lệ.")

    try:
        lines = []
        for ma_sp, sl in gop.items():
            sp = repo.get_product(conn, ma_sp)
            if sp["TinhTrang"] != "Đang kinh doanh":
                raise BusinessError(f"Sản phẩm “{sp['TenSP']}” hiện đã ngừng kinh doanh.")
            if sp["SoLuongTon"] + 1e-9 < sl:
                raise BusinessError(
                    f"“{sp['TenSP']}” chỉ còn {sp['SoLuongTon']:g} {sp['TenDVT']} trong kho, không đủ để bán {sl:g} {sp['TenDVT']}."
                )
            don_gia_ban = float(sp["DonGiaBan"])
            if don_gia_ban <= 0:
                raise BusinessError(f"“{sp['TenSP']}” chưa có đơn giá bán hợp lệ (chưa có đơn giá mua).")
            lines.append((ma_sp, sl, don_gia_ban, round(sl * don_gia_ban, 2)))

        tong_tien = round(sum(x[3] for x in lines), 2)
        if pttt == "Tiền mặt":
            nhan = (
                validate_price(so_tien_nhan, label="Số tiền nhận từ khách", allow_zero=True)
                if so_tien_nhan not in (None, "")
                else tong_tien
            )
            if nhan + 1e-6 < tong_tien:
                raise BusinessError(
                    f"Số tiền khách đưa ({format_vnd(nhan)}) nhỏ hơn tổng tiền thanh toán ({format_vnd(tong_tien)})."
                )
        else:
            nhan = tong_tien

        so_phieu = repo.next_code(conn, "PHIEUBANHANG", "SoPhieuBan", _voucher_prefix("PB", ngay_chuan), width=3)
        repo.insert_sale(conn, {
            "SoPhieuBan": so_phieu,
            "NgayLap": ngay_luu,
            "TenKhachHang": ten_kh,
            "MaNV_Lap": ma_nv,
            "PhuongThucThanhToan": pttt,
            "TongTien": tong_tien,
            "SoTienNhan": nhan,
            "SoDienThoai": sdt,
            "DiaChi": dia_chi,
            "Nguon": NGUON_QUAY,
            "TrangThai": TT_CHO_DUYET,
            "GhiChu": (ghi_chu or "").strip() or None,
        })
        for idx, (ma_sp, sl, dg, _tt) in enumerate(lines, start=1):
            repo.insert_sale_line(conn, so_phieu, idx, ma_sp, sl, dg)
            if not repo.decrease_stock_atomic(conn, ma_sp, sl):
                raise BusinessError("Tồn kho vừa thay đổi bởi giao dịch khác, vui lòng kiểm tra lại.")
        conn.commit()
        return so_phieu
    except Exception:
        conn.rollback()
        raise


def sua_phieu_ban(
    conn,
    so_phieu,
    khach,
    items,
    ngay_lap,
    ghi_chu=None,
    ma_nv=None,
    pttt="Tiền mặt",
    so_tien_nhan=None,
):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên thực hiện sửa phiếu.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "sửa phiếu bán hàng")
    p, old_lines = repo.get_sale(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu bán hàng cần sửa.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(
            f"Phiếu bán hàng đang ở trạng thái “{p['TrangThai']}”. Chỉ được chỉnh sửa khi phiếu còn ở trạng thái “Chờ duyệt”."
        )
    if not bool(repo.get_tham_so(conn)["ChoPhepNVBanSuaPhieu"]):
        raise BusinessError("Quy định hệ thống hiện không cho phép sửa phiếu bán hàng.")
    if pttt not in ("Tiền mặt", "Chuyển khoản"):
        raise BusinessError("Phương thức thanh toán phải là Tiền mặt hoặc Chuyển khoản.")

    ngay_chuan = validate_ngay_lap(ngay_lap, "Ngày lập phiếu bán")
    _check_not_locked_period(conn, p["NgayLap"])
    _check_not_locked_period(conn, ngay_chuan)

    ten_kh = ((khach or {}).get("ten") or "").strip() or "Khách lẻ"
    sdt = validate_phone((khach or {}).get("sdt"), required=False, label="Số điện thoại khách hàng")
    dia_chi = ((khach or {}).get("dia_chi") or "").strip() or None

    old_qty_map = {ln["MaSP"]: round(float(ln["SoLuong"]), 3) for ln in old_lines}
    old_price_map = {ln["MaSP"]: float(ln["DonGiaBan"]) for ln in old_lines}

    gop = {}
    for row_idx, it in enumerate(items, start=1):
        ma_sp = (it.get("MaSP") or "").strip()
        if not ma_sp:
            continue
        sp = repo.get_product(conn, ma_sp)
        if sp is None:
            raise BusinessError(f"Dòng {row_idx}: Sản phẩm mã “{ma_sp}” không tồn tại.")
        if sp["TinhTrang"] != "Đang kinh doanh" and ma_sp not in old_qty_map:
            raise BusinessError(f"Dòng {row_idx}: Sản phẩm “{sp['TenSP']}” hiện đã ngừng kinh doanh.")
        sl = validate_quantity_by_unit(
            it.get("SoLuong"), sp["TenSP"], sp["TenDVT"], sp["ChoPhepThapPhan"],
            allow_zero=False, label="Số lượng bán",
        )
        gop[ma_sp] = round(gop.get(ma_sp, 0.0) + sl, 3)

    if not gop:
        raise BusinessError("Phiếu bán hàng phải có ít nhất một sản phẩm hợp lệ.")

    affected = set(old_qty_map.keys()) | set(gop.keys())
    deltas = {}
    lines = []
    for ma_sp in affected:
        delta = round(old_qty_map.get(ma_sp, 0.0) - gop.get(ma_sp, 0.0), 3)
        deltas[ma_sp] = delta
        if delta < -1e-9:
            sp = repo.get_product(conn, ma_sp)
            sau_sua = round(float(sp["SoLuongTon"]) + delta, 3)
            if sau_sua < -1e-9:
                raise BusinessError(
                    f"Không thể tăng số lượng bán của “{sp['TenSP']}”: tồn kho hiện tại chỉ còn "
                    f"{sp['SoLuongTon']:g} {sp['TenDVT']}, cần thêm {abs(delta):g} {sp['TenDVT']} (sẽ gây tồn kho âm)."
                )

    for ma_sp, sl in gop.items():
        sp = repo.get_product(conn, ma_sp)
        don_gia_ban = old_price_map.get(ma_sp, float(sp["DonGiaBan"]))
        if don_gia_ban <= 0:
            raise BusinessError(f"“{sp['TenSP']}” chưa có đơn giá bán hợp lệ.")
        lines.append((ma_sp, sl, don_gia_ban, round(sl * don_gia_ban, 2)))

    tong_tien = round(sum(x[3] for x in lines), 2)
    if pttt == "Tiền mặt":
        nhan = (
            validate_price(so_tien_nhan, label="Số tiền nhận từ khách", allow_zero=True)
            if so_tien_nhan not in (None, "")
            else tong_tien
        )
        if nhan + 1e-6 < tong_tien:
            raise BusinessError(
                f"Số tiền khách đưa ({format_vnd(nhan)}) nhỏ hơn tổng tiền thanh toán ({format_vnd(tong_tien)})."
            )
    else:
        nhan = tong_tien

    try:
        now = _now_str()
        for ma_sp, delta in deltas.items():
            if abs(delta) > 1e-9:
                if not repo.adjust_stock_atomic(conn, ma_sp, delta):
                    sp = repo.get_product(conn, ma_sp)
                    raise BusinessError(f"Tồn kho của “{sp['TenSP']}” không đủ để hoàn tất cập nhật.")

        repo.update_sale_header(conn, so_phieu, {
            "NgayLap": ngay_chuan,
            "TenKhachHang": ten_kh,
            "SoDienThoai": sdt,
            "DiaChi": dia_chi,
            "PhuongThucThanhToan": pttt,
            "TongTien": tong_tien,
            "SoTienNhan": nhan,
            "GhiChu": (ghi_chu or "").strip() or None,
            "NgayCapNhat": now,
        })
        repo.delete_sale_lines(conn, so_phieu)
        for idx, (ma_sp, sl, dg, _tt) in enumerate(lines, start=1):
            repo.insert_sale_line(conn, so_phieu, idx, ma_sp, sl, dg)

        repo.insert_rule_log(
            conn, "Sửa phiếu bán hàng", so_phieu,
            f"Tổng: {format_vnd(p['TongTien'])}", f"Tổng: {format_vnd(tong_tien)}",
            now, ma_nv, "Cập nhật phiếu bán hàng và điều chỉnh tồn kho",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def huy_phieu_ban(conn, so_phieu, ly_do_huy=None, ma_nv=None):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên hủy phiếu bán.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "hủy phiếu bán hàng")
    p, lines = repo.get_sale(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu bán hàng.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(
            f"Phiếu bán hàng đang ở trạng thái “{p['TrangThai']}”. Chỉ được hủy khi phiếu còn “Chờ duyệt”."
        )
    ly_do = (ly_do_huy or "").strip()
    if not ly_do:
        raise BusinessError("Vui lòng nhập lý do hủy phiếu bán hàng.")
    _check_not_locked_period(conn, p["NgayLap"])

    try:
        now = _now_str()
        for ct in lines:
            repo.restore_stock(conn, ct["MaSP"], ct["SoLuong"])
        repo.update_sale_cancel(conn, so_phieu, ly_do_huy=ly_do, ngay_cap_nhat=now)
        repo.insert_rule_log(
            conn, "Hủy phiếu bán hàng", so_phieu, TT_CHO_DUYET, TT_DA_HUY, now, ma_nv, ly_do
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def duyet_phieu_ban(conn, so_phieu, ma_nv_duyet, can_approve=False):
    if not can_approve:
        raise BusinessError("Bạn không có quyền duyệt phiếu bán hàng.")
    p, _lines = repo.get_sale(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu bán hàng.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(f"Phiếu bán hàng hiện ở trạng thái “{p['TrangThai']}”, không thể duyệt lại.")
    if p["MaNV_Lap"] == ma_nv_duyet:
        raise BusinessError("Người duyệt phiếu bán hàng phải khác nhân viên lập phiếu (không được tự duyệt).")
    _check_not_locked_period(conn, p["NgayLap"])

    now = _now_str()
    repo.approve_sale(conn, so_phieu, ma_nv_duyet, now)
    repo.insert_rule_log(
        conn, "Duyệt phiếu bán hàng", so_phieu, TT_CHO_DUYET, TT_DA_DUYET, now, ma_nv_duyet,
        f"Phê duyệt phiếu bán {format_vnd(p['TongTien'])}",
    )
    conn.commit()


def tu_choi_phieu_ban(conn, so_phieu, ly_do_tu_choi, ma_nv_duyet, can_approve=False):
    if not can_approve:
        raise BusinessError("Bạn không có quyền từ chối phiếu bán hàng.")
    ly_do = (ly_do_tu_choi or "").strip()
    if not ly_do:
        raise BusinessError("Bắt buộc nhập lý do khi từ chối phiếu bán hàng.")
    p, lines = repo.get_sale(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu bán hàng.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(f"Phiếu bán hàng hiện ở trạng thái “{p['TrangThai']}”, không thể từ chối.")
    if p["MaNV_Lap"] == ma_nv_duyet:
        raise BusinessError("Người từ chối phiếu bán hàng phải khác nhân viên lập phiếu.")
    _check_not_locked_period(conn, p["NgayLap"])

    try:
        now = _now_str()
        for ct in lines:
            repo.restore_stock(conn, ct["MaSP"], ct["SoLuong"])
        repo.reject_sale(conn, so_phieu, ma_nv_duyet, now, ly_do)
        repo.insert_rule_log(
            conn, "Từ chối phiếu bán hàng", so_phieu, TT_CHO_DUYET, TT_TU_CHOI, now, ma_nv_duyet, ly_do
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def lay_danh_sach_phieu_ban(conn, q="", nguon="", trang_thai="", pttt="", tu_ngay="", den_ngay=""):
    rows = repo.list_sales(
        conn, q=q, nguon=nguon, trang_thai=trang_thai, pttt=pttt, tu_ngay=tu_ngay, den_ngay=den_ngay
    )
    tong = sum(r["TongTien"] for r in rows if r["TrangThai"] == TT_DA_DUYET)
    return rows, tong


def lay_phieu_ban(conn, so_phieu):
    return repo.get_sale(conn, so_phieu)


# ------------------------------------------------------------------ PHIẾU DỊCH VỤ, THU TIỀN & TIẾN ĐỘ
def _parse_service_lines(conn, items, ngay_chuan, ti_le, old_price_map=None, existing_ma_dvs=None):
    old_price_map = old_price_map or {}
    existing_ma_dvs = existing_ma_dvs or set()
    lines = []
    for row_idx, it in enumerate(items, start=1):
        ma_dv = (it.get("MaDichVu") or "").strip()
        if not ma_dv:
            continue
        dv = repo.get_service(conn, ma_dv)
        if dv is None:
            raise BusinessError(f"Dòng {row_idx}: Dịch vụ mã “{ma_dv}” không tồn tại.")
        if dv["TinhTrang"] != "Đang hoạt động" and ma_dv not in existing_ma_dvs:
            raise BusinessError(f"Dòng {row_idx}: Dịch vụ “{dv['TenDichVu']}” hiện đã ngừng hoạt động.")
        sl = to_int(it.get("SoLuong"))
        if sl is None or sl <= 0:
            raise BusinessError(f"Dòng {row_idx} (“{dv['TenDichVu']}”): số lượng dịch vụ phải là số nguyên dương.")
        cpr = validate_price(
            it.get("ChiPhiRieng") if it.get("ChiPhiRieng") not in (None, "") else 0,
            label=f"Dòng {row_idx} (“{dv['TenDichVu']}”) – Chi phí riêng",
            allow_zero=True,
        )
        tra = validate_price(
            it.get("TraTruoc"),
            label=f"Dòng {row_idx} (“{dv['TenDichVu']}”) – Tiền trả trước",
            allow_zero=True,
        )
        ngay_giao = parse_date(it.get("NgayGiaoDuKien"), f"Dòng {row_idx} (“{dv['TenDichVu']}”) – Ngày giao dự kiến")
        if ngay_giao < ngay_chuan:
            raise BusinessError(
                f"Dòng {row_idx} (“{dv['TenDichVu']}”): ngày giao dự kiến không được trước ngày lập phiếu."
            )

        dg_co_ban = round(float(old_price_map.get(ma_dv, dv["DonGiaCoBan"])), 2)
        thanh_tien = round(sl * (dg_co_ban + cpr), 2)
        toi_thieu = round(thanh_tien * ti_le, 2)
        if tra + 1e-6 < toi_thieu:
            raise BusinessError(
                f"Dòng {row_idx} (“{dv['TenDichVu']}”): tiền trả trước phải đạt tối thiểu {format_vnd(toi_thieu)} "
                f"({round(ti_le * 100, 2):g}% thành tiền)."
            )
        if tra > thanh_tien + 1e-6:
            raise BusinessError(
                f"Dòng {row_idx} (“{dv['TenDichVu']}”): tiền trả trước không được vượt quá thành tiền ({format_vnd(thanh_tien)})."
            )
        ghi_chu_dong = (it.get("GhiChu") or "").strip() or None
        lines.append((ma_dv, dg_co_ban, cpr, sl, tra, ngay_giao, ghi_chu_dong))

    if not lines:
        raise BusinessError("Phiếu dịch vụ phải có ít nhất một hạng mục dịch vụ.")
    return lines


def tao_phieu_dich_vu(conn, khach, items, ngay_lap, ma_nv, hinh_thuc="Tiền mặt"):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên tiếp nhận dịch vụ.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "lập phiếu dịch vụ")
    ten_kh = ((khach or {}).get("ten") or "").strip()
    if not ten_kh:
        raise BusinessError("Trường “Họ tên khách hàng” là bắt buộc, không được để trống.")
    sdt = validate_phone((khach or {}).get("sdt"), required=True, label="Số điện thoại khách hàng")

    ngay_chuan = validate_ngay_lap(ngay_lap, "Ngày lập phiếu dịch vụ")
    _check_not_locked_period(conn, ngay_chuan)
    if hinh_thuc not in ("Tiền mặt", "Chuyển khoản"):
        hinh_thuc = "Tiền mặt"

    ti_le = float(repo.get_tham_so(conn)["TiLeTraTruoc"])
    lines = _parse_service_lines(conn, items, ngay_chuan, ti_le)

    try:
        so_phieu = repo.next_code(conn, "PHIEUDICHVU", "SoPhieuDV", _voucher_prefix("PDV", ngay_chuan), width=3)
        repo.insert_service_voucher(conn, so_phieu, ngay_chuan, ten_kh, sdt, ma_nv, ti_le, trang_thai=TT_CHO_DUYET)
        tong_tra = 0.0
        for idx, ln in enumerate(lines, start=1):
            repo.insert_service_line(conn, so_phieu, idx, *ln)
            tong_tra += ln[4]
        tong_tra = round(tong_tra, 2)
        if tong_tra > 0:
            ma_thu = repo.next_code(conn, "THUTIENDICHVU", "MaPhieuThuDV", _voucher_prefix("PTDV", ngay_chuan), width=3)
            repo.insert_service_receipt(
                conn, ma_thu, so_phieu, ngay_chuan, tong_tra,
                "Thu trả trước", hinh_thuc, ma_nv, "Thu tiền đặt trước khi tiếp nhận phiếu dịch vụ",
            )
        conn.commit()
        return so_phieu
    except Exception:
        conn.rollback()
        raise


def sua_phieu_dich_vu(conn, so_phieu, khach, items, ngay_lap, ma_nv, hinh_thuc="Tiền mặt"):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên thực hiện sửa phiếu.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "sửa phiếu dịch vụ")
    p, old_lines, _receipts, _logs = repo.get_service_voucher(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu dịch vụ cần sửa.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(
            f"Phiếu dịch vụ đang ở trạng thái “{p['TrangThai']}”. Chỉ được chỉnh sửa khi phiếu còn ở trạng thái “Chờ duyệt”."
        )
    if not bool(repo.get_tham_so(conn)["ChoPhepNVBanSuaPhieu"]):
        raise BusinessError("Quy định hệ thống hiện không cho phép sửa phiếu dịch vụ.")
    if any(ln["TinhTrang"] == DV_DA_GIAO for ln in old_lines):
        raise BusinessError("Không thể sửa phiếu dịch vụ khi đã có hạng mục bàn giao (Đã giao).")
    if repo.count_service_post_receipts(conn, so_phieu) > 0:
        raise BusinessError("Không thể sửa phiếu dịch vụ đã phát sinh phiếu thu phần còn lại.")

    ten_kh = ((khach or {}).get("ten") or "").strip()
    if not ten_kh:
        raise BusinessError("Trường “Họ tên khách hàng” là bắt buộc, không được để trống.")
    sdt = validate_phone((khach or {}).get("sdt"), required=True, label="Số điện thoại khách hàng")

    ngay_chuan = validate_ngay_lap(ngay_lap, "Ngày lập phiếu dịch vụ")
    _check_not_locked_period(conn, p["NgayLap"])
    _check_not_locked_period(conn, ngay_chuan)
    if hinh_thuc not in ("Tiền mặt", "Chuyển khoản"):
        hinh_thuc = "Tiền mặt"

    ti_le = float(p["TiLeTraTruocApDung"])
    old_price_map = {ln["MaDichVu"]: float(ln["DonGiaDichVu"]) for ln in old_lines}
    lines = _parse_service_lines(
        conn, items, ngay_chuan, ti_le, old_price_map=old_price_map, existing_ma_dvs=set(old_price_map.keys())
    )
    new_total = round(sum(ln[3] * (ln[1] + ln[2]) for ln in lines), 2)

    try:
        now = _now_str()
        repo.update_service_voucher_header(conn, so_phieu, ngay_chuan, ten_kh, sdt, now)
        repo.delete_service_lines(conn, so_phieu)
        tong_tra = 0.0
        for idx, ln in enumerate(lines, start=1):
            repo.insert_service_line(conn, so_phieu, idx, *ln)
            tong_tra += ln[4]
        tong_tra = round(tong_tra, 2)

        repo.delete_service_prepay_receipts(conn, so_phieu)
        if tong_tra > 0:
            ma_thu = repo.next_code(conn, "THUTIENDICHVU", "MaPhieuThuDV", _voucher_prefix("PTDV", ngay_chuan), width=3)
            repo.insert_service_receipt(
                conn, ma_thu, so_phieu, ngay_chuan, tong_tra,
                "Thu trả trước", hinh_thuc, ma_nv, "Cập nhật tiền đặt trước theo phiếu dịch vụ đã sửa",
            )

        repo.insert_rule_log(
            conn, "Sửa phiếu dịch vụ", so_phieu,
            f"Tổng: {format_vnd(p['TongTien'])}", f"Tổng: {format_vnd(new_total)}",
            now, ma_nv, "Cập nhật thông tin và hạng mục phiếu dịch vụ",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def huy_phieu_dich_vu(conn, so_phieu, ly_do_huy, ma_nv):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên hủy phiếu dịch vụ.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "hủy phiếu dịch vụ")
    ly_do = (ly_do_huy or "").strip()
    if not ly_do:
        raise BusinessError("Vui lòng nhập lý do hủy phiếu dịch vụ.")
    p, lines, _receipts, _logs = repo.get_service_voucher(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu dịch vụ.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(
            f"Phiếu dịch vụ đang ở trạng thái “{p['TrangThai']}”. Chỉ được hủy khi phiếu còn “Chờ duyệt”."
        )
    if any(ln["TinhTrang"] == DV_DA_GIAO for ln in lines):
        raise BusinessError(
            "Không thể hủy phiếu dịch vụ đã có hạng mục bàn giao cho khách. "
            "Cần chuyển ngược trạng thái hạng mục về Chưa giao trước nếu cần xử lý."
        )
    _check_not_locked_period(conn, p["NgayLap"])

    try:
        now = _now_str()
        repo.cancel_service_voucher(conn, so_phieu, ly_do, now)
        repo.insert_rule_log(
            conn, "Hủy phiếu dịch vụ", so_phieu, TT_CHO_DUYET, TT_DA_HUY, now, ma_nv, ly_do
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def duyet_phieu_dich_vu(conn, so_phieu, ma_nv_duyet, can_approve=False):
    if not can_approve:
        raise BusinessError("Bạn không có quyền duyệt phiếu dịch vụ.")
    p, _lines, _rcp, _logs = repo.get_service_voucher(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu dịch vụ.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(f"Phiếu dịch vụ hiện ở trạng thái “{p['TrangThai']}”, không thể duyệt lại.")
    if p["MaNV_Lap"] == ma_nv_duyet:
        raise BusinessError("Người duyệt phiếu dịch vụ phải khác nhân viên lập phiếu (không được tự duyệt).")
    _check_not_locked_period(conn, p["NgayLap"])

    now = _now_str()
    repo.approve_service_voucher(conn, so_phieu, ma_nv_duyet, now)
    repo.insert_rule_log(
        conn, "Duyệt phiếu dịch vụ", so_phieu, TT_CHO_DUYET, TT_DA_DUYET, now, ma_nv_duyet,
        f"Phê duyệt phiếu dịch vụ khách {p['TenKhachHang']}",
    )
    conn.commit()


def tu_choi_phieu_dich_vu(conn, so_phieu, ly_do_tu_choi, ma_nv_duyet, can_approve=False):
    if not can_approve:
        raise BusinessError("Bạn không có quyền từ chối phiếu dịch vụ.")
    ly_do = (ly_do_tu_choi or "").strip()
    if not ly_do:
        raise BusinessError("Bắt buộc nhập lý do khi từ chối phiếu dịch vụ.")
    p, lines, _rcp, _logs = repo.get_service_voucher(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu dịch vụ.")
    if p["TrangThai"] != TT_CHO_DUYET:
        raise BusinessError(f"Phiếu dịch vụ hiện ở trạng thái “{p['TrangThai']}”, không thể từ chối.")
    if p["MaNV_Lap"] == ma_nv_duyet:
        raise BusinessError("Người từ chối phiếu dịch vụ phải khác nhân viên lập phiếu.")
    if any(ln["TinhTrang"] == DV_DA_GIAO for ln in lines):
        raise BusinessError("Không thể từ chối phiếu dịch vụ đã có hạng mục bàn giao cho khách.")
    _check_not_locked_period(conn, p["NgayLap"])

    now = _now_str()
    repo.reject_service_voucher(conn, so_phieu, ma_nv_duyet, now, ly_do)
    repo.insert_rule_log(
        conn, "Từ chối phiếu dịch vụ", so_phieu, TT_CHO_DUYET, TT_TU_CHOI, now, ma_nv_duyet, ly_do
    )
    conn.commit()


def lay_danh_sach_phieu_dich_vu(conn, q="", tinh_trang="", trang_thai="", tu_ngay="", den_ngay=""):
    rows = repo.list_service_vouchers(
        conn, q=q, tinh_trang=tinh_trang, trang_thai=trang_thai, tu_ngay=tu_ngay, den_ngay=den_ngay
    )
    tong = sum(r["TongTien"] for r in rows if r["TrangThai"] == TT_DA_DUYET)
    return rows, tong


def lay_phieu_dich_vu(conn, so_phieu):
    return repo.get_service_voucher(conn, so_phieu)


def thu_tien_dich_vu(conn, so_phieu, so_tien, hinh_thuc="Tiền mặt", ma_nv=None, ghi_chu=None, ngay_thu=None):
    if not ma_nv:
        raise BusinessError("Thiếu thông tin nhân viên thu tiền.")
    _assert_not_manager_voucher_actor(conn, ma_nv, "lập phiếu thu tiền dịch vụ")
    p, _, _, _ = repo.get_service_voucher(conn, so_phieu)
    if p is None:
        raise BusinessError("Không tìm thấy phiếu dịch vụ.")
    if p["TrangThai"] in (TT_DA_HUY, TT_TU_CHOI):
        raise BusinessError(f"Phiếu dịch vụ đã {p['TrangThai'].lower()}, không thể lập phiếu thu tiền.")
    so_tien_val = validate_price(so_tien, label="Số tiền thu", allow_zero=False)
    if hinh_thuc not in ("Tiền mặt", "Chuyển khoản"):
        hinh_thuc = "Tiền mặt"

    con_phai_thu = round(p["TongTien"] - p["DaThu"], 2)
    if so_tien_val > con_phai_thu + 1e-6:
        raise BusinessError(
            f"Số tiền thu ({format_vnd(so_tien_val)}) vượt quá số tiền còn phải thu ({format_vnd(con_phai_thu)})."
        )

    ngay_str = ngay_thu or datetime.now().strftime("%Y-%m-%d %H:%M")
    _check_not_locked_period(conn, ngay_str)
    ma_thu = repo.next_code(conn, "THUTIENDICHVU", "MaPhieuThuDV", _voucher_prefix("PTDV", ngay_str), width=3)
    repo.insert_service_receipt(
        conn, ma_thu, so_phieu, ngay_str, so_tien_val,
        "Thu phần còn lại", hinh_thuc, ma_nv, (ghi_chu or "").strip() or None,
    )
    conn.commit()
    return ma_thu


def cap_nhat_tinh_trang_dich_vu(
    conn, ma_chi_tiet, tinh_trang_moi, ma_nv, co_quyen_chuyen_nguoc=False, ly_do=None, ghi_chu=None
):
    ct = repo.get_service_line(conn, ma_chi_tiet)
    if ct is None:
        raise BusinessError("Không tìm thấy dòng dịch vụ cần cập nhật.")
    if ct["TrangThaiPhieu"] in (TT_DA_HUY, TT_TU_CHOI):
        raise BusinessError(f"Phiếu dịch vụ đã {ct['TrangThaiPhieu'].lower()}, không thể cập nhật tình trạng.")
    _check_not_locked_period(conn, ct["NgayLap"])

    cu = ct["TinhTrang"]
    if tinh_trang_moi not in (DV_CHUA_GIAO, DV_DA_GIAO):
        raise BusinessError("Tình trạng mới không hợp lệ.")
    if cu == tinh_trang_moi:
        raise BusinessError(f"Hạng mục này hiện đã ở trạng thái “{tinh_trang_moi}”.")

    ly_do_s = (ly_do or "").strip() or None
    if cu == DV_CHUA_GIAO and tinh_trang_moi == DV_DA_GIAO:
        _assert_not_manager_voucher_actor(conn, ma_nv, "xác nhận bàn giao dịch vụ")
    if cu == DV_DA_GIAO and tinh_trang_moi == DV_CHUA_GIAO:
        if not co_quyen_chuyen_nguoc:
            raise BusinessError("Bạn không có quyền chuyển ngược trạng thái từ “Đã giao” về “Chưa giao”.")
        if not ly_do_s:
            raise BusinessError("Bắt buộc phải nhập lý do khi chuyển ngược trạng thái từ “Đã giao” về “Chưa giao”.")

    ghi_chu_s = ghi_chu.strip() or None if ghi_chu is not None else None
    try:
        repo.update_service_line_status(conn, ma_chi_tiet, tinh_trang_moi, ghi_chu=ghi_chu_s)
        repo.insert_status_history(
            conn, ma_chi_tiet, ma_nv, _now_str(), cu, tinh_trang_moi, ly_do_s
        )
        conn.commit()
        return ct["SoPhieuDV"]
    except Exception:
        conn.rollback()
        raise


def lay_bang_tien_do_dich_vu(conn, q="", tinh_trang=DV_CHUA_GIAO):
    return repo.list_service_status_items(conn, q=q, tinh_trang=tinh_trang)
