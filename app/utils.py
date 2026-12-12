"""Hàm tiện ích chung: định dạng tiền tệ/số lượng/ngày tháng, xác thực đầu vào, BusinessError."""
import math
import re
from datetime import date, datetime

from flask import current_app, g, url_for

PLACEHOLDER_IMG = "img/products/ring-solitaire.jpg"

ROLE_LABELS = {
    "QuanLy": "Quản lý",
    "NhanVienBanHang": "Nhân viên bán hàng",
    "NhanVienKho": "Nhân viên kho",
}


class BusinessError(Exception):
    """Lỗi vi phạm quy định nghiệp vụ (hiển thị rõ nguyên nhân và trường bị lỗi cho người dùng)."""


# ------------------------------------------------------------------ CHUYỂN KIỂU & XÁC THỰC AN TOÀN
def to_int(value, default=None):
    try:
        s = str(value).strip()
        if not s:
            return default
        if not re.fullmatch(r"[+-]?\d+", s):
            return default
        return int(s)
    except (TypeError, ValueError):
        return default


def to_float(value, default=None):
    try:
        s = str(value).strip().replace(",", ".")
        if not s:
            return default
        num = float(s)
        if not math.isfinite(num):
            return default
        return num
    except (TypeError, ValueError):
        return default


def parse_date(value, label="Ngày"):
    s = (value or "").strip()
    if len(s) >= 10:
        s = s[:10]
    try:
        return datetime.strptime(s, "%Y-%m-%d").date().isoformat()
    except ValueError:
        raise BusinessError(f"{label} không hợp lệ (định dạng chuẩn YYYY-MM-DD).")


def validate_ngay_lap(value, label="Ngày lập"):
    d = parse_date(value, label)
    if d > date.today().isoformat():
        raise BusinessError(f"{label} không được lớn hơn ngày hiện tại ({date.today().strftime('%d/%m/%Y')}).")
    return d


def validate_date_range(tu_ngay, den_ngay):
    """Kiểm tra cặp ngày lọc hợp lệ (từ ngày <= đến ngày)."""
    tu = (tu_ngay or "").strip()
    den = (den_ngay or "").strip()
    if tu:
        tu = parse_date(tu, "Từ ngày")
    if den:
        den = parse_date(den, "Đến ngày")
    if tu and den and tu > den:
        raise BusinessError("Khoảng thời gian tra cứu không hợp lệ: “Từ ngày” không được lớn hơn “Đến ngày”.")
    return tu, den


