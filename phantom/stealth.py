"""Stealth layer for phantom-browser.

Fingerprint coherence rules:
- UA must match the real Chromium build (built at runtime from browser.version)
- GPU strings must match a plausible real desktop (Linux + Mesa Intel)
- All patch values come from one CFG dict injected as window.__phantom_cfg
"""
import json

# Launch args: remove automation tells, keep page behavior normal
LAUNCH_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-infobars",
    "--disable-notifications",
    "--mute-audio",
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--renderer-process-limit=4",
    "--force-color-profile=srgb",
    "--use-gl=angle",
    "--enable-unsafe-swiftshader",
    "--disable-features=IsolateOrigins",
]
IGNORE_DEFAULT_ARGS = ["--enable-automation", "--headless=old"]

# A real, common Linux desktop GPU string (Chrome on X11, Mesa UHD 620)
DEFAULT_CFG = {
    "languages": ["en-US", "en"],
    "platform": "Linux x86_64",
    "cores": 8,
    "memory": 8,
    "dpr": 1,
    "gpu_vendor": "Mesa",
    "gpu_renderer": "ANGLE (Intel, Mesa Intel(R) UHD Graphics (CML GT2), "
                    "OpenGL 4.6 (Core Profile) Mesa 24.0.9)",
    "brands_ua": "",
    "platform_version": "6.8.0",
    "architecture": "x86",
    "bitness": "64",
    "wow64": False,
    "model": "",
    "mobile": False,
    "seed": 1337,
    "canvas_noise": True,
    "audio_noise": True,
    "screen": {"width": 1366, "height": 768},
}


def build_ua(version: str) -> str:
    """Chrome UA from the real browser version (no HeadlessChrome)."""
    v = version.split(".")[0]
    return (f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            f"(KHTML, like Gecko) Chrome/{v}.0.0.0 Safari/537.36")


def context_kwargs(cfg: dict, version: str, locale: str, timezone_id: str,
                   viewport: dict, proxy: str = "") -> dict:
    kw = {
        "user_agent": build_ua(version),
        "locale": locale,
        "timezone_id": timezone_id,
        "viewport": viewport,
        "device_scale_factor": cfg.get("dpr", 1),
        "color_scheme": "dark" if cfg.get("dark") else "light",
        "is_mobile": False,
        "has_touch": False,
        "extra_http_headers": {
            "Accept-Language": f"{locale},en;q=0.9",
            "Sec-CH-UA": f'"Chromium";v="{version.split(".")[0]}", '
                         f'"Google Chrome";v="{version.split(".")[0]}", '
                         f'"Not-A.Brand";v="99"',
            "Sec-CH-UA-Platform": '"Linux"',
            "Sec-CH-UA-Mobile": "?0",
        },
    }
    if proxy:
        kw["proxy"] = {"server": proxy}
    return kw


