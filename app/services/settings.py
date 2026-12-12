"""Tầng Nghiệp vụ (Business Layer): Xác thực người dùng, Cấp phát quyền động (3 vai trò + QuyenChiTiet),
Thay đổi quy định hệ thống (THAMSO), Nhật ký thay đổi, và Sao lưu / Phục hồi CSDL.
"""
import os
import re
import sqlite3
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from .. import db as db_mod
from .. import repositories as repo
from ..permissions import (
    PERM_DEFS,
    PERM_KEYS,
    VALID_ROLES,
    default_perms_for_role,
    resolve_user_perms,
    serialize_user_perms,
)
from ..utils import BusinessError, ROLE_LABELS, to_float, to_int, validate_phone


# ------------------------------------------------------------------ XÁC THỰC & TÀI KHOẢN & CẤP PHÁT QUYỀN
def xac_thuc_dang_nhap(conn, username, password):
    user = repo.get_user_by_username(conn, (username or "").strip())
    if user is None or not check_password_hash(user["MatKhau"], password or ""):
        raise BusinessError("Tên đăng nhập hoặc mật khẩu không đúng.")
    if user["TinhTrang"] != "Đang làm việc":
        raise BusinessError("Tài khoản này đã ngừng hoạt động (Đã nghỉ việc).")
    return user


def lay_nguoi_dung(conn, ma_nv):
    return repo.get_user_by_id(conn, ma_nv)


def lay_danh_sach_nguoi_dung(conn):
    return repo.list_users(conn)


def lay_danh_sach_nguoi_dung_kem_quyen(conn):
    """Trả về danh sách người dùng kèm bản đồ quyền chi tiết đã giải mã để hiển thị ở ma trận phân quyền."""
    rows = repo.list_users(conn)
    out = []
    for u in rows:
        d = dict(u)
        d["perms"] = resolve_user_perms(u)
        out.append(d)
    return out


def tao_tai_khoan(conn, ten_dang_nhap, mat_khau, ten_nv, vai_tro, co_quyen_chuyen_nguoc=False, perms_override=None):
    u = (ten_dang_nhap or "").strip()
    pw = mat_khau or ""
    ten = (ten_nv or "").strip()
    if not u or len(u) < 3 or not re.fullmatch(r"[A-Za-z0-9_.\-]+", u):
        raise BusinessError("Tên đăng nhập phải có ít nhất 3 ký tự (chỉ gồm chữ, số, _, ., -).")
    if len(pw) < 6:
        raise BusinessError("Mật khẩu phải có ít nhất 6 ký tự.")
    if not ten:
        raise BusinessError("Trường “Họ tên nhân viên” là bắt buộc, không được để trống.")
    if vai_tro not in VALID_ROLES:
        raise BusinessError("Vai trò phải là Quản lý, Nhân viên bán hàng hoặc Nhân viên kho.")

    base = default_perms_for_role(vai_tro)
    if isinstance(perms_override, dict):
        for k in PERM_KEYS:
            if k in perms_override:
                base[k] = bool(perms_override[k])
    if co_quyen_chuyen_nguoc:
        base["revert_service"] = True

    perms_json, clean_perms = serialize_user_perms(vai_tro, base)
    quyen_cn = 1 if clean_perms.get("revert_service") else 0

    try:
        ma_nv = repo.next_code(conn, "NGUOIDUNG", "MaNV", "NV", width=3)
        repo.insert_user(conn, ma_nv, ten, vai_tro, u, generate_password_hash(pw), quyen_cn, quyen_chi_tiet=perms_json)
        conn.commit()
        return ma_nv
    except sqlite3.IntegrityError:
        conn.rollback()
        raise BusinessError(f"Tên đăng nhập “{u}” đã tồn tại.")


def doi_mat_khau(conn, ma_nv, mat_khau_cu, mat_khau_moi, xac_nhan):
    user = repo.get_user_by_id(conn, ma_nv)
    if user is None:
        raise BusinessError("Không tìm thấy tài khoản.")
    if not check_password_hash(user["MatKhau"], mat_khau_cu or ""):
        raise BusinessError("Mật khẩu hiện tại không chính xác.")
    if not mat_khau_moi or len(mat_khau_moi) < 6:
        raise BusinessError("Mật khẩu mới phải có ít nhất 6 ký tự.")
    if mat_khau_moi != xac_nhan:
        raise BusinessError("Xác nhận mật khẩu mới không khớp.")
    repo.update_user_password(conn, ma_nv, generate_password_hash(mat_khau_moi))
    conn.commit()


