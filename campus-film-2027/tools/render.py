"""Frame renderer for the 2026 -> 2027 campus ministry film. 1920x1080, 30 fps, 150 s.
usage: python3 render.py ROOT OUT.mp4 [--preview t1,t2,...] [--workers 4] [--range a b]"""
import sys, os, math, subprocess, glob, argparse
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont

W, H, FPS, DUR = 1920, 1080, 30, 150.0
NF = int(DUR * FPS)
LB = 138  # letterbox bar height -> 2.39:1
ROOT = None

WHITE = (0.89, 0.925, 0.95)      # BGR warm off-white
AMBER = (0.36, 0.66, 0.95)
GRAY = (0.72, 0.74, 0.76)
DIMW = (0.86, 0.88, 0.90)


def ease_out(x):
    x = min(max(x, 0.0), 1.0)
    return 1 - (1 - x) ** 3


def ease_io(x):
    x = min(max(x, 0.0), 1.0)
    return 0.5 - 0.5 * math.cos(math.pi * x)


def env(t, t0, t1, fin, fout):
    if t < t0 or t > t1:
        return 0.0
    a = 1.0 if fin <= 0 else min(1.0, (t - t0) / fin)
    b = 1.0 if fout <= 0 else min(1.0, (t1 - t) / fout)
    return ease_io(min(a, b))


# ------------------------------------------------------------------ fonts / text
FONTS = {}


def font(name, size):
    key = (name, size)
    if key not in FONTS:
        FONTS[key] = ImageFont.truetype(os.path.join(ROOT, "fonts", name), size)
    return FONTS[key]


STYLES = {
    "serif_xl": ("NotoSerifKR_600SemiBold.ttf", 84, WHITE, 2),
    "serif_xl_a": ("NotoSerifKR_600SemiBold.ttf", 84, AMBER, 2),
    "serif_xl_g": ("NotoSerifKR_500Medium.ttf", 84, GRAY, 2),
    "serif_l": ("NotoSerifKR_600SemiBold.ttf", 76, WHITE, 1),
    "serif_l_a": ("NotoSerifKR_600SemiBold.ttf", 76, AMBER, 1),
    "serif_m": ("NotoSerifKR_500Medium.ttf", 68, WHITE, 1),
    "serif_m_a": ("NotoSerifKR_600SemiBold.ttf", 68, AMBER, 1),
    "num": ("NotoSerifKR_400Regular.ttf", 200, WHITE, 6),
    "num_m": ("NotoSerifKR_400Regular.ttf", 120, WHITE, 4),
    "num_m_a": ("NotoSerifKR_500Medium.ttf", 120, AMBER, 4),
    "year": ("NotoSerifKR_300Light.ttf", 280, WHITE, 24),
    "sans_s": ("Pretendard-Medium.ttf", 42, DIMW, 5),
    "sans_open": ("Pretendard-SemiBold.ttf", 84, WHITE, 14),
    "sans_open2": ("Pretendard-Medium.ttf", 52, DIMW, 6),
    "sans_s2": ("Pretendard-Medium.ttf", 36, GRAY, 2),
    "sans_xs": ("Pretendard-Regular.ttf", 31, GRAY, 1),
    "credit": ("Pretendard-Medium.ttf", 40, (0.90, 0.91, 0.93), 1),
    "credit_team": ("Pretendard-Medium.ttf", 46, DIMW, 3),
    "credit_l": ("Pretendard-Bold.ttf", 38, AMBER, 5),
    "src": ("Pretendard-Medium.ttf", 31, (0.80, 0.82, 0.85), 1),
    "label_l": ("Pretendard-Bold.ttf", 40, AMBER, 6),
    "title_kr": ("Pretendard-SemiBold.ttf", 40, AMBER, 8),
    "plan_h": ("NotoSerifKR_600SemiBold.ttf", 58, WHITE, 2),
    "plan_hs": ("Pretendard-Medium.ttf", 36, GRAY, 2),
    "plan_m": ("Pretendard-Bold.ttf", 44, AMBER, 1),
    "plan_e": ("Pretendard-SemiBold.ttf", 50, WHITE, 0),
    "plan_ea": ("Pretendard-Bold.ttf", 50, AMBER, 0),
    "plan_eg": ("Pretendard-Medium.ttf", 46, GRAY, 0),
    "title_s2": ("Pretendard-Medium.ttf", 52, WHITE, 8),
    "title_en": ("Pretendard-Bold.ttf", 104, WHITE, 12),
    "title_on": ("NotoSerifKR_500Medium.ttf", 54, AMBER, 3),
    "title_date": ("Pretendard-SemiBold.ttf", 54, WHITE, 3),
    "title_place": ("Pretendard-Medium.ttf", 40, DIMW, 2),
    "num_b": ("NotoSerifKR_600SemiBold.ttf", 190, WHITE, 2),
    "num_unit": ("NotoSerifKR_600SemiBold.ttf", 76, WHITE, 1),
    "stat": ("Pretendard-SemiBold.ttf", 54, WHITE, 1),
    "name_l": ("Pretendard-SemiBold.ttf", 62, WHITE, 1),
    "sans_m": ("Pretendard-Medium.ttf", 48, DIMW, 1),
    "sans_mw": ("Pretendard-SemiBold.ttf", 46, WHITE, 1),
    "label": ("Pretendard-Bold.ttf", 34, AMBER, 7),
    "ref": ("Pretendard-Medium.ttf", 34, GRAY, 2),
    "title_s": ("Pretendard-Medium.ttf", 54, WHITE, 16),
    "tl_m": ("Pretendard-Bold.ttf", 30, AMBER, 1),
    "tl_e": ("Pretendard-Medium.ttf", 29, WHITE, 0),
    "tl_eg": ("Pretendard-Regular.ttf", 27, GRAY, 0),
    "tl_ea": ("Pretendard-Bold.ttf", 29, AMBER, 0),
}


