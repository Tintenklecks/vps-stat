/* Self-hosted, consent-aware analytics tracker. */
(() => {
  const script = document.currentScript;
  const endpoint = script?.dataset.endpoint || "/analytics/event";
  const consentKey = script?.dataset.consentKey || "analytics_consent";
  const allowed = new Set(["pageview", "engagement", "external_click", "web_vitals"]);
  const send = (type, data = {}) => {
    if (!allowed.has(type)) return;
    const campaign = new URLSearchParams(location.search);
    const query = new URLSearchParams([...campaign].filter(([key]) => ["utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"].includes(key))).toString();
    const payload = { type, path: location.pathname, query, referrer: document.referrer, ...data };
    if (localStorage.getItem(consentKey) === "granted") {
      payload.client_id = localStorage.getItem("analytics_client_id") || crypto.randomUUID();
      localStorage.setItem("analytics_client_id", payload.client_id);
      payload.session_id = sessionStorage.getItem("analytics_session_id") || crypto.randomUUID();
      sessionStorage.setItem("analytics_session_id", payload.session_id);
      payload.consent = true;
      payload.language = navigator.language;
      payload.timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
      payload.screen = [screen.width, screen.height].join("x");
    }
    navigator.sendBeacon(endpoint, new Blob([JSON.stringify(payload)], { type: "text/plain" }));
  };
  window.analyticsConsent = granted => {
    if (granted) localStorage.setItem(consentKey, "granted");
    else { localStorage.removeItem(consentKey); localStorage.removeItem("analytics_client_id"); sessionStorage.removeItem("analytics_session_id"); }
  };
  const start = performance.now();
  send("pageview");
  addEventListener("pagehide", () => send("engagement", { seconds: Math.round((performance.now() - start) / 1000) }));
  addEventListener("click", event => {
    const link = event.target.closest("a[href]");
    if (link && new URL(link.href, location.href).origin !== location.origin) send("external_click", { target_host: new URL(link.href, location.href).host });
  });
  addEventListener("load", () => {
    const nav = performance.getEntriesByType("navigation")[0];
    if (nav) send("web_vitals", { load_ms: Math.round(nav.loadEventEnd), dom_ms: Math.round(nav.domContentLoadedEventEnd) });
  });
})();
