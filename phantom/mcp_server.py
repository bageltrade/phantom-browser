"""MCP (Model Context Protocol) server for phantom-browser.

JSON-RPC 2.0, two transports:
  stdio:  python3 -m phantom.mcp_server            (newline-delimited JSON)
  http:   POST http://host:8123/mcp                (single-shot JSON-RPC)

Tools (30): container lifecycle, navigation, acting, screenshots (4 modes),
extraction, cookies, fingerprint, proxy exit-IP test, captcha status/solve/
submit, health. Runs against the same engine as the HTTP API — one shared
container space.
"""
import json
import sys
import threading

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "phantom-browser", "version": "0.3.5"}

TOOLS = [
    {"name": "phantom_container_new", "description":
        "Create an isolated browser container: own fingerprint identity, own "
        "proxy/IP, own persistent profile. Engine: patchright (Cloudflare-hard, "
        "default) or playwright (JS fingerprint patches). country ISO-code "
        "aligns locale+timezone; with a proxy the identity re-aligns to the "
        "proxy's exit country automatically.",
     "inputSchema": {"type": "object", "properties": {
        "id": {"type": "string"},
        "engine": {"type": "string", "enum": ["patchright", "playwright"]},
        "proxy": {"type": "string",
                  "description": "http://user:pass@host:port or socks5://host:port"},
        "country": {"type": "string", "description": "ISO code: US GB DE FR ES BR JP NG IN CA NL SG"},
        "persistent": {"type": "boolean", "default": True},
        "viewport": {"type": "object", "properties": {
            "width": {"type": "integer"}, "height": {"type": "integer"}}}},
        "required": []}},
    {"name": "phantom_navigate", "description":
        "Navigate a container to a URL. Solves Cloudflare challenges "
        "(passive + CDP-pierced human click) and runs the layered captcha "
        "cascade. Returns title, text, screenshot(b64), cf + captcha verdicts.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "url": {"type": "string"},
        "timeout_ms": {"type": "integer", "default": 60000},
        "solve": {"type": "boolean", "default": True},
        "screenshot": {"type": "boolean", "default": True}},
        "required": ["url"]}},
    {"name": "phantom_act", "description":
        "Run a sequence of page actions: goto, click (selector/text/x+y), "
        "type (humanized keystrokes), press, scroll, move, wait, extract_text, "
        "extract (selector+attr), screenshot, url, evaluate(js).",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"},
        "actions": {"type": "array", "items": {"type": "object"}}},
        "required": ["actions"]}},
    {"name": "phantom_screenshot", "description":
        "Screenshot a container's page: mode=viewport (default), full "
        "(full page), element (selector), region (x,y,width,height). "
        "Returns PNG as base64.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "mode": {"type": "string",
        "enum": ["viewport", "full", "element", "region"]},
        "selector": {"type": "string"},
        "rect": {"type": "object", "properties": {
            "x": {"type": "number"}, "y": {"type": "number"},
            "width": {"type": "number"}, "height": {"type": "number"}}}},
        "required": []}},
    {"name": "phantom_extract", "description":
        "Extract readable page text (scripts/styles stripped).",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}}, "required": []}},
    {"name": "phantom_content", "description":
        "Raw page content: mode=text (default) or html.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"},
        "mode": {"type": "string", "enum": ["text", "html"]}}, "required": []}},
    {"name": "phantom_cookies", "description":
        "All cookies for the container (includes cf_clearance etc).",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}}, "required": []}},
    {"name": "phantom_fingerprint", "description":
        "Live self-report of the container's fingerprint: webdriver, UA, "
        "plugins, GPU strings, canvas stability, timezone, hardware.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}}, "required": []}},
    {"name": "phantom_proxy_test", "description":
        "Verify the container's exit IP: fetches geo/ISP through the browser "
        "(proxy included) and reports country/timezone/ISP/proxy flags.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}}, "required": []}},
    {"name": "phantom_captcha_status", "description":
        "Detect captchas on the current page: turnstile, recaptcha-v2/v3, "
        "hcaptcha, geetest, awswaf, image — with sitekey + widget geometry.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}}, "required": []}},
    {"name": "phantom_captcha_current", "description":
     "Screenshot just the captcha widget region (agent-in-the-loop): look at it, then answer via phantom_captcha_submit.",
     "input_schema": {"type": "object", "properties": {
         "container": {"type": "string"}}}},
    {"name": "phantom_captcha_solve", "description":
        "Run the full-auto captcha cascade now: N rounds of passive → click → "
        "math/slider → solver-API (incl. image OCR) → agent handoff; auto-submits "
        "the form after a token lands. Image captchas without a solver return a "
        "widget screenshot b64 for phantom_captcha_submit.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"},
        "rounds": {"type": "integer",
                   "description": "cascade rounds (default config auto_captcha.rounds=2)"},
        "auto_submit": {"type": "boolean", "default": True}}, "required": []}},
    {"name": "phantom_captcha_submit", "description":
        "Submit an agent-read captcha answer: text (typed into the captcha "
        "input + form submit) or token (injected into the widget response "
        "fields + callbacks fired).",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"},
        "text": {"type": "string"}, "token": {"type": "string"},
        "input_selector": {"type": "string"}}, "required": []}},
    {"name": "phantom_container_list", "description":
        "List containers with engine, proxy, identity summary, geo, "
        "challenge/captcha state, idle time.",
     "inputSchema": {"type": "object", "properties": {}, "required": []}},
    {"name": "phantom_container_close", "description":
        "Close a container (profile persists on disk if it was persistent).",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}}, "required": ["container"]}},

    {"name": "phantom_health", "description":
     "Service health: version, engine, chrome build, solver status, container ids, transports.",
     "inputSchema": {"type": "object", "properties": {}, "required": []}},
    {"name": "phantom_container_info", "description":
     "One container's full detail: engine, proxy, identity summary, geo, cf/captcha state.",
     "inputSchema": {"type": "object", "properties": {"container": {"type": "string"}}, "required": []}},
    {"name": "phantom_page_info", "description":
     "Current URL + title of the container's page (cheap state check).",
     "inputSchema": {"type": "object", "properties": {"container": {"type": "string"}}, "required": []}},
    {"name": "phantom_click", "description":
     "Humanized click: by selector, by visible text, or at x/y coordinates. double=true for double-click, button=right for context menu.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "selector": {"type": "string"},
        "text": {"type": "string"}, "x": {"type": "number"}, "y": {"type": "number"},
        "double": {"type": "boolean"}, "button": {"type": "string", "enum": ["left", "right", "middle"]}},
      "required": []}},
    {"name": "phantom_type", "description":
     "Humanized per-character typing into a selector (or the focused element), optional Enter.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "selector": {"type": "string"},
        "text": {"type": "string"}, "press_enter": {"type": "boolean"}},
      "required": ["text"]}},
    {"name": "phantom_press", "description": "Press a keyboard key (Enter, Tab, Escape, ArrowDown, ...).",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "key": {"type": "string"}}, "required": ["key"]}},
    {"name": "phantom_scroll", "description": "Mouse-wheel scroll, positive dy scrolls down.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "dy": {"type": "integer", "default": 600}}, "required": []}},
    {"name": "phantom_hover", "description": "Humanized mouse move + hover on a selector.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "selector": {"type": "string"}}, "required": ["selector"]}},
    {"name": "phantom_select", "description": "Select an <option> in a dropdown by value/label.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "selector": {"type": "string"},
        "value": {"type": "string"}}, "required": ["selector", "value"]}},
    {"name": "phantom_evaluate", "description": "Run arbitrary JavaScript in the page, returns the value.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "js": {"type": "string"}, "arg": {}}, "required": ["js"]}},
    {"name": "phantom_wait", "description": "Wait ms (max 15000) — for lazy content/animations.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "ms": {"type": "integer"}}, "required": []}},
    {"name": "phantom_reload", "description": "Reload the current page.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "timeout_ms": {"type": "integer"}}, "required": []}},
    {"name": "phantom_back", "description": "Browser history: back one page.",
     "inputSchema": {"type": "object", "properties": {"container": {"type": "string"}}, "required": []}},
    {"name": "phantom_forward", "description": "Browser history: forward one page.",
     "inputSchema": {"type": "object", "properties": {"container": {"type": "string"}}, "required": []}},
    {"name": "phantom_pdf", "description":
     "Render the page to a PDF file (chromium print-to-pdf, A4), saved under shots/, returns the path.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}, "format": {"type": "string", "default": "A4"},
        "background": {"type": "boolean", "default": True}}, "required": []}},
]


