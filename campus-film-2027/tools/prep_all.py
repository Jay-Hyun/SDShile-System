import sys, os, glob
sys.path.insert(0, os.path.dirname(__file__))
import cv2, numpy as np
from multiprocessing import Pool
from relight import relight
ROOT = sys.argv[1]
STRONG = {'004','005','006','007','008','011','012','013','up6','up7'}
def key(p):
    b = os.path.basename(p)
    if p.startswith(os.path.join(ROOT,'up')): return 'up'+b.split('.')[0]
    if b.startswith('P_16-28-22') or b.startswith('P_16-28-24'): return 'pr' + b.split('_')[-1].split('.')[0][-1]
    return b.split('_')[-1].split('.')[0] if b.startswith('P_') else b
def job(p):
    k = key(p)
    out = os.path.join(ROOT, 'prep', k + '.jpg')
    im = cv2.imread(p)  # applies EXIF orientation
    s = 2880.0 / max(im.shape[:2])
    if s < 1: im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    st = 0.9 if k in STRONG else 1.0
    if k == 'up12': r = im  # poster: untouched
    else: r = relight(im, st)
    cv2.imwrite(out, r, [cv2.IMWRITE_JPEG_QUALITY, 95])
    small = cv2.resize(r, (320, int(320 * r.shape[0] / r.shape[1])), interpolation=cv2.INTER_AREA)
    cv2.putText(small, k, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    return k, r.shape, small
if __name__ == '__main__':
    files = sorted(glob.glob(os.path.join(ROOT, 'drive', '*.jpg'))) + sorted(glob.glob(os.path.join(ROOT, 'up', '*.jpg')))
    with Pool(4) as pool:
        res = pool.map(job, files)
    tiles = []
    for k, sh, sm in res:
        print(k, sh)
        t = np.zeros((240, 320, 3), np.uint8)
        h = min(240, sm.shape[0]); t[:h, :sm.shape[1]] = sm[:h] if sm.shape[0] <= 240 else cv2.resize(sm, (int(sm.shape[1]*240/sm.shape[0]), 240))[:, :320] if False else sm[:h]
        if sm.shape[0] > 240:
            r2 = cv2.resize(sm, (int(320*240/sm.shape[0]), 240)); t[:] = 0; t[:, :r2.shape[1]] = r2
            cv2.putText(t, k, (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        tiles.append(t)
    while len(tiles) % 7: tiles.append(np.zeros((240, 320, 3), np.uint8))
    rows = [np.hstack(tiles[i:i+7]) for i in range(0, len(tiles), 7)]
    cv2.imwrite(os.path.join(ROOT, 'test', 'contact_relit.jpg'), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 80])
