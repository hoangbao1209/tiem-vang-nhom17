/* SevenTeen Jewellers — Tính toán chứng từ, kiểm tra số lượng theo ĐVT,
   tồn kho bán hàng, kiểm kê quá khứ, dropdown topbar & xem sản phẩm 3D */

function formatVND(n) {
  const num = Number(n) || 0;
  return Math.round(num).toLocaleString("vi-VN") + " ₫";
}

function formatQtyText(n) {
  const num = Math.round((Number(n) || 0) * 1000) / 1000;
  if (Math.abs(num) < 1e-9) return "0";
  if (Math.abs(num - Math.round(num)) < 1e-9) return String(Math.round(num));
  return String(num);
}

function addVoucherRow(tbodyId, templateId) {
  const tbody = document.getElementById(tbodyId);
  const tpl = document.getElementById(templateId);
  if (!tbody || !tpl) return;
  tbody.appendChild(tpl.content.cloneNode(true));
  recalcVoucher();
}

function removeVoucherRow(btn) {
  const tbody = btn.closest("tbody");
  if (tbody && tbody.querySelectorAll("tr").length > 1) {
    btn.closest("tr").remove();
    recalcVoucher();
  }
}

function filterSelectOptions(inputId, selectId) {
  const input = document.getElementById(inputId);
  const sel = document.getElementById(selectId);
  if (!input || !sel) return;
  const kw = input.value.trim().toLowerCase();
  Array.from(sel.options).forEach((opt, idx) => {
    if (idx === 0) return;
    const match = !kw || opt.textContent.toLowerCase().includes(kw);
    opt.hidden = !match;
  });
}

function applyUnitQtyRule(qtyInput, allowDecimal, dvtName, allowZero) {
  if (!qtyInput) return;
  const isDec = String(allowDecimal) === "1";
  qtyInput.step = isDec ? "0.001" : "1";
  qtyInput.min = allowZero ? "0" : (isDec ? "0.001" : "1");

  const raw = qtyInput.value.trim();
  if (!raw) {
    qtyInput.setCustomValidity("");
    qtyInput.classList.remove("is-invalid");
    return;
  }
  const val = Number(raw);
  if (!Number.isFinite(val) || (allowZero ? val < 0 : val <= 0)) {
    qtyInput.setCustomValidity(allowZero ? "Số lượng không được âm." : "Số lượng phải lớn hơn 0.");
    qtyInput.classList.add("is-invalid");
    return;
  }
  if (!isDec && Math.abs(val - Math.round(val)) > 1e-9) {
    qtyInput.setCustomValidity(`Đơn vị tính “${dvtName || "nguyên"}” chỉ chấp nhận số nguyên, không nhập số thập phân.`);
    qtyInput.classList.add("is-invalid");
    return;
  }
  qtyInput.setCustomValidity("");
  qtyInput.classList.remove("is-invalid");
}

function validatePhoneInput(input) {
  if (!input) return;
  const raw = input.value.trim();
  if (!raw) {
    input.setCustomValidity("");
    input.classList.remove("is-invalid");
    return;
  }
  if (!/^[\d\s\.\-\+\(\)]+$/.test(raw)) {
    input.setCustomValidity("Số điện thoại chỉ được chứa chữ số (không nhập chữ cái hoặc ký tự lạ).");
    input.classList.add("is-invalid");
    return;
  }
  let cleaned = raw.replace(/[\s\.\-\(\)]+/g, "");
  if (cleaned.startsWith("+84")) cleaned = "0" + cleaned.slice(3);
  if (!/^0\d{9,10}$/.test(cleaned)) {
    input.setCustomValidity("Số điện thoại không hợp lệ (cần 10–11 chữ số, bắt đầu bằng 0 hoặc +84).");
    input.classList.add("is-invalid");
    return;
  }
  input.setCustomValidity("");
  input.classList.remove("is-invalid");
}