# --------------------------------------------------------------------------
# The patch bundle. Runs before every page script (add_init_script).
# Coherence over quantity: every value here must agree with the UA/CH headers.
# --------------------------------------------------------------------------
PATCH_JS = r"""
(() => {
  const CFG = Object.assign({}, window.__phantom_cfg || {});
  const safe = (fn) => { try { return fn(); } catch (e) { return undefined; } };

  // ---- 1. navigator.webdriver --------------------------------------------
  safe(() => Object.defineProperty(Navigator.prototype, "webdriver", {
    get: () => undefined, configurable: true }));

  // ---- 2. window.chrome runtime ------------------------------------------
  safe(() => {
    if (!window.chrome) window.chrome = {};
    const noop = () => {};
    window.chrome.app = {
      isInstalled: false,
      InstallState: { DISABLED: "disabled", INSTALLED: "installed", NOT_INSTALLED: "not_installed" },
      RunningState: { CANNOT_RUN: "cannot_run", READY_TO_RUN: "ready_to_run", RUNNING: "running" },
      getDetails: noop, installState: () => "not_installed", running: () => false,
    };
    window.chrome.csi = () => ({ startE: Date.now(), onloadT: Date.now(), pageT: 666.44, tran: 15 });
    window.chrome.loadTimes = () => ({
      commitLoadTime: Date.now() / 1e3, connectionInfo: "h2", finishDocumentLoadTime: Date.now() / 1e3,
      finishLoadTime: Date.now() / 1e3, firstPaintAfterLoadTime: 0, firstPaintTime: Date.now() / 1e3,
      navigationType: "Other", npnNegotiatedProtocol: "h2", requestTime: Date.now() / 1e3 - 0.01,
      startLoadTime: Date.now() / 1e3, wasAlternateProtocolAvailable: false, wasFetchedViaSpdy: true,
      wasNpnNegotiated: true,
    });
    if (!window.chrome.runtime) {
      window.chrome.runtime = { connect: noop, sendMessage: noop,
        OnInstalledReason: { CHROME_UPDATE: "chrome_update", INSTALL: "install",
          SHARED_MODULE_UPDATE: "shared_module_update", UPDATE: "update" },
        OnRestartRequiredReason: { APP_UPDATE: "app_update", OS_UPDATE: "os_update", PERIODIC: "periodic" },
        PlatformArch: { ARM: "arm", MIPS: "mips", MIPS64: "mips64", X86_32: "x86-32", X86_64: "x86-64" },
        PlatformNaclArch: { ARM: "arm", MIPS: "mips", MIPS64: "mips64", X86_32: "x86-32", X86_64: "x86-64" },
        PlatformOs: { ANDROID: "android", CROS: "cros", LINUX: "linux", MAC: "mac", OPENBSD: "openbsd", WIN: "win" },
        RequestUpdateCheckStatus: { ERROR: "error", NO_UPDATE: "no_update", THROTTLED: "throttled", UPDATE_AVAILABLE: "update_available" } };
    }
  });

  // ---- 3. permissions.query (notifications coherent) ----------------------
  safe(() => {
    // sannysoft-style checks: a fresh profile must not report "prompt"
    // (that's the headless signature); real users have answered the banner
    safe(() => { try { Notification.permission = "denied"; } catch (e) {} });
    const orig = navigator.permissions.query.bind(navigator.permissions);
    navigator.permissions.query = (desc) =>
      desc && desc.name === "notifications"
        ? Promise.resolve({ state: (window.Notification && Notification.permission) || "denied",
                            onchange: null })
        : orig(desc);
  });

  // ---- 4. plugins + mimeTypes (Chrome PDF set) ----------------------------
  safe(() => {
    const makePlugin = (name, desc, fn) => {
      const p = { name, description: desc, filename: fn, length: 1 };
      p[0] = { type: "application/pdf", suffixes: "pdf", description: desc,
               enabledPlugin: p };
      p.item = (i) => p[i]; p.namedItem = (n) => n === "application/pdf" ? p[0] : null;
      Object.defineProperty(p, Symbol.iterator, { value: function* () { yield p[0]; } });
      return p;
    };
    const plugins = [
      makePlugin("PDF Viewer", "Portable Document Format", "internal-pdf-viewer"),
      makePlugin("Chrome PDF Viewer", "Portable Document Format", "internal-pdf-viewer"),
      makePlugin("Chromium PDF Viewer", "Portable Document Format", "internal-pdf-viewer"),
      makePlugin("Microsoft Edge PDF Viewer", "Portable Document Format", "internal-pdf-viewer"),
      makePlugin("WebKit built-in PDF", "Portable Document Format", "internal-pdf-viewer"),
    ];
    const arr = { length: plugins.length, item: (i) => plugins[i] || null,
                  namedItem: (n) => plugins.find((x) => x.name === n) || null };
    plugins.forEach((p, i) => arr[i] = p);
    // make instanceof checks pass (sannysoft: "Plugins is of type PluginArray")
    safe(() => {
      if (window.PluginArray && window.Plugin) {
        Object.setPrototypeOf(arr, PluginArray.prototype);
        plugins.forEach((p) => Object.setPrototypeOf(p, Plugin.prototype));
      }
    });
    Object.defineProperty(arr, Symbol.iterator, { value: function* () { yield* plugins; } });
    Object.defineProperty(Navigator.prototype, "plugins", { get: () => arr, configurable: true });
    const mimes = [{ type: "application/pdf", suffixes: "pdf",
                     description: "Portable Document Format", enabledPlugin: arr[0] }];
    const mArr = { length: mimes.length, item: (i) => mimes[i] || null,
                   namedItem: (n) => mimes.find((x) => x.type === n) || null };
    mimes.forEach((m, i) => mArr[i] = m);
    Object.defineProperty(mArr, Symbol.iterator, { value: function* () { yield* mimes; } });
    Object.defineProperty(Navigator.prototype, "mimeTypes", { get: () => mArr, configurable: true });
  });

  // ---- 5. languages / platform / hardware ---------------------------------
  safe(() => Object.defineProperty(Navigator.prototype, "languages",
    { get: () => CFG.languages || ["en-US", "en"], configurable: true }));
  safe(() => Object.defineProperty(Navigator.prototype, "platform",
    { get: () => CFG.platform || "Linux x86_64", configurable: true }));
  safe(() => Object.defineProperty(Navigator.prototype, "hardwareConcurrency",
    { get: () => CFG.cores || 8, configurable: true }));
  safe(() => Object.defineProperty(Navigator.prototype, "deviceMemory",
    { get: () => CFG.memory || 8, configurable: true }));

  // ---- 6. UA-CH high entropy values ---------------------------------------
  safe(() => {
    if (!navigator.userAgentData) return;
    const orig = navigator.userAgentData.getHighEntropyValues.bind(navigator.userAgentData);
    navigator.userAgentData.getHighEntropyValues = async (hints) => {
      const base = await orig(hints).catch(() => ({}));
      const out = Object.assign({}, base);
      if (hints.includes("architecture")) out.architecture = CFG.architecture;
      if (hints.includes("bitness")) out.bitness = CFG.bitness;
      if (hints.includes("model")) out.model = CFG.model || "";
      if (hints.includes("mobile")) out.mobile = !!CFG.mobile;
      if (hints.includes("platformVersion")) out.platformVersion = CFG.platform_version;
      if (hints.includes("uaFullVersion")) out.uaFullVersion = CFG.brands_ua || base.uaFullVersion;
      if (hints.includes("wow64")) out.wow64 = !!CFG.wow64;
      return out;
    };
  });

  // ---- 7. WebGL vendor/renderer -------------------------------------------
  safe(() => {
    const V = CFG.gpu_vendor || "Mesa";
    const R = CFG.gpu_renderer || "ANGLE (Intel, Mesa Intel(R) UHD Graphics)";
    const patch = (proto) => {
      const orig = proto.getParameter;
      proto.getParameter = function (p) {
        if (p === 37445) return V;          // UNMASKED_VENDOR_WEBGL
        if (p === 37446) return R;          // UNMASKED_RENDERER_WEBGL
        return orig.call(this, p);
      };
    };
    patch(WebGLRenderingContext.prototype);
    if (window.WebGL2RenderingContext) patch(WebGL2RenderingContext.prototype);
  });

  // ---- 8. canvas noise (deterministic per-pixel: stable within session) ----
  safe(() => {
    if (!CFG.canvas_noise) return;
    const SEED = (CFG.seed || 1) >>> 0;
    const noisy = (x, y) => {
      let t = (x * 374761393 + y * 668265263 + SEED * 974634) | 0;
      t = Math.imul(t ^ (t >>> 13), 1274126177) | 0;
      return ((t ^ (t >>> 16)) & 3) - 1;  // -1..2
    };
    const origGID = CanvasRenderingContext2D.prototype.getImageData;
    CanvasRenderingContext2D.prototype.getImageData = function (sx, sy, sw, sh, cs) {
      const d = origGID.call(this, sx, sy, sw, sh, cs);
      try {
        for (let y = 0; y < d.height; y++)
          for (let x = (y * 7) % 7; x < d.width; x += 7) {
            const i = (y * d.width + x) * 4, n = noisy(x + sx, y + sy);
            d.data[i] = Math.max(0, Math.min(255, d.data[i] + n));
            d.data[i + 1] = Math.max(0, Math.min(255, d.data[i + 1] + n));
          }
      } catch (e) {}
      return d;
    };
    const origTDU = HTMLCanvasElement.prototype.toDataURL;
    HTMLCanvasElement.prototype.toDataURL = function (...a) {
      try {
        const ctx = this.getContext("2d");
        if (ctx && this.width && this.height) {
          const d = ctx.getImageData(0, 0, this.width, this.height);
          ctx.putImageData(d, 0, 0);
        }
      } catch (e) {}
      return origTDU.apply(this, a);
    };
  });

  // ---- 9. AudioContext fingerprint noise ----------------------------------
  safe(() => {
    if (!CFG.audio_noise) return;
    const orig = AudioBuffer.prototype.getChannelData;
    AudioBuffer.prototype.getChannelData = function (ch) {
      const d = orig.call(this, ch);
      try {
        if (!d.__noisy) {
          const copy = new Float32Array(d);
          for (let i = 0; i < copy.length; i += 97)
            copy[i] = copy[i] + noisyish(i, ch);
          copy.__noisy = true;
          return copy;
        }
      } catch (e) {}
      return d;
    };
    const SEED = (CFG.seed || 1) >>> 0;
    function noisyish(i, ch) {
      let t = (i * 69069 + ch * 8191 + SEED) | 0;
      t = Math.imul(t ^ (t >>> 15), 2246822519) | 0;
      return ((t ^ (t >>> 13)) & 7) * 1e-7;
    }
  });

  // ---- 10. window/screen coherence ----------------------------------------
  safe(() => {
    const S = CFG.screen || {};
    if (S.width) {
      Object.defineProperty(window, "outerWidth", { get: () => S.width, configurable: true });
      Object.defineProperty(screen, "width", { get: () => S.width, configurable: true });
      Object.defineProperty(screen, "availWidth", { get: () => S.width, configurable: true });
    }
    if (S.height) {
      Object.defineProperty(window, "outerHeight", { get: () => S.height, configurable: true });
      Object.defineProperty(screen, "height", { get: () => S.height, configurable: true });
      Object.defineProperty(screen, "availHeight",
        { get: () => S.height - 48, configurable: true });
    }
    safe(() => Object.defineProperty(screen, "colorDepth", { get: () => 24, configurable: true }));
  });

  // ---- 11. document.hasFocus always true ----------------------------------
  safe(() => { Document.prototype.hasFocus = function () { return true; }; });

  // ---- 12. cdc_ variable sweep (chromedriver leftovers) -------------------
  safe(() => {
    for (const k of Object.keys(window))
      if (/^cdc_|\$cdc_|^__\$/.test(k)) { try { delete window[k]; } catch (e) {} }
  });
})();
"""


def init_scripts(cfg: dict) -> list:
    """Returns the list of add_init_script payloads for a context."""
    merged = dict(DEFAULT_CFG)
    merged.update({k: v for k, v in (cfg or {}).items()
                   if k in DEFAULT_CFG or k in ("dark",)})
    return [
        "window.__phantom_cfg = " + json.dumps(merged) + ";",
        PATCH_JS,
    ]