def normalize_phone_digits(value):
    """Chuẩn hóa chuỗi số điện thoại chỉ còn chữ số (chuyển +84 thành 0) để tra cứu chính xác."""
    raw = (value or "").strip()
    if not raw:
        return ""
    cleaned = re.sub(r"[\s\.\-\(\)]+", "", raw)
    if cleaned.startswith("+84"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("84") and len(cleaned) >= 11:
        cleaned = "0" + cleaned[2:]
    return cleaned


def validate_phone(value, required=False, label="Số điện thoại"):
    """Kiểm tra định dạng số điện thoại Việt Nam (chặn chữ cái và ký tự không hợp lệ)."""
    raw = (value or "").strip()
    if not raw:
        if required:
            raise BusinessError(f"Vui lòng nhập {label.lower()}.")
        return None
    if not re.fullmatch(r"[\d\s\.\-\+\(\)]+", raw):
        raise BusinessError(f"{label} không hợp lệ: chỉ được nhập chữ số (không chứa chữ cái hoặc ký tự đặc biệt).")
    if "+" in raw[1:]:
        raise BusinessError(f"{label} không hợp lệ: dấu '+' chỉ được đặt ở đầu số (+84...).")
    cleaned = re.sub(r"[\s\.\-\(\)]+", "", raw)
    if cleaned.startswith("+84"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("+"):
        raise BusinessError(f"{label} không hợp lệ: chỉ hỗ trợ đầu số 0 hoặc +84.")
    if not re.fullmatch(r"0\d{9,10}", cleaned):
        raise BusinessError(f"{label} không hợp lệ (cần gồm 10–11 chữ số và bắt đầu bằng số 0 hoặc +84).")
    return cleaned


def validate_price(value, label="Đơn giá", allow_zero=False):
    """Kiểm tra đơn giá/chi phí: phải là số hợp lệ, không âm (hoặc > 0 nếu allow_zero=False)."""
    num = to_float(value)
    if num is None:
        raise BusinessError(f"{label} không hợp lệ (vui lòng nhập số).")
    if allow_zero:
        if num < 0:
            raise BusinessError(f"{label} không được là số âm.")
    else:
        if num <= 0:
            raise BusinessError(f"{label} phải lớn hơn 0 (không được âm hoặc bằng 0).")
    return round(num, 2)


def validate_quantity_by_unit(value, ten_sp, ten_dvt, cho_phep_thap_phan, allow_zero=False, label="Số lượng"):
    """Kiểm tra số lượng theo đơn vị tính: chặn số thập phân với Chiếc/Cặp/Viên, cho phép với Chỉ/Lượng."""
    num = to_float(value)
    if num is None:
        raise BusinessError(f"“{ten_sp}”: {label.lower()} không hợp lệ.")
    if allow_zero:
        if num < 0:
            raise BusinessError(f"“{ten_sp}”: {label.lower()} không được âm (phải ≥ 0).")
    else:
        if num <= 0:
            raise BusinessError(f"“{ten_sp}”: {label.lower()} phải lớn hơn 0.")

    if not bool(cho_phep_thap_phan):
        if abs(num - round(num)) > 1e-9:
            raise BusinessError(
                f"“{ten_sp}” có đơn vị tính là “{ten_dvt}”, {label.lower()} bắt buộc là số nguyên "
                f"(không được nhập số thập phân)."
            )
        return float(int(round(num)))
    return round(num, 3)


def rows_from_form(form, fields):
    """Gom các cột dữ liệu mảng từ form thành danh sách từ điển từng dòng."""
    cols = [form.getlist(f) for f in fields]
    n = max((len(c) for c in cols), default=0)
    return [
        {f: (cols[i][r].strip() if r < len(cols[i]) else "") for i, f in enumerate(fields)}
        for r in range(n)
    ]


# ------------------------------------------------------------------ ĐỊNH DẠNG HIỂN THỊ
def format_vnd(value):
    if value is None or value == "":
        value = 0
    try:
        return f"{float(value):,.0f}".replace(",", ".") + " ₫"
    except (TypeError, ValueError):
        return str(value)


def format_number(value):
    try:
        return f"{float(value):,.0f}".replace(",", ".")
    except (TypeError, ValueError):
        return value


def format_qty(value):
    """Hiển thị số lượng gọn: 2.0 -> '2', 1.5 -> '1.5', 0.25 -> '0.25'."""
    if value is None or value == "":
        return "0"
    try:
        num = round(float(value), 3)
        if abs(num) < 1e-9:
            return "0"
        if abs(num - round(num)) < 1e-9:
            return str(int(round(num)))
        return f"{num:g}"
    except (TypeError, ValueError):
        return str(value)


def format_pct(value):
    """Hiển thị tỷ lệ thập phân sang %: 0.15 -> '15%', 0.025 -> '2.5%'."""
    if value is None or value == "":
        return "0%"
    try:
        pct = round(float(value) * 100.0, 2)
        if abs(pct - round(pct)) < 1e-9:
            return f"{int(round(pct))}%"
        return f"{pct:g}%"
    except (TypeError, ValueError):
        return str(value)


def format_pct_num(value):
    """Chuyển tỷ lệ thập phân thành số % dùng trong ô input: 0.15 -> 15."""
    if value is None or value == "":
        return 0
    try:
        pct = round(float(value) * 100.0, 2)
        if abs(pct - round(pct)) < 1e-9:
            return int(round(pct))
        return pct
    except (TypeError, ValueError):
        return 0


def format_plain(value):
    """Dùng cho thuộc tính value của input số: 150000.0 -> 150000."""
    if value is None:
        return ""
    if isinstance(value, float) and abs(value - round(value)) < 1e-9:
        return int(round(value))
    return value


def format_date(value):
    if not value:
        return ""
    s = str(value).strip()
    try:
        if len(s) >= 16:
            return datetime.strptime(s[:16], "%Y-%m-%d %H:%M").strftime("%d/%m/%Y %H:%M")
        return datetime.strptime(s[:10], "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return s


def format_role(value):
    return ROLE_LABELS.get(value, value or "")


def product_img(p):
    path = p["HinhAnh"] if p is not None and p["HinhAnh"] else PLACEHOLDER_IMG
    if path.startswith(("http://", "https://")):
        return path
    return url_for("static", filename=path)


def register_template_helpers(app):
    from .auth import can_revert_service, has_perm

    app.jinja_env.filters["vnd"] = format_vnd
    app.jinja_env.filters["num"] = format_number
    app.jinja_env.filters["qty"] = format_qty
    app.jinja_env.filters["pct"] = format_pct
    app.jinja_env.filters["pct_num"] = format_pct_num
    app.jinja_env.filters["plain"] = format_plain
    app.jinja_env.filters["date"] = format_date
    app.jinja_env.filters["role"] = format_role
    app.jinja_env.globals["product_img"] = product_img
    app.jinja_env.globals["has_perm"] = has_perm
    app.jinja_env.globals["can_revert_service"] = can_revert_service

    @app.context_processor
    def inject_globals():
        from .db import get_db
        from .permissions import PERM_DEFS
        from . import repositories as repo

        db = get_db()
        tham_so = repo.get_tham_so(db)
        base_store = dict(current_app.config["STORE_INFO"])
        if tham_so is not None:
            base_store["TenCuaHang"] = tham_so["TenCuaHang"] or base_store["TenCuaHang"]
            base_store["DiaChi"] = tham_so["DiaChi"] or base_store["DiaChi"]
            base_store["SoDienThoai"] = tham_so["SoDienThoai"] or base_store["SoDienThoai"]
            base_store["Email"] = tham_so["Email"] or base_store["Email"]
            base_store["NguongCanhBaoTon"] = int(tham_so["NguongCanhBaoTon"])
        g.tham_so = tham_so
        pending_approvals = repo.count_pending_approvals(db) if g.user is not None else {
            "ban": 0, "mua": 0, "dv": 0, "kk": 0, "tong": 0
        }
        return {
            "store": base_store,
            "tham_so": tham_so,
            "today": date.today().isoformat(),
            "ti_le_tra_truoc_pct": format_pct_num(tham_so["TiLeTraTruoc"]),
            "role_labels": ROLE_LABELS,
            "pending_approvals": pending_approvals,
            "perm_defs": PERM_DEFS,
            "user_perms": getattr(g, "user_perms", {}),
            "is_manager_user": bool(g.user is not None and g.user["VaiTro"] == "QuanLy"),
        }