function updateSalePayment() {
  const ptttEl = document.getElementById("sale-pttt");
  const nhanInput = document.getElementById("sale-so-tien-nhan");
  const thuaEl = document.getElementById("sale-tien-thua");
  const totalEl = document.getElementById("voucher-total");
  if (!ptttEl || !nhanInput || !thuaEl || !totalEl) return;

  const total = Number(totalEl.dataset.raw || 0);
  if (ptttEl.value === "Chuyển khoản") {
    nhanInput.value = total;
    nhanInput.readOnly = true;
    nhanInput.setCustomValidity("");
    thuaEl.textContent = formatVND(0);
    thuaEl.style.color = "var(--text-secondary)";
  } else {
    nhanInput.readOnly = false;
    if (!nhanInput.dataset.touched) {
      nhanInput.value = total;
    }
    const nhan = Number(nhanInput.value || 0);
    const thua = nhan - total;
    if (thua >= 0) {
      nhanInput.setCustomValidity("");
      nhanInput.classList.remove("is-invalid");
      thuaEl.textContent = formatVND(thua);
      thuaEl.style.color = "var(--emerald)";
    } else {
      nhanInput.setCustomValidity("Số tiền khách đưa nhỏ hơn tổng tiền thanh toán.");
      nhanInput.classList.add("is-invalid");
      thuaEl.textContent = "Thiếu " + formatVND(Math.abs(thua));
      thuaEl.style.color = "var(--ruby)";
    }
  }
}

