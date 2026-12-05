"""Relight dark event photos: local tone mapping that lifts people in front of a bright LED wall,
plus a soft virtual key light on detected faces, then a warm cinematic grade."""
import sys
import cv2
import numpy as np

_FACE = None


def _faces(bgr8):
    global _FACE
    if _FACE is None:
        _FACE = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    g = cv2.cvtColor(bgr8, cv2.COLOR_BGR2GRAY)
    s = 1000.0 / max(g.shape)
    gs = cv2.resize(g, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    gs = cv2.equalizeHist(gs)
    det = _FACE.detectMultiScale(gs, scaleFactor=1.08, minNeighbors=6, minSize=(18, 18))
    return [(x / s, y / s, w / s, h / s) for (x, y, w, h) in det]


def relight(bgr8, strength=1.0, key_light=False, grade=True, wb=0.5, denoise=None, state=None):
    if denoise is None:
        denoise = strength <= 0.95
    if denoise:
        bgr8 = cv2.fastNlMeansDenoisingColored(bgr8, None, 3, 9, 7, 21)
    img = bgr8.astype(np.float32) / 255.0
    lin = np.power(img, 2.2)
    if wb > 0:
        # partial gray-world white balance on mid-tones (fixes green/cyan casts from LED walls)
        lum0 = lin.mean(axis=2)
        m = (lum0 > np.percentile(lum0, 20)) & (lum0 < np.percentile(lum0, 97))
        if state is not None and 'gain' in state:
            gain = state['gain']
        else:
            means = np.array([lin[..., c][m].mean() for c in range(3)])
            gain = means.mean() / np.maximum(means, 1e-6)
            if state is not None:
                state['gain'] = gain
        lin = lin * (1 + (gain - 1) * wb)[None, None, :]
    L = 0.0722 * lin[..., 0] + 0.7152 * lin[..., 1] + 0.2126 * lin[..., 2]
    L = np.maximum(L, 1e-5)
    logL = np.log2(L)

    # edge-aware base layer on a downsampled copy
    h, w = L.shape
    s = 640.0 / max(h, w)
    small = cv2.resize(logL, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    base_s = small.copy()
    for _ in range(2):
        base_s = cv2.bilateralFilter(base_s, d=0, sigmaColor=1.2, sigmaSpace=18)
    base = cv2.resize(base_s, (w, h), interpolation=cv2.INTER_CUBIC)
    detail = logL - base

    # compress base: pull highlights down, push shadows up
    if state is not None and 'hi' in state:
        hi = state['hi']
    else:
        hi = np.percentile(base, 99.5)
        if state is not None:
            state['hi'] = hi
    comp = 0.55 + 0.45 * (1 - strength)
    new_base = (base - hi) * comp + hi - 0.35 * strength
    new_logL = new_base + detail * (1.0 + 0.08 * min(strength, 1.0))

    # virtual key light on faces/bodies (soft elliptical exposure boost)
    if key_light:
        mask = np.zeros((h, w), np.float32)
        for (x, y, fw, fh) in _faces(bgr8):
            cx, cy = x + fw / 2, y + fh * 1.6
            ax, ay = fw * 2.2, fh * 4.0
            yy, xx = np.ogrid[:h, :w]
            d = ((xx - cx) / ax) ** 2 + ((yy - cy) / ay) ** 2
            mask = np.maximum(mask, np.exp(-d * 1.5))
        # only lift where it is dark
        dark = np.clip(1.0 - (np.exp2(base) / np.exp2(hi)) * 3, 0, 1)
        new_logL += 0.55 * strength * mask * dark

    newL = np.exp2(new_logL)
    ratio = newL / L
    out = lin * ratio[..., None]
    # gentle filmic shoulder
    out = out / (1 + out * 0.35) * 1.35
    out = np.power(np.clip(out, 0, 1), 1 / 2.2).astype(np.float32)

    # shadow colour cleanup: neutralise LED/sensor cast, kill chroma noise, desaturate deep shadows
    lab = cv2.cvtColor(out, cv2.COLOR_BGR2LAB)
    Lc, A, B = lab[..., 0], lab[..., 1], lab[..., 2]
    shadow = np.clip((45.0 - Lc) / 30.0, 0, 1)
    sm = shadow > 0.5
    if sm.sum() > 1000:
        A = A - shadow * float(np.median(A[sm]))
        B = B - shadow * float(np.median(B[sm]))
    sig = max(2.0, max(h, w) / 900.0)
    A = A * (1 - shadow) + cv2.GaussianBlur(A, (0, 0), sig) * shadow
    B = B * (1 - shadow) + cv2.GaussianBlur(B, (0, 0), sig) * shadow
    desat = 0.55 + 0.45 * np.clip((Lc - 12.0) / 40.0, 0, 1)
    A = A * desat + shadow * 1.0   # tiny warm push in shadows (skin friendly)
    B = B * desat + shadow * 3.0
    out = cv2.cvtColor(np.dstack([Lc, A, B]).astype(np.float32), cv2.COLOR_LAB2BGR)
    # suppress green spill (exit lights / projected lyrics on backs) in darker areas
    hsv = cv2.cvtColor(np.clip(out, 0, 1), cv2.COLOR_BGR2HSV)  # H in degrees
    H, S, V = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    gmask = np.clip(1 - np.abs(H - 130.0) / 55.0, 0, 1) * np.clip((0.75 - V) / 0.35, 0, 1)
    gmask = cv2.GaussianBlur(gmask, (0, 0), sig)
    S = S * (1 - 0.8 * gmask)
    out = cv2.cvtColor(np.dstack([H, S, V]).astype(np.float32), cv2.COLOR_HSV2BGR)

    if grade:
        # lift blacks slightly, warm mids/highlights, cool shadows (subtle teal/amber)
        lum = out.mean(axis=2, keepdims=True)
        sh = np.clip(1 - lum * 2, 0, 1)
        hl = np.clip(lum * 2 - 1, 0, 1)
        out = out + sh * np.array([0.010, 0.002, -0.004]) + hl * np.array([-0.022, -0.002, 0.024])  # BGR
        out = out * 0.96 + 0.025
        # saturation trim (LED walls go cyan) then slight contrast S-curve
        g = out.mean(axis=2, keepdims=True)
        out = g + (out - g) * 0.92
        out = np.clip(out, 0, 1)
        out = out + 0.06 * np.sin((out - 0.5) * np.pi) * (0.5 - np.abs(out - 0.5))
    return np.clip(out * 255 + 0.5, 0, 255).astype(np.uint8)


if __name__ == "__main__":
    src, dst = sys.argv[1], sys.argv[2]
    st = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    im = cv2.imread(src)
    cv2.imwrite(dst, relight(im, st), [cv2.IMWRITE_JPEG_QUALITY, 94])
