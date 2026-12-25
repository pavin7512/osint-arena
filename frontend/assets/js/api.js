/* global window, document, fetch, sessionStorage, FormData, Blob, URL */
(function () {
  "use strict";
  const POA = (window.POA = window.POA || {});
  const config = window.POA_CONFIG || {};
  const API_BASE = String(config.API_BASE_URL || "http://localhost:8000/api/v1").replace(/\/+$/, "");
  const TOKEN_KEY = "poa_token";

  class ApiError extends Error {
    constructor(message, status, data) {
      super(message);
      this.name = "ApiError";
      this.status = status;
      this.data = data;
    }
  }

  const auth = {
    getToken() {
      try { return sessionStorage.getItem(TOKEN_KEY); } catch (error) { return null; }
    },
    setToken(token) {
      try { sessionStorage.setItem(TOKEN_KEY, token); } catch (error) { /* ignore storage errors */ }
    },
    clear() {
      try { sessionStorage.removeItem(TOKEN_KEY); } catch (error) { /* ignore storage errors */ }
    }
  };

  function messageFromDetail(detail) {
    if (!detail) return null;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail.map((item) => {
        const loc = Array.isArray(item.loc) ? item.loc[item.loc.length - 1] : "";
        const prefix = loc && typeof loc === "string" ? `${loc.replace(/_/g, " ")}: ` : "";
        return `${prefix}${item.msg || "Invalid value"}`;
      }).join(" · ");
    }
    if (typeof detail === "object" && detail.message) return detail.message;
    return null;
  }

  function extractError(data, status) {
    const fromDetail = messageFromDetail(data && data.detail);
    if (fromDetail) return fromDetail;
    if (data && typeof data.message === "string") return data.message;
    if (status === 413) return "The request is too large. Reduce the image or file size and try again.";
    if (status === 429) return "Too many requests. Wait a moment and try again.";
    if (status === 502 || status === 503) return "The service is temporarily unavailable. Try again shortly.";
    if (status >= 500) return `The server could not complete the request (error ${status}). Try again shortly.`;
    return `Request failed (error ${status}).`;
  }

  function redirectToLogin() {
    if (window.location.pathname.endsWith("/login.html") || window.location.pathname === "/login" ) return;
    window.location.replace("/login.html?expired=1");
  }

  async function request(path, opts) {
    const options = Object.assign({ method: "GET", body: undefined, form: undefined, auth: true, redirectOn401: true, signal: undefined }, opts || {});
    const headers = { Accept: "application/json" };
    const token = auth.getToken();
    if (options.auth && token) headers.Authorization = `Bearer ${token}`;
    let payload;
    if (options.form instanceof FormData) {
      payload = options.form;
    } else if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      payload = JSON.stringify(options.body);
    }
    let response;
    try {
      response = await fetch(`${API_BASE}${path}`, { method: options.method, headers, body: payload, signal: options.signal });
    } catch (error) {
      if (error && error.name === "AbortError") throw error;
      throw new ApiError("Cannot reach the server. Check your connection and try again.", 0, null);
    }

    const contentType = response.headers.get("content-type") || "";
    let data = null;
    if (contentType.includes("application/json")) {
      data = await response.json().catch(() => null);
    } else if (response.status !== 204) {
      data = await response.text().catch(() => null);
    }

    if (!response.ok) {
      const detail = data && data.detail;
      if (response.status === 401 && options.auth && options.redirectOn401) {
        auth.clear();
        redirectToLogin();
        throw new ApiError("Your session has expired. Sign in again.", 401, data);
      }
      if (response.status === 403 && detail && typeof detail === "object" && detail.code === "PASSWORD_CHANGE_REQUIRED") {
        if (!window.location.pathname.endsWith("/change-password.html")) {
          window.location.replace("/change-password.html");
        }
        throw new ApiError(detail.message || "Change your temporary password first.", 403, data);
      }
      throw new ApiError(extractError(data, response.status), response.status, data);
    }
    return data;
  }

  function filenameFromDisposition(header, fallback) {
    if (!header) return fallback;
    const utf8 = /filename\*=UTF-8''([^;]+)/i.exec(header);
    if (utf8 && utf8[1]) {
      try { return decodeURIComponent(utf8[1]); } catch (error) { /* fall through */ }
    }
    const plain = /filename="?([^";]+)"?/i.exec(header);
    return plain && plain[1] ? plain[1] : fallback;
  }

  async function download(path, fallbackName) {
    const headers = { Accept: "text/csv,application/json" };
    const token = auth.getToken();
    if (token) headers.Authorization = `Bearer ${token}`;
    let response;
    try {
      response = await fetch(`${API_BASE}${path}`, { method: "GET", headers });
    } catch (error) {
      throw new ApiError("Cannot reach the server to download the export.", 0, null);
    }
    if (response.status === 401) {
      auth.clear();
      redirectToLogin();
      throw new ApiError("Your session has expired. Sign in again.", 401, null);
    }
    if (!response.ok) {
      let data = null;
      try { data = await response.json(); } catch (error) { /* ignore */ }
      throw new ApiError(extractError(data, response.status), response.status, data);
    }
    const blob = await response.blob();
    const filename = filenameFromDisposition(response.headers.get("content-disposition"), fallbackName || "export.csv");
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1500);
    return filename;
  }

  async function login(identifier, password) {
    const data = await request("/auth/login", { method: "POST", body: { identifier, password }, auth: false, redirectOn401: false });
    auth.setToken(data.access_token);
    return data;
  }

  async function logout() {
    try { await request("/auth/logout", { method: "POST" }); } catch (error) { /* clear locally even if the call fails */ }
    auth.clear();
    window.location.replace("/login.html");
  }

  POA.api = {
    base: API_BASE,
    auth,
    request,
    get: (path, opts) => request(path, Object.assign({ method: "GET" }, opts || {})),
    post: (path, body, opts) => request(path, Object.assign({ method: "POST", body }, opts || {})),
    patch: (path, body, opts) => request(path, Object.assign({ method: "PATCH", body }, opts || {})),
    del: (path, opts) => request(path, Object.assign({ method: "DELETE" }, opts || {})),
    upload: (path, form, method = "POST") => request(path, { method, form }),
    download,
    login,
    logout,
    ApiError
  };
})();