function recalcVoucher() {
  // 1. Phiếu mua hàng
  const purchaseTable = document.getElementById("purchase-items-body");
  if (purchaseTable) {
    let total = 0;
    purchaseTable.querySelectorAll("tr").forEach((tr) => {
      const sel = tr.querySelector("select[name='MaSP']");
      const opt = sel && sel.selectedOptions[0];
      const loaiEl = tr.querySelector(".cell-loai");
      const dvtEl = tr.querySelector(".cell-dvt");
      const qtyInput = tr.querySelector("input[name='SoLuong']");
      const priceInput = tr.querySelector("input[name='DonGia']");
      if (opt && opt.value) {
        if (loaiEl) loaiEl.textContent = opt.dataset.loai || "—";
        if (dvtEl) {
          const modeLabel = opt.dataset.decimal === "1" ? "Thập phân" : "Số nguyên";
          dvtEl.innerHTML = `${opt.dataset.dvt || "—"}<span class="stock-meta-sub">${modeLabel}</span>`;
        }
        applyUnitQtyRule(qtyInput, opt.dataset.decimal, opt.dataset.dvt, false);
        if (priceInput && !priceInput.dataset.touched && opt.dataset.giamua) {
          priceInput.value = opt.dataset.giamua;
        }
      }
      if (priceInput) {
        const pVal = Number(priceInput.value);
        if (!Number.isFinite(pVal) || pVal <= 0) {
          priceInput.setCustomValidity("Đơn giá mua phải lớn hơn 0 (không được âm hoặc bằng 0).");
          priceInput.classList.add("is-invalid");
        } else {
          priceInput.setCustomValidity("");
          priceInput.classList.remove("is-invalid");
        }
      }
      const qty = Number(qtyInput?.value || 0);
      const price = Number(priceInput?.value || 0);
      const sub = Math.max(qty, 0) * Math.max(price, 0);
      total += sub;
      const subEl = tr.querySelector(".cell-thanhtien");
      if (subEl) subEl.textContent = formatVND(sub);
    });
    const totalEl = document.getElementById("voucher-total");
    if (totalEl) totalEl.textContent = formatVND(total);
  }

  // 2. Phiếu bán hàng (hiển thị tồn kho trực quan & tồn còn lại sau bán)
  const saleTable = document.getElementById("sale-items-body");
  if (saleTable) {
    const minTon = Number(saleTable.dataset.minton || 2);
    let total = 0;
    saleTable.querySelectorAll("tr").forEach((tr) => {
      const sel = tr.querySelector("select[name='MaSP']");
      const opt = sel && sel.selectedOptions[0];
      const loaiEl = tr.querySelector(".cell-loai");
      const dvtEl = tr.querySelector(".cell-dvt");
      const tonEl = tr.querySelector(".cell-ton");
      const giaEl = tr.querySelector(".cell-giaban");
      const qtyInput = tr.querySelector("input[name='SoLuong']");
      let price = 0;
      const qty = Number(qtyInput?.value || 0);

      if (opt && opt.value) {
        const dvt = opt.dataset.dvt || "";
        const avail = Number(opt.dataset.ton || 0);
        if (loaiEl) loaiEl.textContent = opt.dataset.loai || "—";
        if (dvtEl) dvtEl.textContent = dvt || "—";
        price = Number(opt.dataset.giaban || 0);
        if (giaEl) giaEl.textContent = formatVND(price);
        if (qtyInput) qtyInput.max = String(avail);
        applyUnitQtyRule(qtyInput, opt.dataset.decimal, dvt, false);

        if (tonEl) {
          const rem = Math.round((avail - qty) * 1000) / 1000;
          const badgeClass = avail <= 0 ? "badge-danger" : (avail <= minTon ? "badge-warning" : "badge-success");
          const remHtml = rem < 0
            ? `<span class="stock-meta-sub is-over">Vượt tồn ${formatQtyText(Math.abs(rem))} ${dvt}</span>`
            : `<span class="stock-meta-sub">Sau bán: còn ${formatQtyText(rem)} ${dvt}</span>`;
          tonEl.innerHTML = `<span class="badge ${badgeClass}">Còn ${formatQtyText(avail)} ${dvt}</span>${remHtml}`;
        }
        if (qtyInput && qty > avail + 1e-9) {
          qtyInput.setCustomValidity(`Không đủ hàng trong kho (hiện còn ${formatQtyText(avail)} ${dvt}).`);
          qtyInput.classList.add("is-invalid");
        }
      } else if (tonEl) {
        tonEl.textContent = "—";
      }

      const sub = Math.max(qty, 0) * price;
      total += sub;
      const subEl = tr.querySelector(".cell-thanhtien");
      if (subEl) subEl.textContent = formatVND(sub);
    });
    const totalEl = document.getElementById("voucher-total");
    if (totalEl) {
      totalEl.dataset.raw = String(Math.round(total));
      totalEl.textContent = formatVND(total);
    }
    updateSalePayment();
  }

  // 3. Phiếu dịch vụ
  const svTable = document.getElementById("service-items-body");
  if (svTable) {
    const sysRatio = Number(svTable.dataset.ratio || 50);
    let total = 0;
    let totalPre = 0;
    let totalRem = 0;
    svTable.querySelectorAll("tr").forEach((tr) => {
      const sel = tr.querySelector("select[name='MaDichVu']");
      const opt = sel && sel.selectedOptions[0];
      const dgdvEl = tr.querySelector(".cell-dgdv");
      const dgdtEl = tr.querySelector(".cell-dgdt");
      const ttEl = tr.querySelector(".cell-thanhtien");
      const clEl = tr.querySelector(".cell-conlai");
      const minHint = tr.querySelector(".cell-min-hint");
      const cpr = Number(tr.querySelector("input[name='ChiPhiRieng']")?.value || 0);
      const qty = Number(tr.querySelector("input[name='SoLuong']")?.value || 0);
      const traInput = tr.querySelector("input[name='TraTruoc']");

      const base = opt && opt.value ? Number(opt.dataset.dongia || 0) : 0;
      const dgdt = base + Math.max(cpr, 0);
      const sub = dgdt * Math.max(qty, 0);
      const minPre = Math.round((sub * sysRatio) / 100);

      if (dgdvEl) dgdvEl.textContent = formatVND(base);
      if (dgdtEl) dgdtEl.textContent = formatVND(dgdt);
      if (ttEl) ttEl.textContent = formatVND(sub);
      if (minHint) {
        minHint.textContent = `Tối thiểu ${sysRatio}%: ${formatVND(minPre)}`;
      }
      if (traInput && !traInput.dataset.touched && sub > 0) {
        traInput.value = minPre;
      }
      const tra = Number(traInput?.value || 0);
      const rem = sub - tra;
      if (clEl) clEl.textContent = formatVND(rem);

      if (minHint && sub > 0) {
        if (tra < minPre) {
          minHint.style.color = "var(--ruby)";
        } else if (tra > sub) {
          minHint.textContent = "Không vượt quá thành tiền";
          minHint.style.color = "var(--ruby)";
        } else {
          minHint.style.color = "var(--emerald)";
        }
      }

      total += sub;
      totalPre += tra;
      totalRem += rem;
    });
    const tEl = document.getElementById("voucher-total");
    const pEl = document.getElementById("voucher-prepaid");
    const rEl = document.getElementById("voucher-remain");
    if (tEl) tEl.textContent = formatVND(total);
    if (pEl) pEl.textContent = formatVND(totalPre);
    if (rEl) rEl.textContent = formatVND(totalRem);
  }

  // 4. Phiếu kiểm kê kho
  const kkTable = document.getElementById("stocktake-items-body");
  if (kkTable) {
    let diffCount = 0;
    kkTable.querySelectorAll("tr").forEach((tr) => {
      const sysVal = Number(tr.dataset.ton || 0);
      const actualInput = tr.querySelector("input[name='TonThucTe']");
      const diffEl = tr.querySelector(".cell-diff");
      const reasonInput = tr.querySelector("input[name='LyDoChenhLech']");
      applyUnitQtyRule(actualInput, tr.dataset.decimal, tr.dataset.dvt, true);

      const actual = Number(actualInput?.value ?? sysVal);
      const diff = Math.round((actual - sysVal) * 1000) / 1000;
      const isDiff = Math.abs(diff) > 1e-9;
      if (isDiff) diffCount += 1;
      if (diffEl) {
        diffEl.textContent = diff > 0 ? `+${formatQtyText(diff)}` : formatQtyText(diff);
        diffEl.style.color = isDiff ? "var(--ruby)" : "var(--emerald)";
        diffEl.style.fontWeight = "600";
      }
      if (reasonInput) {
        reasonInput.required = isDiff;
        reasonInput.placeholder = isDiff ? "Bắt buộc nhập lý do chênh lệch" : "Khớp số liệu";
        reasonInput.classList.toggle("is-invalid", isDiff && !reasonInput.value.trim());
      }
    });
    const countEl = document.getElementById("stocktake-diff-count");
    if (countEl) {
      countEl.textContent = diffCount === 0 ? "Tất cả đều khớp" : `${diffCount} sản phẩm chênh lệch`;
      countEl.className = diffCount === 0 ? "badge badge-success" : "badge badge-danger";
    }
  }
}

