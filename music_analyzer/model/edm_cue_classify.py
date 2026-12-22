"""Say what kind of moment each EDM-CUE cue point marks.

EDM-CUE (ETH-DISCO) is four DJs' rekordbox libraries: exact beat grids and hand-placed cues,
but no names on the cues. The DJ already says WHERE something changes; the look-ahead teacher
(tension_pseudo.py) says WHAT: a drop, a break, a build-up, or just the next phrase.

python edm_cue_classify.py refs                 beats for newly fetched audio
python edm_cue_classify.py features [workers]   per-beat features on the DJ's grid
python edm_cue_classify.py classify             check on expert labels, then cues.json
python edm_cue_classify.py export               training targets for tension_train.py

Needs the audio (groundtruth/edm_cue/audio). The upload's offset against the DJ's file comes
from eval.py edmcue_ref; tracks whose grid does not fit are left out.
"""
import collections
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "eval"))
sys.path.insert(0, HERE)
import tension_data as T  # noqa: E402

EC = os.path.join(T.GT, "edm_cue")
CACHE = os.path.join(EC, "features")
REFS = os.path.join(EC, "refs")
OUT = os.path.join(EC, "cues.json")
SEC = ("none", "intro", "build", "drop", "break", "outro")


def rows():
    import pyarrow.parquet as pq
    return {str(r["id"]): r for f in ("train", "valid") for r in pq.read_table(os.path.join(EC, f + ".parquet")).to_pylist()}


def _job(it):
    tid = it["id"][3:]
    fp = os.path.join(CACHE, tid + ".npz")
    if os.path.exists(fp):
        return tid, None
    try:
        rp = os.path.join(REFS, tid + ".json")
        if os.path.exists(rp):
            ref = json.load(open(rp))
        else:
            import eval as E
            if not os.path.exists(E.wav_path(it)):
                return tid, "no beats yet"
            ref = E.edmcue_ref(it, {})
        if not ref["usable"]:
            return tid, "grid does not fit (%.2f)" % ref["grid_fit"]
        g = it["grid"]
        P = 60.0 / g["bpm"]
        off = (ref["beats"][0] - g["start_pos"]) % P       # same master, so the shift is the short way round
        off = off - P if off > P / 2 else off
        beats = np.array(ref["beats"])
        first = int(round((beats[0] - g["start_pos"] - off) / P))
        downs = beats[(-first) % 4::4]                     # bar lines as the DJ set them
        feat, bt = T.review_features(it["audio"], beats, downs)
        with open(fp + ".partial", "wb") as fh:
            np.savez_compressed(fh, feat=feat, beat_t=bt.astype(np.float32), off=off)
        os.replace(fp + ".partial", fp)
        return tid, None
    except Exception as e:
        return tid, repr(e)


def refs():
    """The DJ's grid placed on each upload with offline Beat This! beats (GPU, one song at a time).
    The decoded audio is only kept while a song is being read: all of them would fill the disk."""
    import eval as E
    os.makedirs(REFS, exist_ok=True)
    its = [i for i in E.items() if i["id"].startswith("ec_")]
    its = [i for i in its if not os.path.exists(os.path.join(REFS, i["id"][3:] + ".json"))]
    print(len(its), "to do", flush=True)
    bad = 0
    for n, it in enumerate(its, 1):
        wav, made = E.wav_path(it), False
        try:
            if not os.path.exists(wav):
                made = True
                E.decode(it["audio"], wav)
            ref = E.edmcue_ref(it, {})
            json.dump(ref, open(os.path.join(REFS, it["id"][3:] + ".json"), "w"))
        except Exception as e:
            bad += 1
            print(it["id"], repr(e)[:150], flush=True)
        finally:
            if made and os.path.exists(wav):
                os.remove(wav)
        if n % 20 == 0:
            print(n, "of", len(its), "errors", bad, flush=True)
    print("done", len(its), "errors", bad, flush=True)


