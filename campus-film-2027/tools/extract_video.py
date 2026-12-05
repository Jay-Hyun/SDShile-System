import sys, os, subprocess
sys.path.insert(0, os.path.dirname(__file__))
import numpy as np, cv2
from relight import relight
src, t0, dur, outdir = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
os.makedirs(outdir, exist_ok=True)
w, h = 1280, 720
p = subprocess.run(['ffmpeg', '-v', 'error', '-ss', str(t0), '-i', src, '-t', str(dur), '-f', 'rawvideo',
                    '-pix_fmt', 'bgr24', '-'], capture_output=True)
fr = np.frombuffer(p.stdout, np.uint8).reshape(-1, h, w, 3)
st = {}
for i, f in enumerate(fr):
    f = cv2.fastNlMeansDenoisingColored(np.ascontiguousarray(f), None, 3, 7, 5, 15)
    r = relight(f, 1.0, denoise=False, state=st)
    r = cv2.resize(r, (1920, 1080), interpolation=cv2.INTER_LANCZOS4)
    bl = cv2.GaussianBlur(r, (0, 0), 1.2)
    r = cv2.addWeighted(r, 1.35, bl, -0.35, 0)
    cv2.imwrite(os.path.join(outdir, f'{i:04d}.jpg'), r, [cv2.IMWRITE_JPEG_QUALITY, 94])
print(outdir, len(fr))