async function reloadStocktakeAsOfDate(ngay) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(ngay || "").trim())) return;
  const kkTable = document.getElementById("stocktake-items-body");
  const apiUrl = kkTable?.dataset.api;
  if (!kkTable || !apiUrl) return;

  try {
    const res = await fetch(`${apiUrl}?ngay=${encodeURIComponent(ngay)}`);
    const data = await res.json();
    const lockAlert = document.getElementById("stocktake-lock-alert");
    const submitBtn = document.getElementById("stocktake-submit-btn");
    const dateBadge = document.getElementById("stocktake-date-label");

    if (!data.ok) {
      if (lockAlert) {
        lockAlert.style.display = "flex";
        lockAlert.querySelector("span").textContent = data.error || "Ngày kiểm kê không hợp lệ.";
      }
      if (submitBtn) submitBtn.disabled = true;
      return;
    }

    if (dateBadge) {
      const parts = data.ngay.split("-");
      dateBadge.textContent = `${parts[2]}/${parts[1]}/${parts[0]}`;
    }

    if (lockAlert) {
      lockAlert.style.display = data.locked ? "flex" : "none";
      if (data.locked) {
        lockAlert.querySelector("span").textContent =
          `Kỳ kế toán của ngày ${dateBadge ? dateBadge.textContent : data.ngay} đã khóa sổ — không thể lưu phiếu kiểm kê trong kỳ này.`;
      }
    }
    if (submitBtn) submitBtn.disabled = Boolean(data.locked);

    const map = {};
    data.items.forEach((it) => { map[it.MaSP] = it; });
    kkTable.querySelectorAll("tr").forEach((tr) => {
      const ma = tr.dataset.masp;
      const item = map[ma];
      if (!item) return;
      tr.dataset.ton = String(item.TonTaiNgay);
      const sysCell = tr.querySelector(".cell-sys-ton");
      if (sysCell) sysCell.textContent = item.TonText;
      const actualInput = tr.querySelector("input[name='TonThucTe']");
      if (actualInput && !actualInput.dataset.touched) {
        actualInput.value = item.TonText;
      }
    });
    recalcVoucher();
  } catch (err) {
    console.error("Không thể tải tồn kho theo ngày:", err);
  }
}