def features(workers):
    import eval as E
    os.makedirs(CACHE, exist_ok=True)
    its = [i for i in E.items() if i["id"].startswith("ec_")]
    bad = {}
    with Pool(workers) as p:
        for n, (tid, err) in enumerate(p.imap_unordered(_job, its)):
            if err:
                bad[tid] = err
            if n % 20 == 19:
                print(n + 1, "of", len(its), "left out", len(bad), flush=True)
    print("done", len(its), "left out", len(bad), list(bad.items())[:5], flush=True)


def load_teacher():
    import torch
    import tension_pseudo as P
    import tension_train as M
    ck = torch.load(os.path.join(P.OUT, "best.pt"), map_location="cpu", weights_only=False)
    net = P.Teacher(ck["n_in"])
    net.load_state_dict(ck["state"])
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    torch.set_num_threads(2)
    net.eval().to(dev)

    def run(feat):
        with torch.no_grad():
            y = net(torch.from_numpy(M.with_clock(feat, 0))[None].to(dev))[0].cpu().numpy()
        s = np.exp(y[:, :6] - y[:, :6].max(1, keepdims=True))
        return M.sig(y[:, M.O_DROP]), M.sig(y[:, M.O_REL]), s / s.sum(1, keepdims=True)
    return run


def kind(j, pd, pr, sec, thr=0.5):
    """What starts at beat j: (name, drop probability)."""
    n = len(pd)
    d = float(pd[max(0, j - 1):j + 2].max())
    after = sec[j:min(n, j + 16)].mean(0)
    a = int(after.argmax())
    b = int(sec[max(0, j - 16):j].mean(0).argmax()) if j > 0 else -1
    if d >= thr:
        return "drop", d
    if b == a:
        return "same (" + SEC[a] + ")", d
    return SEC[a], d


def check(run):
    """Accuracy when told where a section starts, on songs the teacher never saw."""
    import glob
    conf = collections.Counter()
    hit = far = nfar = nan = 0
    for p in sorted(glob.glob(os.path.join(T.OUT, "*.npz"))):
        b = os.path.basename(p)
        if not b.startswith(("rv_", "an_")):
            continue
        d = np.load(p, allow_pickle=True)
        if str(d["split"]) != "test":
            continue
        pd, pr, sec = run(d["feat"])
        if b.startswith("an_"):
            j = int(np.argmax(d["drop"]))
            nan += 1
            hit += kind(j, pd, pr, sec)[0] == "drop"
            for o in (-64, -32):                           # phrase lines before his drop, known not to be drops
                if j + o >= 16:
                    nfar += 1
                    far += kind(j + o, pd, pr, sec)[0] == "drop"
        else:
            for j in np.flatnonzero(d["rel"] >= 1):
                true = "drop" if d["drop"][j] >= 1 else SEC[int(d["section"][j])] if d["section"][j] >= 0 else "?"
                conf[(true, kind(j, pd, pr, sec)[0])] += 1
    tp = sum(v for (t, k), v in conf.items() if t == k == "drop")
    print("expert set (house/techno): drop precision %.2f recall %.2f" % (
        tp / max(1, sum(v for (t, k), v in conf.items() if k == "drop")), tp / max(1, sum(v for (t, k), v in conf.items() if t == "drop"))))
    for t in sorted({t for t, _ in conf}):
        print("  true", t, dict(collections.Counter({k: v for (a, k), v in conf.items() if a == t}).most_common(6)))
    print("Anhad's held-out drops called drop: %d of %d; his non-drop phrase lines called drop: %d of %d" % (hit, nan, far, nfar))


