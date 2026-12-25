/* global window, document, performance, navigator */
(function () {
  "use strict";
  const POA = (window.POA = window.POA || {});

  const STATUS_LABELS = {
    draft: "Draft", ready: "Ready", live: "Live", paused: "Paused", completed: "Completed",
    published: "Published", unpublished: "Unpublished", archived: "Archived",
    submitted: "Submitted", under_review: "Under Review", evaluated: "Evaluated", rejected: "Rejected",
    active: "Active", disabled: "Disabled", complete: "Complete", "in progress": "In Progress",
    "not started": "Not Started", pending: "Pending"
  };

  const CATEGORY_LABELS = {
    landmark_identification: "Landmark Identification",
    building_identification: "Building Identification",
    geolocation: "Geolocation",
    image_metadata: "Image Metadata",
    reverse_image_investigation: "Reverse Image Investigation",
    geographic_intelligence: "Geographic Intelligence",
    multi_clue_investigation: "Multi-Clue Investigation"
  };

  function esc(value) {
    return String(value === null || value === undefined ? "" : value).replace(/[&<>"']/g, (ch) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
    ));
  }

  function safeUrl(value) {
    if (!value) return "#";
    try {
      const url = new URL(String(value), window.location.origin);
      if (url.protocol !== "http:" && url.protocol !== "https:") return "#";
      return esc(url.href);
    } catch (error) {
      return "#";
    }
  }

  function externalLink(url, label, className) {
    const safe = safeUrl(url);
    const text = esc(label || url);
    if (safe === "#") return `<span class="${className || ""}">${text}</span>`;
    return `<a class="${className || ""}" href="${safe}" target="_blank" rel="noopener noreferrer nofollow">${text}</a>`;
  }

  function fmtDate(value, opts) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    const options = opts || { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" };
    return date.toLocaleString(undefined, options);
  }

  function fmtDateOnly(value) {
    return fmtDate(value, { day: "2-digit", month: "short", year: "numeric" });
  }

  function fmtNumber(value, digits = 2) {
    if (value === null || value === undefined || value === "") return "—";
    const num = Number(value);
    if (Number.isNaN(num)) return "—";
    const rounded = Math.round(num * 100) / 100;
    return Number.isInteger(rounded) ? String(rounded) : rounded.toFixed(digits).replace(/0+$/, "").replace(/\.$/, "");
  }

  function fmtClock(totalSeconds) {
    const seconds = Math.max(0, Math.floor(Number(totalSeconds) || 0));
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = seconds % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${pad(h)}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
  }

  function humanizeKey(key) {
    return String(key || "").replace(/_/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
  }

  function initials(name) {
    const parts = String(name || "?").trim().split(/\s+/).filter(Boolean);
    if (!parts.length) return "?";
    return (parts[0][0] + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
  }

  function badge(status, label) {
    const key = String(status || "neutral").toLowerCase();
    const text = label || STATUS_LABELS[key] || humanizeKey(status);
    return `<span class="badge badge-${esc(key)}"><span class="badge-dot"></span>${esc(text)}</span>`;
  }

  function diffBadge(difficulty) {
    const key = String(difficulty || "").toLowerCase();
    return `<span class="badge diff diff-${esc(key)}">${esc(humanizeKey(key))}</span>`;
  }

  function categoryLabel(category, provided) {
    return provided || CATEGORY_LABELS[category] || humanizeKey(category);
  }

  function statCard(opts) {
    const tone = opts.tone || "sky";
    return `<div class="stat-card">
      <div class="stat-icon ${esc(tone)}"><i data-lucide="${esc(opts.icon || "activity")}"></i></div>
      <div class="stat-info">
        <div class="stat-label">${esc(opts.label)}</div>
        <div class="stat-value">${esc(opts.value)}</div>
        ${opts.meta ? `<div class="stat-meta">${esc(opts.meta)}</div>` : ""}
      </div>
    </div>`;
  }

  function icons() {
    if (window.lucide && typeof window.lucide.createIcons === "function") {
      try {
        window.lucide.createIcons({ attrs: { "stroke-width": "1.8", "aria-hidden": "true" } });
      } catch (error) { /* icon rendering is optional */ }
    }
  }

  function loadingHTML(text) {
    return `<div class="loading-block"><span class="spinner" aria-hidden="true"></span><span>${esc(text || "Loading…")}</span></div>`;
  }

  function emptyState(opts) {
    return `<div class="empty-state">
      <div class="empty-icon"><i data-lucide="${esc(opts.icon || "inbox")}"></i></div>
      <h3>${esc(opts.title || "Nothing here yet")}</h3>
      ${opts.text ? `<p>${esc(opts.text)}</p>` : ""}
      ${opts.action ? opts.action : ""}
    </div>`;
  }

  function errorBlock(message, retryLabel) {
    return `<div class="error-block">
      <div class="alert alert-error"><i data-lucide="alert-triangle"></i><span>${esc(message || "Something went wrong.")}</span></div>
      ${retryLabel ? `<button class="btn btn-secondary btn-sm" data-retry-load><i data-lucide="refresh-cw"></i>${esc(retryLabel)}</button>` : ""}
    </div>`;
  }

  function toast(message, type = "info", timeout = 4500) {
    const root = document.getElementById("toast-root");
    if (!root) return;
    const iconMap = { success: "check-circle-2", error: "alert-circle", warning: "alert-triangle", info: "info" };
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.setAttribute("role", type === "error" ? "alert" : "status");
    el.innerHTML = `<i data-lucide="${iconMap[type] || "info"}"></i><span>${esc(message)}</span>`;
    el.addEventListener("click", () => el.remove());
    root.appendChild(el);
    icons();
    window.setTimeout(() => {
      el.classList.add("leaving");
      window.setTimeout(() => el.remove(), 220);
    }, timeout);
  }

  // ------------------------------------------------------------------ Modal stack
  const modalLayers = [];
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && modalLayers.length) {
      const top = modalLayers[modalLayers.length - 1];
      if (typeof top._close === "function") top._close();
    }
  });

  function openModal(opts) {
    const root = document.getElementById("modal-root");
    if (!root) throw new Error("Modal root is missing");
    const layer = document.createElement("div");
    layer.className = "modal-layer";
    layer.setAttribute("role", "dialog");
    layer.setAttribute("aria-modal", "true");
    if (opts.title) layer.setAttribute("aria-label", String(opts.title));
    const sizeClass = { sm: "modal-sm", md: "", lg: "modal-lg", xl: "modal-xl" }[opts.size || "md"] || "";
    layer.innerHTML = `<div class="modal ${sizeClass}" tabindex="-1" role="document">
      <div class="modal-header">
        <div>
          ${opts.eyebrow ? `<span class="eyebrow">${esc(opts.eyebrow)}</span>` : ""}
          <h2>${esc(opts.title || "")}</h2>
          ${opts.subtitle ? `<p>${esc(opts.subtitle)}</p>` : ""}
        </div>
        <button type="button" class="modal-close" aria-label="Close dialog"><i data-lucide="x"></i></button>
      </div>
      <div class="modal-body">${opts.content || ""}</div>
      ${opts.footer ? `<div class="modal-footer">${opts.footer}</div>` : ""}
    </div>`;
    const close = () => closeModal(layer);
    function closeModal(target) {
      if (!target.isConnected) return;
      target.remove();
      const index = modalLayers.indexOf(target);
      if (index >= 0) modalLayers.splice(index, 1);
      if (!modalLayers.length) document.body.classList.remove("modal-open");
      if (typeof target._onClose === "function") {
        const callback = target._onClose;
        target._onClose = null;
        callback();
      }
      const top = modalLayers[modalLayers.length - 1];
      if (top) top.querySelector(".modal-close")?.focus({ preventScroll: true });
    }
    layer._close = close;
    layer.close = close;
    layer._onClose = typeof opts.onClose === "function" ? opts.onClose : null;
    layer.addEventListener("mousedown", (event) => {
      if (event.target === layer) closeModal(layer);
    });
    layer.querySelector(".modal-close").addEventListener("click", closeModal.bind(null, layer));
    root.appendChild(layer);
    modalLayers.push(layer);
    document.body.classList.add("modal-open");
    icons();
    window.requestAnimationFrame(() => layer.querySelector(".modal")?.focus({ preventScroll: true }));
    return layer;
  }

  function confirmDialog(opts) {
    const options = Object.assign({
      title: "Please confirm", message: "", confirmLabel: "Confirm", cancelLabel: "Cancel", tone: "primary"
    }, opts || {});
    return new Promise((resolve) => {
      let settled = false;
      const finish = (value) => {
        if (settled) return;
        settled = true;
        resolve(value);
      };
      const layer = openModal({
        size: "sm",
        title: options.title,
        content: `<p class="muted" style="font-size:.9rem;line-height:1.65;">${esc(options.message)}</p>`,
        footer: `<button type="button" class="btn btn-secondary" data-confirm-cancel>${esc(options.cancelLabel)}</button>
          <button type="button" class="btn ${options.tone === "danger" ? "btn-danger" : "btn-primary"}" data-confirm-ok>${esc(options.confirmLabel)}</button>`,
        onClose: () => finish(false)
      });
      layer.querySelector("[data-confirm-ok]").addEventListener("click", () => {
        finish(true);
        layer.close();
      });
      layer.querySelector("[data-confirm-cancel]").addEventListener("click", () => layer.close());
      window.requestAnimationFrame(() => layer.querySelector("[data-confirm-ok]")?.focus());
    });
  }

  function setBusy(button, busy, busyText) {
    if (!button) return;
    if (busy) {
      if (!button.dataset.originalHtml) button.dataset.originalHtml = button.innerHTML;
      button.disabled = true;
      button.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>${esc(busyText || "Working…")}</span>`;
    } else {
      button.disabled = false;
      if (button.dataset.originalHtml) {
        button.innerHTML = button.dataset.originalHtml;
        delete button.dataset.originalHtml;
        icons();
      }
    }
  }

  function showFormAlert(el, message, type) {
    if (!el) return;
    if (!message) {
      el.hidden = true;
      el.innerHTML = "";
      return;
    }
    el.className = `alert alert-${type || "error"}`;
    el.innerHTML = `<i data-lucide="${type === "success" ? "check-circle-2" : "alert-triangle"}"></i><span>${esc(message)}</span>`;
    el.hidden = false;
    icons();
  }

  function renderPagination(container, meta, onPage) {
    if (!container) return;
    const total = Number(meta.total || 0);
    const pageSize = Number(meta.page_size || 20);
    const page = Number(meta.page || 1);
    const pages = Math.max(1, Math.ceil(total / pageSize));
    if (total <= 0) {
      container.innerHTML = "";
      return;
    }
    const from = (page - 1) * pageSize + 1;
    const to = Math.min(total, page * pageSize);
    container.innerHTML = `<div class="pagination">
      <span>Showing <strong>${from}–${to}</strong> of <strong>${total}</strong></span>
      <div class="pagination-controls">
        <button type="button" class="btn btn-secondary btn-sm" data-page-prev ${page <= 1 ? "disabled" : ""}><i data-lucide="chevron-left"></i>Previous</button>
        <span class="page-info">Page ${page} of ${pages}</span>
        <button type="button" class="btn btn-secondary btn-sm" data-page-next ${page >= pages ? "disabled" : ""}>Next<i data-lucide="chevron-right"></i></button>
      </div>
    </div>`;
    icons();
    container.querySelector("[data-page-prev]")?.addEventListener("click", () => { if (page > 1) onPage(page - 1); });
    container.querySelector("[data-page-next]")?.addEventListener("click", () => { if (page < pages) onPage(page + 1); });
  }

  function startCountdown(el, opts) {
    if (!el) return () => {};
    const options = opts || {};
    let stopped = false;
    let intervalId = null;
    let zeroFired = false;
    const running = options.status === "live" && options.timer_running;
    if (!running) {
      el.textContent = fmtClock(options.remaining_seconds || 0);
      return () => {};
    }
    // Anchor to the server-provided remaining seconds, never to the browser's wall clock.
    const endAt = performance.now() + Math.max(0, Number(options.remaining_seconds) || 0) * 1000;
    const tick = () => {
      if (stopped) return;
      const remaining = Math.max(0, Math.ceil((endAt - performance.now()) / 1000));
      el.textContent = fmtClock(remaining);
      if (remaining <= 0 && !zeroFired) {
        zeroFired = true;
        if (intervalId) window.clearInterval(intervalId);
        if (typeof options.onZero === "function") options.onZero();
      }
    };
    tick();
    intervalId = window.setInterval(tick, 250);
    return () => {
      stopped = true;
      if (intervalId) window.clearInterval(intervalId);
    };
  }

  function debounce(fn, wait = 300) {
    let timer = null;
    return function debounced(...args) {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => fn.apply(this, args), wait);
    };
  }

  function queryParam(name) {
    return new URLSearchParams(window.location.search).get(name);
  }

  function escapeRegExp(value) {
    return String(value).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  POA.ui = {
    esc, safeUrl, externalLink, fmtDate, fmtDateOnly, fmtNumber, fmtClock, humanizeKey, initials,
    badge, diffBadge, categoryLabel, statCard, icons, loadingHTML, emptyState, errorBlock, toast,
    openModal, confirmDialog, setBusy, showFormAlert, renderPagination, startCountdown, debounce,
    queryParam, STATUS_LABELS, CATEGORY_LABELS, escapeRegExp
  };
})();