class TextBlock:
    """Rich multi-line text pre-rendered to float arrays (colour, alpha, shadow-alpha)."""
    cache = {}

    def __init__(self, lines, align="center", spacing=1.55, shadow=0.55):
        key = (repr(lines), align, spacing, shadow)
        if key in TextBlock.cache:
            self.__dict__.update(TextBlock.cache[key].__dict__)
            return
        # measure
        metrics = []
        for line in lines:
            segs = [(s, STYLES[st]) for s, st in line] if line else []
            wsum, hmax = 0, 0
            for s, (fn, sz, col, tr) in segs:
                f = font(fn, sz)
                wsum += sum(f.getlength(ch) + tr for ch in s)
                hmax = max(hmax, sz)
            if segs:
                wsum -= segs[-1][1][3]          # no tracking after the last glyph (true centring)
            metrics.append((segs, wsum, hmax if hmax else 30))
        pad = 40
        tw = int(max(m[1] for m in metrics)) + 2 * pad
        heights = [int(m[2] * spacing) for m in metrics]
        th = sum(heights) + 2 * pad
        rgb = np.zeros((th, tw, 3), np.float32)
        alpha = np.zeros((th, tw), np.float32)
        y = pad
        for (segs, wsum, hmax), lh in zip(metrics, heights):
            if align == "center":
                x = (tw - wsum) / 2
            elif align == "right":
                x = tw - pad - wsum
            else:
                x = pad
            for s, (fn, sz, col, tr) in segs:
                f = font(fn, sz)
                im = Image.new("L", (tw, th), 0)
                d = ImageDraw.Draw(im)
                baseline = y + lh / 2 + 0.37 * hmax   # glyphs optically centred in the line box, shared baseline
                for ch in s:
                    d.text((x, baseline), ch, font=f, fill=255, anchor="ls")
                    x += f.getlength(ch) + tr
                a = np.asarray(im, np.float32) / 255.0
                rgb += a[..., None] * np.array(col, np.float32)
                alpha = np.maximum(alpha, a)
            y += lh
        rgb = rgb / np.maximum(alpha[..., None], 1e-4)
        self.rgb, self.alpha = rgb, alpha
        self.shadow = np.clip(cv2.GaussianBlur(alpha, (0, 0), 9) * 1.6, 0, 1) * shadow
        self.w, self.h, self.pad = tw, th, pad
        TextBlock.cache[key] = self

    def draw(self, frame, cx, cy, a, dy=0.0, blur=0.0, anchor="center", wipe=None):
        if a <= 0.003:
            return
        rgb, al, sh = self.rgb, self.alpha, self.shadow
        if wipe is not None and wipe < 1.0:
            edge = max(80.0, self.w * 0.22)
            pos = wipe * (self.w + edge)
            xs = np.arange(self.w, dtype=np.float32)
            m = np.clip((pos - xs) / edge, 0, 1)[None, :]
            al = al * m
            sh = sh * m
        if blur > 0.3:
            k = blur
            al = cv2.GaussianBlur(al, (0, 0), k)
            sh = cv2.GaussianBlur(sh, (0, 0), k)
        if anchor == "center":
            x0 = int(round(cx - self.w / 2))
        elif anchor == "right":  # cx is the x of the text's right edge
            x0 = int(round(cx - (self.w - self.pad)))
        else:  # left: cx is the x of the text's left edge
            x0 = int(round(cx - self.pad))
        y0 = int(round(cy - self.h / 2 + dy))
        fx0, fy0 = max(x0, 0), max(y0, 0)
        fx1, fy1 = min(x0 + self.w, W), min(y0 + self.h, H)
        if fx1 <= fx0 or fy1 <= fy0:
            return
        sx0, sy0 = fx0 - x0, fy0 - y0
        sl = (slice(sy0, sy0 + fy1 - fy0), slice(sx0, sx0 + fx1 - fx0))
        reg = frame[fy0:fy1, fx0:fx1]
        reg *= (1 - sh[sl] * a)[..., None]
        A = (al[sl] * a)[..., None]
        reg[:] = reg * (1 - A) + rgb[sl] * A


class Txt:
    def __init__(self, t0, t1, lines, x=W / 2, y=H / 2, align="center", anchor="center", fin=0.9, fout=0.7,
                 rise=16, blur=7, spacing=1.55, shadow=0.72, dynamic=None, scrim=0.6, reveal=None):
        self.scrim = scrim
        self.reveal = reveal
        self.t0, self.t1, self.x, self.y = t0, t1, x, y
        self.lines, self.align, self.anchor = lines, align, anchor
        self.fin, self.fout, self.rise, self.blur = fin, fout, rise, blur
        self.spacing, self.shadow, self.dynamic = spacing, shadow, dynamic

    def draw(self, frame, t, phase="all"):
        if t < self.t0 or t > self.t1:
            return
        a = env(t, self.t0, self.t1, self.fin, self.fout)
        p = ease_out((t - self.t0) / self.fin) if self.fin > 0 else 1
        lines = self.dynamic(t) if self.dynamic else self.lines
        tb = TextBlock(lines, self.align, self.spacing, self.shadow)
        if self.scrim > 0 and phase in ("all", "scrim"):
            hh = max(110.0, (tb.h - 2 * tb.pad) * 0.9 + 60)
            ys = np.arange(H, dtype=np.float32)
            prof = np.exp(-((ys - self.y) / hh) ** 2)
            if self.anchor == "left":
                xs = np.arange(W, dtype=np.float32)
                xprof = np.clip(1.15 - (xs - self.x) / (tb.w * 1.25), 0, 1) ** 1.5
                m = prof[:, None] * xprof[None, :]
            else:
                xs = np.arange(W, dtype=np.float32)
                xprof = np.exp(-((xs - self.x) / max(500.0, tb.w * 0.85)) ** 2)
                m = prof[:, None] * xprof[None, :]
            frame *= (1 - self.scrim * a * m)[..., None]
        if phase == "scrim":
            return
        if self.reveal == "wipe":
            wp = ease_io((t - self.t0) / (self.fin * 1.7))
            tb.draw(frame, self.x, self.y, 1.0 if t < self.t1 - self.fout else a, dy=(1 - p) * 6, anchor=self.anchor,
                    wipe=wp)
        else:
            tb.draw(frame, self.x, self.y, a, dy=(1 - p) * self.rise, blur=(1 - p) * self.blur, anchor=self.anchor)


# ------------------------------------------------------------------ image sources
IMG = {}


def load_img(k):
    if k not in IMG:
        im = cv2.imread(os.path.join(ROOT, "prep", k + ".jpg"))
        s = 2700.0 / max(im.shape[:2])
        if s < 1:
            im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
        IMG[k] = im
    return IMG[k]


VID = {}


def load_vid(k):
    if k not in VID:
        files = sorted(glob.glob(os.path.join(ROOT, "vid", k, "*.jpg")))
        VID[k] = files
    return VID[k]


VIDCACHE = {}


def vid_frame(k, i):
    files = load_vid(k)
    i = int(min(max(i, 0), len(files) - 1))
    key = (k, i)
    if key not in VIDCACHE:
        if len(VIDCACHE) > 40:
            VIDCACHE.clear()
        VIDCACHE[key] = cv2.imread(files[i]).astype(np.float32) / 255.0
    return VIDCACHE[key]