def classify():
    import glob
    run = load_teacher()
    check(run)
    meta = rows()
    out, c, base, per = {}, collections.Counter(), collections.Counter(), collections.Counter()
    for p in sorted(glob.glob(os.path.join(CACHE, "*.npz"))):
        tid = os.path.basename(p)[:-4]
        d = np.load(p)
        bt = d["beat_t"]
        pd, pr, sec = run(d["feat"])
        js = {}
        for t in sorted(meta[tid]["cue_pts"]):
            j = int(np.argmin(np.abs(bt - (t + float(d["off"])))))
            if abs(bt[j] - t - float(d["off"])) < 0.06:
                js[j] = t
        res = []
        for j in js:
            k, q = kind(j, pd, pr, sec)
            res.append(dict(cue=js[j], time=float(bt[j]), kind=k, p_drop=round(q, 3)))
            c[k] += 1
        for j in range(min(js, default=0) % 64, len(bt) - 16, 64):    # phrase lines of the same song he did not mark
            if all(abs(j - i) > 2 for i in js):
                base[kind(j, pd, pr, sec)[0]] += 1
        peaks = [i for i in range(len(pd)) if pd[i] >= 0.8 and pd[i] == pd[max(0, i - 8):i + 9].max()]
        per["teacher drops"] += len(peaks)
        per["teacher drops on a cue"] += sum(any(abs(i - j) <= 1 for j in js) for i in peaks)
        per["songs with a drop cue"] += any(r["kind"] == "drop" for r in res)
        out[tid] = dict(title=meta[tid]["title"], artists=meta[tid]["artists"], cues=res)
    json.dump(out, open(OUT, "w"), indent=1)
    n, m = sum(c.values()), sum(base.values())
    print(len(out), "songs,", n, "cues:", [(k, v, "%.0f%%" % (100 * v / n)) for k, v in c.most_common()])
    print("unmarked phrase lines:", m, [(k, "%.0f%%" % (100 * v / max(m, 1))) for k, v in base.most_common()])
    print(dict(per))


def known(n, sure, maybe):
    """1 where the countdown to the next sure mark is certain: no unconfirmed one comes first."""
    a, b = T.to_go(n, sure), T.to_go(n, maybe)
    return (a <= b).astype(np.float32)


def export():
    """Training targets (tension_data/ec_<id>.npz) from the classified cues. A mark the teacher sees but
    the DJ did not cue is neither taught nor denied: its beats are masked out."""
    run = load_teacher()
    n = drops = 0
    for tid, r in json.load(open(OUT)).items():
        d = np.load(os.path.join(CACHE, tid + ".npz"))
        feat, bt = d["feat"], d["beat_t"]
        m = len(feat)
        pd, pr, sec = run(feat)
        at = lambda c: int(np.argmin(np.abs(bt - c["time"])))
        di = sorted({at(c) for c in r["cues"] if c["kind"] == "drop"})
        ri = sorted(set(di) | {at(c) for c in r["cues"] if not c["kind"].startswith("same")})
        ri = [j for j in ri if j > 8]                          # the cue on the first beat is not a release
        def peaks(p, own):
            return [j for j in range(m) if p[j] >= 0.5 and p[j] == p[max(0, j - 8):j + 9].max() and all(abs(j - i) > 2 for i in own)]
        du, ru = peaks(pd, di), peaks(pr, ri)
        md, mr = np.ones(m, np.float32), np.ones(m, np.float32)
        for j in du:
            md[max(0, j - 2):j + 3] = 0
        for j in ru:
            mr[max(0, j - 2):j + 3] = 0
        T.save("ec_" + tid, "train", 0.7, feat, bt, np.full(m, -100, np.int64), di, ri, np.zeros(m),
               dict(drop=md, rel=mr, ttd=known(m, di, du), ttr=known(m, ri, ru)), drops_s=bt[di])
        n += 1
        drops += len(di)
    print("written", n, "songs with", drops, "drops")


if __name__ == "__main__":
    {"refs": refs, "features": lambda: features(int(sys.argv[2]) if len(sys.argv) > 2 else 6), "classify": classify, "export": export}[sys.argv[1]]()
