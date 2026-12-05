"""Edit + cinematic, stage-oriented mix of 「오소서 진리의 성령님」 (orchestra, vocals removed) for the 150 s film.

usage: python3 music_mix2.py ROOT
reads  ROOT/music/sep/htdemucs/ososo/{drums,bass,other,vocals}.wav, ROOT/music/beats.npy, ROOT/mov/IMG_2468.MOV
writes ROOT/audio/final_mix_v2.wav, ROOT/music/anchors.json

Stage (venue PA) targets: lows mono below 160 Hz, sub-rumble cut, moderate width, -16 LUFS integrated,
true peak <= -2 dBTP, LRA kept musical (no heavy squashing)."""
import sys, os, json, subprocess
import numpy as np
import soundfile as sf
from scipy import signal
import pyloudnorm as pyln

ROOT = sys.argv[1]
sys.path.insert(0, os.path.join(ROOT, "tools"))
import score as sc  # boom / reverse_swell / riser / make_ir (48 kHz)

SR = 48000
DUR = 150.0
N = int(SR * DUR)
STEM = os.path.join(ROOT, "music", "sep", "htdemucs", "ososo")


# ------------------------------------------------------------------ helpers
def load48(path):
    x, sr = sf.read(path, always_2d=True)
    if sr != SR:
        from math import gcd
        g = gcd(SR, sr)
        x = signal.resample_poly(x, SR // g, sr // g, axis=0)
    return x.astype(np.float64)


def biquad(kind, f0, gain_db=0.0, q=0.707):
    A = 10 ** (gain_db / 40)
    w0 = 2 * np.pi * f0 / SR
    al = np.sin(w0) / (2 * q)
    c = np.cos(w0)
    if kind == "peak":
        b = [1 + al * A, -2 * c, 1 - al * A]; a = [1 + al / A, -2 * c, 1 - al / A]
    elif kind == "lowshelf":
        sA = 2 * np.sqrt(A) * al
        b = [A * ((A + 1) - (A - 1) * c + sA), 2 * A * ((A - 1) - (A + 1) * c), A * ((A + 1) - (A - 1) * c - sA)]
        a = [(A + 1) + (A - 1) * c + sA, -2 * ((A - 1) + (A + 1) * c), (A + 1) + (A - 1) * c - sA]
    elif kind == "highshelf":
        sA = 2 * np.sqrt(A) * al
        b = [A * ((A + 1) + (A - 1) * c + sA), -2 * A * ((A - 1) + (A + 1) * c), A * ((A + 1) + (A - 1) * c - sA)]
        a = [(A + 1) - (A - 1) * c + sA, 2 * ((A - 1) - (A + 1) * c), (A + 1) - (A - 1) * c - sA]
    b = np.array(b) / a[0]; a = np.array(a) / a[0]
    return b, a


def eq(x, bands):
    for band in bands:
        b, a = biquad(*band)
        x = signal.lfilter(b, a, x, axis=0)
    return x


def hp(x, f, order=4):
    return signal.sosfilt(signal.butter(order, f / (SR / 2), "high", output="sos"), x, axis=0)


def lp(x, f, order=4):
    return signal.sosfilt(signal.butter(order, f / (SR / 2), "low", output="sos"), x, axis=0)


def env_follow(x, att, rel):
    a1 = np.exp(-1 / (att * SR)); r1 = np.exp(-1 / (rel * SR))
    y = np.zeros_like(x)
    prev = 0.0
    # block-wise for speed: run on decimated signal then upsample
    dec = 48
    xd = x[::dec]
    yd = np.zeros_like(xd)
    a1d, r1d = a1 ** dec, r1 ** dec
    for i, v in enumerate(xd):
        prev = (a1d if v > prev else r1d) * prev + (1 - (a1d if v > prev else r1d)) * v
        yd[i] = prev
    y = np.interp(np.arange(len(x)), np.arange(len(xd)) * dec, yd)
    return y


def glue_comp(x, thr_db=-20, ratio=1.8, att=0.03, rel=0.25, makeup_db=0.0):
    det = np.sqrt(env_follow((x ** 2).mean(axis=1), att, rel) + 1e-12)
    lvl = 20 * np.log10(det + 1e-12)
    over = np.maximum(lvl - thr_db, 0)
    gr = -over * (1 - 1 / ratio)
    g = 10 ** ((gr + makeup_db) / 20)
    return x * g[:, None]


def true_peak_limit(x, ceiling_db=-2.0, look=0.005, rel=0.08):
    ceil = 10 ** (ceiling_db / 20)
    up = signal.resample_poly(np.abs(x).max(axis=1), 4, 1)
    pk = up.reshape(-1, 4).max(axis=1)[: len(x)]
    need = np.minimum(1.0, ceil / np.maximum(pk, 1e-9))
    w = int(look * SR)
    # lookahead: min over the next w samples
    from scipy.ndimage import minimum_filter1d
    g = minimum_filter1d(need, size=2 * w + 1, origin=0)
    # smooth release
    r1 = np.exp(-1 / (rel * SR))
    dec = 16
    gd = g[::dec].copy()
    for i in range(1, len(gd)):
        gd[i] = min(gd[i], gd[i - 1] * r1 ** dec + (1 - r1 ** dec) * gd[i])
    g2 = np.interp(np.arange(len(g)), np.arange(len(gd)) * dec, gd)
    g2 = np.minimum(g2, g)
    return x * g2[:, None]


def place(buf, x, t, fade_in=0.0, fade_out=0.0, gain=1.0):
    i = int(round(t * SR))
    n = min(len(x), N - i)
    if n <= 0:
        return
    seg = x[:n] * gain
    if fade_in > 0:
        k = min(n, int(fade_in * SR))
        seg[:k] *= np.sin(np.linspace(0, np.pi / 2, k)) [:, None]
    if fade_out > 0:
        k = min(n, int(fade_out * SR))
        seg[-k:] *= np.cos(np.linspace(0, np.pi / 2, k))[:, None]
    buf[i:i + n] += seg


# ------------------------------------------------------------------ 1. instrumental from stems
stems = {k: load48(os.path.join(STEM, k + ".wav")) for k in ("drums", "bass", "other", "vocals")}
full = sum(stems.values())
inst = stems["drums"] + stems["bass"] + stems["other"]
rv = np.sqrt((stems["vocals"] ** 2).mean()); ri = np.sqrt((inst ** 2).mean())
print(f"vocals rms {20*np.log10(rv):.1f} dB, instrumental rms {20*np.log10(ri):.1f} dB")

# vocal-bleed cleanup: demucs leaves faint breathy residue in 'other'; a gentle upward expander on the
# 1-5 kHz band would be overkill, so keep it simple and let reverb/eq smooth it.

# ------------------------------------------------------------------ 2. restoration / enhancement
x = hp(inst, 30, 4)
# bandwidth extension: mp3 was band-limited ~11.8 kHz -> synthesise gentle 'air' from 5.5-11 kHz content
band = signal.sosfilt(signal.butter(4, [5500 / (SR / 2), 11000 / (SR / 2)], "band", output="sos"), x, axis=0)
air = hp(np.tanh(band * 6.0) / 6.0, 11000, 6)
x = x + air * 0.55
# tonal EQ for a big room: a little warmth, less mud/boxiness, clear strings, soft top
x = eq(x, [("lowshelf", 95, 1.0, 0.7), ("peak", 280, -2.0, 0.9), ("peak", 520, -1.0, 1.2),
           ("peak", 3000, 1.2, 0.8), ("highshelf", 9500, 1.5, 0.7)])
# M/S: mono lows (<160 Hz) for PA, subtle widening above
mid = (x[:, 0] + x[:, 1]) / 2
side = (x[:, 0] - x[:, 1]) / 2
side = hp(side, 160, 4) * 1.18
x = np.stack([mid + side, mid - side], axis=1)
# hall: short pre-delay, 2.6 s tail, damped highs; keeps codec/separation artefacts out of focus
ir = sc.make_ir(2.6, 3.2, predelay=0.032, damp_hz=5500)
wet = np.stack([signal.fftconvolve(x[:, c], ir[:, c])[: len(x)] for c in range(2)], axis=1)
wet = hp(wet, 220, 2)
x = x * 0.92 + wet * 0.20
x = glue_comp(x, thr_db=-22, ratio=1.7, att=0.03, rel=0.3)
song = x

# ------------------------------------------------------------------ 3. edit to the film
bt = np.load(os.path.join(ROOT, "music", "beats.npy"))
beat = float(np.median(np.diff(bt)))


def nb(t):
    return float(bt[np.argmin(np.abs(bt - t))])


i0 = int(np.argmin(np.abs(bt - 4.5)))
S0 = float(bt[i0 + 16])               # bar 5 of the intro (skip first 4 bars)
P1_END = nb(71.13)                    # end of verse, just before the chorus
B_IN = nb(119.39)                     # chorus final line -> hush -> bridge build
HIT = nb(146.60)                      # final chorus downbeat (big hit)
CUT_A, CUT_B = nb(153.83), nb(165.79) # 16-beat repeat removed in the final chorus
CHORD = 207.96                        # last chord onset
END_SONG = 217.45

T_START = 12.4
v_p1_end = T_START + (P1_END - S0)
v_hit = v_p1_end + (HIT - B_IN)
v_cut = v_hit + (CUT_A - HIT)
v_chord = v_cut + (CHORD - CUT_B)
print(f"S0 {S0:.2f}  part1 -> {v_p1_end:.2f}  hit {v_hit:.2f}  cut {v_cut:.2f}  chord {v_chord:.2f}")

XF = 0.10   # crossfade length at joins (s)
PRE = 0.035 # join slightly before the beat so the next attack is intact


def seg(a, b):
    return song[int((a) * SR): int((b) * SR)].copy()


mus = np.zeros((N, 2))
place(mus, seg(S0 - 0.02, P1_END - PRE + XF), T_START - 0.02, fade_in=0.35, fade_out=XF)
place(mus, seg(B_IN - PRE, HIT - PRE + XF), v_p1_end - PRE, fade_in=XF, fade_out=XF)
place(mus, seg(HIT - PRE, CUT_A - PRE + XF), v_hit - PRE, fade_in=XF, fade_out=XF)
tail = seg(CUT_B - PRE, END_SONG)
place(mus, tail, v_cut - PRE, fade_in=XF)
# end: let the last chord ring, equal-power fade to silence at 150 s
fo0, fo1 = 147.2, 149.95
t = np.arange(N) / SR
fade = np.where(t < fo0, 1.0, np.cos(np.clip((t - fo0) / (fo1 - fo0), 0, 1) * np.pi / 2))
mus *= fade[:, None]

# section leveling toward a cinematic arc (target short-term RMS, dBFS, pre-master).
# Without the choir the final chorus is the quietest part of the orchestra, so it is lifted here.
def short_rms_db(x, win=2.0):
    p = (x ** 2).mean(axis=1)
    k = int(win * SR)
    c = np.convolve(p, np.ones(k) / k, mode="same")
    return 10 * np.log10(c + 1e-12)
meas = short_rms_db(mus)
tgt_pts = [(0, -26), (T_START, -26), (24.0, -24.5), (40.0, -23.5), (v_p1_end - 0.5, -23.0), (v_p1_end + 3.0, -22.0),
           (v_p1_end + 4.0, -27.5), (v_hit - 9.0, -26.5), (v_hit - 0.3, -20.0), (v_hit, -15.5), (v_hit + 4.0, -16.5),
           (v_chord - 2.0, -16.5), (v_chord, -16.0), (150, -17.0)]
tt_, gg_ = zip(*tgt_pts)
tgt = np.interp(t, tt_, gg_)
active = meas > -60
gain_db = np.where(active, np.clip((tgt - meas) * 0.85, -8, 13), 0.0)
k = int(1.5 * SR)
gain_db = np.convolve(np.pad(gain_db, (k, k), mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="same")[k:-k]
mus *= (10 ** (gain_db / 20))[:, None]
mus = glue_comp(mus, thr_db=-22, ratio=1.6, att=0.04, rel=0.4)

# ------------------------------------------------------------------ 4. cinematic sound design (subtle)
fx = np.zeros((N, 2))
sc.stereo_add(fx, sc.boom(0.9, 4.0), v_hit, 0.0)                        # sub impact under the hit
sc.stereo_add(fx, sc.reverse_swell([50, 57, 62, 66], 2.2, 0.55), v_hit - 2.2, 0.0)  # D major swell (song key)
sc.stereo_add(fx, sc.riser(3.0, 0.07, 300, 6000), v_hit - 3.0, 0.0)
sc.stereo_add(fx, sc.boom(0.35, 3.0), v_p1_end + (123.0 - B_IN), 0.0)   # soft low 'breath' at the hush
fx = hp(fx, 32, 4)
ir2 = sc.make_ir(2.2, 3.0, damp_hz=5000)
fx = fx * 0.8 + np.stack([signal.fftconvolve(fx[:, c], ir2[:, c])[:N] for c in range(2)], axis=1) * 0.25

# ------------------------------------------------------------------ 5. live worship intro (from the night)
raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", "0", "-i", os.path.join(ROOT, "mov", "IMG_2468.MOV"),
                      "-t", "12.4", "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True).stdout
live = np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)
n = len(live)
tl = np.arange(n) / SR
out = np.zeros_like(live); zi = np.zeros((2, 2)); blk = 512
for s0 in range(0, n, blk):
    p = np.clip((s0 / SR - 0.5) / 2.9, 0, 1)
    fc = 500 * (11000 / 500) ** (p ** 1.3)
    b, a = signal.butter(2, fc / (SR / 2))
    out[s0:s0 + blk], zi = signal.lfilter(b, a, live[s0:s0 + blk], axis=0, zi=zi)
live = hp(out, 80, 4)
live = eq(live, [("peak", 250, -2.5, 0.8), ("peak", 2500, -1.5, 1.0)])   # phone-mic boxiness / harshness
live = np.stack([signal.fftconvolve(live[:, c], ir[:, c])[:n] for c in range(2)], axis=1) * 0.25 + live * 0.9
live *= 10 ** (-26.0 / 20) / np.sqrt((live[int(2*SR):] ** 2).mean())
env_l = np.clip(tl / 1.8, 0, 1) ** 1.5 * (1 - 0.35 * np.clip((tl - 8.0) / 1.5, 0, 1)) * np.clip((12.25 - tl) / 0.12, 0, 1)
live *= env_l[:, None]
# room tone bed under the cold open (unpitched)
rt = hp(lp(np.random.default_rng(5).standard_normal((n, 2)), 900, 2), 120, 2) * 0.004 * env_l[:, None]

mix = mus + fx
mix[:n] += live + rt

# ------------------------------------------------------------------ 6. master for stage playback
mix = hp(mix, 28, 4)
meter = pyln.Meter(SR)
L = meter.integrated_loudness(mix)
mix *= 10 ** ((-16.0 - L) / 20)
mix = true_peak_limit(mix, -2.0)
L2 = meter.integrated_loudness(mix)
mix *= 10 ** ((-16.0 - L2) / 20)
mix = true_peak_limit(mix, -2.0)
os.makedirs(os.path.join(ROOT, "audio"), exist_ok=True)
sf.write(os.path.join(ROOT, "audio", "final_mix_v2.wav"), mix.astype(np.float32), SR, subtype="FLOAT")
corr = np.corrcoef(mix[:, 0], mix[:, 1])[0, 1]
print(f"integrated {meter.integrated_loudness(mix):.1f} LUFS, sample peak {20*np.log10(np.abs(mix).max()):.2f} dBFS, L/R corr {corr:.2f}")
json.dump({"beat": beat, "s0": S0, "p1_end": v_p1_end, "hit": v_hit, "chord": v_chord,
           "hush": v_p1_end + (123.0 - B_IN)}, open(os.path.join(ROOT, "music", "anchors.json"), "w"), indent=1)
print("anchors written")