def kenburns(src, p, z0, z1, c0, c1, ow, oh):
    ih, iw = src.shape[:2]
    cover = max(ow / iw, oh / ih)
    pe = 0.65 * p + 0.35 * ease_io(p)
    z = z0 + (z1 - z0) * pe
    s = cover * z
    cx = (c0[0] + (c1[0] - c0[0]) * pe) * iw
    cy = (c0[1] + (c1[1] - c0[1]) * pe) * ih
    hw, hh = ow / 2 / s, oh / 2 / s
    cx = min(max(cx, hw), iw - hw)
    cy = min(max(cy, hh), ih - hh)
    M = np.float32([[s, 0, ow / 2 - s * cx], [0, s, oh / 2 - s * cy]])
    return cv2.warpAffine(src, M, (ow, oh), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


class Clip:
    def __init__(self, t0, t1, kind, src=None, fin=0.6, fout=0.6, z=(1.0, 1.08), c0=(0.5, 0.5), c1=None,
                 dim=1.0, region=None, speed=1.0, dimfn=None, soft=0.0):
        self.soft = soft
        self.t0, self.t1, self.kind, self.src = t0, t1, kind, src
        self.fin, self.fout, self.z, self.c0 = fin, fout, z, c0
        self.c1 = c1 if c1 is not None else c0
        self.dim, self.region, self.speed, self.dimfn = dim, region, speed, dimfn

    def weight(self, t):
        if t < self.t0 or t > self.t1:
            return 0.0
        a = 1.0 if self.fin <= 0 else min(1.0, (t - self.t0) / self.fin)
        b = 1.0 if self.fout <= 0 else min(1.0, (self.t1 - t) / self.fout)
        return min(a, b)

    def render(self, t):
        x0, y0, ow, oh = self.region if self.region else (0, 0, W, H)
        p = (t - self.t0) / (self.t1 - self.t0)
        if self.kind == "photo":
            im = kenburns(load_img(self.src), p, self.z[0], self.z[1], self.c0, self.c1, ow, oh)
            if self.soft > 0:
                im = cv2.GaussianBlur(im, (0, 0), self.soft)
            im = im.astype(np.float32) / 255.0
        elif self.kind == "video":
            fi = (t - self.t0) * self.speed * 30.0
            i0 = math.floor(fi)
            fr = fi - i0
            a = vid_frame(self.src, i0)
            b = vid_frame(self.src, i0 + 1)
            f = a * (1 - fr) + b * fr
            im = kenburns(f, p, self.z[0], self.z[1], self.c0, self.c1, ow, oh)
        elif self.kind == "blur":
            im = kenburns(load_img(self.src), p, self.z[0], self.z[1], self.c0, self.c1, ow // 4, oh // 4)
            im = cv2.GaussianBlur(im, (0, 0), 6)
            im = cv2.resize(im, (ow, oh), interpolation=cv2.INTER_LINEAR).astype(np.float32) / 255.0
        elif self.kind == "dawn":
            im = dawn(t, self.t0)
        else:
            im = np.zeros((oh, ow, 3), np.float32)
        d = self.dimfn(t) if self.dimfn else self.dim
        if d != 1.0:
            im = im * d
        if self.region:
            full = np.zeros((H, W, 3), np.float32)
            full[y0:y0 + oh, x0:x0 + ow] = im
            # soft inner edge for the split panel
            m = np.ones((oh, ow), np.float32)
            edge = 90
            if x0 > 0:
                m[:, :edge] *= np.linspace(0, 1, edge)[None, :]
            if x0 + ow < W:
                m[:, -edge:] *= np.linspace(1, 0, edge)[None, :]
            full[y0:y0 + oh, x0:x0 + ow] *= m[..., None]
            return full
        return im


# ------------------------------------------------------------------ procedural layers
_grid = None


def dawn(t, t0):
    global _grid
    if _grid is None:
        yy, xx = np.mgrid[0:H // 4, 0:W // 4].astype(np.float32)
        _grid = (yy / (H // 4), xx / (W // 4))
    yy, xx = _grid
    p = ease_io((t - t0) / 9.0)
    top = np.array([0.10, 0.05, 0.03])
    mid = np.array([0.22, 0.13, 0.10])
    hor = np.array([0.32, 0.50, 0.85])
    g = np.clip((yy - 0.15) / 0.85, 0, 1)[..., None]
    sky = top * (1 - g) + mid * g
    sun_y = 1.18 - 0.22 * p
    d = np.sqrt(((xx - 0.5) * 1.78) ** 2 + (yy - sun_y) ** 2)
    glow = np.exp(-(d / (0.42 + 0.1 * p)) ** 2)[..., None] * (0.25 + 0.75 * p)
    core = np.exp(-(d / 0.12) ** 2)[..., None] * p * 0.42
    img = sky + hor * glow * 0.9 + np.array([0.75, 0.88, 1.0]) * core
    img = img * (0.35 + 0.65 * min(1.0, (t - t0) / 2.0))
    return cv2.resize(img.astype(np.float32), (W, H), interpolation=cv2.INTER_CUBIC)


class Embers:
    """Rising sparks: crisp white-hot cores with short motion trails, amber halo, and a few large
    out-of-focus sparks close to the lens. Driven by film (real) time so speed stays natural."""
    def __init__(self, seed=3, n=1300, t_start=91.5, t_end=150.0, nb=34):
        r = np.random.default_rng(seed)
        self.tb = r.uniform(t_start - 7, t_end, n)
        self.life = r.uniform(3.5, 8.0, n)
        self.x0 = r.uniform(-50, W + 50, n)
        self.y0 = r.uniform(H * 0.5, H + 80, n)
        self.vy = r.uniform(55, 170, n)
        self.vx = r.uniform(-14, 20, n)
        self.sw = r.uniform(8, 36, n)
        self.sf = r.uniform(0.15, 0.6, n)
        self.ph = r.uniform(0, 6.28, n)
        self.sz = r.uniform(1.1, 3.0, n) ** 1.25
        self.br = r.uniform(0.55, 1.0, n)
        self.fl = r.uniform(3, 9, n)
        self.btb = r.uniform(t_start - 7, t_end, nb)
        self.blife = r.uniform(3.5, 6.5, nb)
        self.bx0 = r.uniform(0, W, nb)
        self.by0 = r.uniform(H * 0.65, H + 140, nb)
        self.bvy = r.uniform(110, 230, nb)
        self.bvx = r.uniform(-25, 25, nb)
        self.bsz = r.uniform(10, 22, nb)
        self.bbr = r.uniform(0.10, 0.26, nb)

    def render(self, t, inten):
        if inten <= 0.01:
            return None
        core = np.zeros((H, W), np.float32)
        halo = np.zeros((H // 2, W // 2), np.float32)
        age = t - self.tb
        for i in np.nonzero((age > 0) & (age < self.life))[0]:
            a = age[i]
            sway = self.sf[i] * 6.28 * a + self.ph[i]
            x = self.x0[i] + self.vx[i] * a + self.sw[i] * math.sin(sway)
            y = self.y0[i] - self.vy[i] * a
            if y < -20 or x < -20 or x > W + 20:
                continue
            lf = a / self.life[i]
            b = self.br[i] * math.sin(math.pi * lf) ** 0.7 * (0.62 + 0.38 * math.sin(self.fl[i] * a + self.ph[i]))
            dx = self.vx[i] + self.sw[i] * self.sf[i] * 6.28 * math.cos(sway)
            tx, ty = x - dx * 0.085, y + self.vy[i] * 0.085
            th = max(1, int(round(self.sz[i] * 1.2)))
            cv2.line(core, (int(x * 8), int(y * 8)), (int(tx * 8), int(ty * 8)), float(b) * 0.6, th, cv2.LINE_AA, shift=3)
            cv2.circle(core, (int(x * 8), int(y * 8)), max(4, int(self.sz[i] * 8)), float(b), -1, cv2.LINE_AA, shift=3)
            cv2.circle(halo, (int(x * 4), int(y * 4)), max(4, int(self.sz[i] * 1.8 * 4)), float(b), -1, cv2.LINE_AA, shift=3)
        bok = np.zeros((H // 4, W // 4), np.float32)
        bage = t - self.btb
        for i in np.nonzero((bage > 0) & (bage < self.blife))[0]:
            a = bage[i]
            x = self.bx0[i] + self.bvx[i] * a
            y = self.by0[i] - self.bvy[i] * a
            b = self.bbr[i] * math.sin(math.pi * a / self.blife[i]) ** 0.8
            cv2.circle(bok, (int(x * 2), int(y * 2)), int(self.bsz[i] * 2), float(b), -1, cv2.LINE_AA, shift=3)
        core = cv2.GaussianBlur(core, (0, 0), 0.55) * 1.35
        halo = cv2.resize(cv2.GaussianBlur(halo, (0, 0), 4.0), (W, H), interpolation=cv2.INTER_LINEAR)
        bok = cv2.resize(cv2.GaussianBlur(bok, (0, 0), 2.2), (W, H), interpolation=cv2.INTER_LINEAR)
        return core * inten, (halo * 2.4 + bok * 1.3) * inten


def ember_intensity(t):
    pts = [(91.8, 0), (93.6, 0.8), (95.6, 1.0), (100.6, 1.0), (101.4, 0.55), (109.6, 0.55), (110.2, 0.7),
           (116.8, 0.7), (117.4, 0.3), (128.6, 0.3), (129.2, 0.35), (137.0, 0.35), (138.5, 1.0), (148.6, 1.0),
           (150.0, 0.0)]
    if t <= pts[0][0] or t >= pts[-1][0]:
        return 0.0
    for (a, va), (b, vb) in zip(pts, pts[1:]):
        if a <= t <= b:
            return va + (vb - va) * ease_io((t - a) / (b - a))
    return 0.0


LEAKS = [(25.0, 1.6, 0.18, 1), (44.2, 1.4, 0.14, -1), (95.6, 1.7, 0.42, 1), (137.0, 2.4, 0.22, -1),
         (7.4, 1.4, 0.12, 1)]


def leak_layer(t):
    tot = None
    for (tc, dur, amp, dirn) in LEAKS:
        if abs(t - tc) > dur:
            continue
        p = (t - (tc - dur)) / (2 * dur)
        a = math.sin(math.pi * p) ** 2 * amp
        h, w = 54, 96
        yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
        cx = (0.15 + 0.7 * p) if dirn > 0 else (0.85 - 0.7 * p)
        d = ((xx / w - cx) * 1.6) ** 2 + ((yy / h - 0.35) * 1.0) ** 2
        blob = np.exp(-d / 0.08)
        lay = np.stack([blob * 0.35, blob * 0.62, blob * 1.0], axis=-1) * a
        lay = cv2.resize(lay, (W, H), interpolation=cv2.INTER_CUBIC)
        tot = lay if tot is None else tot + lay
    return tot


_vig = None
_grain = None


def vignette():
    global _vig
    if _vig is None:
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        d = np.sqrt(((xx - W / 2) / (W / 2)) ** 2 + ((yy - H / 2) / (H / 2)) ** 2 * 0.8)
        _vig = (1 - 0.38 * np.clip(d - 0.45, 0, 1) ** 1.6)[..., None].astype(np.float32)
    return _vig


def grain(fi):
    global _grain
    if _grain is None:
        r = np.random.default_rng(11)
        _grain = [cv2.GaussianBlur(r.standard_normal((H // 2, W // 2)).astype(np.float32), (0, 0), 0.6)
                  for _ in range(12)]
    g = cv2.resize(_grain[fi % 12], (W, H), interpolation=cv2.INTER_LINEAR)
    return g


# ------------------------------------------------------------------ custom graphics
def draw_line(frame, p0, p1, col, a, th=1.5):
    lay = np.zeros((H, W), np.float32)
    cv2.line(lay, (int(p0[0] * 8), int(p0[1] * 8)), (int(p1[0] * 8), int(p1[1] * 8)), 1.0,
             max(1, int(th)), cv2.LINE_AA, shift=3)
    A = (lay * a)[..., None]
    frame[:] = frame * (1 - A) + np.array(col, np.float32) * A


def draw_dot(frame, c, r, col, a):
    lay = np.zeros((H, W), np.float32)
    cv2.circle(lay, (int(c[0] * 8), int(c[1] * 8)), int(r * 8), 1.0, -1, cv2.LINE_AA, shift=3)
    A = (lay * a)[..., None]
    frame[:] = frame * (1 - A) + np.array(col, np.float32) * A


def g_tracks(frame, t):
    t0, t1 = 109.8, 117.0
    if not (t0 <= t <= t1):
        return
    fo = env(t, t0, t1, 0.0, 0.6)
    # branch lines from the header down to the two columns
    p = ease_out((t - 110.7) / 1.1)
    if p > 0:
        cx, ytop = W / 2, 400
        draw_line(frame, (cx, ytop), (cx, ytop + 50 * p), AMBER, 0.7 * fo)
        if p > 0.4:
            q = (p - 0.4) / 0.6
            draw_line(frame, (cx, ytop + 50), (cx - 440 * q, ytop + 50), AMBER, 0.7 * fo)
            draw_line(frame, (cx, ytop + 50), (cx + 440 * q, ytop + 50), AMBER, 0.7 * fo)
        if p >= 1.0:
            for sx in (-440, 440):
                draw_dot(frame, (cx + sx, ytop + 50), 4.5, AMBER, fo)
    # vertical divider
    pd = ease_out((t - 111.3) / 1.0)
    if pd > 0:
        draw_line(frame, (W / 2, 485), (W / 2, 485 + 360 * pd), GRAY, 0.35 * fo)


TL_X0, TL_X1, TL_Y = 150, 1770, 560


def mx(m):
    return TL_X0 + (m - 2) * (TL_X1 - TL_X0) / 10.0


TL_EVENTS = [  # month, above?, month label, event lines [(text, style)], highlight
    (2.0, True, "2월", [[("신입생 OT 전도", "tl_e")]]),
    (3.0, False, "3월", [[("강단교류", "tl_ea")]]),
    (3.5, True, "3–4월", [[("교수님 티타임", "tl_ea")]]),
    (4.0, False, "4월", [[("지구채플 섬김", "tl_e")]]),
    (5.0, True, "5월", [[("상반기 연합예배", "tl_ea")], [("정왕역 거리찬양", "tl_e")]]),
    (7.5, False, "7–8월", [[("쉼 · 수련회 기도", "tl_eg")]]),
    (9.0, True, "9월", [[("강단교류", "tl_ea")], [("청년 리더 격려", "tl_e")]]),
    (10.0, False, "10월", [[("강단교류", "tl_ea")], [("지구채플 섬김", "tl_e")]]),
    (11.0, True, "11월", [[("가을 연합예배", "tl_ea")]]),
    (12.0, False, "12월", [[("신우회 조찬기도회", "tl_ea")]]),
]


def g_plan(frame, t):
    t0, t1 = 128.8, 137.4
    if not (t0 <= t <= t1):
        return
    fo = env(t, t0, t1, 0.0, 0.6)
    pd = ease_out((t - 129.2) / 1.2)
    if pd > 0:
        draw_line(frame, (W / 2 - 15, 280), (W / 2 - 15, 280 + 505 * pd), GRAY, 0.35 * fo)
    for ci, cx in enumerate((230, 1030)):
        pu = ease_out((t - (129.3 + ci * 0.5)) / 0.8)
        if pu > 0:
            draw_line(frame, (cx, 340), (cx + 600 * pu, 340), AMBER, 0.55 * fo, th=2)


def g_timeline(frame, t):
    t0, t1 = 130.8, 137.4
    if not (t0 <= t <= t1):
        return
    fo = env(t, t0, t1, 0.5, 0.6)
    head = ease_io((t - 131.2) / 3.0)
    xh_lab = TL_X0 + (TL_X1 + 160 - TL_X0) * head   # label reveal front (overshoots the last month)
    xh = min(xh_lab, TL_X1)
    # base line (dim) + progressed line (amber)
    draw_line(frame, (TL_X0, TL_Y), (TL_X1, TL_Y), GRAY, 0.35 * fo)
    if head > 0:
        draw_line(frame, (TL_X0, TL_Y), (xh, TL_Y), AMBER, 0.9 * fo, th=2)
        draw_dot(frame, (xh, TL_Y), 6, AMBER, fo * (1 if head < 1 else 0.0))
    # summer rest band
    a7, a8 = mx(7), mx(8)
    if xh > a7:
        lay = np.zeros((H, W), np.float32)
        lay[TL_Y - 3:TL_Y + 4, int(a7):int(min(xh, a8))] = 1
        frame[:] = frame * (1 - (lay * 0.6 * fo)[..., None])
    for m in range(2, 13):
        x = mx(m)
        if x <= xh + 1:
            draw_dot(frame, (x, TL_Y), 3.2, WHITE if m not in (7, 8) else GRAY, fo)
    for (m, above, ml, ev) in TL_EVENTS:
        x = mx(m)
        if x > xh_lab + 2:
            continue
        ta = ease_out((xh_lab - x) / 110.0 + 0.05) * fo
        lines = [[(ml, "tl_m")]] + ev
        tb = TextBlock(lines, "center", 1.45, 0.4)
        y = TL_Y - 34 - tb.h / 2 + tb.pad if above else TL_Y + 34 + tb.h / 2 - tb.pad
        draw_line(frame, (x, TL_Y + (-8 if above else 8)), (x, TL_Y + (-22 if above else 22)), GRAY, 0.6 * ta)
        tb.draw(frame, x, y, ta, dy=(8 if above else -8) * (1 - ta))


# ------------------------------------------------------------------ timeline
def build():
    C = []
    T = []
    # ---- A: cold open
    C.append(Clip(3.2, 8.3, "video", "vA", fin=0.9, fout=0.6, z=(1.02, 1.08), c0=(0.5, 0.5), speed=0.5))
    C.append(Clip(7.7, 12.25, "photo", "005", fin=0.6, fout=0.18, z=(1.0, 1.13), c0=(0.5, 0.56), c1=(0.5, 0.52)))
    # opening title card (design time < 3.1 is before the footage; bars are closed = black)
    T.append(Txt(-3.2, 2.75, [[("캠퍼스 · 지역교회 연합예배", "title_kr")]], y=300, fin=0.9, fout=0.6, scrim=0))
    T.append(Txt(-2.8, 2.75, [[("WORSHIP TOGETHER", "title_en")]], y=412, fin=1.3, fout=0.6, reveal="wipe", scrim=0))
    T.append(Txt(-2.0, 2.75, [[("on Campus", "title_on")]], y=505, fin=1.0, fout=0.6, rise=6, scrim=0))
    T.append(Txt(-1.4, 2.75, [[("2026. 11. 24 (화)   저녁 7시", "title_date")]], y=648, fin=0.9, fout=0.6, scrim=0))
    T.append(Txt(-0.9, 2.75, [[("경기과학기술대학교 창조 A관 대강당", "title_place")]], y=725, fin=0.9, fout=0.6, rise=8,
                 scrim=0))
    T.append(Txt(4.6, 7.6, [[("한국공학대학교  ·  경기과학기술대학교  ·  시흥 · 안산 지역교회", "sans_s")]],
                 y=872, fin=0.8, fout=0.6, rise=8))
    T.append(Txt(8.6, 12.15, [[("같은 캠퍼스, 모르는 사이.", "serif_l")]], y=H / 2, fin=1.2, fout=0.25, reveal="wipe"))
    # ---- B
    def counter(t):
        p = ease_out((t - 13.0) / 1.8)
        v = int(round(16000 * p / 10.0)) * 10
        return [[(f"{v:,}", "num")]]
    T.append(Txt(12.9, 18.55, None, y=385, fin=0.6, fout=0.5, dynamic=counter, rise=0, blur=3, scrim=0))
    T.append(Txt(14.4, 18.55, [[("한국공학대학교 10,000명   ·   경기과학기술대학교 6,000명", "sans_m")]],
                 y=538, fin=0.8, fout=0.5, rise=8, scrim=0))
    T.append(Txt(15.6, 18.55, [[("같은 하나님을 믿으면서도", "serif_m")], [("서로를 몰랐던 우리가 있었습니다.", "serif_m")]],
                 y=706, fin=0.9, fout=0.5, scrim=0))
    C.append(Clip(18.8, 22.6, "photo", "pr1", fin=0.9, fout=0.6, z=(1.12, 1.02), c0=(0.52, 0.55)))
    C.append(Clip(22.0, 25.8, "photo", "003", fin=0.6, fout=0.6, z=(1.0, 1.1), c0=(0.45, 0.55), c1=(0.5, 0.5)))
    T.append(Txt(19.5, 25.0, [[("연합예배가 열리던 날,", "serif_l")], [("예배보다 먼저 기도가 있었습니다.", "serif_l")]],
                 y=800, fin=1.0, fout=0.7))
    # ---- C: the night (montage)
    C.append(Clip(25.2, 29.0, "photo", "006", fin=0.6, fout=0.6, z=(1.0, 1.1), c0=(0.62, 0.45)))
    C.append(Clip(28.4, 32.2, "photo", "009", fin=0.6, fout=0.6, z=(1.14, 1.03), c0=(0.5, 0.62)))
    C.append(Clip(31.6, 35.4, "video", "vB", fin=0.6, fout=0.6, z=(1.0, 1.06), c0=(0.5, 0.5), speed=0.6))
    C.append(Clip(34.8, 38.6, "photo", "015", fin=0.6, fout=0.6, z=(1.0, 1.1), c0=(0.45, 0.62)))
    C.append(Clip(38.0, 41.8, "photo", "017", fin=0.6, fout=0.6, z=(1.12, 1.02), c0=(0.5, 0.6)))
    C.append(Clip(41.2, 45.0, "video", "vC", fin=0.6, fout=0.6, z=(1.0, 1.05), c0=(0.5, 0.5), speed=0.66))
    C.append(Clip(44.4, 48.2, "photo", "027", fin=0.6, fout=0.6, z=(1.0, 1.12), c0=(0.52, 0.6)))
    C.append(Clip(47.6, 51.4, "photo", "024", fin=0.6, fout=0.6, z=(1.45, 1.6), c0=(0.64, 0.6), c1=(0.65, 0.58)))
    C.append(Clip(50.8, 54.6, "photo", "up27", fin=0.6, fout=0.6, z=(1.06, 1.18), c0=(0.43, 0.6), c1=(0.47, 0.64)))
    T.append(Txt(25.8, 30.9, [[("학생과 교수, 교직원, 그리고 지역교회가", "serif_m")], [("처음으로 한자리에 섰습니다.", "serif_m")]],
                 y=810, fin=1.0, fout=0.7))
    T.append(Txt(31.8, 37.4, [[("교회도, 단체도 달랐지만", "serif_l")]], y=830, fin=1.0, fout=0.7))
    T.append(Txt(38.3, 43.8, [[("부르는 이름은 ", "serif_l"), ("하나", "serif_l_a"), ("였습니다.", "serif_l")]], y=830, fin=1.0, fout=0.7))
    T.append(Txt(44.8, 49.8, [[("이 캠퍼스에서 만난 하나님을", "serif_m")], [("한 청년이 고백했을 때", "serif_m")]],
                 y=810, fin=1.0, fout=0.7))
    T.append(Txt(50.1, 54.0, [[("그 고백은", "serif_m")], [("우리 모두의 ", "serif_m"), ("기도", "serif_m_a"), ("가 되었습니다.", "serif_m")]],
                 y=810, fin=1.0, fout=0.6))
    # ---- D: why we worship / why union (sermon, Hosea 6:1-3)
    C.append(Clip(54.0, 57.8, "photo", "up1", fin=0.6, fout=0.6, z=(1.0, 1.08), c0=(0.56, 0.42)))
    C.append(Clip(57.2, 61.0, "photo", "029", fin=0.6, fout=0.9, z=(1.0, 1.08), c0=(0.5, 0.5), c1=(0.52, 0.54)))
    T.append(Txt(55.0, 60.2, [[("말씀", "label_l")], [("이호창 목사  ·  생명샘교회", "name_l")]],
                 x=140, y=835, align="left", anchor="left", fin=0.9, fout=0.6, spacing=1.5, scrim=0.85, shadow=0.85))
    # three points: phrases in one left-aligned column, references in a second column (baselines matched)
    X1, X2 = 518, 518 + 731 + 60
    T.append(Txt(60.9, 66.5, [[("우리는 왜 예배하는가", "label")]], x=X1, y=335, align="left", anchor="left",
                 fin=0.8, fout=0.6, scrim=0))
    for (t0, txt, ref, yy) in ((61.4, "돌아가기 위해", "호 6:1", 450), (62.5, "그분 앞에 서기 위해", "호 6:2", 565),
                               (63.6, "힘써 그분을 알기 위해", "호 6:3", 680)):
        T.append(Txt(t0, 66.5, [[(txt, "serif_l")]], x=X1, y=yy, align="left", anchor="left", fin=1.0, fout=0.6,
                     reveal="wipe", scrim=0))
        T.append(Txt(t0 + 0.5, 66.5, [[(ref, "ref")]], x=X2, y=yy + 16, align="left", anchor="left", fin=0.8,
                     fout=0.6, rise=0, blur=2, scrim=0))
    T.append(Txt(67.3, 72.9, [[("오라 ", "serif_xl"), ("우리가", "serif_xl_a"), (" 여호와께로 돌아가자", "serif_xl")], [],
                              [("호세아 6:1", "ref")]], y=H / 2, fin=1.3, fout=0.7, spacing=1.0, reveal="wipe", scrim=0))
    C.append(Clip(73.2, 80.0, "photo", "028", fin=1.0, fout=0.6, z=(1.0, 1.12), c0=(0.55, 0.45), dim=0.78))
    T.append(Txt(74.0, 79.4, [[("돌아가자는 부르심은", "serif_l")], [("처음부터 ", "serif_l"), ("함께", "serif_l_a"), (" 가자는 부르심이었습니다.", "serif_l")]],
                 y=800, fin=1.0, fout=0.7))
    C.append(Clip(79.4, 86.4, "photo", "001", fin=0.6, fout=0.6, z=(1.1, 1.0), c0=(0.55, 0.6), dim=0.82))
    T.append(Txt(80.2, 82.9, [[("그래서 우리는 연합합니다.", "serif_l")]], y=820, fin=0.9, fout=0.5))
    T.append(Txt(83.1, 86.0, [[("더 커지기 위해서가 아니라,", "serif_m")], [("함께", "serif_m_a"), (" 그분 앞에 서기 위해서.", "serif_m")]],
                 y=810, fin=0.9, fout=0.6))
    # ---- E: fruit
    C.append(Clip(86.0, 89.8, "photo", "up9", fin=0.6, fout=0.6, z=(1.0, 1.08), c0=(0.55, 0.5), dim=0.30, soft=5))
    C.append(Clip(89.2, 92.8, "photo", "up8", fin=0.6, fout=0.6, z=(1.06, 1.12), c0=(0.5, 0.5), dim=0.30, soft=5))
    T.append(Txt(86.5, 92.3, [[("2026 캠퍼스 사역으로 맺어진 열매", "label_l")]], y=335, fin=0.8, fout=0.6, scrim=0, shadow=0.9))
    T.append(Txt(87.2, 92.3, [[("4", "num_b"), (" 명", "num_unit")]], x=W / 2 - 320, y=500, fin=0.9, fout=0.6, scrim=0.5, shadow=0.9))
    T.append(Txt(87.6, 92.3, [[("CCC에 새로 등록한 학생", "stat")]], x=W / 2 - 320, y=665, fin=0.9, fout=0.6, rise=8, scrim=0, shadow=0.9))
    T.append(Txt(88.2, 92.3, [[("2", "num_b"), (" 명", "num_unit")]], x=W / 2 + 320, y=500, fin=0.9, fout=0.6, scrim=0.5, shadow=0.9))
    T.append(Txt(88.6, 92.3, [[("청년회에 합류한 청년", "stat")]], x=W / 2 + 320, y=665, fin=0.9, fout=0.6, rise=8, scrim=0, shadow=0.9))
    T.append(Txt(92.7, 95.45, [[("작은 숫자.", "serif_l")], [("그러나 꺼지지 않을 ", "serif_l"), ("불씨", "serif_l_a"), (".", "serif_l")]],
                 y=H / 2, fin=0.9, fout=0.3, scrim=0))
    # ---- F: 2027
    T.append(Txt(95.8, 100.9, [[("2027", "year")]], y=460, fin=1.6, fout=0.7, rise=0, blur=14, scrim=0))
    T.append(Txt(97.0, 100.9, [[("생명샘교회 캠퍼스사역팀", "title_s2")]], y=650, fin=1.0, fout=0.7, scrim=0))
    T.append(Txt(98.0, 100.9, [[("“이 땅의 부흥의 시작은 학생들로부터”", "serif_m")]], y=795, fin=1.0, fout=0.7, scrim=0))
    C.append(Clip(100.8, 110.4, "photo", "010", fin=0.9, fout=0.6, z=(1.22, 1.36), c0=(0.5, 0.7), c1=(0.52, 0.68), dim=0.55))
    T.append(Txt(101.3, 105.9, [[("흩어진 불씨는 꺼지지만,", "serif_l")]], y=H / 2 - 42, fin=0.9, fout=0.6))
    T.append(Txt(102.4, 105.9, [[("모인 불씨는 ", "serif_l"), ("번집니다", "serif_l_a"), (".", "serif_l")]],
                 y=H / 2 + 45, fin=0.9, fout=0.5))
    T.append(Txt(106.2, 110.0, [[("모인 우리가,", "serif_m")], [("이 캠퍼스에 청년 선교의 불을 지핍니다.", "serif_m")]],
                 y=H / 2, fin=0.8, fout=0.5))
    C.append(Clip(109.8, 117.2, "blur", "004", fin=0.6, fout=0.6, z=(1.05, 1.12), c0=(0.5, 0.5), dim=0.3))
    T.append(Txt(110.1, 116.6, [[("생명샘교회 캠퍼스 사역", "label")], [("함께 예배하는 길, 다음 세대를 세우는 길", "serif_m")]],
                 y=275, fin=0.9, fout=0.6, spacing=1.7, scrim=0))
    T.append(Txt(111.5, 116.6, [[("TRACK 01", "label")], [("연합사역", "serif_l")], [],
                                [("캠퍼스와 지역교회가", "sans_m")], [("함께 예배하고, 함께 기도합니다", "sans_m")]],
                 x=W / 2 - 440, y=675, fin=1.0, fout=0.6, spacing=1.4, scrim=0))
    T.append(Txt(112.3, 116.6, [[("TRACK 02", "label")], [("장학사역", "serif_l")], [],
                                [("생명샘교회 장학위원회가", "sans_m")], [("다음 세대의 배움과 믿음을 세웁니다", "sans_m")]],
                 x=W / 2 + 440, y=675, fin=1.0, fout=0.6, spacing=1.4, scrim=0))
    # 강단교류 — split, photo left
    C.append(Clip(117.0, 123.2, "photo", "029", fin=0.6, fout=0.6, z=(1.0, 1.08), c0=(0.55, 0.52),
                  region=(0, LB, 860, H - 2 * LB), dim=0.92))
    T.append(Txt(117.5, 122.6, [[("01  ·  강단교류", "label")], [("교회는 캠퍼스로,", "serif_l")], [("캠퍼스는 교회로.", "serif_l")]],
                 x=950, y=405, align="left", anchor="left", fin=1.0, fout=0.6, spacing=1.5, scrim=0))
    T.append(Txt(118.4, 122.6, [[("3월 · 9월", "tl_m")], [("CCC 간사  →  생명샘교회 청년 예배", "sans_m")], [],
                                [("10월", "tl_m")], [("생명샘교회 목사  →  CCC 화요 예배", "sans_m")]],
                 x=950, y=730, align="left", anchor="left", fin=1.0, fout=0.6, spacing=1.3, scrim=0))
    # 교직원 신우회 — split, photo right
    C.append(Clip(122.8, 129.0, "photo", "018", fin=0.6, fout=0.6, z=(1.1, 1.2), c0=(0.66, 0.5), c1=(0.7, 0.48),
                  region=(1080, LB, 840, H - 2 * LB), dim=0.92))
    T.append(Txt(123.3, 128.4, [[("02  ·  교직원 신우회", "label")], [("학생들 곁에,", "serif_l")], [("먼저 기도하는", "serif_l")], [("어른들이 있도록", "serif_l")]],
                 x=130, y=395, align="left", anchor="left", fin=1.0, fout=0.6, spacing=1.6, scrim=0))
    T.append(Txt(124.1, 128.4, [[("3–4월", "tl_m")], [("신앙의 교수님들과 티타임", "sans_m")], [],
                                [("12월", "tl_m")], [("교직원 신우회 첫 조찬기도회", "sans_m")]],
                 x=130, y=770, align="left", anchor="left", fin=1.0, fout=0.6, spacing=1.25, scrim=0))
    # annual plan: two semester columns, one row per month, key events in amber
    T.append(Txt(128.6, 137.0, [[("2027 연간 플랜", "label_l")]], y=212, fin=0.8, fout=0.6, scrim=0))
    COLS = ((230, "1학기", "2–6월", [("2월", [("신입생 OT 전도", "plan_e")]),
                                    ("3월", [("강단교류", "plan_ea")]),
                                    ("3–4월", [("교수님 티타임", "plan_ea")]),
                                    ("4월", [("지구채플 섬김", "plan_e")]),
                                    ("5월", [("상반기 연합예배", "plan_ea")]),
                                    ("5월", [("정왕역 거리찬양", "plan_e")])]),
            (1030, "2학기", "9–12월", [("9월", [("강단교류", "plan_ea"), (" · 청년 리더 격려", "plan_e")]),
                                      ("10월", [("강단교류", "plan_ea"), (" · 지구채플 섬김", "plan_e")]),
                                      ("11월", [("가을 연합예배", "plan_ea")]),
                                      ("12월", [("교직원 신우회 조찬기도회", "plan_ea")]),
                                      ("7–8월", [("방학 · 수련회 기도 응원", "plan_eg")]),
                                      ("연중", [("캠퍼스 선교 중보기도", "plan_e")])]))
    for ci, (cx, head, sub, rows) in enumerate(COLS):
        t_head = 129.0 + ci * 0.5
        T.append(Txt(t_head, 137.0, [[(head, "plan_h"), ("   " + sub, "plan_hs")]], x=cx, y=292, align="left",
                     anchor="left", fin=0.8, fout=0.6, rise=8, scrim=0))
        for ri, (mon, ev) in enumerate(rows):
            tr = t_head + 0.45 + ri * 0.32
            yy = 398 + ri * 70
            T.append(Txt(tr, 137.0, [[(mon, "plan_m")]], x=cx, y=yy + 3, align="left", anchor="left", fin=0.6,
                         fout=0.6, rise=6, blur=3, scrim=0))
            T.append(Txt(tr + 0.08, 137.0, [ev], x=cx + 160, y=yy, align="left", anchor="left", fin=0.6, fout=0.6,
                         rise=6, blur=3, scrim=0))
    T.append(Txt(132.8, 137.0, [[("작게, 꾸준히, 기도로", "serif_m_a")]], y=838, fin=1.0, fout=0.6, scrim=0))
    T.append(Txt(133.4, 137.0, [[("“번제보다 하나님을 아는 것을 원하노라”  호세아 6:6", "sans_s2")]],
                 y=900, fin=1.0, fout=0.6, rise=6, scrim=0))
    # ---- G: outro
    C.append(Clip(137.2, 150.0, "dawn", None, fin=1.2, fout=0.9))
    T.append(Txt(138.2, 143.6, [[("우리가 여호와를 알자 힘써 여호와를 알자", "serif_m")],
                                [("그의 나타나심은 ", "serif_m"), ("새벽 빛", "serif_m_a"), (" 같이 어김없나니", "serif_m")],
                                [], [("호세아 6:3", "ref")]],
                 y=H / 2 - 20, fin=1.5, fout=0.8, spacing=1.35, reveal="wipe", scrim=0.35))
    T.append(Txt(144.3, 149.3, [[("2027, 이 캠퍼스에도", "serif_xl")], [("새벽", "serif_xl_a"), ("이 옵니다.", "serif_xl")]],
                 y=330, fin=1.4, fout=0.8, reveal="wipe", scrim=0.35))
    T.append(Txt(145.4, 149.3, [[("한국공학대학교 · 경기과학기술대학교 CCC   ×   생명샘교회 캠퍼스 사역팀", "credit_team")]],
                 y=548, fin=1.0, fout=0.8, rise=8, scrim=0.25))
    T.append(Txt(146.1, 149.3, [[("함께한 교회와 공동체", "credit_l")],
                                [("솔빛교회 · 빛소망교회 · 함께하는신일교회 · 양떼교회 · 군자대현교회", "credit")],
                                [("안산오륜교회 · 시흥소명학교 · 생명샘교회 · 한국대학생선교회(CCC)", "credit")]],
                 y=710, fin=1.0, fout=0.8, rise=6, spacing=1.5, scrim=0.35, shadow=0.85))
    T.append(Txt(144.8, 149.3, [[("BGM  오소서 진리의 성령님 - 기쁜찬양교회", "src")]],
                 x=W - 70, y=LB + 38, align="right", anchor="right", fin=1.0, fout=0.8, rise=0, blur=2, scrim=0, shadow=0.8))
    return C, T


CLIPS, TEXTS = None, None
EMB = None



# ------------------------------------------------------------------ cinematic finishing
def bloom(frame):
    """Highlight bloom + warm film halation + anamorphic horizontal streaks from small point lights."""
    q = cv2.resize(frame, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
    hl = np.clip((q - 0.74) / 0.26, 0, 1) * q
    b1 = cv2.GaussianBlur(hl, (0, 0), 2.5)
    b2 = cv2.GaussianBlur(hl, (0, 0), 9)
    glow = (b1 * 0.5 + b2 * 0.55) * np.array([0.55, 0.78, 1.0], np.float32)
    # streak sources: only near-clipped point lights in the ceiling band (keeps screen lyrics/text clean)
    pk = np.clip((q.min(axis=2) - 0.93) / 0.07, 0, 1)
    pk = np.clip(pk - cv2.GaussianBlur(pk, (0, 0), 2.0), 0, None)
    yy = (np.arange(H // 4, dtype=np.float32) / (H // 4))[:, None]
    pk *= np.clip((0.42 - yy) / 0.12, 0, 1)
    streak = cv2.GaussianBlur(pk, (0, 0), sigmaX=38, sigmaY=0.6)
    streak = streak[..., None] * np.array([1.0, 0.8, 0.55], np.float32) * 2.2
    add = cv2.resize(glow * 0.33 + streak, (W, H), interpolation=cv2.INTER_LINEAR)
    return frame + add


class Dust:
    """Slow motes floating in the stage light (lit by the image underneath)."""
    def __init__(self, seed=21, n=150, nb=12):
        r = np.random.default_rng(seed)
        self.x0 = r.uniform(0, W, n); self.y0 = r.uniform(0, H, n)
        self.vx = r.uniform(-7, 9, n); self.vy = r.uniform(-6, 3, n)
        self.sw = r.uniform(3, 14, n); self.sf = r.uniform(0.05, 0.25, n); self.ph = r.uniform(0, 6.28, n)
        self.sz = r.uniform(0.6, 2.0, n); self.br = r.uniform(0.25, 0.9, n); self.tw = r.uniform(0.3, 1.2, n)
        self.bx = r.uniform(0, W, nb); self.by = r.uniform(0, H, nb)
        self.bvx = r.uniform(-5, 5, nb); self.bvy = r.uniform(-4, 2, nb)
        self.bs = r.uniform(7, 16, nb); self.bb = r.uniform(0.08, 0.2, nb)

    def render(self, t, inten, frame):
        if inten <= 0.01:
            return None
        lay = np.zeros((H // 2, W // 2), np.float32)
        bok = np.zeros((H // 2, W // 2), np.float32)
        xs = (self.x0 + self.vx * t + self.sw * np.sin(self.sf * 6.28 * t + self.ph)) % W
        ys = (self.y0 + self.vy * t + self.sw * 0.6 * np.cos(self.sf * 5.0 * t + self.ph)) % H
        bs = self.br * (0.6 + 0.4 * np.sin(self.tw * 6.28 * t + self.ph))
        for x, y, sz, b in zip(xs, ys, self.sz, bs):
            cv2.circle(lay, (int(x * 4), int(y * 4)), max(1, int(sz * 4)), float(b), -1, cv2.LINE_AA, shift=3)
        bxs = (self.bx + self.bvx * t) % W
        bys = (self.by + self.bvy * t) % H
        for x, y, sz, b in zip(bxs, bys, self.bs, self.bb):
            cv2.circle(bok, (int(x * 4), int(y * 4)), int(sz * 4), float(b), -1, cv2.LINE_AA, shift=3)
        d = cv2.GaussianBlur(lay, (0, 0), 0.9) + cv2.GaussianBlur(bok, (0, 0), 3.5)
        lum = cv2.resize(frame.mean(axis=2), (W // 2, H // 2), interpolation=cv2.INTER_AREA)
        lum = cv2.GaussianBlur(lum, (0, 0), 12)
        d = d * (0.12 + 1.1 * lum)
        return cv2.resize(d, (W, H), interpolation=cv2.INTER_LINEAR) * inten


def dust_intensity(t):
    pts = [(3.0, 0), (4.0, 0.6), (12.0, 0.6), (12.3, 0), (18.6, 0), (19.6, 0.6), (60.2, 0.6), (61.0, 0),
           (73.0, 0), (74.0, 0.55), (92.6, 0.55), (93.2, 0), (100.6, 0), (101.4, 0.35), (109.8, 0.35),
           (110.4, 0), (116.8, 0), (117.6, 0.3), (128.8, 0.3), (129.4, 0)]
    if t <= pts[0][0] or t >= pts[-1][0]:
        return 0.0
    for (a, va), (b, vb) in zip(pts, pts[1:]):
        if a <= t <= b:
            return va + (vb - va) * ease_io((t - a) / (b - a))
    return 0.0


def chroma_ab(frame):
    out = frame.copy()
    for ch, s in ((2, 1.0016), (0, 0.9984)):
        M = np.float32([[s, 0, (1 - s) * W / 2], [0, s, (1 - s) * H / 2]])
        out[..., ch] = cv2.warpAffine(frame[..., ch], M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    return out


def bar_height(t, t_new):
    h = LB
    if t < 3.1:
        h = H // 2
    elif t < 4.8:
        h = LB + (H / 2 - LB) * (1 - ease_io((t - 3.1) / 1.7))
    if t_new > DUR - 1.2:
        h = max(h, LB + (H / 2 - LB) * ease_io((t_new - (DUR - 1.2)) / 1.15))
    return int(round(h))


DUST = None

WARP_OLD = [0.0, 12.4, 60.4, 95.6, 137.2, 144.3, 147.0, 150.0]
SHIFT = 0.0
WARP_NEW = list(WARP_OLD)


def load_warp(root):
    """Design timeline (old) -> music-locked timeline (new), from music/anchors.json."""
    global WARP_NEW
    fn = os.path.join(root, "music", "anchors.json")
    if not os.path.exists(fn):
        return
    import json
    a = json.load(open(fn))
    global DUR, NF
    DUR = float(a.get("end", 150.0))
    NF = int(round(DUR * FPS))
    lead = float(a.get("outro_lead", 7.24))
    f = a["beat"] * 4 / 3.2           # one montage shot (3.2 s in the design) = one bar
    global WARP_OLD, SHIFT
    ts = float(a.get("t_start", 12.4))
    SHIFT = ts - 12.4
    WARP_OLD = [-SHIFT, 0.0, 12.4, 60.4, 95.6, 137.2, 144.3, 147.0, 150.0]
    WARP_NEW = [0.0, SHIFT, ts, ts + 48.0 * f, a["hit"], a["chord"] - lead, a["chord"], a["chord"] + 2.7, DUR]


def design_time(t_new):
    return float(np.interp(t_new, WARP_NEW, WARP_OLD))


def render_frame(fi):
    t_new = fi / FPS
    t = design_time(t_new)
    frame = np.zeros((H, W, 3), np.float32)
    for c in CLIPS:
        w = c.weight(t)
        if w <= 0:
            continue
        im = c.render(t)
        w = ease_io(w)
        frame = frame * (1 - w) + im * w
    g_tracks(frame, t)
    frame = bloom(frame)
    lk = leak_layer(t)
    if lk is not None:
        frame = 1 - (1 - np.clip(frame, 0, 1)) * (1 - lk)
    e = EMB.render(t_new, ember_intensity(t))
    if e is not None:
        core, glow = e
        frame += glow[..., None] * np.array([0.16, 0.48, 1.0], np.float32) * 1.05
        frame += core[..., None] * np.array([0.62, 0.88, 1.0], np.float32) * 1.3
    dd = DUST.render(t, dust_intensity(t), frame)
    if dd is not None:
        frame += dd[..., None] * np.array([0.80, 0.90, 1.0], np.float32)
    frame *= vignette()
    frame = chroma_ab(frame)
    bh = bar_height(t, t_new)
    frame[:bh] = 0
    frame[H - bh:] = 0
    for tx in TEXTS:                 # all backing gradients first, so none darkens another caption's text
        tx.draw(frame, t, "scrim")
    for tx in TEXTS:
        tx.draw(frame, t, "text")
    g_plan(frame, t)
    if -1.9 < t < 2.75:
        pdv = ease_out((t + 1.8) / 0.9) * env(t, -1.9, 2.75, 0.2, 0.6)
        draw_line(frame, (W / 2 - 170 * pdv, 572), (W / 2 + 170 * pdv, 572), AMBER, 0.85 * pdv, th=2)
    # film grain (luma weighted toward mid-tones)
    lum = frame.mean(axis=2, keepdims=True)
    gw = 0.022 + 0.03 * np.clip(lum * (1 - lum) * 4, 0, 1)
    frame += grain(fi)[..., None] * gw
    # global fade at the very end
    if t_new > DUR - 0.8:
        frame *= max(0.0, (DUR - t_new) / 0.8)
    return np.clip(frame * 255 + 0.5, 0, 255).astype(np.uint8)


def init(root):
    global ROOT, CLIPS, TEXTS, EMB, DUST
    ROOT = root
    DUST = Dust()
    load_warp(root)
    CLIPS, TEXTS = build()
    EMB = Embers(t_start=float(np.interp(91.5, WARP_OLD, WARP_NEW)), t_end=DUR)


def render_range(args):
    root, a, b, out = args
    init(root)
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}",
                          "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "15",
                          "-pix_fmt", "yuv420p", "-x264-params", "keyint=60", out], stdin=subprocess.PIPE)
    for fi in range(a, b):
        p.stdin.write(render_frame(fi).tobytes())
    p.stdin.close()
    p.wait()
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("out")
    ap.add_argument("--preview", default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--range", nargs=2, type=float, default=None)
    a = ap.parse_args()
    if a.preview:
        init(a.root)
        ts = [float(x) for x in a.preview.split(",")]
        ims = [cv2.resize(render_frame(int(round(t * FPS))), (640, 360), interpolation=cv2.INTER_AREA) for t in ts]
        for im, t in zip(ims, ts):
            cv2.putText(im, f"{t:.1f}", (8, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        while len(ims) % 3:
            ims.append(np.zeros_like(ims[0]))
        cv2.imwrite(a.out, np.vstack([np.hstack(ims[i:i + 3]) for i in range(0, len(ims), 3)]),
                    [cv2.IMWRITE_JPEG_QUALITY, 85])
        sys.exit(0)
    from multiprocessing import Pool
    load_warp(a.root)
    f0, f1 = (0, NF) if a.range is None else (int(a.range[0] * FPS), int(a.range[1] * FPS))
    n = a.workers
    step = math.ceil((f1 - f0) / n)
    segs = [(a.root, f0 + i * step, min(f1, f0 + (i + 1) * step), f"{a.out}.part{i}.mp4") for i in range(n)]
    with Pool(n) as pool:
        parts = pool.map(render_range, segs)
    lst = a.out + ".txt"
    with open(lst, "w") as fh:
        for pth in parts:
            fh.write(f"file '{os.path.abspath(pth)}'\n")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", a.out], check=True)
    print("done", a.out)
