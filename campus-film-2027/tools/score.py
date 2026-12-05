"""Procedural cinematic score for the 2026->2027 campus ministry film (150 s, D major, 75 BPM).
Bar grid: music starts at T0 = 12.4 s, one bar = 3.2 s; bar k starts at 12.4 + 3.2k (k = 0..42, ends 150.0).
Writes a 48 kHz stereo float WAV."""
import sys
import numpy as np
import soundfile as sf
from scipy import signal

SR = 48000
DUR = 150.0
N = int(SR * DUR)
T0, BAR, BEAT = 12.4, 3.2, 0.8
rng = np.random.default_rng(7)


def bt(k, beat=0.0):
    return T0 + BAR * k + BEAT * beat


def mtof(m):
    return 440.0 * 2 ** ((m - 69) / 12.0)


def stereo_add(buf, x, t, pan=0.0, gain=1.0):
    """x mono or (n,2); pan -1..1 (constant power)."""
    i = int(round(t * SR))
    if i >= N:
        return
    if x.ndim == 1:
        a = np.pi / 4 * (pan + 1)
        x = np.stack([x * np.cos(a), x * np.sin(a)], axis=1) * np.sqrt(2)
    n = min(len(x), N - i)
    if i < 0:
        x = x[-i:]
        n = min(len(x), N)
        i = 0
    buf[i:i + n] += x[:n] * gain


# ---------------------------------------------------------------- instruments
def piano(m, vel=0.7, dur=2.0):
    f0 = mtof(m)
    length = min(9.0, 2.5 + 5.0 * (60 / max(m, 30)) ** 2) + 0.4
    n = int(length * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    B = 0.00035 * (f0 / 261.6) ** 0.5
    bright = 0.6 + 0.8 * vel
    for k in range(1, 16):
        fk = k * f0 * np.sqrt(1 + B * k * k)
        if fk > 11000:
            break
        amp = (1.0 / k ** (1.55 - 0.35 * bright)) * (1 if k == 1 else 0.85)
        t60 = (length - 0.4) / (1 + 0.22 * (k - 1)) * (1.0 if m < 72 else 0.75)
        fast = np.exp(-6.9 * t / (t60 * 0.18)) * 0.45 + 0.55 * np.exp(-6.9 * t / t60)
        for det in (-0.9, 0.9):  # two strings, slight beating
            f = fk * 2 ** (det / 1200)
            out += amp * fast * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28))
    # damper release after note duration
    rel = np.ones(n)
    ri = int(dur * SR)
    if ri < n:
        rel[ri:] = np.exp(-(np.arange(n - ri) / SR) / 0.35)
    att = np.clip(t / 0.004, 0, 1)
    hammer = rng.standard_normal(n) * np.exp(-t / 0.006) * 0.03 * vel
    hammer = signal.lfilter(*signal.butter(2, min(0.99, f0 * 6 / (SR / 2))), hammer)
    x = (out * att * rel + hammer) * vel ** 1.4
    # soft lowpass that follows velocity (felt-piano tone)
    cut = min(0.95, (1800 + 5000 * vel) / (SR / 2))
    x = signal.lfilter(*signal.butter(1, cut), x)
    return x * 0.12


def polyblep_saw(freq, n, phase0):
    dt = freq / SR
    ph = (phase0 + np.cumsum(np.full(n, dt))) % 1.0
    y = 2 * ph - 1
    # polyBLEP correction
    m1 = ph < dt
    tt = ph[m1] / dt
    y[m1] -= tt + tt - tt * tt - 1
    m2 = ph > 1 - dt
    tt = (ph[m2] - 1) / dt
    y[m2] -= tt * tt + tt + tt + 1
    return y


