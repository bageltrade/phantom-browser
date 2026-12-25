"""Residential-IP offerwall PTC machine.
Reads proxy from /tmp/resi-px.txt each cycle (hot-reload on tunnel rotation).
Cycles campaigns (top-reward first), solves alcaptcha inline, paces 75-160s.
Drops dead campaigns, refreshes identity hourly, refreshes feed hourly."""
import json, sys, time, random
sys.path.insert(0, "/home/user/scripts")
sys.argv = ["x", ""]
exec(open("/home/user/scripts/ow-grind2.py").read().split('if __name__ == "__main__":')[0])

BEARER = "UwxcLVwQtdBJl7AjOOjIhaeMZZrIVt2ZkHVAi9PT"
STATE = "/tmp/resi-state.json"

def log(m): print(f"{time.strftime('%H:%M:%S')} {m}", flush=True)

def px():
    a = open("/tmp/resi-px.txt").read().strip()
    return f"http://rgnbzy:cgy45g3eyu@{a}"

def fresh_feed():
    p = px()
    out = curl(["-x", p, "-A", UA,
        f"https://offerwall.me/api.php?api={PUB}&id={USER}&ip=105.112.66.41&token={BEARER}&country=NG"
        f"&identityExpires={EXP}&identitySignature={SIG}"], 30)
    try:
        data = json.loads(out).get("data", [])
        rows = []
        for c in data:
            mx = c.get("max", 0) or 0
            cid = c["_id"] if "_id" in c else c["url"].split("1=")[1].split("&")[0]
            rows.append({"cid": cid, "title": c["title"][:36], "reward": float(c["reward"]),
                         "max": mx, "dur": c["duration"], "score": float(c["reward"]) * max(mx, 1)})
        rows.sort(key=lambda r: -r["score"])
        return rows
    except Exception:
        return []

def load_state():
    try: return json.load(open(STATE))
    except Exception: return {"done": {}, "dead": []}

def save_state(s): json.dump(s, open(STATE, "w"))

def chain_one(cid):
    p = px()
    st = curl(["-x", p, "-X", "POST", "https://offerwall.me/api/public/ptc/start",
        "-H", "Content-Type: application/json", "-A", UA,
        "-H", f"x-offerwall-user-expires: {EXP}", "-H", f"x-offerwall-user-signature: {SIG}",
        "-d", json.dumps({"iframeKey": PUB, "userId": USER, "campaignId": cid, "replaceSessionId": None,
            "deviceFingerprint": "3f2a9c8b7d1e4f6a2b8c5d7e9f0a1b2c",
            "browserFingerprint": "8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d", "timezone": "Africa/Lagos"})], 20)
    if "sessionToken" not in st:
        try: err = json.loads(st); rid = err.get("replaceSessionId")
        except Exception: rid = None
        if rid:
            st = curl(["-x", p, "-X", "POST", "https://offerwall.me/api/public/ptc/start",
                "-H", "Content-Type: application/json", "-A", UA,
                "-H", f"x-offerwall-user-expires: {EXP}", "-H", f"x-offerwall-user-signature: {SIG}",
                "-d", json.dumps({"iframeKey": PUB, "userId": USER, "campaignId": cid, "replaceSessionId": rid,
                    "deviceFingerprint": "3f2a9c8b7d1e4f6a2b8c5d7e9f0a1b2c",
                    "browserFingerprint": "8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c3d", "timezone": "Africa/Lagos"})], 20)
        else:
            return st[:120]
    sess = json.loads(st)
    log(f"  start ok req={sess.get('requiredSeconds')}s")
    alc = None
    for attempt in range(5):
        alc, why = solve_via(p, maxr=10)
        if alc: break
        log(f"  solve fail {attempt+1}: {why}")
    if not alc:
        return "solve-failed:" + str(why)
    time.sleep(max(sess.get("requiredSeconds", 2) + 2, 5))
    comp = curl(["-x", p, "-X", "POST", "https://offerwall.me/api/public/ptc/complete",
        "-H", "Content-Type: application/json", "-A", UA,
        "-H", f"x-offerwall-user-expires: {EXP}", "-H", f"x-offerwall-user-signature: {SIG}",
        "-d", json.dumps({"iframeKey": PUB, "userId": USER, "campaignId": cid,
            "sessionToken": sess["sessionToken"], "alcaptcha-response": alc})], 25)
    return "COMPLETE:" + comp[:180]

if __name__ == "__main__":
    log("RESI-PTC MACHINE START")
    EXP, SIG = [x.strip() for x in open("/tmp/ident.txt").read().split()]
    st = load_state()
    feed = fresh_feed()
    log(f"feed: {len(feed)} campaigns; top: " + ", ".join(f"{r['cid'][:10]}({r['reward']}Tx{r['max']})" for r in feed[:5]))
    last_feed = time.time()
    last_ident = time.time()
    while True:
        # hot-reload identity hourly
        if time.time() - last_ident > 3000:
            try:
                refresh_ident()
                EXP, SIG = [x.strip() for x in open("/tmp/ident.txt").read().split()]
                last_ident = time.time()
                log("identity refreshed")
            except Exception as e:
                log(f"ident refresh failed: {e}")
        # hot-reload feed hourly
        if time.time() - last_feed > 3600:
            feed = fresh_feed()
            last_feed = time.time()
            log(f"feed refreshed: {len(feed)} campaigns")
        if not feed:
            log("no campaigns; sleeping 300"); time.sleep(300); continue
        for row in feed[:]:
            cid = row["cid"]
            if cid in st["dead"]: continue
            done = st["done"].get(cid, 0)
            if row["max"] and done >= row["max"]:
                continue
            log(f"VIEW {row['title']} [{cid[:10]}] {row['reward']}T (done {done}/{row['max']})")
            res = chain_one(cid)
            log(f"  -> {res[:140]}")
            if '"success":true' in res:
                st["done"][cid] = done + 1
                save_state(st)
                json.dump({"last": res}, open("/tmp/resi-last.json", "w"))
                time.sleep(random.uniform(75, 160))
            elif "unavailable" in res:
                st["dead"].append(cid); save_state(st)
                feed = fresh_feed(); last_feed = time.time()
            elif "PTC_ACTIVE" in res:
                log("  session hung; waiting 8 min for TTL")
                time.sleep(480)
            elif "Access blocked" in res:
                log("  verdict block — tunnel IP may have flipped; waiting 5 min")
                time.sleep(300)
            else:
                time.sleep(45)
        time.sleep(60)
