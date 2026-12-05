"""v3 music: natural, grand, stage-oriented. No synthetic FX.

usage: python3 music_mix3.py ROOT SOURCE OUT.wav
  SOURCE = path to an instrumental wav (separated MR) or the literal word 'full' (original mp3, choir kept)

- MR: bass up, highs softened, natural hall reverb, mono lows (<120 Hz), gentle glue, cinematic level arc
- live worship sound from the night: natural EQ only, ends on Bm/D chords and crossfades into the MR intro (D major)
- short natural-sound breaks under the two worship video clips (MR dips under them)
- master: -16 LUFS integrated, true peak <= -2 dBTP
Edit points / anchors are the same as music_mix2 (so the video timeline does not move)."""
import sys, os, json, subprocess
import numpy as np
import soundfile as sf
from scipy import signal
from scipy.ndimage import minimum_filter1d, uniform_filter1d
import pyloudnorm as pyln

ROOT, SOURCE, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path.insert(0, os.path.join(ROOT, "tools"))
import score as sc  # make_ir only

SR = 48000
N = int(185.0 * SR)          # working length; trimmed to END at the end
t = np.arange(N) / SR


def load48(path):
    if path.lower().endswith((".mp3", ".mov", ".m4a")):
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"],
                             capture_output=True).stdout
        return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)
    x, sr = sf.read(path, always_2d=True)
    if sr != SR:
        from math import gcd
        g = gcd(SR, sr)
        x = signal.resample_poly(x, SR // g, sr // g, axis=0)
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x.astype(np.float64)


def biquad(kind, f0, gain_db=0.0, q=0.707):
    A = 10 ** (gain_db / 40); w0 = 2 * np.pi * f0 / SR; al = np.sin(w0) / (2 * q); c = np.cos(w0)
    if kind == "peak":
        b = [1 + al * A, -2 * c, 1 - al * A]; a = [1 + al / A, -2 * c, 1 - al / A]
    elif kind == "lowshelf":
        sA = 2 * np.sqrt(A) * al
        b = [A * ((A + 1) - (A - 1) * c + sA), 2 * A * ((A - 1) - (A + 1) * c), A * ((A + 1) - (A - 1) * c - sA)]
        a = [(A + 1) + (A - 1) * c + sA, -2 * ((A - 1) + (A + 1) * c), (A + 1) + (A - 1) * c - sA]
    else:  # highshelf
        sA = 2 * np.sqrt(A) * al
        b = [A * ((A + 1) + (A - 1) * c + sA), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - sA)]
        a = [(A + 1) - (A - 1) * c + sA, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - sA]
    return np.array(b) / a[0], np.array(a) / a[0]


def eq(x, bands):
    for band in bands:
        b, a = biquad(*band)
        x = signal.lfilter(b, a, x, axis=0)
    return x


def hp(x, f, order=4):
    return signal.sosfilt(signal.butter(order, f / (SR / 2), "high", output="sos"), x, axis=0)


def lp(x, f, order=4):
    return signal.sosfilt(signal.butter(order, f / (SR / 2), "low", output="sos"), x, axis=0)


def smooth_env(p, win):
    return uniform_filter1d(p, size=max(1, int(win * SR)), mode="nearest")


def smooth_sym(g, half):
    return uniform_filter1d(g, size=2 * int(half * SR) + 1, mode="nearest")


def glue(x, thr_db=-21, ratio=1.6, win=0.08):
    lvl = 10 * np.log10(smooth_env((x ** 2).mean(axis=1), win) + 1e-12)
    gr = -np.maximum(lvl - thr_db, 0) * (1 - 1 / ratio)
    gr = smooth_sym(gr, 0.15)
    return x * (10 ** (gr / 20))[:, None]


def tp_limit(x, ceiling_db=-2.0):
    ceil = 10 ** (ceiling_db / 20)
    up = signal.resample_poly(np.abs(x).max(axis=1), 4, 1)
    pk = up.reshape(-1, 4).max(axis=1)[: len(x)]
    need = np.minimum(1.0, ceil / np.maximum(pk, 1e-9))
    g = minimum_filter1d(need, size=2 * int(0.006 * SR) + 1)
    g2 = smooth_sym(g, 0.06)
    return x * np.minimum(g2, g)[:, None]


def place(buf, x, at, fin=0.0, fout=0.0, gain=1.0):
    i = int(round(at * SR))
    if i < 0:
        x = x[-i:]; i = 0
    n = min(len(x), len(buf) - i)
    if n <= 0:
        return
    seg = x[:n] * gain
    if fin > 0:
        k = min(n, int(fin * SR)); seg[:k] *= np.sin(np.linspace(0, np.pi / 2, k))[:, None]
    if fout > 0:
        k = min(n, int(fout * SR)); seg[-k:] *= np.cos(np.linspace(0, np.pi / 2, k))[:, None]
    buf[i:i + n] += seg


def convolve(x, ir):
    return np.stack([signal.fftconvolve(x[:, c], ir[:, c])[: len(x)] for c in range(2)], axis=1)