def pad_chord(notes, t0, t1, level=0.5, cutoff=1400, attack=1.4, release=2.2, voices=6, spread=14,
              vibrato=0.0):
    dur = t1 - t0 + release
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros((n, 2))
    env = np.clip(t / attack, 0, 1) ** 1.5
    hold = t1 - t0
    env = np.where(t > hold, env * np.exp(-(t - hold) / (release / 3.0)), env)
    for m in notes:
        f = mtof(m)
        for v in range(voices):
            det = (v - (voices - 1) / 2) / ((voices - 1) / 2) * spread
            ff = f * 2 ** (det / 1200)
            if vibrato:
                ff = ff * (1 + vibrato * np.sin(2 * np.pi * (4.8 + 0.3 * v) * t + v))
                ph = np.cumsum(ff / SR) + rng.uniform()
                y = 2 * (ph % 1.0) - 1
            else:
                y = polyblep_saw(ff, n, rng.uniform())
            pan = (v / (voices - 1)) * 1.6 - 0.8
            a = np.pi / 4 * (pan + 1)
            out[:, 0] += y * np.cos(a)
            out[:, 1] += y * np.sin(a)
    b, a = signal.butter(2, cutoff / (SR / 2))
    out = signal.lfilter(b, a, out, axis=0)
    out = signal.lfilter(b, a, out, axis=0)
    return out * env[:, None] * level / (len(notes) * voices) * 2.2


def pluck(m, vel=0.6, decay=0.22):
    f = mtof(m)
    n = int(0.9 * SR)
    t = np.arange(n) / SR
    y = polyblep_saw(f, n, 0.0) + 0.6 * polyblep_saw(f * 1.004, n, 0.3)
    env = np.exp(-t / decay) * np.clip(t / 0.003, 0, 1)
    # filter envelope: crude by blending a strongly-lowpassed copy
    lo = signal.lfilter(*signal.butter(2, 300 / (SR / 2)), y)
    hi = signal.lfilter(*signal.butter(2, 2400 / (SR / 2)), y)
    fe = np.exp(-t / 0.08)
    return (lo * (1 - fe) + hi * fe) * env * vel * 0.18


def boom(level=1.0, length=4.0):
    n = int(length * SR)
    t = np.arange(n) / SR
    f = 32 + 48 * np.exp(-t / 0.18)
    ph = 2 * np.pi * np.cumsum(f) / SR
    s = np.sin(ph) * np.exp(-t / 1.1)
    nz = signal.lfilter(*signal.butter(2, 180 / (SR / 2)), rng.standard_normal(n)) * np.exp(-t / 0.25) * 0.6
    body = signal.lfilter(*signal.butter(2, [60 / (SR / 2), 900 / (SR / 2)], btype="band"),
                          rng.standard_normal(n)) * np.exp(-t / 0.5) * 0.25
    return (s + nz + body) * level * 0.5


def heartbeat(level=0.5):
    n = int(0.6 * SR)
    t = np.arange(n) / SR
    f = 45 + 60 * np.exp(-t / 0.03)
    s = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t / 0.16)
    return s * level * 0.5


def riser(length, level=0.4, f_lo=250, f_hi=7000):
    n = int(length * SR)
    t = np.arange(n) / SR
    x = rng.standard_normal((n, 2))
    out = np.zeros_like(x)
    blk = 1024
    zi = None
    for s0 in range(0, n, blk):
        frac = s0 / n
        fc = f_lo * (f_hi / f_lo) ** (frac ** 1.6)
        b, a = signal.butter(2, [fc * 0.7 / (SR / 2), min(0.99, fc * 1.4 / (SR / 2))], btype="band")
        if zi is None:
            zi = np.zeros((max(len(a), len(b)) - 1, 2))
        out[s0:s0 + blk], zi = signal.lfilter(b, a, x[s0:s0 + blk], axis=0, zi=zi)
    env = (t / length) ** 2.2
    return out * env[:, None] * level


def reverse_swell(m_notes, length=2.4, level=0.5):
    x = np.zeros(int((length + 9) * SR))
    for m in m_notes:
        p = piano(m, 0.6, 6.0)
        x[:len(p)] += p
    seg = x[: int(length * SR)][::-1]
    env = np.linspace(0, 1, len(seg)) ** 2
    return seg * env * level


