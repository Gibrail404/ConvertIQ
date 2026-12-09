/* ConvertIQ snippet. Loads asynchronously, sends first-party events, and applies approved experiment changes.
   Usage: <script async src="https://API/v1/snippet.js" data-key="PUBLIC_KEY"></script>
   Manual: window.convertiq.track("purchase", {value: 49.9, product: "sku"}) */
(function () {
  var s = document.currentScript; if (!s) return;
  var key = s.getAttribute("data-key"); if (!key) return;
  var api = s.src.replace(/\/v1\/snippet\.js.*$/, "");
  var VID = "ciq_vid", vid;
  try { vid = localStorage.getItem(VID); if (!vid) { vid = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2) + Date.now()); localStorage.setItem(VID, vid); } } catch (e) { vid = "anon" + Math.random().toString(36).slice(2); }
  var device = /Mobi|Android|iPhone/i.test(navigator.userAgent) ? "mobile" : "desktop";
  var queue = [], timer = null, seen = {}, exposed = {};
  function eid() { return Math.random().toString(36).slice(2) + Date.now().toString(36); }
  function flush() {
    if (!queue.length) return; var batch = queue.splice(0, queue.length);
    var body = JSON.stringify({ key: key, events: batch });
    try { if (navigator.sendBeacon && navigator.sendBeacon(api + "/v1/collect", new Blob([body], { type: "text/plain" }))) return; } catch (e) {}
    try { fetch(api + "/v1/collect", { method: "POST", body: body, keepalive: true, headers: { "Content-Type": "text/plain" } }); } catch (e) {}
  }
  function track(type, p) {
    p = p || {};
    queue.push({ event_id: p.event_id || eid(), visitor: vid, type: type, path: location.pathname, product: p.product || null, value: typeof p.value === "number" ? p.value : null, device: device, exp_id: p.exp_id || null, variant: p.variant || null, ts: new Date().toISOString() });
    if (!timer) timer = setTimeout(function () { timer = null; flush(); }, 800);
  }
  window.convertiq = { track: track, visitor: vid };
  addEventListener("pagehide", flush); addEventListener("visibilitychange", function () { if (document.visibilityState === "hidden") flush(); });

  // ---- automatic events (Shopify, WooCommerce, and common patterns)
  var path = location.pathname, onProduct = /\/products?\//i.test(path) || document.body.classList.contains("single-product") || !!document.querySelector('script[type="application/ld+json"]') && /"@type"\s*:\s*"Product"/.test((document.querySelector('script[type="application/ld+json"]') || {}).textContent || "");
  track("pageview");
  if (onProduct) track("product_view", { product: (path.split("/").filter(Boolean).pop() || "").slice(0, 150) });
  if (/\/checkouts?\b|\/checkout\b/i.test(path)) track("begin_checkout");
  if (/thank[_-]you|order-received|\/orders\//i.test(path) || (window.Shopify && window.Shopify.checkout && /thank/i.test(path))) {
    var total = window.Shopify && window.Shopify.checkout ? parseFloat(window.Shopify.checkout.total_price) : null;
    var oid = window.Shopify && window.Shopify.checkout ? String(window.Shopify.checkout.order_id || window.Shopify.checkout.token) : path;
    track("purchase", { value: isNaN(total) ? null : total, event_id: "purchase-" + oid });
  }
  document.addEventListener("click", function (e) {
    var t = e.target && e.target.closest ? e.target.closest("button, input[type=submit], a, [name=add]") : null; if (!t) return;
    var txt = (t.textContent || t.value || "") + " " + (t.getAttribute("name") || "") + " " + (t.className || "");
    var form = t.closest && t.closest("form");
    if (/add[\s_-]?to[\s_-]?(cart|bag|basket)|single_add_to_cart_button|name=add\b/i.test(txt) || (form && /\/cart\/add/.test(form.getAttribute("action") || ""))) track("add_to_cart", { product: (path.split("/").filter(Boolean).pop() || "").slice(0, 150) });
  }, true);

  // ---- experiments
  function apply(ch) {
    try {
      var els = document.querySelectorAll(ch.selector); if (!els.length) return;
      els.forEach(function (el) {
        if (ch.action === "text") el.textContent = ch.value;
        else if (ch.action === "html") el.innerHTML = ch.value;
        else if (ch.action === "append") el.insertAdjacentHTML("beforeend", ch.value);
        else if (ch.action === "hide") el.style.display = "none";
        else if (ch.action === "css") el.style.cssText += ";" + ch.value;
        else if (ch.action === "attr" && ch.name) el.setAttribute(ch.name, ch.value);
      });
    } catch (e) {}
  }
  function run() {
    fetch(api + "/v1/assign?key=" + encodeURIComponent(key) + "&vid=" + encodeURIComponent(vid) + "&path=" + encodeURIComponent(path), { credentials: "omit" })
      .then(function (r) { return r.json(); }).then(function (res) {
        (res.experiments || []).forEach(function (x) {
          if (x.variant === "variant") (x.changes || []).forEach(apply);
          if (!exposed[x.id]) { exposed[x.id] = 1; track("exposure", { exp_id: x.id, variant: x.variant }); }
        });
      }).catch(function () {});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", run); else run();
})();
