"""Tầng Điều khiển Xác thực & Phân quyền RBAC (Presentation Controller – không chứa SQL).
- Mọi vai trò đều có quyền Tra cứu (tồn kho, khách hàng, chứng từ, danh mục ở chế độ xem).
- Quản lý bị khóa cứng 4 quyền lập/sửa/hủy chứng từ; chỉ xem, duyệt/từ chối và cấp phát quyền.
- Quyền chi tiết đọc từ NGUOIDUNG.QuyenChiTiet và có hiệu lực ngay lập tức sau khi Quản lý cấp phát.
"""
import functools

from flask import Blueprint, abort, flash, g, redirect, render_template, request, session, url_for

from .db import get_db
from .permissions import ALWAYS_VIEW_PERMS, MANAGER_LOCKED_OUT_PERMS, resolve_user_perms
from .services import settings as settings_svc
from .utils import BusinessError

bp = Blueprint("auth", __name__)


@bp.before_app_request
def load_logged_in_user():
    ma_nv = session.get("user_id")
    g.user = None
    g.user_perms = {}
    if ma_nv is not None:
        u = settings_svc.lay_nguoi_dung(get_db(), ma_nv)
        if u is not None and u["TinhTrang"] == "Đang làm việc":
            g.user = u
            g.user_perms = resolve_user_perms(u)
        else:
            session.pop("user_id", None)


def is_manager():
    return g.user is not None and g.user["VaiTro"] == "QuanLy"


def can_revert_service():
    return has_perm("revert_service")


def has_perm(perm):
    """Kiểm tra quyền hiển thị & thao tác theo phân quyền động (QuyenChiTiet) và quy định hệ thống."""
    if g.user is None:
        return False

    # 1. Tra cứu mở cho tất cả 3 vai trò
    if perm in ALWAYS_VIEW_PERMS:
        return True

    role = g.user["VaiTro"]
    perms = getattr(g, "user_perms", None) or resolve_user_perms(g.user)

    # 2. Cưỡng chế khóa cứng 4 quyền lập/sửa/hủy chứng từ đối với Quản lý
    if role == "QuanLy" and perm in (
        MANAGER_LOCKED_OUT_PERMS
        | {"sales_edit", "sales_cancel", "services_edit", "services_cancel", "purchases_edit", "purchases_cancel"}
    ):
        return False

    # 3. Quyền sửa / hủy phụ thuộc quyền lập phiếu + công tắc động trong THAMSO
    if perm in ("sales_edit", "services_edit"):
        base_key = "create_sale" if perm == "sales_edit" else "create_service"
        if not perms.get(base_key, False):
            return False
        ts = getattr(g, "tham_so", None) or settings_svc.lay_tham_so(get_db())
        return bool(ts["ChoPhepNVBanSuaPhieu"])

    if perm == "purchases_edit":
        if not perms.get("create_purchase", False):
            return False
        ts = getattr(g, "tham_so", None) or settings_svc.lay_tham_so(get_db())
        return bool(ts["ChoPhepNVKhoSuaPhieuMua"])

    if perm == "sales_cancel":
        return bool(perms.get("create_sale", False))
    if perm == "services_cancel":
        return bool(perms.get("create_service", False))
    if perm == "purchases_cancel":
        return bool(perms.get("create_purchase", False))

    # 4. Alias nhóm quản trị & phê duyệt
    alias_map = {
        "products_manage": "manage_catalog",
        "suppliers_manage": "manage_catalog",
        "categories_manage": "manage_catalog",
        "service_types_manage": "manage_catalog",
        "report_inventory": "view_reports",
        "report_revenue": "view_reports",
        "period_manage": "view_reports",
        "stocktake_confirm": "approve_vouchers",
        "settings": "manage_settings",
        "permissions_manage": "manage_users",
    }
    resolved_key = alias_map.get(perm, perm)
    return bool(perms.get(resolved_key, False))


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def manager_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        if not is_manager():
            abort(403)
        return view(*args, **kwargs)
    return wrapped


def perm_required(perm):
    """Decorator kiểm tra quyền nghiệp vụ chặt chẽ cho từng tuyến đường."""
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                return redirect(url_for("auth.login", next=request.path))
            if not has_perm(perm):
                abort(403)
            return view(*args, **kwargs)
        return wrapped
    return decorator


@bp.route("/")
def root_redirect():
    if g.user is not None:
        return redirect(url_for("admin.dashboard"))
    return redirect(url_for("auth.login"))


@bp.route("/dang-nhap", methods=["GET", "POST"])
def login():
    if g.user is not None:
        return redirect(url_for("admin.dashboard"))
    if request.method == "POST":
        username = request.form.get("TenDangNhap", "")
        password = request.form.get("MatKhau", "")
        try:
            user = settings_svc.xac_thuc_dang_nhap(get_db(), username, password)
        except BusinessError as e:
            flash(str(e), "error")
        else:
            session.clear()
            session["user_id"] = user["MaNV"]
            flash(f"Xin chào {user['TenNV']}!", "success")
            nxt = request.args.get("next", "")
            if nxt.startswith("/quan-ly") and not nxt.startswith("//"):
                return redirect(nxt)
            return redirect(url_for("admin.dashboard"))
    return render_template("auth/login.html")


@bp.route("/doi-mat-khau", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        try:
            settings_svc.doi_mat_khau(
                get_db(),
                g.user["MaNV"],
                request.form.get("MatKhauCu", ""),
                request.form.get("MatKhauMoi", ""),
                request.form.get("XacNhan", ""),
            )
            flash("Đã đổi mật khẩu thành công.", "success")
            return redirect(url_for("admin.dashboard"))
        except BusinessError as e:
            flash(str(e), "error")
    return render_template("auth/change_password.html")


@bp.route("/dang-xuat")
def logout():
    session.pop("user_id", None)
    flash("Đã đăng xuất khỏi hệ thống quản lý SevenTeen Jewellers.", "info")
    return redirect(url_for("auth.login"))