def make_ir(rt60=3.6, length=4.5, predelay=0.025, damp_hz=4500):
    n = int(length * SR)
    t = np.arange(n) / SR
    ir = np.zeros((n, 2))
    for ch in range(2):
        nz = rng.standard_normal(n)
        lo = signal.lfilter(*signal.butter(2, 1200 / (SR / 2)), nz)
        hi = nz - lo
        e_lo = np.exp(-6.9 * t / rt60)
        e_hi = np.exp(-6.9 * t / (rt60 * 0.45))
        r = lo * e_lo + hi * e_hi * 0.7
        r = signal.lfilter(*signal.butter(1, damp_hz / (SR / 2)), r)
        # early reflections
        for d, g in [(0.011, 0.5), (0.019, 0.35), (0.027, 0.3), (0.041, 0.22), (0.053, 0.18)]:
            r[int((d + ch * 0.003) * SR)] += g * (1 if rng.uniform() > 0.5 else -1)
        ir[:, ch] = r
    pd = int(predelay * SR)
    ir = np.vstack([np.zeros((pd, 2)), ir])
    return ir / np.sqrt((ir ** 2).sum(axis=0, keepdims=True)) * 0.9


def reverb(x, ir, wet):
    y = np.stack([signal.fftconvolve(x[:, c], ir[:, c])[: len(x)] for c in range(2)], axis=1)
    return x * (1 - wet * 0.5) + y * wet


# ---------------------------------------------------------------- harmony
CH = {
    "Dadd9": (38, [50, 57, 64, 66]), "Bm7": (35, [47, 54, 57, 62]), "Gmaj7": (31, [43, 50, 54, 59]),
    "Asus4": (33, [45, 50, 52, 57]), "A": (33, [45, 52, 57, 61]), "G": (31, [43, 50, 55, 59]),
    "D/F#": (30, [42, 45, 50, 54]), "Em7": (28, [40, 47, 50, 55]), "D": (38, [50, 54, 57, 62]),
    "Gadd9": (31, [43, 50, 57, 59]),
}
PROG = (["Dadd9", "Bm7", "Gmaj7", "Asus4"] +                                   # k0-3   B
        ["G", "D/F#", "Em7", "A", "Bm7", "G", "D", "A", "Asus4"] +              # k4-12  C
        ["Bm7", "G", "Em7", "Asus4", "D", "Bm7", "G", "D/F#", "Em7", "A"] +     # k13-22 D
        ["Bm7", "G", "Asus4"] +                                                 # k23-25 E
        ["D", "Bm7", "G", "A", "D/F#", "G", "Em7", "A", "Bm7", "G", "D/F#", "Em7", "Asus4"] +  # k26-38 F
        ["Gmaj7", "D/F#", "Gadd9", "Dadd9"])                                    # k39-42 G
assert len(PROG) == 43

MOTIF = {  # bar -> list of (beat, midi, vel, dur)
    0: [(0, 78, .55, 1.4), (1.5, 76, .45, .6), (2, 74, .5, 1), (3, 69, .42, 1.6)],
    1: [(0, 74, .5, 1.4), (1.5, 73, .42, .6), (2, 71, .46, 1), (3, 66, .4, 1.6)],
    2: [(0, 71, .48, 1.4), (1.5, 74, .45, .6), (2, 78, .55, 2.2)],
    3: [(0, 76, .5, 1.8), (2, 74, .42, .9), (3, 76, .46, 1.4)],
    8: [(0, 74, .5, 1.4), (1.5, 73, .42, .6), (2, 71, .46, 1), (3, 66, .4, 1.6)],
    9: [(0, 71, .48, 1.4), (1.5, 74, .45, .6), (2, 79, .55, 2.2)],
    10: [(0, 78, .55, 1.4), (1.5, 76, .45, .6), (2, 74, .5, 1), (3, 69, .42, 1.6)],
    11: [(0, 76, .5, 1.8), (2, 73, .42, .9), (3, 69, .4, 1.4)],
    17: [(0, 74, .6, 3.0)],
    21: [(0, 71, .45, 1.4), (2, 74, .45, 1.4)],
    22: [(0, 76, .5, 2.4)],
    34: [(0, 86, .5, 1.4), (1.5, 85, .42, .6), (2, 83, .46, 1), (3, 78, .42, 1.6)],
    35: [(0, 83, .48, 1.4), (1.5, 86, .45, .6), (2, 90, .52, 2.2)],
    36: [(0, 90, .5, 1.4), (1.5, 88, .44, .6), (2, 86, .48, 1), (3, 81, .42, 1.6)],
    37: [(0, 88, .5, 1.8), (2, 86, .44, .9), (3, 88, .46, 1.4)],
    39: [(0, 71, .45, 1.4), (1.5, 74, .42, .6), (2, 78, .5, 2.2)],
    40: [(0, 78, .5, 1.4), (1.5, 76, .42, .6), (2, 74, .46, 1), (3, 69, .4, 1.6)],
    41: [(0, 71, .45, 1.6), (2, 69, .42, 2.0)],
    42: [(0, 66, .45, 4.0), (0.05, 62, .35, 4.0), (0.1, 69, .35, 4.0), (0.15, 74, .4, 4.0)],
}


