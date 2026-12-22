"""Beat-grid review tool (v2) for tracks where rekordbox and Beat This! disagree.

  python beat_review.py            # then open http://127.0.0.1:8765

Each disputed song shows two scrolling spectrograms: A = rekordbox's grid, B = Beat This!'s grid, each
with beat lines and downbeat lines, its own play/pause and seek bar, and optional clicks (the music ducks
slightly under each click). Both grids are first folded into 120-180 BPM (doubled or halved).

Tempo is settled automatically when the web tempo (groundtruth/web_bpm.json, from bpm_lookup.py) agrees
with A or B after folding, or when A and B agree and there is no web tempo. Only when they all disagree is
the user asked for the tempo. Otherwise the user only says which grid sits on the beat and where the "one" is.

Answers: groundtruth/beat_review_v2.json (decisions) and groundtruth/beat_review_labels/<id>.json
(the final beats and downbeats), which beat_data.py rekordbox uses as training labels.
"""
import base64
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import numpy as np

DATA = os.environ.get("LJ_DATA", "C:/Users/Anhad/Documents-Unsynced/LEDJacket_music_data")
RB = os.path.join(DATA, "groundtruth", "rekordbox_grids")
WEB = os.path.join(DATA, "groundtruth", "web_bpm.json")
OUT = os.path.join(DATA, "groundtruth", "beat_review_v2.json")
LAB = os.path.join(DATA, "groundtruth", "beat_review_labels")
PREFS = os.path.join(DATA, "groundtruth", "beat_review_prefs.json")  # slider settings, kept between runs
RB_SHIFT = 0.012  # same convention as beat_data.RB_SHIFT
LO, HI = 120.0, 180.0  # the user's music sits here; tempos are doubled or halved into this range
lock = threading.Lock()


def npz_for(tid):
    for dd in ("beat_data", "beat_data_excluded"):
        for pre in ("lib_", "lm_"):
            p = os.path.join(DATA, dd, pre + tid + ".npz")
            if os.path.exists(p):
                return p
    return None


BT = os.path.join(DATA, "groundtruth", "beat_review_bt")  # Beat This! grids kept here, since answers overwrite the npz


def bt_labels(tid):
    fp = os.path.join(BT, tid + ".json")
    if os.path.exists(fp):
        j = json.load(open(fp))
        return np.array(j["beats"]), np.array(j["downs"])
    p = npz_for(tid)
    if p is None:
        return None
    d = np.load(p)
    if str(d["src"]).startswith(("rekordbox", "review")):
        return None
    os.makedirs(BT, exist_ok=True)
    json.dump({"beats": d["beats"].astype(float).round(4).tolist(), "downs": d["downs"].astype(float).round(4).tolist()}, open(fp, "w"))
    return d["beats"].astype(float), d["downs"].astype(float)


def bpm_of(b):
    return 60.0 / float(np.median(np.diff(b))) if len(b) > 2 else 0.0


def fold_bpm(bpm):
    if bpm <= 0:
        return 0.0, 1.0
    k = 1.0
    while bpm * k < LO - 1:
        k *= 2
    while bpm * k > HI + 1:
        k /= 2
    return bpm * k, k


def fold_grid(beats, downs, k):
    """Double (k=2,4) or halve (k=1/2) a beat grid; downbeats every 4 beats from the first old downbeat."""
    b = np.asarray(beats, float)
    if k >= 2:
        m = int(round(k))
        fr = np.arange(m) / m
        b = (b[:-1, None] + np.diff(b)[:, None] * fr[None, :]).ravel()
        b = np.append(b, beats[-1])
    elif k <= 0.5:
        step = int(round(1 / k))
        par = 0
        if len(downs):
            i0 = int(np.argmin(np.abs(b - downs[0])))
            par = i0 % step
        b = b[par::step]
    ph = 0
    if len(downs) and len(b):
        ph = int(np.argmin(np.abs(b - downs[0]))) % 4
    return b, b[ph::4]


def fmeasure(ref, est, win=0.05):
    ref, est = np.asarray(ref, float), np.asarray(est, float)
    if not len(ref) or not len(est):
        return 0.0
    j = np.clip(np.searchsorted(est, ref), 1, len(est) - 1)
    d = np.minimum(np.abs(est[j] - ref), np.abs(est[j - 1] - ref))
    hit = int(np.sum(d <= win))
    return 2 * hit / (len(ref) + len(est))


def close(a, b, tol=0.02):
    return a > 0 and b > 0 and abs(a / b - 1) < tol