def _one(engine, cid, action):
    """Single convenience action -> flat {ok, data?, error?} response."""
    r = engine.act(cid, [action])
    res = (r.get("results") or [{}])[0]
    out = {"container": cid, "ok": res.get("ok", False)}
    if "data" in res:
        out["data"] = res["data"]
    if not res.get("ok"):
        out["error"] = res.get("error", "action failed")
    return out


def _pick_container(engine, args):
    cid = args.get("container")
    if not cid:
        ids = engine.container_ids()
        if not ids:
            engine.create_container()
            ids = engine.container_ids()
        cid = ids[0]
    return cid


def call_tool(engine, name, args):
    if name == "phantom_container_new":
        return engine.create_container(
            cid=args.get("id"), engine=args.get("engine"),
            proxy_str=args.get("proxy", ""), country=args.get("country", ""),
            persistent=args.get("persistent", True),
            viewport=args.get("viewport"))
    if name == "phantom_navigate":
        cid = _pick_container(engine, args)
        return engine.goto(cid, args["url"],
                           int(args.get("timeout_ms", 60000)),
                           bool(args.get("solve", True)),
                           bool(args.get("screenshot", True)))
    if name == "phantom_act":
        cid = _pick_container(engine, args)
        return engine.act(cid, args.get("actions", []))
    if name == "phantom_screenshot":
        cid = _pick_container(engine, args)
        b64 = engine.screenshot(cid, mode=args.get("mode", "viewport"),
                                selector=args.get("selector"),
                                rect=args.get("rect"))
        return {"container": cid, "mode": args.get("mode", "viewport"),
                "screenshot_b64": b64}
    if name == "phantom_extract":
        cid = _pick_container(engine, args)
        return {"container": cid, "text": engine.content(cid, "text")}
    if name == "phantom_content":
        cid = _pick_container(engine, args)
        return {"container": cid,
                "content": engine.content(cid, args.get("mode", "text"))}
    if name == "phantom_cookies":
        cid = _pick_container(engine, args)
        return {"container": cid, "cookies": engine.cookies(cid)}
    if name == "phantom_fingerprint":
        cid = _pick_container(engine, args)
        return engine.fingerprint(cid)
    if name == "phantom_proxy_test":
        cid = _pick_container(engine, args)
        return engine.proxy_test(cid)
    if name == "phantom_captcha_status":
        cid = _pick_container(engine, args)
        return engine.captcha_status(cid)
    if name == "phantom_captcha_current":
        return engine.captcha_current(args.get("container"))
    if name == "phantom_captcha_solve":
        cid = _pick_container(engine, args)
        return engine.solve_captcha_now(
            cid, rounds=args.get("rounds"), auto_submit=args.get("auto_submit", True))
    if name == "phantom_captcha_submit":
        cid = _pick_container(engine, args)
        return engine.captcha_submit(cid, text=args.get("text"),
                                     token=args.get("token"),
                                     input_selector=args.get("input_selector"))
    if name == "phantom_container_list":
        return {"containers": [engine.container_info(cid)
                               for cid in engine.container_ids()]}
    if name == "phantom_container_close":
        return {"ok": engine.close_container(args.get("container", ""))}
    if name == "phantom_health":
        return {"ok": True, "version": SERVER_INFO["version"],
                "engine": engine.engine_name, "chrome": engine.version,
                "containers": engine.container_ids(),
                "solver": (engine.solver.provider or "none") +
                          ("+ready" if engine.solver.ready else ""),
                "mcp": {"http": "POST /mcp", "stdio": "python3 -m phantom.mcp_server",
                        "tools": len(TOOLS)}}
    if name == "phantom_container_info":
        return engine.container_info(_pick_container(engine, args))
    if name == "phantom_page_info":
        cid = _pick_container(engine, args)
        r = engine.act(cid, [{"type": "url"},
                             {"type": "evaluate", "js": "() => document.title"}])
        res = r.get("results") or []
        return {"container": cid,
                "url": res[0].get("data") if len(res) > 0 else None,
                "title": res[1].get("data") if len(res) > 1 else None}
    if name == "phantom_click":
        cid = _pick_container(engine, args)
        a = {k: v for k, v in args.items() if k in
             ("selector", "text", "x", "y", "double", "button")}
        a["type"] = "click"
        return _one(engine, cid, a)
    if name == "phantom_type":
        cid = _pick_container(engine, args)
        a = {"type": "type", "text": str(args["text"])}
        if args.get("selector"):
            a["selector"] = args["selector"]
        if args.get("press_enter"):
            a["press_enter"] = True
        return _one(engine, cid, a)
    if name == "phantom_press":
        cid = _pick_container(engine, args)
        return _one(engine, cid, {"type": "press", "key": args["key"]})
    if name == "phantom_scroll":
        cid = _pick_container(engine, args)
        return _one(engine, cid, {"type": "scroll", "dy": int(args.get("dy", 600))})
    if name == "phantom_hover":
        cid = _pick_container(engine, args)
        return _one(engine, cid, {"type": "hover", "selector": args["selector"]})
    if name == "phantom_select":
        cid = _pick_container(engine, args)
        return _one(engine, cid, {"type": "select", "selector": args["selector"],
                                  "value": args["value"]})
    if name == "phantom_evaluate":
        cid = _pick_container(engine, args)
        a = {"type": "evaluate", "js": args["js"]}
        if args.get("arg") is not None:
            a["arg"] = args["arg"]
        return _one(engine, cid, a)
    if name == "phantom_wait":
        cid = _pick_container(engine, args)
        return _one(engine, cid, {"type": "wait", "ms": int(args.get("ms", 1000))})
    if name == "phantom_reload":
        cid = _pick_container(engine, args)
        a = {"type": "reload"}
        if args.get("timeout_ms"):
            a["timeout_ms"] = int(args["timeout_ms"])
        return _one(engine, cid, a)
    if name == "phantom_back":
        cid = _pick_container(engine, args)
        return _one(engine, cid, {"type": "back"})
    if name == "phantom_forward":
        cid = _pick_container(engine, args)
        return _one(engine, cid, {"type": "forward"})
    if name == "phantom_pdf":
        cid = _pick_container(engine, args)
        a = {"type": "pdf", "background": bool(args.get("background", True))}
        if args.get("format"):
            a["format"] = args["format"]
        return _one(engine, cid, a)
    raise KeyError(f"unknown tool {name}")