def section(k):
    if k <= 3: return "B"
    if k <= 12: return "C"
    if k <= 22: return "D"
    if k <= 25: return "E"
    if k <= 38: return "F"
    return "G"


def build():
    pianoL = np.zeros((N, 2))
    padL = np.zeros((N, 2))
    strL = np.zeros((N, 2))
    fxL = np.zeros((N, 2))
    pulseL = np.zeros((N, 2))

    def hum():
        return rng.normal(0, 0.006)

    for k, name in enumerate(PROG):
        bass, voc = CH[name]
        sec = section(k)
        t = bt(k)
        # ---- piano left hand + arpeggio
        if sec == "B":
            stereo_add(pianoL, piano(bass + 12, 0.42, 3.0), t + hum(), -0.25)
        elif sec in ("C", "F"):
            stereo_add(pianoL, piano(bass + 12, 0.5, 1.5), t + hum(), -0.3)
            stereo_add(pianoL, piano(bass + 12, 0.38, 1.5), bt(k, 2) + hum(), -0.3)
            arp = [voc[1] + 12, voc[2] + 12, voc[3] + 12, voc[2] + 12]
            for i, b in enumerate([0.5, 1, 1.5, 2.5, 3, 3.5]):
                m = arp[i % len(arp)]
                stereo_add(pianoL, piano(m, 0.30 + 0.06 * (i == 0), 0.7), bt(k, b) + hum(), 0.15 + 0.05 * (m - 60) / 12)
        elif sec == "D":
            if k not in (15, 16):  # scripture bars: almost silent
                stereo_add(pianoL, piano(bass + 12, 0.38, 3.0), t + hum(), -0.25)
                for i, b in enumerate([1, 2, 3]):
                    stereo_add(pianoL, piano(voc[i + 1] + 12, 0.24, 1.2), bt(k, b) + hum(), 0.2)
            else:
                stereo_add(pianoL, piano(bass + 24, 0.3, 3.0), t + hum(), 0.0)
        elif sec == "E":
            stereo_add(pianoL, piano(bass + 12, 0.42, 1.5), t + hum(), -0.25)
            for i, b in enumerate([0.5, 1, 1.5, 2, 2.5, 3, 3.5]):
                m = [voc[1] + 12, voc[2] + 12, voc[3] + 12][i % 3]
                stereo_add(pianoL, piano(m, 0.26, 0.6), bt(k, b) + hum(), 0.2)
        elif sec == "G":
            stereo_add(pianoL, piano(bass + 12, 0.42, 3.0), t + hum(), -0.25)
            if k < 42:
                for i, b in enumerate([1, 2, 3]):
                    stereo_add(pianoL, piano(voc[i + 1] + 12, 0.24, 1.2), bt(k, b) + hum(), 0.2)
        for (b, m, v, d) in MOTIF.get(k, []):
            stereo_add(pianoL, piano(m, v, d * BEAT), bt(k, b) + hum(), 0.25)

        # ---- pads
        lvl = {"B": 0.0, "C": 0.28, "D": 0.22, "E": 0.3, "F": 0.42, "G": 0.26}[sec]
        if k in (15, 16):
            lvl = 0.12
        if lvl > 0:
            cut = {"C": 1300, "D": 900, "E": 1500, "F": 2400, "G": 1100}[sec]
            stereo_add(padL, pad_chord([bass + 12] + voc, t, t + BAR, lvl, cut), t)
        # ---- high strings
        if k >= 30 and k <= 38:
            lv = 0.10 + 0.012 * (k - 30)
            stereo_add(strL, pad_chord([n + 12 for n in voc[1:]] + [voc[3] + 24], t, t + BAR, lv, 3800,
                                       attack=1.0, voices=4, spread=8, vibrato=0.0025), t)
        if 39 <= k <= 41:
            stereo_add(strL, pad_chord([n + 12 for n in voc[1:]], t, t + BAR, 0.08, 3000, attack=1.6,
                                       voices=4, spread=8, vibrato=0.002), t)
        # ---- pulse (eighth-note ostinato)
        if 28 <= k <= 38:
            v0 = 0.35 + 0.05 * (k - 28)
            for i in range(8):
                acc = 1.0 if i % 2 == 0 else 0.7
                stereo_add(pulseL, pluck(bass + 24, v0 * acc), bt(k, i * 0.5), -0.1 if i % 2 else 0.1)
        if k in (24, 25):
            for i in range(0, 8, 2):
                stereo_add(pulseL, pluck(bass + 24, 0.22), bt(k, i * 0.5), 0.0)
        if 33 <= k <= 38:
            for b in (0, 2):
                stereo_add(fxL, heartbeat(0.55 + 0.05 * (k - 33)), bt(k, b), 0.0)

    # ---- impacts & transitions
    stereo_add(fxL, boom(0.55), bt(17), 0.0)            # "우리"
    stereo_add(fxL, boom(1.0), bt(26), 0.0)             # 2027 title
    stereo_add(fxL, boom(0.45), bt(13), 0.0)            # sermon
    stereo_add(fxL, boom(0.5), bt(39), 0.0)             # outro
    stereo_add(fxL, riser(3.2, 0.2), bt(25), 0.0)      # into 2027
    stereo_add(fxL, riser(3.0, 0.16, 400, 5000), bt(38) + 0.2, 0.0)
    stereo_add(fxL, reverse_swell([50, 57, 62, 66], 2.4, 0.9), bt(26) - 2.4, 0.0)
    stereo_add(fxL, reverse_swell([47, 54, 62], 1.8, 0.6), bt(13) - 1.8, 0.0)
    # cold-open bed: wind + sub rumble (unpitched, sits under the live worship audio)
    n0 = int(12.3 * SR)
    wind = signal.lfilter(*signal.butter(2, [120 / (SR / 2), 900 / (SR / 2)], btype="band"),
                          rng.standard_normal((n0, 2)), axis=0)
    tt = np.arange(n0) / SR
    wind *= (np.clip(tt / 3, 0, 1) * (0.6 + 0.4 * np.sin(2 * np.pi * tt / 5.3)))[:, None] * 0.05
    sub = np.sin(2 * np.pi * 36.7 * tt) * np.clip(tt / 6, 0, 1) * 0.06
    wind[:, 0] += sub
    wind[:, 1] += sub
    fade = np.clip((12.2 - tt) / 0.12, 0, 1)[:, None]
    fxL[:n0] += wind * fade

    ir_big = make_ir(3.8, 5.0)
    ir_mid = make_ir(2.2, 3.0, damp_hz=6000)
    mix = (reverb(pianoL, ir_big, 0.42) * 1.0 + reverb(padL, ir_big, 0.55) * 0.9 +
           reverb(strL, ir_big, 0.6) * 0.9 + reverb(pulseL, ir_mid, 0.2) * 0.8 +
           reverb(fxL, ir_mid, 0.25) * 1.0)
    mix = signal.lfilter(*signal.butter(2, 28 / (SR / 2), btype="high"), mix, axis=0)
    return mix


def master(x, target_rms_db=-19.0):
    rms = np.sqrt((x[int(13 * SR):] ** 2).mean())
    x = x * (10 ** (target_rms_db / 20) / rms)
    x = np.tanh(x * 1.1) / np.tanh(1.1)
    peak = np.abs(x).max()
    if peak > 0.89:
        x = x * 0.89 / peak
    return x


if __name__ == "__main__":
    out = sys.argv[1]
    mix = build()
    sf.write(out, master(mix).astype(np.float32), SR, subtype="FLOAT")
    print("wrote", out)