/* ============================================================================
   3D PRODUCT INSPECT VIEWER & TILT EFFECTS
   ============================================================================ */
function bind3DStage(stage) {
  if (!stage || stage.dataset.bound3d === "1") return;
  stage.dataset.bound3d = "1";
  let rx = 0, ry = 0, dragging = false, sx = 0, sy = 0;

  stage.addEventListener("pointerdown", (ev) => {
    if (stage.classList.contains("is-zoomed")) return;
    dragging = true;
    sx = ev.clientX;
    sy = ev.clientY;
    stage.classList.remove("is-auto-3d");
    stage.style.cursor = "grabbing";
  });
  window.addEventListener("pointerup", () => {
    if (dragging) {
      dragging = false;
      stage.style.cursor = "grab";
    }
  });
  stage.addEventListener("pointermove", (ev) => {
    const r = stage.getBoundingClientRect();
    const px = ((ev.clientX - r.left) / r.width) * 100;
    const py = ((ev.clientY - r.top) / r.height) * 100;
    stage.style.setProperty("--glare-x", `${px.toFixed(1)}%`);
    stage.style.setProperty("--glare-y", `${py.toFixed(1)}%`);
    if (stage.classList.contains("is-zoomed")) {
      stage.style.setProperty("--zoom-x", `${px.toFixed(1)}%`);
      stage.style.setProperty("--zoom-y", `${py.toFixed(1)}%`);
      return;
    }
    if (dragging) {
      ry = Math.max(-24, Math.min(24, ry + (ev.clientX - sx) * 0.25));
      rx = Math.max(-18, Math.min(18, rx - (ev.clientY - sy) * 0.25));
      sx = ev.clientX;
      sy = ev.clientY;
      stage.style.transform = `rotateX(${rx.toFixed(1)}deg) rotateY(${ry.toFixed(1)}deg)`;
    }
  });
}

function openProduct3DModal(el) {
  const dlg = document.getElementById("product-3d-dialog");
  if (!dlg || !el) return;
  const d = el.dataset;
  document.getElementById("p3d-title").textContent = d.ten || "Sản phẩm";
  document.getElementById("p3d-code").textContent = d.ma || "";
  document.getElementById("p3d-cat").textContent = d.loai || "";
  document.getElementById("p3d-img").src = d.img || "";
  document.getElementById("p3d-img").alt = d.ten || "";
  document.getElementById("p3d-buy").textContent = d.giamua || "—";
  document.getElementById("p3d-sell").textContent = d.giaban || "—";
  document.getElementById("p3d-stock").textContent = d.ton || "—";
  document.getElementById("p3d-spec").textContent = d.spec || "—";
  document.getElementById("p3d-warranty").textContent = d.baohanh || "Bảo hành làm sạch & đánh bóng trọn đời";
  document.getElementById("p3d-desc").textContent = d.mota || "Sản phẩm vàng bạc đá quý chuẩn kiểm định tại SevenTeen Jewellers.";

  const stage = document.getElementById("p3d-stage");
  stage.style.transform = "";
  stage.classList.remove("is-zoomed");
  stage.classList.add("is-auto-3d");
  bind3DStage(stage);
  dlg.showModal();
}

function initLogin3DTilt() {
  document.querySelectorAll(".login-3d-card").forEach((card) => {
    card.addEventListener("pointermove", (ev) => {
      const r = card.getBoundingClientRect();
      const x = (ev.clientX - r.left) / r.width;
      const y = (ev.clientY - r.top) / r.height;
      const ry = (x - 0.5) * 14;
      const rx = (0.5 - y) * 10;
      card.style.setProperty("--glare-x", `${(x * 100).toFixed(1)}%`);
      card.style.setProperty("--glare-y", `${(y * 100).toFixed(1)}%`);
      card.style.transform = `rotateX(${rx.toFixed(1)}deg) rotateY(${ry.toFixed(1)}deg)`;
    });
    card.addEventListener("pointerleave", () => {
      card.style.transform = "";
    });
  });
}

