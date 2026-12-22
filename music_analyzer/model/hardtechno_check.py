"""Check the teacher (and any tension net) on a public set of hand-named cues.

groundtruth/public_dj_libraries: a hard techno DJ's rekordbox export (TimeToAlign/tta_test_data) whose
cues are named intro / buildup / core / breakdown / outro; "core" is the main high-energy part, so the
start of a core that follows something else is a drop. Nothing here is used for training.

python hardtechno_check.py prepare     beats and per-beat features (GPU for Beat This!)
python hardtechno_check.py score       is each named cue heard as what the DJ called it?
python hardtechno_check.py export      test files for tension_eval.py
"""
import collections
import glob
import json
import os
import sys
import xml.etree.ElementTree as ET

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "eval"))
sys.path.insert(0, HERE)
import edm_cue_classify as C  # noqa: E402
import tension_data as T  # noqa: E402

D = os.path.join(T.GT, "public_dj_libraries")
OUT = os.path.join(D, "moriero_features")
NAMES = (("build", "build"), ("builidup", "build"), ("core", "drop"), ("drop", "drop"), ("breakd", "break"), ("intro", "intro"), ("outro", "outro"))


def tracks():
    f = [r["file"] for r in json.load(open(os.path.join(D, "index.json"))) if r["path"] == "data/audio/moriero_dj_set/rekordbox.xml"][0]
    found = json.load(open(os.path.join(D, "moriero_found.json")))
    for t in ET.parse(os.path.join(D, "files", f)).getroot().iter("TRACK"):
        tid, tempo = t.get("TrackID") or "?", t.findall("TEMPO")
        a = [p for p in glob.glob(os.path.join(D, "moriero_audio", tid + ".*")) if not p.endswith(".part")]
        if tid not in found or not a or not tempo:
            continue
        cues = {}
        for m in t.findall("POSITION_MARK"):
            n = (m.get("Name") or "").lower()
            for k, v in NAMES:
                if k in n:
                    cues[round(float(m.get("Start")), 3)] = v
                    break
        g = tempo[0]
        P = 60 / float(g.get("Bpm"))
        yield dict(id="mo_" + tid, name=t.get("Name"), audio=a[0], cues=sorted(cues.items()), n_tempo=len(tempo),
                   grid=dict(bpm=float(g.get("Bpm")), start_pos=float(g.get("Inizio")) - (int(g.get("Battito")) - 1) * P))


def prepare():
    import eval as E
    os.makedirs(OUT, exist_ok=True)
    for it in tracks():
        fp = os.path.join(OUT, it["id"] + ".npz")
        if os.path.exists(fp):
            continue
        wav = E.wav_path(it)
        E.decode(it["audio"], wav)
        ref = E.edmcue_ref(it, {})
        os.remove(wav)
        g = it["grid"]
        P = 60 / g["bpm"]
        b = np.array(ref["beats"])
        off = (b[0] - g["start_pos"]) % P
        off = off - P if off > P / 2 else off
        first = int(round((b[0] - g["start_pos"] - off) / P))
        feat, bt = T.review_features(it["audio"], b, b[(-first) % 4::4])
        np.savez_compressed(fp, feat=feat, beat_t=bt.astype(np.float32), off=off, fit=ref["grid_fit"])
        print("%-45s fit %.2f shift %+.3f s, grids in file %d" % (it["name"][:45], ref["grid_fit"], off, it["n_tempo"]), flush=True)
    print("done", flush=True)


def score():
    run = C.load_teacher()
    conf, near, used = collections.Counter(), collections.Counter(), 0
    for it in tracks():
        fp = os.path.join(OUT, it["id"] + ".npz")
        if not os.path.exists(fp) or not it["cues"]:
            continue
        d = np.load(fp)
        if float(d["fit"]) < 0.8:
            continue
        used += 1
        bt = d["beat_t"]
        pd, pr, sec = run(d["feat"])
        prev = None
        for t, name in it["cues"]:
            j = int(np.argmin(np.abs(bt - t - float(d["off"]))))
            true = "core again" if name == "drop" and prev == "drop" else name
            conf[(true, C.kind(j, pd, pr, sec)[0])] += 1
            if true == "drop":                       # where is the teacher's own drop peak?
                w = pd[max(0, j - 16):j + 17]
                o = int(w.argmax()) - min(j, 16)
                near[o if w.max() >= 0.5 else "none"] += 1
            prev = name
    print(used, "songs")
    for t in sorted({a for a, _ in conf}):
        print("  named", t, dict(collections.Counter({k: v for (a, k), v in conf.items() if a == t}).most_common(6)))
    print("teacher's strongest drop within 4 bars of a named one, beats away:", near.most_common(8))


def export():
    """The same songs as a test set for the realtime net (tension_data/ht_*.npz, never trained on)."""
    n = 0
    for it in tracks():
        fp = os.path.join(OUT, it["id"] + ".npz")
        if not os.path.exists(fp) or not it["cues"]:
            continue
        d = np.load(fp)
        if float(d["fit"]) < 0.8:
            continue
        bt, prev, di, ri = d["beat_t"], None, [], []
        for t, name in it["cues"]:
            j = int(np.argmin(np.abs(bt - t - float(d["off"]))))
            if name != prev and prev is not None:
                ri.append(j)
                if name == "drop":
                    di.append(j)
            prev = name
        m = len(bt)
        one = np.ones(m, np.float32)
        T.save("ht_" + it["id"][3:], "test", 1.0, d["feat"], bt, np.full(m, -100, np.int64), sorted(set(di)), sorted(set(ri)),
               np.zeros(m), dict(rel=one, ttr=one), drops_s=bt[sorted(set(di))])
        n += len(set(di))
    print("drops", n)


if __name__ == "__main__":
    {"prepare": prepare, "score": score, "export": export}[sys.argv[1]]()