# ------------------------------------------------------------------ source
# SOURCE: 'full' (original, choir kept) | path to instrumental wav | 'hybrid:<inst.wav>:<t0>:<t1>'
#         hybrid = instrumental until film time t0, linear crossfade to the original by t1 (inside the
#         choir-free bridge, where both are nearly identical), original afterwards.
ir_hall = sc.make_ir(2.8, 3.6, predelay=0.028, damp_hz=4500)
HYB = None
if SOURCE == "full":
    srcs = {"full": load48(os.path.join(ROOT, "music", "ososo.mp3"))}
    choir = True
elif SOURCE.startswith("hybrid:"):
    _, ipath, h0, h1 = SOURCE.split(":")
    HYB = (float(h0), float(h1))
    srcs = {"mr": load48(ipath), "full": load48(os.path.join(ROOT, "music", "ososo.mp3"))}
    choir = "hybrid"
else:
    srcs = {"mr": load48(SOURCE)}
    choir = False


def tone(src):
    """warm, big, soft top"""
    x = hp(src, 32, 4)
    x = eq(x, [("peak", 68, 3.0, 0.9), ("lowshelf", 140, 6.0, 0.7), ("peak", 320, -1.5, 0.9), ("peak", 900, -2.5, 0.6),
               ("peak", 2800, -1.0, 0.8), ("highshelf", 5500, -3.0, 0.7)])
    x = lp(x, 13500, 4)
    mid = (x[:, 0] + x[:, 1]) / 2
    side = hp((x[:, 0] - x[:, 1]) / 2, 120, 4) * 1.10        # mono lows for the PA, slight width above
    x = np.stack([mid + side, mid - side], axis=1)
    wet = convolve(x, ir_hall)
    wet = lp(hp(wet, 180, 2), 7000, 2)
    x = x * 0.9 + wet * 0.24
    return glue(x, thr_db=-22, ratio=1.5)


songs = {k: tone(v) for k, v in srcs.items()}

# ------------------------------------------------------------------ edit (same joins as v2)
bt = np.load(os.path.join(ROOT, "music", "beats.npy"))
nb = lambda tt: float(bt[np.argmin(np.abs(bt - tt))])
i0 = int(np.argmin(np.abs(bt - 4.5)))
S0 = float(bt[i0 + 16])
P1_END, B_IN, HIT = nb(71.13), nb(119.39), nb(146.60)
CHORD, END_SONG = 207.96, 217.45
SHIFT = 3.7                                    # opening title card added before the footage
T_START = 12.4 + SHIFT
v_p1 = T_START + (P1_END - S0)
v_hit = v_p1 + (HIT - B_IN)
v_chord = v_hit + (CHORD - HIT)                # no cut in the final chorus: the song runs to its natural end
END = v_chord + (END_SONG - CHORD) + 2.2       # last chord + hall tail
XF, PRE = 0.10, 0.035
JXF = 0.25                                     # softer join verse -> chorus end
PREROLL = 0.9                                  # MR enters ~11.5 s and rises slowly under the live sound
RISE = 5.5
def edit(song):
    seg = lambda a, b: song[int(a * SR): int(b * SR)].copy()
    out = np.zeros((N, 2))
    place(out, seg(S0 - PREROLL, P1_END - PRE + JXF / 2), T_START - PREROLL, fin=0.0, fout=JXF)
    k = int(RISE * SR); i = int((T_START - PREROLL) * SR)
    out[i:i + k] *= (np.sin(np.linspace(0, np.pi / 2, k)) ** 2)[:, None]
    place(out, seg(B_IN - PRE - JXF / 2, HIT - PRE + XF), v_p1 - PRE - JXF / 2, fin=JXF, fout=XF)
    place(out, seg(HIT - PRE, END_SONG), v_hit - PRE, fin=XF)
    return out


eds = {k: edit(v) for k, v in songs.items()}
if HYB:
    w = np.clip((t - HYB[0]) / (HYB[1] - HYB[0]), 0, 1)[:, None]
    mus = eds["mr"] * (1 - w) + eds["full"] * w
else:
    mus = next(iter(eds.values()))
# ending: the recording stops on the held chord, so ease it out over its last 4 s and let the hall carry the tail
v_send = v_chord + (END_SONG - CHORD)
fo0 = v_send - 4.0
mus *= np.where(t < fo0, 1.0, np.cos(np.clip((t - fo0) / 4.0, 0, 1) * np.pi / 2))[:, None]
i_t = int((v_chord + 2.0) * SR)
mus[i_t:] += lp(convolve(mus[i_t:], ir_hall), 6000, 2) * 0.22

# design->film time for the visual moments the mix reacts to (same warp as render.py)
beat = float(np.median(np.diff(bt)))
f = beat * 4 / 3.2
WO = [-SHIFT, 0.0, 12.4, 60.4, 95.6, 137.2, 144.3, 147.0, 150.0]
WN = [0.0, SHIFT, T_START, T_START + 48.0 * f, v_hit, v_chord - 8.5, v_chord, v_chord + 2.7, END]
film = lambda old: float(np.interp(old, WO, WN))
vB0, vB1 = film(31.6), film(35.4)
vC0, vC1 = film(41.2), film(45.0)

