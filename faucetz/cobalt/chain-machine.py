"""DreamFaucet/adslab shortlink-chain machine — FULLY WORKING (+200 credited Dec-23).

Protocol (all verified):
  1. faucetpayz /shortlinks/partner/adslab/{id}  (one-time signed link) -> adslab SPA
  2. emoji captcha -> synthetic mouse click on matching option
  3. mein-ppc interstitial -> Continue to Site
  4. dreamfaucet gate /safelink/gate/{T}: 3x [GET /visit/N -> 10s -> POST /safelink/api/gate
     {token,index,_csrf}]  (fetch-marking works; visit GET must precede each mark)
  5. Continue -> POST /safelink/api/captcha {token,_csrf,uip} -> mein-ppc widget challenge
     (rotate/quiz/oddone, banners[] images, attempts_left=1!) -> POST mein-ppc
     /api/captcha-solve.php {code,answer:idx} -> token -> POST /safelink/api/captcha-verify
     {token,captcha_token,_csrf} -> {success,next:/s/CODE}
  6. /s/CODE splash -> #btnContinue
  7. claim steps 1..4: page has 10s timer; modal iframe /claim/{T}/ad = impression
     (open as real tab 11s); POST /safelink/api/banner (FormData token,page,_csrf,ad_id,v)
     -> POST /safelink/api/step {token,page,_csrf} -> {next_url, final}
     (a failed step POST resets the 10s cooldown — never hammer; reload on
      "session expired"; "does not need a sponsored ad click" = already marked)
  8. final /s/ page -> Continue to Site -> adslab /shortlink-confirm -> CREDIT.
This module runs steps 4-8 given a live chrome already sitting on the gate page.
"""
import json, time, urllib.request, websocket


