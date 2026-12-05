import numpy as np, librosa, json, sys
y, sr = librosa.load('music/ososo.mp3', sr=22050, mono=True)
hop = 256
o = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop)
tempo, beats = librosa.beat.beat_track(onset_envelope=o, sr=sr, hop_length=hop, start_bpm=80, tightness=200)
bt = librosa.frames_to_time(beats, sr=sr, hop_length=hop)
print('tempo(start80)', tempo, len(bt), 'median ibi', np.median(np.diff(bt)))
chroma = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
key_prof = chroma.mean(axis=1)
names = 'C C# D D# E F F# G G# A A# B'.split()
maj = np.array([6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88]); mnr = np.array([6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17])
sc = [(np.corrcoef(np.roll(maj,k),key_prof)[0,1], names[k]+' major') for k in range(12)] + [(np.corrcoef(np.roll(mnr,k),key_prof)[0,1], names[k]+' minor') for k in range(12)]
print('key', sorted(sc)[-3:])
# downbeat phase: which beat mod 4 has strongest onset/bass
bf = librosa.time_to_frames(bt, sr=sr, hop_length=hop)
S = np.abs(librosa.stft(y, hop_length=hop, n_fft=2048))
low = S[:12].sum(axis=0)
for ph in range(4):
    idx = bf[ph::4]
    print('phase', ph, 'onset', o[idx].mean().round(3), 'low', low[idx].mean().round(2))
np.save('music/beats.npy', bt)