def resolve(tid, web):
    g = json.load(open(os.path.join(RB, tid + ".json")))
    a = np.array(g["beats"]) + RB_SHIFT
    ad = np.array(g["downbeats"]) + RB_SHIFT
    bt = bt_labels(tid)
    b, bd = bt if bt else (np.array([]), np.array([]))
    fa, ka = fold_bpm(bpm_of(a))
    fb, kb = fold_bpm(bpm_of(b))
    w = (web.get(tid) or {}).get("songbpm") or {}
    fw, _ = fold_bpm(w.get("bpm", 0.0))
    A, Ad = fold_grid(a, ad, ka)
    B, Bd = fold_grid(b, bd, kb) if len(b) else (b, bd)
    fab = fmeasure(A, B) if len(B) else 0.0
    down_same = len(Bd) > 0 and fmeasure(Ad, Bd) >= 0.8
    if fab >= 0.9 and close(fa, fb) and (not fw or close(fa, fw)):
        # Only a factor of 2 apart: once folded into 120-180 the two grids are the same beats.
        status = "auto" if down_same else "down"
        return {"A": A, "Ad": Ad, "B": B, "Bd": Bd, "fa": fa, "fb": fb, "fw": fw, "rawA": bpm_of(a), "rawB": bpm_of(b),
                "web": w, "status": status, "agree": ["A", "B"], "why": "grids match after folding", "path": g["path"]}
    if fw:
        agree = [x for x, f in (("A", fa), ("B", fb)) if close(f, fw)]
        status = "ok" if agree else "tempo"
        why = "web %.0f BPM%s" % (w["bpm"], " (folded %.0f)" % fw if not close(fw, w["bpm"]) else "")
    else:
        agree = ["A", "B"] if close(fa, fb) else []
        status = "ok" if agree else "tempo"
        why = "no web tempo found"
    return {"A": A, "Ad": Ad, "B": B, "Bd": Bd, "fa": fa, "fb": fb, "fw": fw, "rawA": bpm_of(a), "rawB": bpm_of(b),
            "web": w, "status": status, "agree": agree, "why": why, "path": g["path"]}


def load_web():
    try:
        return json.load(open(WEB, encoding="utf-8"))
    except Exception:
        return {}


def items():
    fusion = json.load(open(os.path.join(DATA, "beat_data", "rekordbox_fusion.json")))
    out = [tid for tid, v in fusion.items()
           if (v.startswith("disagree") or v.startswith("review")) and os.path.exists(os.path.join(RB, tid + ".json"))
           and bt_labels(tid) is not None]
    out.sort(key=lambda t: (not os.path.exists(os.path.join(DATA, "beat_data", "lib_" + t + ".npz")), t))
    return out


ITEMS = items()


def title(tid):
    info = os.path.join(DATA, "library", "info", tid + ".info.json")
    if os.path.exists(info):
        j = json.load(open(info, encoding="utf-8"))
        return (j.get("uploader") or "") + " - " + (j.get("title") or "")
    w = load_web().get(tid) or {}
    return w.get("query") or tid


def answers():
    return json.load(open(OUT)) if os.path.exists(OUT) else {}


def PAGE():
    return open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "beat_review.html"), encoding="utf-8").read()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype="application/json", code=200):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        p = unquote(self.path)
        if p == "/":
            return self.send(PAGE(), "text/html; charset=utf-8")
        if p == "/api/prefs":
            return self.send(json.load(open(PREFS)) if os.path.exists(PREFS) else {})
        if p == "/api/list":
            web = load_web()
            st, shown, auto = {}, [], 0
            os.makedirs(LAB, exist_ok=True)
            for t in ITEMS:
                try:
                    r = resolve(t, web)
                except Exception:
                    continue
                st[t] = r["status"]
                if r["status"] == "auto":
                    # Same beats and same "one" once folded: label it without asking.
                    auto += 1
                    fp = os.path.join(LAB, t + ".json")
                    if not os.path.exists(fp):
                        json.dump({"beats": np.round(r["A"], 4).tolist(), "downbeats": np.round(r["Ad"], 4).tolist(),
                                   "bpm": r["fa"], "source": "auto_folded"}, open(fp, "w"))
                else:
                    shown.append(t)
            return self.send({"items": shown, "status": st, "answers": answers(), "web_n": len(web), "auto": auto})
        if p.startswith("/api/track/"):
            tid = os.path.basename(p)
            r = resolve(tid, load_web())
            sp = None
            q = npz_for(tid)
            if q:
                x = np.load(q)["x"].astype(np.float32)
                lo, hi = np.percentile(x, 2), np.percentile(x, 99.5)
                sp = base64.b64encode(np.clip((x - lo) / (hi - lo + 1e-6) * 255, 0, 255).astype(np.uint8).tobytes()).decode()
            rd = lambda v: np.round(np.asarray(v, float), 4).tolist()
            return self.send({"id": tid, "title": title(tid), "A": rd(r["A"]), "Ad": rd(r["Ad"]), "B": rd(r["B"]), "Bd": rd(r["Bd"]),
                              "fa": r["fa"], "fb": r["fb"], "fw": r["fw"], "rawA": r["rawA"], "rawB": r["rawB"],
                              "web": r["web"], "status": r["status"], "agree": r["agree"], "why": r["why"],
                              "spec": sp, "bands": 64, "fps": 100})
        if p.startswith("/audio/"):
            tid = os.path.basename(p)
            g = json.load(open(os.path.join(RB, tid + ".json")))
            data = open(g["path"], "rb").read()
            return self.send(data, "audio/mp4" if g["path"].endswith(".m4a") else "audio/mpeg")
        self.send({"error": "not found"}, code=404)

    def do_POST(self):
        if self.path == "/api/prefs":
            json.dump(json.loads(self.rfile.read(int(self.headers["Content-Length"]))), open(PREFS, "w"))
            return self.send({"ok": True})
        if self.path != "/api/answer":
            return self.send({"error": "not found"}, code=404)
        r = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        with lock:
            a = answers()
            lab = r.pop("labels", None)
            a[r["id"]] = r
            json.dump(a, open(OUT, "w"), indent=0)
            os.makedirs(LAB, exist_ok=True)
            fp = os.path.join(LAB, r["id"] + ".json")
            if lab and r.get("grid") in ("A", "B"):
                json.dump(lab, open(fp, "w"))
            elif os.path.exists(fp):
                os.replace(fp, fp + ".old")
        self.send({"ok": True, "n": len(a)})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"{len(ITEMS)} disputed tracks; open http://127.0.0.1:{port}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