def cap_nhat_vai_tro_tai_khoan(conn, ma_nv, vai_tro_moi, current_ma_nv, actor_ma_nv):
    if ma_nv == current_ma_nv:
        raise BusinessError("Không thể tự thay đổi vai trò của tài khoản đang đăng nhập.")
    u = repo.get_user_by_id(conn, ma_nv)
    if u is None:
        raise BusinessError("Không tìm thấy nhân viên.")
    if vai_tro_moi not in VALID_ROLES:
        raise BusinessError("Vai trò được chọn không hợp lệ.")
    if u["VaiTro"] == "QuanLy" and vai_tro_moi != "QuanLy" and repo.count_active_managers(conn) <= 1:
        raise BusinessError("Hệ thống phải còn ít nhất một tài khoản Quản lý đang làm việc.")
    if u["VaiTro"] == vai_tro_moi:
        return u["TenNV"], False
    perms_json, clean = serialize_user_perms(vai_tro_moi, default_perms_for_role(vai_tro_moi))
    co_quyen = 1 if clean.get("revert_service") else 0
    repo.update_user_role(conn, ma_nv, vai_tro_moi, co_quyen, quyen_chi_tiet=perms_json)
    repo.insert_rule_log(
        conn, "Phân quyền tài khoản", ma_nv,
        ROLE_LABELS.get(u["VaiTro"], u["VaiTro"]),
        ROLE_LABELS.get(vai_tro_moi, vai_tro_moi),
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        actor_ma_nv,
        f"Thay đổi vai trò nhân viên {u['TenNV']} và áp dụng bộ quyền mặc định mới",
    )
    conn.commit()
    return u["TenNV"], True


def cap_nhat_quyen_tai_khoan(conn, ma_nv, vai_tro_moi, perms_dict, current_ma_nv, actor_ma_nv):
    """Cấp phát / thu hồi quyền chi tiết cho một tài khoản (khóa cứng 4 quyền lập phiếu với Quản lý)."""
    u = repo.get_user_by_id(conn, ma_nv)
    if u is None:
        raise BusinessError("Không tìm thấy nhân viên cần cấp quyền.")
    role_target = vai_tro_moi if vai_tro_moi in VALID_ROLES else u["VaiTro"]
    if ma_nv == current_ma_nv and role_target != u["VaiTro"]:
        raise BusinessError("Không thể tự thay đổi vai trò của tài khoản đang đăng nhập.")
    if ma_nv == current_ma_nv and not bool((perms_dict or {}).get("manage_users", True)):
        raise BusinessError("Không thể tự thu hồi quyền quản lý phân quyền của chính mình.")
    if u["VaiTro"] == "QuanLy" and role_target != "QuanLy" and repo.count_active_managers(conn) <= 1:
        raise BusinessError("Hệ thống phải còn ít nhất một tài khoản Quản lý đang làm việc.")

    old_perms = resolve_user_perms(u)
    perms_json, clean_perms = serialize_user_perms(role_target, perms_dict)
    co_quyen = 1 if clean_perms.get("revert_service") else 0

    changed_labels = []
    if role_target != u["VaiTro"]:
        changed_labels.append(f"Vai trò: {ROLE_LABELS.get(u['VaiTro'])} → {ROLE_LABELS.get(role_target)}")
    for d in PERM_DEFS:
        k = d["key"]
        if bool(old_perms.get(k)) != bool(clean_perms.get(k)):
            changed_labels.append(f"{'Cấp' if clean_perms[k] else 'Thu hồi'} [{d['label']}]")

    if not changed_labels:
        return u["TenNV"], False

    repo.update_user_role(conn, ma_nv, role_target, co_quyen, quyen_chi_tiet=perms_json)
    repo.insert_rule_log(
        conn,
        "Cấp phát quyền",
        ma_nv,
        f"{ROLE_LABELS.get(u['VaiTro'])} ({sum(1 for v in old_perms.values() if v)} quyền)",
        f"{ROLE_LABELS.get(role_target)} ({sum(1 for v in clean_perms.values() if v)} quyền)",
        datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        actor_ma_nv,
        "; ".join(changed_labels[:6]),
    )
    conn.commit()
    return u["TenNV"], True