def _shrink(data):
    """Keep MCP payloads agent-sized: save big screenshots to disk and
    replace them with a path reference instead of slicing JSON mid-string."""
    if not isinstance(data, dict):
        return data
    data = dict(data)
    b64 = data.get("screenshot_b64") or data.get("widget_screenshot_b64")
    if b64 and len(b64) > 60000:
        import base64 as _b64
        import os
        import time as _t
        from .engine import SHOTS
        path = os.path.join(SHOTS, f"mcp-{int(_t.time()*1000)}.png")
        try:
            open(path, "wb").write(_b64.b64decode(b64))
        except Exception:
            path = None
        for k in ("screenshot_b64", "widget_screenshot_b64"):
            if k in data:
                data[k] = f"<saved:{path}>" if path else "<too-large-dropped>"
    if isinstance(data.get("text"), str) and len(data["text"]) > 30000:
        data["text"] = data["text"][:30000] + "…[truncated — use phantom_extract]"
    if isinstance(data.get("content"), str) and len(data["content"]) > 30000:
        data["content"] = data["content"][:30000] + "…[truncated]"
    return data


def handle_request(engine, req):
    """JSON-RPC 2.0 single request -> response dict (or None for notifications)."""
    method = req.get("method", "")
    rid = req.get("id")
    is_notification = rid is None
    try:
        if method == "initialize":
            result = {"protocolVersion": PROTOCOL_VERSION,
                      "capabilities": {"tools": {}},
                      "serverInfo": SERVER_INFO}
        elif method == "notifications/initialized" or method.startswith("notifications/"):
            return None
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": TOOLS}
        elif method == "tools/call":
            name = (req.get("params") or {}).get("name", "")
            args = (req.get("params") or {}).get("args") or \
                (req.get("params") or {}).get("arguments") or {}
            try:
                data = _shrink(call_tool(engine, name, args))
                result = {"content": [{"type": "text",
                                       "text": json.dumps(data)}],
                          "isError": False}
            except Exception as e:
                result = {"content": [{"type": "text",
                                       "text": f"{type(e).__name__}: {str(e)[:300]}"}],
                          "isError": True}
        elif method == "resources/list":
            result = {"resources": []}
        elif method == "prompts/list":
            result = {"prompts": []}
        else:
            if is_notification:
                return None
            return {"jsonrpc": "2.0", "id": rid,
                    "error": {"code": -32601, "message": f"unknown method {method}"}}
        return None if is_notification else {"jsonrpc": "2.0", "id": rid,
                                             "result": result}
    except Exception as e:
        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": rid,
                "error": {"code": -32603, "message": f"{type(e).__name__}: {str(e)[:200]}"}}


def serve_stdio(engine=None):
    """Newline-delimited JSON-RPC over stdin/stdout."""
    if engine is None:
        from .engine import Engine
        cfg = {}
        try:
            import os
            cfg = json.load(open(os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "config.json")))
        except Exception:
            pass
        engine = Engine(cfg)
    print(f"[phantom-mcp] ready ({engine.engine_name} chrome {engine.version}, "
          f"15 tools)", file=sys.stderr, flush=True)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except Exception:
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": {
                "code": -32700, "message": "parse error"}}), flush=True)
            continue
        resp = handle_request(engine, req)
        if resp is not None:
            print(json.dumps(resp), flush=True)


if __name__ == "__main__":
    serve_stdio()
