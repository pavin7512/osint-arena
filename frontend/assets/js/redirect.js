/* global window, document, sessionStorage */
(function () {
  "use strict";
  const homeForRole = { admin: "/admin/dashboard.html", participant: "/participant/dashboard.html", judge: "/judge/dashboard.html" };
  const target = document.getElementById("redirect-status");

  (async function redirect() {
    const token = window.POA.api.auth.getToken();
    if (!token) {
      window.location.replace("/login.html");
      return;
    }
    try {
      const user = await window.POA.api.get("/auth/me");
      if (user.must_change_password) {
        window.location.replace("/change-password.html");
        return;
      }
      window.location.replace(homeForRole[user.role] || "/login.html");
    } catch (error) {
      window.POA.api.auth.clear();
      if (target) target.textContent = "Your session is not valid. Opening the sign-in page…";
      window.setTimeout(() => window.location.replace("/login.html?expired=1"), 600);
    }
  })();
})();
