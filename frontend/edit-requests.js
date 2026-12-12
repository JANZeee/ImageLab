"use strict";

// Retain only the opaque request ID and a digest of the request while its outcome is unknown.
const FrameEditRequests = (() => {
  const pending = new Map();
  function load(key) {
    if (pending.has(key)) return pending.get(key);
    try { return sessionStorage.getItem(key); }
    catch { return null; }
  }
  function store(key, value) {
    pending.set(key, value);
    try {
      if (value) sessionStorage.setItem(key, value);
      else {
        sessionStorage.removeItem(key);
        pending.delete(key);
      }
    } catch { /* A local null also prevents a failed removal from reviving a completed request. */ }
  }
  async function send(scope, payload, submit) {
    const signature = JSON.stringify([scope, payload.case_id, payload.frame, payload.instruction.trim(),
      Boolean(payload.annotate_people), payload.source_image]);
    const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(signature));
    const key = "razerimagelab.edit." + Array.from(new Uint8Array(bytes), n => n.toString(16).padStart(2, "0")).join("");
    const token = load(key) || crypto.randomUUID();
    store(key, token);
    try {
      const result = await submit({...payload, request_id: token});
      if (!result?.case?.id || (payload.case_id && result.case.parent_case_id !== payload.case_id)) {
        throw new Error("服务返回了无效的数据，请刷新后重试。");
      }
      if (load(key) === token) store(key, null);
      return result;
    } catch (error) {
      if (error.code === "edit_attempt_closed" && load(key) === token) store(key, null);
      throw error;
    }
  }
  return {send};
})();
