// ==UserScript==
// @name         FaucetPayz AdSurfer (Cobalt)
// @namespace    fpz.cobalt
// @version      1.0.0
// @description  Autonomous paid-to-click circuit: opens each ad leg naturally (real WebView = clean record), waits the server-checked duration, verifies with the natively-minted Turnstile token, chains csrf across all ads, loops all day. Fully automatic on-device farming.
// @match        https://faucetpayz.com/ads
// @match        https://www.faucetpayz.com/ads
// @run-at       document-idle
// ==/UserScript==
(function () {
  "use strict";

  var panel = document.createElement("div");
  panel.style.cssText = "position:fixed;bottom:8px;right:8px;z-index:999999;background:#101418;color:#d6f5d6;font:12px monospace;padding:10px;border-radius:10px;box-shadow:0 4px 16px rgba(0,0,0,.5);max-width:92vw;opacity:.95";
  document.body.appendChild(panel);
  function status(m) { panel.innerHTML = "<b style='color:#8affa0'>AdSurfer</b> — " + m; }

  var running = true;
  var btn = document.createElement("button");
  btn.textContent = "⏸"; btn.style.cssText = "margin-left:8px;background:#234;border:0;color:#d6f5d6;border-radius:6px;padding:2px 8px";
  btn.onclick = function () { running = !running; btn.textContent = running ? "⏸" : "▶"; };
  panel.querySelector("b").appendChild(btn);

  function rndName() {
    var a = new Uint8Array(16); crypto.getRandomValues(a);
    return [].map.call(a, function (b) { return b.toString(16).padStart(2, "0"); }).join("");
  }

  function cards() {
    var seen = {}, out = [];
    [].slice.call(document.querySelectorAll("a[data-js-surf]")).forEach(function (a) {
      var uid = a.getAttribute("data-js-surf"), d = +a.getAttribute("data-js-duration");
      if (uid && !seen[uid]) { seen[uid] = 1; out.push({ uid: uid, duration: d, el: a }); }
    });
    return out;
  }

  function csrfNow() {
    var f = document.querySelector("#surfForm input[name=csrf_token]");
    return f ? f.value : null;
  }

  function tokenNow() { // natively minted by the page's own widget
    var i = document.querySelector("#surfForm input[name=cf-turnstile-response]");
    return i && i.value ? i.value : null;
  }

  function verify(uid, name, csrf, token) {
    var body = new URLSearchParams();
    body.append("csrf_token", csrf);
    body.append("uid", uid);
    body.append("cf-turnstile-response", token);
    body.append("c", name);
    return fetch("/ajax/verify", {
      method: "POST",
      headers: { "Content-Type": "application/x-www-form-urlencoded", "X-Requested-With": "XMLHttpRequest" },
      credentials: "same-origin",
      body: body.toString()
    }).then(function (r) { return r.json(); });
  }

  var cursor = 0;
  function step(list, csrf) {
    if (!running) { status("paused — ⏸/▶ on the panel"); setTimeout(function () { step(list, csrf); }, 3000); return; }
    if (cursor >= list.length) {
      status("circuit done — reloading for the next round…");
      setTimeout(function () { location.reload(); }, 15000); return;
    }
    var ad = list[cursor];
    var name = rndName();
    var url = location.origin + "/view/" + ad.uid + "/" + name;
    status("ad " + (cursor + 1) + "/" + list.length + " — opening leg (" + ad.duration + "s)…");
    var win = window.open(url, name);            // synchronous: records (name,start) server-side
    var t0 = Date.now();
    (function poll() {
      var tok = tokenNow();
      if (!tok) {
        status("ad " + (cursor + 1) + " — minting token naturally… (keep tab visible)");
        if (win) { try { win.close(); } catch (e) {} }
        setTimeout(poll, 4000); return;
      }
      var left = ad.duration * 1000 + 2000 - (Date.now() - t0);
      if (left > 0) {
        status("ad " + (cursor + 1) + " — watching… " + Math.ceil(left / 1000) + "s");
        setTimeout(poll, 1000); return;
      }
      verify(ad.uid, name, csrf, tok).then(function (data) {
        if (data.csrf_token) {
          var f = document.querySelector("#surfForm input[name=csrf_token]");
          if (f) f.value = data.csrf_token;
        }
        if (data.status === 200) {
          status("✓ credited: " + (data.message || "") + " — next…");
          cursor++;
          setTimeout(function () { step(list, csrf); }, 3000);
        } else {
          status("✗ " + (data.message || "rejected") + (data.retry ? " (retrying)" : ""));
          if (data.retry) { setTimeout(function () { step(list, csrf); }, 5000); }
          else { cursor++; setTimeout(function () { step(list, csrf); }, 5000); }
        }
      }).catch(function (e) {
        status("verify error: " + e + " — retrying in 10s");
        setTimeout(function () { step(list, csrf); }, 10000);
      });
    })();
  }

  setTimeout(function () {
    var list = cards(), csrf = csrfNow();
    if (!list.length) { status("no ads available right now — reloading in 5 min…"); setTimeout(function () { location.reload(); }, 300000); return; }
    if (!csrf) { status("surf form not found — reload"); setTimeout(function () { location.reload(); }, 10000); return; }
    status(list.length + " ads queued — starting circuit…");
    step(list, csrf);
  }, 2500);
})();
