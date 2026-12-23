"""Antibot puzzle solver — template matching, self-learning.

Puzzle (reverse-engineered): phrase PNG shows values in required click order;
4 word PNGs each encode one value (digit-glyphs or number-words, multiple art
styles per value, random noise speckles per render). Answer = the codes of the
word images joined by spaces, ordered by the phrase.

Learned templates live in the repo (faucetz/templates) plus a data-dir overlay
(faucetz/data/templates) where unknown glyphs land for labeling.
"""
import os
from PIL import Image, ImageFilter

from .config import TPL_REPO, TPL_LEARN

WORD_TPL = {2: ["word-2-script.png"], 9: ["word-9-script.png"], 1: ["word-one.png", "word-1-p.png"], 5: ["word-five.png", "word-five-2.png", "word-5-q.png", "word-5-script.png"],
            8: ["word-eight.png", "word-8-script.png"], 10: ["word-ten.png", "word-10-p.png"],
            6: ["word-six.png", "word-6-p.png"], 3: ["word-three.png"],
            4: ["word-four.png"], 7: ["word-7-p.png"]}
NUM_TPL = {2: ["num-2-p.png"], 9: ["num-9-p.png"], 8: ["num-8.png", "num-8-p.png"], 1: ["num-1.png"], 5: ["num-5.png", "num-5-s3.png", "num-5-p.png"],
           10: ["num-10.png"], 202: ["num-202.png", "num-202-s5.png"],
           101: ["num-101.png", "num-101-s5.png"],
           500: ["num-500.png", "num-500-s5.png"], 50: ["num-50.png"],
           3: ["num-3-s3.png"], 6: ["num-6-s3.png"], 4: ["num-4-s3.png"],
           505: ["num-505-s5.png", "num-505-s2.png"]}
NUMW_TPL = {101: ["num-101-w.png", "num-101-w2.png"],
            500: ["num-500-w.png", "num-500-w2.png", "num-500-q.png"],
            202: ["num-202-w.png", "num-202-w2.png"],
            50: ["num-50-w.png", "num-50-q.png"], 505: ["num-505-w2.png", "num-505-q.png"]}
