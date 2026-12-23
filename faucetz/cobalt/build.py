"""Rebuild the template bundle injected into faucetpayz-claimer.user.js.

Run after adding templates:  python3 faucetz/cobalt/build.py
"""
import os, sys, json, base64, re
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from faucetz.antibot import WORD_TPL, NUM_TPL, NUMW_TPL, _tpl_files, norm_img  # noqa: E402
from PIL import Image  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def pack48(im):
    n = norm_img(im)
    if n is None:
        return None
    px = list(n.getdata())
    bits = bytearray(288)
    for i, p in enumerate(px):
        if p != 255:
            bits[i >> 3] |= 0x80 >> (i & 7)
    return base64.b64encode(bytes(bits)).decode()


def group(spec):
    out = {}
    for v, files in _tpl_files(spec).items():
        arrs = []
        for f in files:
            p = os.path.join(ROOT, "faucetz", "data", "templates", f)
            if not os.path.exists(p):
                p = os.path.join(ROOT, "faucetz", "templates", f)
            if os.path.exists(p):
                b = pack48(Image.open(p))
                if b:
                    arrs.append(b)
        if arrs:
            out[str(v)] = arrs
    return out


bundle = {"words": group(WORD_TPL), "nums": group(NUM_TPL), "numw": group(NUMW_TPL)}
n_tpl = sum(len(v) for g in bundle.values() for v in g.values())
js = os.path.join(ROOT, "faucetz", "cobalt", "faucetpayz-claimer.user.js")
src = open(js).read()
src = re.sub(r"var TPL = \{[\s\S]*?\};", "var TPL = " + json.dumps(bundle, separators=(",", ":")) + ";", src, count=1)
open(js, "w").write(src)
print(f"bundle: {n_tpl} templates | userscript {os.path.getsize(js)} bytes")