def dao_quyen_chuyen_nguoc(conn, ma_nv, actor_ma_nv=None):
    u = repo.get_user_by_id(conn, ma_nv)
    if u is None:
        raise BusinessError("Không tìm thấy nhân viên.")
    perms = resolve_user_perms(u)
    moi = 0 if perms.get("revert_service") else 1
    perms["revert_service"] = bool(moi)
    perms_json, _ = serialize_user_perms(u["VaiTro"], perms)
    repo.update_user_revert_perm(conn, ma_nv, moi, quyen_chi_tiet=perms_json)
    if actor_ma_nv:
        repo.insert_rule_log(
            conn, "Cấp phát quyền", ma_nv,
            "Chuyển ngược DV: Bật" if not moi else "Chuyển ngược DV: Tắt",
            "Chuyển ngược DV: Bật" if moi else "Chuyển ngược DV: Tắt",
            datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            actor_ma_nv,
            f"{'Cấp' if moi else 'Thu hồi'} quyền chuyển ngược trạng thái dịch vụ cho {u['TenNV']}",
        )
    conn.commit()
    return u["TenNV"], bool(moi)


def doi_trang_thai_tai_khoan(conn, ma_nv, current_ma_nv):
    if ma_nv == current_ma_nv:
        raise BusinessError("Không thể tự khóa tài khoản đang đăng nhập.")
    u = repo.get_user_by_id(conn, ma_nv)
    if u is None:
        raise BusinessError("Không tìm thấy tài khoản.")
    moi = "Đã nghỉ việc" if u["TinhTrang"] == "Đang làm việc" else "Đang làm việc"
    if u["VaiTro"] == "QuanLy" and moi == "Đã nghỉ việc" and repo.count_active_managers(conn) <= 1:
        raise BusinessError("Không thể khóa tài khoản Quản lý duy nhất đang hoạt động.")
    repo.update_user_status(conn, ma_nv, moi)
    conn.commit()
    return u["TenNV"], moi


def xoa_tai_khoan(conn, ma_nv, current_ma_nv):
    if ma_nv == current_ma_nv:
        raise BusinessError("Không thể tự xóa tài khoản đang đăng nhập.")
    users = {u["MaNV"]: u for u in repo.list_users(conn)}
    u = users.get(ma_nv)
    if u is None:
        raise BusinessError("Không tìm thấy tài khoản.")
    if u["DaPhatSinh"]:
        raise BusinessError(
            f"Tài khoản “{u['TenNV']}” đã phát sinh chứng từ/nhật ký nên không thể xóa vật lý. "
            "Hãy chuyển sang trạng thái “Đã nghỉ việc”."
        )
    if u["VaiTro"] == "QuanLy" and repo.count_active_managers(conn) <= 1:
        raise BusinessError("Không thể xóa tài khoản Quản lý duy nhất trong hệ thống.")
    repo.delete_user(conn, ma_nv)
    conn.commit()
    return u["TenNV"]


# ------------------------------------------------------------------ THAM SỐ & NHẬT KÝ QUY ĐỊNH
def lay_tham_so(conn):
    return repo.get_tham_so(conn)


