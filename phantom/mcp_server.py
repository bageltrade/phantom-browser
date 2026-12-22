"""MCP (Model Context Protocol) server for phantom-browser.

JSON-RPC 2.0, two transports:
  stdio:  python3 -m phantom.mcp_server            (newline-delimited JSON)
  http:   POST http://host:8123/mcp                (single-shot JSON-RPC)

Tools (14): container lifecycle, navigation, acting, screenshots (4 modes),
extraction, cookies, fingerprint, proxy exit-IP test, captcha status/solve/
submit, health. Runs against the same engine as the HTTP API — one shared
container space.
"""
import json
import sys
import threading

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "phantom-browser", "version": "0.3.0"}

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
        "Run the captcha cascade now: passive wait → CDP-pierced human click "
        "→ commercial solver (2captcha/capsolver, if configured) → for image "
        "captchas returns widget screenshot b64 for the agent to answer with "
        "phantom_captcha_submit.",
     "inputSchema": {"type": "object", "properties": {
        "container": {"type": "string"}}, "required": []}},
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
]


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
        return engine.solve_captcha_now(cid)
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
