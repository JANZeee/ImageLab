/* RAZERImageLab interface locale. Catalogs are bundled locally for offline use. */
(() => {
  "use strict";
  const storageKey = "razerimagelab.ui.language";
  const supported = ["zh-CN", "en"];
  const selector = "#ui-language, [data-ui-language]";
  const skip = "script, style, noscript, pre, code, kbd, [contenteditable=true], [data-i18n-skip]";
  const attributes = ["title", "placeholder", "alt", "aria-label", "aria-description", "aria-valuetext"];
  const strings = new Map();
  const patterns = [];
  const textRecords = new WeakMap();
  const attrRecords = new WeakMap();
  const defaults = new WeakMap();
  const englishCache = new Map();
  let saved;
  try { saved = localStorage.getItem(storageKey) || localStorage.getItem("framelab.ui.language"); } catch { /* Private browsing. */ }
  const requested = new URLSearchParams(location.search).get("lang");
  let locale = [requested, saved].find(value => supported.includes(value)) || "zh-CN";

  function t(input) {
    if (locale !== "en" || typeof input !== "string") return input;
    const key = input.trim();
    if (!key) return input;
    let value = strings.get(key);
    if (value === undefined && /[\u3400-\u9fff]/u.test(key)) {
      value = englishCache.get(key);
      if (value === undefined) {
        for (const [pattern, replacement] of patterns) {
          if (pattern.test(key)) {
            value = key.replace(pattern, replacement);
            if (englishCache.size >= 1000) englishCache.clear();
            englishCache.set(key, value);
            break;
          }
        }
      }
    }
    if (value === undefined) return input;
    const start = input.indexOf(key);
    return input.slice(0, start) + value + input.slice(start + key.length);
  }

  // Preserve the authored value across switches, and notice when a view replaces
  // its own status, an accessibility label, or a validation message.
  function translated(records, key, current) {
    const old = records.get(key);
    const source = old && old.shown === current ? old.source : current;
    const shown = t(source);
    if (shown !== source) records.set(key, {source, shown});
    else records.delete(key);
    return shown;
  }

  function visit(node) {
    const el = node.nodeType === Node.ELEMENT_NODE ? node : node.parentElement;
    if (!el || el.closest(skip)) return;
    if (node.nodeType === Node.TEXT_NODE && (el.closest("textarea") || el.closest(selector))) return;
    if (node.nodeType === Node.TEXT_NODE) {
      const value = translated(textRecords, node, node.data);
      if (node.data !== value) {
        // An option without an explicit value uses its visible text in FormData.
        if (el.tagName === "OPTION" && !el.hasAttribute("value")) el.value = el.textContent;
        node.data = value;
      }
    } else if (node.nodeType === Node.ELEMENT_NODE) {
      for (const attr of attributes) {
        const original = el.getAttribute(attr);
        if (original === null) continue;
        let records = attrRecords.get(el);
        if (!records) attrRecords.set(el, records = new Map());
        const value = translated(records, attr, original);
        if (value !== original) el.setAttribute(attr, value);
      }
    }
  }

  function localize(root) {
    visit(root);
    if (root.nodeType !== Node.ELEMENT_NODE || root.closest(skip)) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: node => node.nodeType === Node.ELEMENT_NODE && node.matches(skip)
        ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT
    });
    while (walker.nextNode()) visit(walker.currentNode);
  }

  // Only application-provided examples are switched. An edited value is a draft.
  function setExample(field, source) {
    const prior = defaults.get(field);
    if (field.value && (!prior || field.value !== prior.shown)) return;
    const shown = t(source);
    defaults.set(field, {source, shown});
    field.value = shown;
  }

  function selectLanguage(value, persist = true) {
    if (!supported.includes(value)) return;
    locale = value;
    if (persist) {
      try { localStorage.setItem(storageKey, value); } catch { /* Still works in this tab. */ }
      const url = new URL(location.href);
      if (url.searchParams.has("lang")) {
        url.searchParams.set("lang", value);
        history.replaceState(history.state, "", url);
      }
    }
    document.documentElement.lang = value;
    document.querySelectorAll(selector).forEach(el => { el.value = value; });
    document.querySelectorAll("input, textarea").forEach(el => {
      const example = defaults.get(el);
      if (example) setExample(el, example.source);
    });
    localize(document.documentElement);
    document.dispatchEvent(new CustomEvent("framelab:language", {detail: value}));
  }

  window.FrameI18n = {
    get locale() { return locale; },
    add(entries, replacements = []) {
      for (const [key, value] of Object.entries(entries)) strings.set(key, value);
      patterns.push(...replacements);
      englishCache.clear();
    },
    t, setLocale: selectLanguage, setExample,
    fillSavedValue(field, value) {
      defaults.delete(field);
      field.value = value;
    },
    sourceText(el) {
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      const parts = [];
      while (walker.nextNode()) parts.push(textRecords.get(walker.currentNode)?.source ?? walker.currentNode.data);
      return parts.join("");
    }
  };
  document.addEventListener("click", event => {
    if (!event.target.closest?.(".skip-link")) return;
    const main = document.querySelector("main");
    if (!main) return;
    event.preventDefault();
    main.focus();
    main.scrollIntoView({block: "start"});
  });
  document.addEventListener("change", event => {
    if (event.target.matches(selector)) selectLanguage(event.target.value);
  });
  document.addEventListener("input", event => { defaults.delete(event.target); });
  window.addEventListener("storage", event => {
    if (event.key === storageKey && supported.includes(event.newValue)) selectLanguage(event.newValue, false);
  });
  const observer = new MutationObserver(mutations => {
    for (const change of mutations) {
      if (change.type === "childList") {
        change.addedNodes.forEach(node => {
          if (!node.isConnected) return;
          if (node.nodeType === Node.ELEMENT_NODE) {
            if (node.matches(selector)) node.value = locale;
            node.querySelectorAll(selector).forEach(el => { el.value = locale; });
          }
          localize(node);
        });
      } else if (change.target.isConnected) visit(change.target);
    }
  });
  function start() {
    selectLanguage(locale, supported.includes(requested));
    observer.observe(document.documentElement, {subtree: true, childList: true, characterData: true,
      attributes: true, attributeFilter: attributes});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, {once: true});
  else queueMicrotask(start);
})();
