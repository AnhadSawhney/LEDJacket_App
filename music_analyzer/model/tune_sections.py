"""Grid-search sections.PARAMS against listeners' drop comments (validate_sections)."""
import glob, itertools, os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sections as S
import validate_sections as V

tracks = []
for f in sorted(glob.glob(os.path.join(V.DATA, "training", "model_data", "*.npz"))):
    tid = os.path.basename(f)[:-4]
    dc = V.drop_comments(tid)
    if not dc:
        continue
    try:
        d = np.load(f)
        if "aux_mix_db" not in d:
            continue
        tracks.append((dc, {k: d[k].astype(np.float64) for k in ("aux_mix_db", "aux_drums_db", "aux_bass_db", "aux_downbeats", "aux_bounds")}))
    except Exception:
        pass
print(len(tracks), "tracks with comments")
grid = dict(drop_thr=[-9, -7, -5, -3], step_db=[0, 4, 6, 9], pre_bars=[4, 8])
res = []
for vals in itertools.product(*grid.values()):
    p = dict(zip(grid, vals))
    tp_p = n_p = tp_r = n_r = 0
    for dc, a in tracks:
        n = len(a["aux_mix_db"])
        _, starts, _ = S.label(a["aux_mix_db"], a["aux_drums_db"], a["aux_bass_db"], a["aux_downbeats"], list(a["aux_bounds"]), n, p)
        for s in starts:
            n_p += 1
            tp_p += any(-3 <= c - s <= 12 for c in dc)
        for cl in V.clusters(dc):
            n_r += 1
            tp_r += any(-3 <= cl[0] - s <= 12 for s in starts)
    pr, rc = tp_p / max(n_p, 1), tp_r / max(n_r, 1)
    res.append((2 * pr * rc / max(pr + rc, 1e-9), pr, rc, n_p, p))
for r in sorted(res, key=lambda r: -r[0])[:8]:
    print("F %.2f  P %.2f  R %.2f  drops %d  %s" % r)
