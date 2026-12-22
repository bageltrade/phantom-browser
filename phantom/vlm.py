"""Vision-language captcha solver — NVIDIA NIM (OpenAI-compatible API).

Model: nvidia/nemotron-3.5-super-vl-120b-a12b (reasoning + vision).
A reasoning model: the chain-of-thought arrives in `reasoning_content` and the
answer in `content`; max_tokens must cover both or content comes back null.

The solver is one layer of the engine's captcha cascade — when the VLM API is
unreachable/unavailable the cascade simply continues with the local strategies
(click / math / slider / solver-API / agent-in-the-loop).
"""
import base64
import json
import re
import time
import urllib.error
import urllib.request

DEFAULT_BASE = "https://integrate.api.nvidia.com/v1"
DEFAULT_MODEL = "nvidia/nemotron-3.5-super-vl-120b-a12b"


class VLMSolver:
    def __init__(self, cfg):
        cfg = cfg or {}
        self.model = cfg.get("model", DEFAULT_MODEL)
        self.api_key = cfg.get("api_key", "")
        self.base_url = (cfg.get("base_url") or DEFAULT_BASE).rstrip("/")
        self.timeout = int(cfg.get("timeout_s", 90))
        self.max_tokens = int(cfg.get("max_tokens", 1024))
        self.last_error = None

    @property
    def ready(self):
        return bool(self.api_key)

    # ------------------------------------------------------------ plumbing --
    def _post(self, content):
        body = json.dumps({
            "model": self.model,
            "messages": [{"role": "user", "content": content}],
            "temperature": 0.0, "max_tokens": self.max_tokens,
            "stream": False}).encode()
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self.api_key})
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            return json.loads(r.read().decode())

    def chat(self, prompt, png_b64=None):
        """Ask the model; returns final content (reasoning stripped).
        One retry on transient screening/rate errors, object→string image_url
        fallback. Raises RuntimeError with a short reason when unusable."""
        variants = []
        if png_b64:
            data_uri = "data:image/png;base64," + png_b64
            variants.append([{"type": "text", "text": prompt},
                             {"type": "image_url", "image_url": {"url": data_uri}}])
            variants.append([{"type": "text", "text": prompt},
                             {"type": "image_url", "image_url": data_uri}])
        else:
            variants.append([{"type": "text", "text": prompt}])
        last = None
        for attempt in range(2):
            for content in variants:
                try:
                    r = self._post(content)
                    msg = (r.get("choices") or [{}])[0].get("message", {})
                    out = msg.get("content")
                    if not out and msg.get("reasoning_content"):
                        # reasoning burned the budget: take its tail as best-effort
                        out = msg["reasoning_content"]
                    self.last_error = None
                    return out or ""
                except urllib.error.HTTPError as e:
                    detail = e.read().decode(errors="replace")[:160]
                    last = f"HTTP {e.code}: {detail}"
                    if e.code in (503, 429):
                        time.sleep(4 if e.code == 503 else 8)
                        continue
                    if e.code == 422 and len(variants) > 1:
                        continue          # try next payload shape
                    raise RuntimeError(last)
                except Exception as e:
                    last = f"{type(e).__name__}: {str(e)[:120]}"
                    time.sleep(3)
        self.last_error = last
        raise RuntimeError(last)

    @staticmethod
    def _json_of(text):
        text = re.sub(r"```(?:json)?", "", text or "").strip()
        m = re.search(r"[\[{].*[\]}]", text, re.S)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except Exception:
            return None

    # ------------------------------------------------------------- tasks ----
    def read_text(self, png_b64):
        """Captcha image → the characters shown (alnum only)."""
        raw = self.chat("This image is a captcha challenge. Type ONLY the "
                        "characters/number shown in the image, nothing else. "
                        "If it shows an arithmetic question, reply with just "
                        "the numeric answer.", png_b64)
        ans = re.sub(r"[^A-Za-z0-9-]", "", (raw or "").strip())
        return ans or None

    def grid_cells(self, png_b64, instruction):
        """Image-grid captcha → {"rows", "cols", "cells": [[r, c], ...]}."""
        prompt = (f"You are solving an image-grid captcha. Instruction: {instruction}\n"
                  "Look at the grid of tiles. Return STRICT JSON only, no prose:\n"
                  '{"rows": <int>, "cols": <int>, "cells": [[row, col], ...]}\n'
                  "row/col are 0-based from the top-left tile, listing every tile "
                  "that matches the instruction.")
        return self._json_of(self.chat(prompt, png_b64))

    def slider_gap(self, png_b64):
        """Puzzle-slider track image → gap position as 0..1 fraction of width."""
        prompt = ("This image is a slider-captcha track: a puzzle piece on the "
                  "left must be dragged right until it fits into the gap/notch "
                  "cut into the track. Return STRICT JSON only, no prose:\n"
                  '{"gap_fraction": <float>}\n'
                  "gap_fraction = horizontal position of the GAP center divided "
                  "by the full track width (0.0 = far left, 1.0 = far right).")
        j = self._json_of(self.chat(prompt, png_b64))
        if j:
            try:
                f = float(j.get("gap_fraction"))
                if 0.0 < f < 1.0:
                    return f
            except Exception:
                pass
        return None

    def probe(self):
        """Cheap liveness check (text-only)."""
        try:
            return "PONG" in (self.chat("Reply with exactly: PONG") or "").upper()
        except Exception:
            return False

    def vision_probe(self):
        """True when IMAGE inputs pass the provider (screening included)."""
        import io
        try:
            from PIL import Image
            img = Image.new("RGB", (24, 24), (30, 90, 200))
            buf = io.BytesIO()
            img.save(buf, "PNG")
            b64 = base64.b64encode(buf.getvalue()).decode()
        except Exception:
            b64 = ("iVBORw0KGgoAAAANSUhEUgAAAAgAAAAICAYAAADED76LAAAAGklEQVR4nGNg"
                   "YGD4z8DAwMDAwMDAwMDAAAAGAAQAH+cM2gAAAABJRU5ErkJggg==")
        try:
            out = (self.chat("What color is this image? Answer with one word.",
                             png_b64=b64) or "").lower()
            return any(w in out for w in ("blue", "navy", "azure", "cobalt",
                                          "dark blue", "blu"))
        except Exception:
            return False
