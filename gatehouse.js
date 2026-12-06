/* Gatehouse beacon — first-party visitor analytics for detroitautomationacademy.com
 * No cookies. No localStorage. No third-party requests: beacons go only to the
 * estate's own collector. Identity is a daily-rotating salted hash computed
 * server-side; nothing persistent is stored on the visitor's device.
 * Spec: ~/workspace/gatehouse/README.md
 */
(function () {
  "use strict";
  var COLLECTOR = "https://gatehouse.smit4786.workers.dev/collect";
  var startedAt = Date.now();
  var path = location.pathname;

  function qs(name) {
    try {
      return new URLSearchParams(location.search).get(name) || "";
    } catch (e) {
      return "";
    }
  }

  function basePayload(type) {
    return {
      v: 1,
      type: type,
      path: path,
      ref: document.referrer || "",
      utm_source: qs("utm_source"),
      utm_medium: qs("utm_medium"),
      utm_campaign: qs("utm_campaign"),
      utm_content: qs("utm_content"),
      utm_term: qs("utm_term"),
      click_id: qs("fbclid") || qs("gclid") || qs("msclkid") || "",
      lang: navigator.language || "",
      vw: window.innerWidth || 0,
      ts: new Date().toISOString()
    };
  }

  function send(payload) {
    var body = JSON.stringify(payload);
    if (navigator.sendBeacon) {
      navigator.sendBeacon(COLLECTOR, new Blob([body], { type: "application/json" }));
    } else {
      fetch(COLLECTOR, { method: "POST", body: body, keepalive: true, headers: { "Content-Type": "application/json" } }).catch(function () {});
    }
  }

  // Pageview
  send(basePayload("pageview"));

  // Engagement: one heartbeat at 30s, one exit record with dwell time.
  var heartbeatSent = false;
  setTimeout(function () {
    if (!document.hidden) {
      heartbeatSent = true;
      send(Object.assign(basePayload("heartbeat"), { dwell_s: Math.round((Date.now() - startedAt) / 1000) }));
    }
  }, 30000);

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "hidden") {
      send(Object.assign(basePayload("exit"), { dwell_s: Math.round((Date.now() - startedAt) / 1000), heartbeat: heartbeatSent ? 1 : 0 }));
    }
  });

  // Outbound + download clicks, delegated so it survives dynamic pages.
  document.addEventListener("click", function (ev) {
    var a = ev.target && ev.target.closest ? ev.target.closest("a[href]") : null;
    if (!a) return;
    var href = a.getAttribute("href") || "";
    var isOutbound = /^https?:\/\//.test(href) && href.indexOf(location.hostname) === -1;
    var isDownload = /\.(pdf|zip|dmg|docx?|xlsx?|csv)(\?|#|$)/i.test(href);
    if (isOutbound || isDownload) {
      send(Object.assign(basePayload("click"), { target: href.slice(0, 300), kind: isDownload ? "download" : "outbound" }));
    }
  });
})();