WORD2NUM = {"zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
            "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}


def _polarity_fix(bw):
    px = list(bw.getdata())
    ink = sum(1 for p in px if p == 0)
    if ink > len(px) // 2:
        bw = bw.point(lambda p: 0 if p > 127 else 255)
    return bw


def _largest_cc_mask(bw):
    """keep only the largest connected ink component (kills noise speckles)"""
    w, h = bw.size
    px = bw.load()
    seen = [[False] * w for _ in range(h)]
    best = None
    for y in range(h):
        for x in range(w):
            if px[x, y] == 255 and not seen[y][x]:
                stack = [(x, y)]
                comp = []
                seen[y][x] = True
                while stack:
                    cx, cy = stack.pop()
                    comp.append((cx, cy))
                    for dx in (-1, 0, 1):
                        for dy in (-1, 0, 1):
                            nx, ny = cx + dx, cy + dy
                            if 0 <= nx < w and 0 <= ny < h and not seen[ny][nx] and px[nx, ny] == 255:
                                seen[ny][nx] = True
                                stack.append((nx, ny))
                if best is None or len(comp) > len(best):
                    best = comp
    out = Image.new("L", bw.size, 0)
    if best:
        op = out.load()
        for cx, cy in best:
            op[cx, cy] = 255
    return out


def norm_img(im, size=(48, 48)):
    """normalize: denoise -> ink bbox -> pad square -> 48x48, ink=0"""
    L = im.convert("L")
    bw = L.point(lambda p: 255 if p < 140 else 0)
    px = list(bw.getdata())
    if sum(1 for p in px if p) > len(px) // 2:
        bw = bw.point(lambda p: 255 - p)
    bw = _largest_cc_mask(bw)
    bbox = bw.getbbox()
    if not bbox:
        return None
    crop = bw.crop(bbox)
    w, h = crop.size
    side = max(w, h)
    pad = Image.new("L", (side, side), 0)
    pad.paste(crop, ((side - w) // 2, (side - h) // 2))
    out = pad.resize(size, Image.LANCZOS)
    return out.point(lambda p: 0 if p > 127 else 255)


def _blur(im):
    return im.filter(ImageFilter.GaussianBlur(0.8))


def dist(a, b):
    """soft Dice on blurred ink masks — tolerant to 1-2px render jitter"""
    fa, fb = _blur(a), _blur(b)
    pa, pb = list(fa.getdata()), list(fb.getdata())
    sa, sb = sum(pa), sum(pb)
    if sa + sb == 0:
        return 1.0
    inter = sum(min(x, y) for x, y in zip(pa, pb))
    return 1 - (2 * inter) / (sa + sb)


def _tpl_files(spec):
    """value -> [paths]: repo templates + data-overlay overrides (same name wins)"""
    out = {}
    for v, files in spec.items():
        paths = []
        for f in files:
            overlay = os.path.join(TPL_LEARN, f)
            repo = os.path.join(TPL_REPO, f)
            if os.path.exists(overlay):
                paths.append(overlay)
            elif os.path.exists(repo):
                paths.append(repo)
        if paths:
            out[v] = paths
    return out


def load_templates():
    def load_group(spec):
        out = {}
        for v, paths in _tpl_files(spec).items():
            ts = [norm_img(Image.open(p)) for p in paths]
            ts = [t for t in ts if t]
            if ts:
                out[v] = ts
        return out
    return load_group(WORD_TPL), load_group(NUM_TPL), load_group(NUMW_TPL)


def _best_val(g, group):
    return sorted((min(dist(g, t) for t in tpls), v) for v, tpls in group.items())


def save_unknown(kind, im):
    n = len([f for f in os.listdir(TPL_LEARN) if f.startswith("unknown-")]) + 1
    p = os.path.join(TPL_LEARN, f"unknown-{kind}-{n}.png")
    im.save(p)
    return p


def segment_blobs(bw, min_gap=3, min_width=4):
    w, h = bw.size
    cols = [sum(1 for y in range(h) if bw.getpixel((x, y)) < 128) >= 2 for x in range(w)]
    blobs, start, gap = [], None, 0
    for x, ink in enumerate(cols):
        if ink:
            if start is None:
                start = x
            gap = 0
        elif start is not None:
            gap += 1
            if gap >= min_gap:
                blobs.append((start, x - gap))
                start, gap = None, 0
    if start is not None:
        blobs.append((start, w - 1))
    return [(a, b) for a, b in blobs if b - a + 1 >= min_width]


def solve_puzzle(phrase_im, word_ims, words, nums, numw, tag=""):
    """returns (ordered codes | None, info)"""
    problems = []
    bw = _polarity_fix(phrase_im.convert("L").point(lambda p: 0 if p < 140 else 255))
    blobs = segment_blobs(bw, min_gap=6, min_width=4)
    if len(blobs) != len(word_ims):
        blobs = segment_blobs(bw, min_gap=4, min_width=3)
    if len(blobs) > len(word_ims):
        wide = [(a, b) for a, b in blobs if (b - a + 1) >= 10]
        if len(wide) == len(word_ims):
            blobs = wide
    values = []
    phrase_alts = []
    if len(blobs) != len(word_ims):
        p = save_unknown(f"phrase-full-{tag}", phrase_im)
        problems.append(f"segmentation {len(blobs)} vs {len(word_ims)} -> {p}")
    else:
        for i, (a, b) in enumerate(blobs):
            g = norm_img(phrase_im.crop((max(0, a - 1), 0, min(phrase_im.width, b + 2), phrase_im.height)))
            ranked = _best_val(g, nums) if g else []
            if not ranked or ranked[0][0] > 0.34:
                p = save_unknown(f"phrase-{tag}-{i}", phrase_im.crop((max(0, a - 2), 0, b + 3, phrase_im.height)))
                problems.append(f"phrase blob {i} unreadable -> {p}")
            else:
                values.append(ranked[0][1])
                phrase_alts.append([(v, d) for d, v in ranked[:4] if d <= 0.40])
    mapping = []
    for code, im in word_ims:
        g = norm_img(im)
        if g is None:
            problems.append(f"word {code} blank")
            mapping.append((code, None))
            continue
        ranked = _best_val(g, words) + _best_val(g, numw) + _best_val(g, nums)
        (d0, v0), rest = ranked[0], ranked[1:]
        d1 = rest[0][0] if rest else 1.0
        # same-font words cluster tightly: keep top alternatives for phrase-
        # constrained repair instead of hard-rejecting on the margin
        alts = [(v, d) for d, v in ranked[:4] if d <= 0.40]
        if d0 <= 0.34:
            mapping.append((code, v0, alts))
        else:
            p = save_unknown(f"word-{tag}-{code}", im)
            ranked_s = ", ".join(f"{v}:{d:.3f}" for d, v in ranked[:5])
            problems.append(f"word {code} unreadable -> {p} [{ranked_s}]")
            mapping.append((code, None, alts))
    if problems:
        return None, "; ".join(problems)
    word_vals = [v for _, v, _ in mapping]
    if sorted(values) != sorted(word_vals):
        fixed = None
        _phrase_repair_done = False
        for i, v in enumerate(values):
            alt = 3 if v == 2 else (2 if v == 3 else None)
            if alt and sorted(values[:i] + [alt] + values[i + 1:]) == sorted(word_vals):
                fixed = values[:i] + [alt] + values[i + 1:]
                break
        if fixed:
            values = fixed
        elif True:
            # phrase-constrained repair: search each word's ranked alternatives
            # for the assignment whose multiset equals the phrase values
            import itertools
            pools = [[v0] + [a for a, _ in alts if a != v0]
                     for _, v0, alts in mapping if alts is not None]
            codes_pool = [c for c, v0, alts in mapping if alts is not None]
            want = sorted(values)
            best_assign, best_cost = None, None
            for combo in itertools.product(*pools):
                if sorted(combo) != want:
                    continue
                cost = 0.0
                for (a, dd), v in zip([(c, None) for c in codes_pool], combo):
                    pass
                # recompute real distances
                cost = sum(next(d for vv, d in alts if vv == v)
                           for (_, _, alts), v in zip([m for m in mapping if m[2] is not None], combo))
                if best_cost is None or cost < best_cost:
                    best_cost, best_assign = cost, combo
            if best_assign is None:
                # phrase-side repair: the phrase blobs themselves can be misread
                if phrase_alts and len(phrase_alts) == len(values):
                    import itertools as _it
                    pools2 = [[v0 for v0, _ in alts] or [values[i]]
                              for i, alts in enumerate(phrase_alts)]
                    want2 = sorted(word_vals)
                    for combo in _it.product(*pools2):
                        if sorted(combo) == want2:
                            values = list(combo)
                            fixed = True
                            break
                    if fixed:
                        word_vals = [v for _, v, _ in mapping]
                    else:
                        return None, f"phrase {values} vs words {word_vals} mismatch (no alt assignment)"
                else:
                    return None, f"phrase {values} vs words {word_vals} mismatch (no alt assignment)"
            mapping = [(c, v, alts) for (c, _, alts), v in zip(
                [m for m in mapping if m[2] is not None], best_assign)]
            word_vals = [v for _, v, _ in mapping]
    used, order = set(), []
    for v in values:
        hit = next((c for c, vv, _ in mapping if vv == v and c not in used), None)
        if hit is None:
            return None, f"value {v} has no word image"
        order.append(hit)
        used.add(hit)
    return order, f"values={values} mapping={[(c, v) for c, v, _ in mapping]}"
