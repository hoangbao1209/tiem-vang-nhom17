"""Định nghĩa ma trận phân quyền động và quy tắc tách bạch trách nhiệm (Segregation of Duties).
- Mọi vai trò đều có quyền Tra cứu (tồn kho, khách hàng, chứng từ, danh mục ở chế độ xem).
- Quản lý: KHÔNG BAO GIỜ được lập/sửa/hủy trực tiếp 4 loại chứng từ (khóa cứng False);
  chỉ Xem, Tra cứu, Duyệt/Từ chối phiếu, Cấp phát quyền & Quản trị hệ thống.
- NV Bán hàng: mặc định lập/sửa/hủy Phiếu bán hàng & Phiếu dịch vụ (khi Chờ duyệt).
- NV Kho: mặc định lập/sửa/hủy Phiếu mua hàng & lập Phiếu kiểm kê kho (khi Chờ duyệt).
"""
import json

VALID_ROLES = ("QuanLy", "NhanVienBanHang", "NhanVienKho")

# Quyền tra cứu luôn bật cho cả 3 vai trò ("tra cứu là ai cũng làm được")
ALWAYS_VIEW_PERMS = frozenset({
    "dashboard",
    "inventory_lookup",
    "customers",
    "sales_view",
    "purchases_view",
    "services_view",
    "service_status_view",
    "stocktakes_view",
    "products_view",
    "suppliers_view",
    "service_types_view",
    "categories_view",
})

# 4 quyền thao tác chứng từ bị KHÓA CỨNG (False) đối với vai trò Quản lý
MANAGER_LOCKED_OUT_PERMS = frozenset({
    "create_sale",
    "create_service",
    "create_purchase",
    "create_stocktake",
})

# 10 quyền nghiệp vụ có thể cấp phát / thu hồi cho từng tài khoản nhân viên
PERM_DEFS = [
    {
        "key": "create_sale",
        "label": "Lập / Sửa / Hủy Phiếu bán hàng",
        "group": "Chứng từ",
        "locked_off_for_manager": True,
    },
    {
        "key": "create_service",
        "label": "Lập / Sửa / Hủy Phiếu dịch vụ, thu tiền & bàn giao",
        "group": "Chứng từ",
        "locked_off_for_manager": True,
    },
    {
        "key": "create_purchase",
        "label": "Lập / Sửa / Hủy Phiếu mua hàng (nhập kho)",
        "group": "Chứng từ",
        "locked_off_for_manager": True,
    },
    {
        "key": "create_stocktake",
        "label": "Lập Phiếu kiểm kê kho",
        "group": "Chứng từ",
        "locked_off_for_manager": True,
    },
    {
        "key": "approve_vouchers",
        "label": "Duyệt / Từ chối 4 loại chứng từ (Bán, Mua, Dịch vụ, Kiểm kê)",
        "group": "Kiểm soát",
        "locked_off_for_manager": False,
    },
    {
        "key": "revert_service",
        "label": "Chuyển ngược trạng thái dịch vụ (Đã giao → Chưa giao)",
        "group": "Kiểm soát",
        "locked_off_for_manager": False,
    },
    {
        "key": "manage_catalog",
        "label": "Quản lý Danh mục (Thêm/Sửa/Xóa SP, NCC, Loại SP & ĐVT, Dịch vụ)",
        "group": "Quản trị",
        "locked_off_for_manager": False,
    },
    {
        "key": "view_reports",
        "label": "Xem Báo cáo Tồn kho, Doanh thu & Chốt/Khóa kỳ kế toán",
        "group": "Quản trị",
        "locked_off_for_manager": False,
    },
    {
        "key": "manage_settings",
        "label": "Cấu hình Quy định hệ thống & Sao lưu / Phục hồi CSDL",
        "group": "Quản trị",
        "locked_off_for_manager": False,
    },
    {
        "key": "manage_users",
        "label": "Cấp phát quyền & Quản lý tài khoản nhân viên",
        "group": "Quản trị",
        "locked_off_for_manager": False,
    },
]

PERM_KEYS = tuple(d["key"] for d in PERM_DEFS)


def default_perms_for_role(role):
    if role == "QuanLy":
        return {
            "create_sale": False,
            "create_service": False,
            "create_purchase": False,
            "create_stocktake": False,
            "approve_vouchers": True,
            "revert_service": True,
            "manage_catalog": True,
            "view_reports": True,
            "manage_settings": True,
            "manage_users": True,
        }
    if role == "NhanVienKho":
        return {
            "create_sale": False,
            "create_service": False,
            "create_purchase": True,
            "create_stocktake": True,
            "approve_vouchers": False,
            "revert_service": False,
            "manage_catalog": False,
            "view_reports": False,
            "manage_settings": False,
            "manage_users": False,
        }
    # NhanVienBanHang
    return {
        "create_sale": True,
        "create_service": True,
        "create_purchase": False,
        "create_stocktake": False,
        "approve_vouchers": False,
        "revert_service": False,
        "manage_catalog": False,
        "view_reports": False,
        "manage_settings": False,
        "manage_users": False,
    }


def sanitize_perms(role, raw_perms=None, co_quyen_chuyen_nguoc=None):
    """Hợp nhất quyền mặc định của vai trò với JSON phân quyền tùy chỉnh và cưỡng chế khóa Quản lý."""
    perms = default_perms_for_role(role)
    if isinstance(raw_perms, str) and raw_perms.strip():
        try:
            parsed = json.loads(raw_perms)
            if isinstance(parsed, dict):
                raw_perms = parsed
            else:
                raw_perms = {}
        except (ValueError, TypeError):
            raw_perms = {}
    if isinstance(raw_perms, dict):
        for k in PERM_KEYS:
            if k in raw_perms:
                perms[k] = bool(raw_perms[k])
    if co_quyen_chuyen_nguoc is not None and not (isinstance(raw_perms, dict) and "revert_service" in raw_perms):
        perms["revert_service"] = bool(co_quyen_chuyen_nguoc)
    # Tách bạch trách nhiệm bắt buộc: Quản lý không bao giờ được lập/sửa/hủy 4 loại chứng từ
    if role == "QuanLy":
        for k in MANAGER_LOCKED_OUT_PERMS:
            perms[k] = False
    return perms


def resolve_user_perms(user):
    """Trả về dict đầy đủ quyền chi tiết của một bản ghi NGUOIDUNG."""
    if user is None:
        return {}
    role = user["VaiTro"]
    raw = user["QuyenChiTiet"] if "QuyenChiTiet" in user.keys() else None
    rev = user["CoQuyenChuyenNguoc"] if "CoQuyenChuyenNguoc" in user.keys() else 0
    return sanitize_perms(role, raw_perms=raw, co_quyen_chuyen_nguoc=rev)


def serialize_user_perms(role, perms_dict):
    clean = sanitize_perms(role, raw_perms=perms_dict)
    return json.dumps(clean, ensure_ascii=False, sort_keys=True), clean