# ------------------------------------------------------------------ cinematic level arc (gentle, no pumping)
p = smooth_env((mus ** 2).mean(axis=1), 2.0)
meas = 10 * np.log10(p + 1e-12)
if choir is True:
    pts = [(0, -25), (T_START, -24), (40, -22.5), (v_p1, -21.5), (v_p1 + 4, -25.5), (v_hit - 8, -24.5),
           (v_hit, -18.0), (v_chord, -17.5), (END, -18.5)]
    amt, lim = 0.5, 5
elif choir == "hybrid":
    pts = [(0, -25), (T_START, -24.5), (40, -23.0), (v_p1, -22.0), (v_p1 + 4, -26.0), (v_hit - 8, -25.0),
           (v_hit, -18.0), (v_chord, -17.5), (END, -18.5)]
    gain_amt = np.where(t < HYB[1], 0.9, 0.5)
    amt, lim = gain_amt, np.where(t < HYB[1], 11, 5)
else:
    pts = [(0, -25), (T_START, -24.5), (40, -23.0), (v_p1, -22.0), (v_p1 + 4, -26.0), (v_hit - 8, -25.0),
           (v_hit, -18.0), (v_chord, -17.5), (END, -18.5)]
    amt, lim = 0.9, 11
tgt = np.interp(t, *zip(*pts))
g = np.where(meas > -60, np.clip((tgt - meas) * amt, -lim, lim), 0.0)
g = smooth_sym(g, 2.0)
# dip the score under the natural-sound breaks
for a, b in ((vB0, vB1), (vC0, vC1)):
    g += -3.0 * np.clip(np.minimum((t - a) / 0.8, (b - t) / 0.8), 0, 1)
mus *= (10 ** (g / 20))[:, None]

# ------------------------------------------------------------------ live sound from the night
mov = os.path.join(ROOT, "mov", "IMG_2468.MOV")
live_all = load48(mov)


def live_proc(x):
    x = hp(x, 75, 4)
    x = eq(x, [("peak", 220, -2.0, 0.8), ("peak", 3200, -2.0, 0.9), ("highshelf", 8000, -2.0, 0.7)])
    x = x * 0.88 + lp(convolve(x, ir_hall), 6000, 2) * 0.18
    return x


LS = 32.0 - (12.0 + SHIFT)                    # live window start: overlap with the MR falls on Bm/Em chords (MOV 0:32-0:38)
L_END = 17.8 + SHIFT
live = live_proc(live_all[int(LS * SR): int((LS + L_END) * SR)].copy())
live *= 10 ** (-25.5 / 20) / np.sqrt((live[int(2 * SR):int(10 * SR)] ** 2).mean())
nl = len(live)
tl = np.arange(nl) / SR
env_l = np.clip(tl / 1.6, 0, 1) ** 1.2
LX = 12.0 + SHIFT
env_l *= np.where(tl < LX, 1.0, np.cos(np.clip((tl - LX) / (L_END - LX), 0, 1) * np.pi / 2) ** 1.4)
live *= env_l[:, None]
mix = mus.copy()
mix[:nl] += live

# natural-sound breaks under the worship clips (G / D chord passages of the live recording)
for (a, b), src_t in (((vB0, vB1), 40.0), ((vC0, vC1), 18.0)):
    d = b - a
    nat = live_proc(live_all[int(src_t * SR): int((src_t + d) * SR)].copy())
    nat = lp(nat, 6500, 2)
    nat *= 10 ** (-27.0 / 20) / np.sqrt((nat ** 2).mean() + 1e-12)
    place(mix, nat, a, fin=0.9, fout=0.9)

# ------------------------------------------------------------------ master (stage)
mix = mix[: int(END * SR)]
mix = hp(mix, 30, 4)
meter = pyln.Meter(SR)
for _ in range(2):
    L = meter.integrated_loudness(mix)
    mix *= 10 ** ((-16.0 - L) / 20)
    mix = tp_limit(mix, -2.0)
sf.write(OUT, mix.astype(np.float32), SR, subtype="FLOAT")
corr = np.corrcoef(mix[:, 0], mix[:, 1])[0, 1]
print(f"{os.path.basename(OUT)}: {meter.integrated_loudness(mix):.1f} LUFS, peak {20*np.log10(np.abs(mix).max()):.2f} dBFS, "
      f"corr {corr:.2f}, hit {v_hit:.2f}, chord {v_chord:.2f}, vB {vB0:.1f}-{vB1:.1f}, vC {vC0:.1f}-{vC1:.1f}")
json.dump({"beat": beat, "hit": v_hit, "chord": v_chord, "end": END, "outro_lead": 8.5, "t_start": T_START},
          open(os.path.join(ROOT, "music", "anchors.json"), "w"), indent=1)
print(f"END {END:.2f} s")