class ChainMachine:
    def __init__(self, cdp_port):
        self.base = f"http://127.0.0.1:{cdp_port}"
        self.mid = 0

    def _tabs(self):
        return json.loads(urllib.request.urlopen(f"{self.base}/json/list", timeout=8).read())

    def _main(self):
        for t in self._tabs():
            if t["type"] == "page" and ("dreamfaucet" in t["url"] or "mein-ppc" in t["url"]) \
               and "/ad?" not in t["url"] and "about:blank" not in t["url"]:
                return t
        raise RuntimeError("no chain tab")

    def _ws(self, page):
        return websocket.create_connection(page["webSocketDebuggerUrl"], timeout=12, origin=self.base)

    def js(self, ws, expr):
        self.mid += 1
        ws.send(json.dumps({"id": self.mid, "method": "Runtime.evaluate",
                            "params": {"expression": expr, "returnByValue": True}}))
        while True:
            r = json.loads(ws.recv())
            if r.get("id") == self.mid:
                return r.get("result", {}).get("result", {}).get("value")

    def click(self, ws, pick_expr):
        return self.js(ws, "(function(){const el=" + pick_expr + ";if(!el)return 'NO';"
                       "if(el.disabled||el.getAttribute('aria-disabled')==='true')return 'LOCKED';"
                       "['pointerdown','mousedown','pointerup','mouseup','click'].forEach("
                       "t=>el.dispatchEvent(new MouseEvent(t,{bubbles:true,cancelable:true,view:window})));"
                       "return 'CLICK:'+((el.textContent||'').trim().slice(0,35));})()")

    def close_tab(self, tid):
        try: urllib.request.urlopen(f"{self.base}/json/close/{tid}", timeout=5).read()
        except Exception: pass

    def run(self):
        for it in range(14):
            ws = self._ws(self._main())
            cur = self.js(ws, "location.href")
            print(f"[{it}] {cur[:85]}", flush=True)
            if "/s/" in cur and "mein-ppc" in cur:
                self.click(ws, "document.getElementById('btnContinue')")
                time.sleep(8)
                continue
            if "dreamfaucet" in cur and "/claim/" in cur:
                st = self._claim_step(ws)
                if st is None:
                    print("step failed"); return None
                if st.get("final") or not st.get("next_url"):
                    print("*** CHAIN FINAL ***"); return st
                nxt = st["next_url"]
                if nxt.startswith("/"): nxt = "https://dreamfaucet.eu.cc" + nxt
                self.js(ws, f"location.href={json.dumps(nxt)}"); time.sleep(8)
                continue
            if "safelink/done" in cur:
                print("*** DONE PAGE ***"); return {"final": True}
            self.click(ws, "document.getElementById('btnContinue')")
            time.sleep(8)
        return None

    def _claim_step(self, ws, _tpl=None, _steponly=None):
        cur = self.js(ws, "location.href")
        try:
            self.js(ws, "location.reload()"); time.sleep(9)
        except Exception:
            ws = self._ws(self._main()); time.sleep(6)
        for _ in range(15):
            txt = self.js(ws, "(document.getElementById('timer-text')||{textContent:''}).textContent") or ""
            if "wait" not in txt.lower(): break
            time.sleep(2)
        d = None
        for _ in range(6):
            m = self.js(ws, "(function(){const md=document.getElementById('click-ad-modal');if(!md)return 'NOMODAL';"
                       "const fr=md.querySelector('iframe[data-embed]');return JSON.stringify({adUrl:fr?fr.getAttribute('data-embed'):null,"
                       "adId:md.getAttribute('data-ad-id'),page:md.getAttribute('data-page'),csrf:md.getAttribute('data-csrf'),"
                       "token:md.getAttribute('data-token')});})()")
            if m and m != "NOMODAL":
                d = json.loads(m); break
            time.sleep(3)
        if not d or not d.get("csrf"):
            print("no modal params"); return None
        if d.get("adUrl"):
            adfull = "https://dreamfaucet.eu.cc" + d["adUrl"] if d["adUrl"].startswith("/") else d["adUrl"]
            req = urllib.request.Request(f"{self.base}/json/new?{adfull}", method="PUT")
            t2 = json.loads(urllib.request.urlopen(req, timeout=15).read())
            time.sleep(11)
            self.close_tab(t2["id"])
        T, P, C = json.dumps(d["token"]), json.dumps(d["page"]), json.dumps(d["csrf"])
        AD = json.dumps(d["adId"])
        body_step = "JSON.stringify({token:" + T + ",page:Number(" + P + "),_csrf:" + C + "})"
        self.js(ws, "(function(){window.__S=null;(async()=>{"
                "const fd=new FormData();fd.append('token'," + T + ");fd.append('page'," + P + ");"
                "fd.append('_csrf'," + C + ");fd.append('ad_id'," + AD + ");fd.append('v','0');"
                "const b=await fetch('/safelink/api/banner',{method:'POST',credentials:'same-origin',body:fd,keepalive:true});"
                "const bj=await b.json().catch(function(){return {};});"
                "const s=await fetch('/safelink/api/step',{method:'POST',credentials:'same-origin',"
                "headers:{'Content-Type':'application/json','Accept':'application/json'},"
                "body:" + body_step + "});"
                "const sj=await s.json().catch(function(){return {};});"
                "window.__S=JSON.stringify({banner:bj,step:sj});})();})()")
        res = None
        for _ in range(14):
            time.sleep(2)
            try: res = self.js(ws, "window.__S")
            except Exception:
                ws = self._ws(self._main()); continue
            if res and res != "null": break
        print("  banner+step:", str(res)[:200], flush=True)
        try:
            j = json.loads(res); st = j.get("step") or {}
            if st.get("success"): return st
            bf = j.get("banner") or {}
            if not bf.get("success") and "does not need" in str(bf):
                pass  # already marked — fall through to step-only
            else:
                return None
        except Exception:
            return None
        for _ in range(3):
            time.sleep(13)   # failed step POSTs reset the cooldown: stay quiet
            self.js(ws, "(function(){window.__S2=null;(async()=>{"
                    "const s=await fetch('/safelink/api/step',{method:'POST',credentials:'same-origin',"
                    "headers:{'Content-Type':'application/json','Accept':'application/json'},"
                    "body:" + body_step + "});"
                    "const j=await s.json().catch(function(){return {};});"
                    "window.__S2=JSON.stringify({step:j});})();})()")
            for _ in range(10):
                time.sleep(2)
                try: r2 = self.js(ws, "window.__S2")
                except Exception:
                    ws = self._ws(self._main()); continue
                if r2 and r2 != "null": break
            try:
                st = json.loads(r2).get("step", {})
            except Exception:
                return None
            print("  step retry:", str(r2)[:160], flush=True)
            if st.get("success"): return st
            if not st.get("wait"): return None
        return None
