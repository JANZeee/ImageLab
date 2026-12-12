"use strict";

// An old source server can serve updated assets while still running old Python.
// Only the desktop launcher's preferred listener may advertise the replacement.
window.RazerWorkbenchHost = (() => {
  const preferred = "http://127.0.0.1:8795";
  const isId = value => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
  async function identity() {
    if (!["127.0.0.1", "localhost"].includes(location.hostname) || location.protocol !== "http:" ||
        location.origin === preferred) return null;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 2500);
    try {
      const response = await fetch(preferred + "/api/workbench-identity", {
        method: "GET", mode: "cors", credentials: "omit", referrerPolicy: "no-referrer",
        cache: "no-store", redirect: "error", signal: controller.signal,
      });
      if (!response.ok) return null;
      const candidate = await response.json();
      return candidate?.app === "RAZERImageLab" && isId(candidate.workspace_id) &&
        isId(candidate.dataset_id) && Array.isArray(candidate.capabilities) &&
        candidate.capabilities.includes("api-settings") ? candidate : null;
    } catch {
      return null;
    } finally {
      clearTimeout(timeout);
    }
  }
  return Object.freeze({
    async resolve(current) {
      if (current?.app !== "RAZERImageLab" || !isId(current.workspace_id) || !isId(current.dataset_id)) return null;
      const next = await identity();
      return next && next.workspace_id === current.workspace_id && next.dataset_id === current.dataset_id ? preferred : null;
    },
    async settingsOrigin() {
      return await identity() ? preferred : null;
    },
  });
})();
