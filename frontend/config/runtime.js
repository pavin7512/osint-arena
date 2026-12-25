/* Local development runtime configuration.
 * "/api/v1" is same-origin: use scripts/dev_server.py, which serves this folder and proxies /api/* to FastAPI.
 * Netlify overwrites this file from the API_BASE_URL environment variable during build.
 */
window.POA_RUNTIME = { API_BASE_URL: "/api/v1" };