document.addEventListener("input", (e) => {
  if (e.target.matches("input[name='DonGia'], input[name='TraTruoc'], #sale-so-tien-nhan, input[name='TonThucTe']")) {
    e.target.dataset.touched = "1";
  }
  if (e.target.matches("input[type='tel']")) {
    validatePhoneInput(e.target);
  }
  if (e.target.id === "sale-so-tien-nhan") {
    updateSalePayment();
    return;
  }
  if (e.target.id === "supplier-quick-search") {
    filterSelectOptions("supplier-quick-search", "purchase-supplier-select");
    return;
  }
  if (e.target.closest("#purchase-items-body, #sale-items-body, #service-items-body, #stocktake-items-body")) {
    recalcVoucher();
  }
});

document.addEventListener("change", (e) => {
  if (e.target.id === "sale-pttt") {
    const nhanInput = document.getElementById("sale-so-tien-nhan");
    if (nhanInput) delete nhanInput.dataset.touched;
    updateSalePayment();
    return;
  }
  if (e.target.id === "stocktake-date-input") {
    reloadStocktakeAsOfDate(e.target.value);
    return;
  }
  if (e.target.matches("select[name='MaSP']")) {
    const tr = e.target.closest("tr");
    const priceInput = tr?.querySelector("input[name='DonGia']");
    if (priceInput) delete priceInput.dataset.touched;
  }
  if (e.target.matches("select[name='MaDichVu']")) {
    const tr = e.target.closest("tr");
    const traInput = tr?.querySelector("input[name='TraTruoc']");
    if (traInput) delete traInput.dataset.touched;
  }
  if (e.target.closest("#purchase-items-body, #sale-items-body, #service-items-body, #stocktake-items-body")) {
    recalcVoucher();
  }
  if (e.target.id === "quick-customer-select") {
    const opt = e.target.selectedOptions[0];
    if (opt && opt.value) {
      const f = e.target.closest("form");
      if (f.querySelector("input[name='TenKH']")) f.querySelector("input[name='TenKH']").value = opt.dataset.ten || "";
      const phoneEl = f.querySelector("input[name='SoDienThoai']");
      if (phoneEl) {
        phoneEl.value = opt.dataset.sdt || "";
        validatePhoneInput(phoneEl);
      }
    }
  }
});

document.addEventListener("click", (e) => {
  // Đóng alert
  if (e.target.matches(".alert-close")) {
    const alertBox = e.target.closest(".alert");
    if (alertBox) alertBox.remove();
    return;
  }
  // Đóng các dropdown topbar khác khi bấm ra ngoài hoặc bấm dropdown khác
  const clickedDropdown = e.target.closest(".nav-dropdown");
  document.querySelectorAll(".nav-dropdown[open]").forEach((dd) => {
    if (dd !== clickedDropdown) dd.removeAttribute("open");
  });

  // Mở modal xem sản phẩm 3D
  const p3dTrigger = e.target.closest("[data-product-3d]");
  if (p3dTrigger) {
    e.preventDefault();
    openProduct3DModal(p3dTrigger);
    return;
  }
  if (e.target.id === "p3d-close" || e.target.id === "p3d-close-foot") {
    document.getElementById("product-3d-dialog")?.close();
    return;
  }
  if (e.target.id === "p3d-orbit") {
    const st = document.getElementById("p3d-stage");
    st?.classList.remove("is-zoomed");
    st?.classList.toggle("is-auto-3d");
    return;
  }
  if (e.target.id === "p3d-zoom") {
    const st = document.getElementById("p3d-stage");
    st?.classList.remove("is-auto-3d");
    st?.classList.toggle("is-zoomed");
    return;
  }
  if (e.target.id === "p3d-reset") {
    const st = document.getElementById("p3d-stage");
    if (st) {
      st.style.transform = "";
      st.classList.remove("is-zoomed", "is-auto-3d");
    }
    return;
  }
});

document.addEventListener("DOMContentLoaded", () => {
  recalcVoucher();
  initLogin3DTilt();
});
