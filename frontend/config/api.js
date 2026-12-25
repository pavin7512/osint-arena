/* Runtime API configuration.
 * Reads window.POA_RUNTIME.API_BASE_URL, which is written to /config/runtime.js.
 * - Bundled local dev proxy: "/api/v1" (same origin; scripts/dev_server.py proxies /api/* to FastAPI).
 * - Netlify build: scripts/build-frontend.sh overwrites runtime.js with the absolute Render URL from API_BASE_URL.
 * - When API_BASE_URL has no /api/v1 suffix, it is appended automatically.
 */
(function () {
  "use strict";
  const runtime = window.POA_RUNTIME || {};
  let base = String(runtime.API_BASE_URL || "/api/v1").trim().replace(/\/+$/, "");
  if (!/\/api\/v1$/i.test(base)) base += "/api/v1";
  window.POA_CONFIG = { API_BASE_URL: base };
})();
