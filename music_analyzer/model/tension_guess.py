"""Drop guesses for the review tool (eval/beat_review.py) from the tension net.

For every song in the review list: per-beat features on the grid the tool trusts most, the
net's drop output, and its strongest peaks. Written to groundtruth/drop_guess_tension.json as
{id: {"drops": [seconds, best guess first], "p": [...], "grid": "A"|"B"}}. Features are kept in
DATA/tension_review/ so a new model only needs the fast part.

python tension_guess.py <model dir> [workers]
"""
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "eval"))

import tension_data as T  # noqa: E402

CACHE = os.path.join(T.B.DATA, "training", "tension_review")
OUT = os.path.join(T.GT, "drop_guess_tension.json")
SURE = 0.9


def feats(tid):
    """Features for one review song, cached. Uses the grid the tool would show as agreed."""
    fp = os.path.join(CACHE, tid + ".npz")
    if os.path.exists(fp):
        d = np.load(fp)
        return d["feat"], d["beat_t"], str(d["grid"])
    import beat_review as R
    r = R.resolve(tid, R.load_web())
    g = "B" if (r["agree"] == ["B"] and len(r["B"])) else "A"
    beats, downs = (r["A"], r["Ad"]) if g == "A" else (r["B"], r["Bd"])
    feat, bt = T.review_features(T.B.lib_path(r["path"]), beats, downs)
    os.makedirs(CACHE, exist_ok=True)
    tmp = fp + ".partial"
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, feat=feat, beat_t=bt.astype(np.float32), grid=g)
    os.replace(tmp, fp)
    return feat, bt, g


def _job(tid):
    try:
        feats(tid)
        return tid, None
    except Exception as e:
        return tid, repr(e)


def cache(ids, workers):
    todo = [i for i in ids if not os.path.exists(os.path.join(CACHE, i + ".npz"))]
    print(len(ids), "songs,", len(todo), "need features", flush=True)
    bad = {}
    if todo:
        with Pool(workers) as p:
            for n, (tid, err) in enumerate(p.imap_unordered(_job, todo, chunksize=2)):
                if err:
                    bad[tid] = err
                if n % 100 == 99:
                    print(n + 1, "of", len(todo), "errors", len(bad), flush=True)
    return bad


def library_ids():
    """Every library song with a rekordbox grid (the review list and the ones nobody disputes)."""
    import beat_review as R
    fusion = json.load(open(os.path.join(T.B.DATA, "training", "beat_data", "rekordbox_fusion.json")))
    return sorted(t for t in fusion if os.path.exists(os.path.join(R.RB, t + ".json")))


def main(model_dir, workers=6):
    import beat_review as R
    if model_dir == "features":     # only fill the feature cache, for the whole library (tension_pseudo.py)
        bad = cache(library_ids(), workers)
        print("done", "errors", len(bad), list(bad.items())[:3], flush=True)
        return
    import torch
    import tension_train as M
    ids = [i for i in R.ITEMS]
    bad = cache(ids, workers)
    ck = torch.load(os.path.join(model_dir, "best.pt"), map_location="cpu", weights_only=False)
    if "hidden" in ck:
        net = M.TensionNet(ck["n_in"], ck["hidden"])
    else:                           # the look-ahead teacher: the tool may use the whole song
        import tension_pseudo
        net = tension_pseudo.Teacher(ck["n_in"])
    net.load_state_dict(ck["state"])
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(2)
    net.eval().to(dev)
    out = {}
    for tid in ids:
        if tid in bad:
            continue
        feat, bt, g = feats(tid)
        with torch.no_grad():
            y = net(torch.from_numpy(M.with_clock(feat, 0))[None].to(dev))[0].cpu().numpy()
        p = M.sig(y[:, M.O_DROP])
        pk = M.nms(p, 0.2, gap=16)[:5]
        # He marks a song's first drop, not its strongest: sure ones in song order, then the rest by strength.
        pk = sorted(i for i in pk if p[i] >= SURE) + [i for i in pk if p[i] < SURE]
        out[tid] = {"drops": [round(float(bt[i]), 3) for i in pk], "p": [round(float(p[i]), 3) for i in pk], "grid": g}
    json.dump(out, open(OUT, "w"))
    print("done", len(out), "errors", len(bad), list(bad.items())[:3], flush=True)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 6)
