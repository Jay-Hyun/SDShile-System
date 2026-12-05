import numpy as np, librosa
y, sr = librosa.load('music/ososo.mp3', sr=22050, mono=True)
hop = 256
bt = np.load('music/beats.npy')
bf = librosa.time_to_frames(bt, sr=sr, hop_length=hop)
chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
mf = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20, hop_length=hop)
rms = librosa.feature.rms(y=y, hop_length=hop)
C = librosa.util.sync(chroma, bf, aggregate=np.mean)
M = librosa.util.sync(mf, bf, aggregate=np.mean)
R = librosa.util.sync(np.log(rms + 1e-6), bf, aggregate=np.mean)
Cn = C / (np.linalg.norm(C, axis=0, keepdims=True) + 1e-9)
Mn = (M - M.mean(axis=1, keepdims=True)) / (M.std(axis=1, keepdims=True) + 1e-9)
nb = Cn.shape[1]
def cost(i, j, k=4):
    # play beats ...i-1, then continue at beat j (j's content replaces i's)
    if i - k < 0 or j - k < 0 or i + k >= nb or j + k >= nb: return 9
    a = np.r_[i - k:i + k]; b = np.r_[j - k:j + k]
    cc = 1 - (Cn[:, a] * Cn[:, b]).sum(axis=0).mean()
    mm = np.sqrt(((Mn[:, a] - Mn[:, b]) ** 2).mean()) / 3
    rr = np.abs(R[0, a] - R[0, b]).mean()
    return cc + 0.5 * mm + 0.3 * rr
def tb(t): return int(np.argmin(np.abs(bt - t)))
def fmt(t): return f'{int(t//60)}:{t%60:05.2f}'
print('beats near 53.4', [fmt(bt[i]) for i in range(tb(53.4)-2, tb(53.4)+3)])
print('beats near 146.6', [fmt(bt[i]) for i in range(tb(146.6)-2, tb(146.6)+3)])
print('== bridge loop (backward jumps, 12/16 beats) in 2:03-2:25')
res = []
for i in range(tb(126), tb(144)):
    for L in (12, 16):
        j = i - L
        if bt[j] < 122.5: continue
        res.append((cost(i, j), L, bt[i], bt[j]))
for c, L, ti, tj in sorted(res)[:8]:
    print(f'cost {c:.3f} L{L} at {fmt(ti)} -> back to {fmt(tj)}')
print('== final chorus cut (forward jumps 16/20/24 beats) in 2:30-3:26')
res = []
for i in range(tb(150), tb(200)):
    for L in (16, 20, 24):
        j = i + L
        if j >= nb - 5 or bt[j] > 207.5: continue
        res.append((cost(i, j), L, bt[i], bt[j]))
for c, L, ti, tj in sorted(res)[:12]:
    print(f'cost {c:.3f} L{L} at {fmt(ti)} -> jump to {fmt(tj)}')
# reference: typical cost of identical-structure repeats vs random
rnd = [cost(np.random.randint(20, nb-20), np.random.randint(20, nb-20)) for _ in range(300)]
print('random cost median', np.median(rnd), 'p10', np.percentile(rnd, 10))
print('== verse -> chorus-end/bridge join')
res = []
for i in range(tb(60), tb(71.5)):
    for j in range(tb(116), tb(125)):
        res.append((cost(i, j, 3), bt[i], bt[j]))
for c, ti, tj in sorted(res)[:10]:
    print(f'cost {c:.3f} {fmt(ti)} -> {fmt(tj)}')
