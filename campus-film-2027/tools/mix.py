"""Final audio: live worship sound for the cold open (0-12.25 s) + synthesized score."""
import sys, subprocess
import numpy as np
import soundfile as sf
from scipy import signal

SR = 48000
score_path, mov_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
score, sr = sf.read(score_path, always_2d=True)
assert sr == SR
N = len(score)

LIVE_START, LIVE_DUR = 0.0, 12.4
raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", str(LIVE_START), "-i", mov_path, "-t", str(LIVE_DUR),
                      "-vn", "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], capture_output=True).stdout
live = np.frombuffer(raw, np.float32).reshape(-1, 2).astype(np.float64)
n = len(live)
t = np.arange(n) / SR

# muffled -> open: block-wise lowpass whose cutoff rises from 500 Hz to 12 kHz between 0.5 s and 3.4 s
out = np.zeros_like(live)
blk = 512
zi = None
for s0 in range(0, n, blk):
    tt = s0 / SR
    p = np.clip((tt - 0.5) / 2.9, 0, 1)
    fc = 500 * (12000 / 500) ** (p ** 1.3)
    b, a = signal.butter(2, fc / (SR / 2))
    if zi is None:
        zi = np.zeros((2, 2))
    out[s0:s0 + blk], zi = signal.lfilter(b, a, live[s0:s0 + blk], axis=0, zi=zi)
live = out
live = signal.lfilter(*signal.butter(2, 70 / (SR / 2), btype="high"), live, axis=0)

# level: target RMS ~ -21 dBFS
rms = np.sqrt((live ** 2).mean())
live *= 10 ** (-21 / 20) / rms
env = np.clip(t / 1.8, 0, 1) ** 1.5                     # fade in from silence
env *= 1 - 0.35 * np.clip((t - 8.0) / 1.5, 0, 1)        # duck under the first title line
env *= np.clip((12.25 - t) / 0.12, 0, 1)                # hard cut into the silent beat
live *= env[:, None]

mix = score.copy()
mix[:n] += live
peak = np.abs(mix).max()
mix = np.tanh(mix * 1.05) / np.tanh(1.05)
mix *= 0.89 / max(np.abs(mix).max(), 1e-9)
sf.write(out_path, mix.astype(np.float32), SR, subtype="FLOAT")
print("peak before", peak, "written", out_path)