def cap_nhat_quy_dinh_he_thong(conn, form_data, ma_nv):
    """Cập nhật đầy đủ quy định hệ thống trong bảng THAMSO và ghi nhật ký truy vết."""
    cu = repo.get_tham_so(conn)

    pt = to_float(form_data.get("TiLeTraTruoc"))
    if pt is None or not (0 <= pt <= 100):
        raise BusinessError("Trường “Tỷ lệ trả trước tối thiểu (%)” phải nằm trong khoảng từ 0 đến 100.")
    moi_tl = round(pt / 100.0, 4)

    nguong = to_int(form_data.get("NguongCanhBaoTon"))
    if nguong is None or nguong < 0 or nguong > 10000:
        raise BusinessError("Trường “Ngưỡng cảnh báo tồn kho thấp” phải là số nguyên từ 0 đến 10.000.")

    ten_ch = (form_data.get("TenCuaHang") or "").strip()
    if not ten_ch:
        raise BusinessError("Trường “Tên cửa hàng” là bắt buộc, không được để trống.")
    dia_chi = (form_data.get("DiaChi") or "").strip()
    if not dia_chi:
        raise BusinessError("Trường “Địa chỉ cửa hàng” là bắt buộc, không được để trống.")
    sdt = validate_phone(form_data.get("SoDienThoai"), required=True, label="Số điện thoại cửa hàng")
    email = (form_data.get("Email") or "").strip()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise BusinessError("Trường “Email cửa hàng” không đúng định dạng email hợp lệ.")

    nv_ban_sua = 1 if form_data.get("ChoPhepNVBanSuaPhieu") == "1" else 0
    nv_kho_sua = 1 if form_data.get("ChoPhepNVKhoSuaPhieuMua") == "1" else 0
    ghi_chu = (form_data.get("GhiChu") or "").strip() or "Cập nhật quy định vận hành hệ thống"

    changes = []
    if abs(moi_tl - float(cu["TiLeTraTruoc"])) > 1e-6:
        changes.append(("Tỷ lệ trả trước", f"{round(float(cu['TiLeTraTruoc'])*100, 2):g}%", f"{pt:g}%"))
    if nguong != int(cu["NguongCanhBaoTon"]):
        changes.append(("Ngưỡng cảnh báo tồn", str(cu["NguongCanhBaoTon"]), str(nguong)))
    if nv_ban_sua != int(cu["ChoPhepNVBanSuaPhieu"]):
        changes.append(("Quyền NV bán sửa phiếu", "Bật" if cu["ChoPhepNVBanSuaPhieu"] else "Tắt", "Bật" if nv_ban_sua else "Tắt"))
    if nv_kho_sua != int(cu["ChoPhepNVKhoSuaPhieuMua"]):
        changes.append(("Quyền NV kho sửa phiếu mua", "Bật" if cu["ChoPhepNVKhoSuaPhieuMua"] else "Tắt", "Bật" if nv_kho_sua else "Tắt"))
    if ten_ch != cu["TenCuaHang"] or dia_chi != cu["DiaChi"] or sdt != cu["SoDienThoai"] or email != cu["Email"]:
        changes.append((
            "Thông tin cửa hàng",
            f"{cu['TenCuaHang']} | {cu['SoDienThoai']}",
            f"{ten_ch} | {sdt}",
        ))

    if not changes:
        return False

    repo.update_tham_so(conn, {
        "TiLeTraTruoc": moi_tl,
        "NguongCanhBaoTon": nguong,
        "ChoPhepNVBanSuaPhieu": nv_ban_sua,
        "ChoPhepNVKhoSuaPhieuMua": nv_kho_sua,
        "TenCuaHang": ten_ch,
        "DiaChi": dia_chi,
        "SoDienThoai": sdt,
        "Email": email or cu["Email"],
    })
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for loai, g_cu, g_moi in changes:
        repo.insert_rule_log(conn, loai, "THAMSO:1", g_cu, g_moi, now, ma_nv, ghi_chu)
    conn.commit()
    return True


def cap_nhat_ti_le_tra_truoc(conn, phan_tram_pct, ma_nv, ghi_chu=None):
    cu = repo.get_tham_so(conn)
    return cap_nhat_quy_dinh_he_thong(conn, {
        "TiLeTraTruoc": phan_tram_pct,
        "NguongCanhBaoTon": cu["NguongCanhBaoTon"],
        "ChoPhepNVBanSuaPhieu": "1" if cu["ChoPhepNVBanSuaPhieu"] else "0",
        "ChoPhepNVKhoSuaPhieuMua": "1" if cu["ChoPhepNVKhoSuaPhieuMua"] else "0",
        "TenCuaHang": cu["TenCuaHang"],
        "DiaChi": cu["DiaChi"],
        "SoDienThoai": cu["SoDienThoai"],
        "Email": cu["Email"],
        "GhiChu": ghi_chu or "Cập nhật tỷ lệ trả trước tối thiểu (chỉ áp dụng cho phiếu dịch vụ mới)",
    }, ma_nv)


def lay_nhat_ky_quy_dinh(conn, limit=30):
    return repo.list_rule_logs(conn, limit=limit)


# ------------------------------------------------------------------ SAO LƯU & PHỤC HỒI
def tao_ban_sao_luu():
    return db_mod.backup_database(label="thu_cong")


def lay_danh_sach_sao_luu():
    return db_mod.list_backups()


def phuc_hoi_tu_file_tren_server(backup_folder, filename):
    safe = os.path.basename(filename or "")
    if not safe.endswith(".db"):
        raise BusinessError("Tên tệp sao lưu không hợp lệ.")
    path = os.path.join(backup_folder, safe)
    if not os.path.isfile(path):
        raise BusinessError("Không tìm thấy tệp sao lưu được chọn.")
    try:
        db_mod.restore_database(path)
    except ValueError as e:
        raise BusinessError(str(e))


def phuc_hoi_tu_file_upload(file_storage, backup_folder):
    if not file_storage or not file_storage.filename:
        raise BusinessError("Vui lòng chọn tệp sao lưu (.db) để phục hồi.")
    if not file_storage.filename.lower().endswith(".db"):
        raise BusinessError("Chỉ chấp nhận tệp sao lưu định dạng .db.")
    os.makedirs(backup_folder, exist_ok=True)
    tmp_path = os.path.join(backup_folder, f"_upload_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db")
    file_storage.save(tmp_path)
    try:
        db_mod.restore_database(tmp_path)
    except ValueError as e:
        raise BusinessError(str(e))
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
