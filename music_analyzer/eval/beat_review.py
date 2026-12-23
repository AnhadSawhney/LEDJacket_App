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

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
RB = os.path.join(DATA, "groundtruth", "rekordbox_grids")
WEB = os.path.join(DATA, "groundtruth", "web_bpm.json")
OUT = os.path.join(DATA, "groundtruth", "beat_review_v2.json")
LAB = os.path.join(DATA, "groundtruth", "beat_review_labels")
PREFS = os.path.join(DATA, "groundtruth", "beat_review_prefs.json")  # slider settings, kept between runs
SETTLED = os.path.join(DATA, "groundtruth", "djay_settled.json")  # songs djay_settle.py settled, left out of the list
PICKED = os.path.join(DATA, "groundtruth", "beat_review_picked.json")  # {id: note}, the songs shown at /picked, in this order
RB_SHIFT = 0.012  # same convention as beat_data.RB_SHIFT
LO, HI = 120.0, 180.0  # the user's music sits here; tempos are doubled or halved into this range
lock = threading.Lock()


def npz_for(tid):
    for dd in ("beat_data", "beat_data_excluded"):
        for pre in ("lib_", "lm_"):
            p = os.path.join(DATA, "training", dd, pre + tid + ".npz")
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
    w = dict((web.get(tid) or {}).get("songbpm") or {})
    bp = (web.get("_beatport", {}).get(tid)) or {}
    if bp.get("bpm"):  # Beatport's tempo is set by labels for DJs: prefer it over songbpm's
        w.update({"bpm": float(bp["bpm"]), "key": bp.get("key"), "mode": None, "src": "Beatport",
                  "songbpm": w.get("bpm")})
    elif w:
        w["src"] = "songbpm"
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
    # Produced music is almost always at a whole-number tempo: when the two differ by under 1 BPM,
    # the one sitting on an integer is right (Anhad's rule).
    if len(b) and abs(fa - fb) < 1:
        ints = [x for x, f in (("A", fa), ("B", fb)) if abs(f - round(f)) < 0.05]
        if len(ints) == 1:
            return {"A": A, "Ad": Ad, "B": B, "Bd": Bd, "fa": fa, "fb": fb, "fw": fw, "rawA": bpm_of(a), "rawB": bpm_of(b),
                    "web": w, "status": "ok", "agree": ints, "why": "whole-number tempo", "path": g["path"]}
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


_tension = {}


def drop_guess(tid, downs):
    """Best guesses for where drops start (s), best first. The teacher's labels when this track has them
    (slow_data drops_s, from stems and All-In-One), else the bar where the low and full-band energy jumps most."""
    tg = os.path.join(DATA, "groundtruth", "drop_guess_tension.json")  # model/tension_guess.py, strongest first
    if os.path.exists(tg):
        mt = os.path.getmtime(tg)
        if _tension.get("mt") != mt:
            try:
                _tension.update(mt=mt, d=json.load(open(tg)))
            except Exception:
                _tension.update(mt=mt, d={})
        e = _tension["d"].get(tid)
        if e and e.get("drops"):
            return e["drops"][:4], "tension"
    p = os.path.join(DATA, "training", "slow_data", tid + ".npz")
    if os.path.exists(p):
        d = np.load(p)
        if len(d["drops_s"]):
            return [round(float(x), 3) for x in d["drops_s"]], "teacher"
    dg = os.path.join(DATA, "groundtruth", "drop_guess.json")  # drop_guess.py: the engine's structure net
    if os.path.exists(dg):
        try:
            e = json.load(open(dg)).get(tid)
        except Exception:
            e = None
        if e and e.get("drops"):
            return e["drops"][:4], "engine"
    q = npz_for(tid)
    if q is None or len(downs) < 12:
        return [], "none"
    x = np.load(q)["x"].astype(np.float32)
    lo = x[:, :12].mean(1)  # kick and bass bands
    al = x.mean(1)
    fr = np.clip((np.asarray(downs) * 100).astype(int), 0, len(x) - 1)
    bar_lo = np.array([lo[a:b].mean() if b > a else lo[a] for a, b in zip(fr[:-1], fr[1:])])
    bar_al = np.array([al[a:b].mean() if b > a else al[a] for a, b in zip(fr[:-1], fr[1:])])
    n = len(bar_lo)
    score = np.full(n, -1e9)
    for i in range(4, n - 4):
        jump = (bar_lo[i:i + 4].mean() - bar_lo[i - 4:i].mean()) + 0.5 * (bar_al[i:i + 4].mean() - bar_al[i - 4:i].mean())
        loud = bar_lo[i:i + 8].mean() - np.median(bar_lo)
        score[i] = jump + 0.5 * loud
    out = []
    for i in np.argsort(-score):
        if score[i] <= -1e8 or len(out) == 3:
            break
        if all(abs(i - j) >= 16 for j in out):
            out.append(int(i))
    if not out:
        return [], "energy"
    # The first drop is wanted: the earliest strong candidate first, then the rest by strength.
    best = score[out[0]]
    strong = sorted(j for j in out if score[j] >= 0.7 * best and j >= 8)
    first = strong[0] if strong else out[0]
    order = [first] + [j for j in out if j != first]
    return [round(float(downs[i]), 3) for i in order], "energy"


def load_web():
    try:
        web = json.load(open(WEB, encoding="utf-8"))
    except Exception:
        web = {}
    try:
        web["_beatport"] = json.load(open(BP, encoding="utf-8"))
    except Exception:
        web["_beatport"] = {}
    return web


def items():
    fusion = json.load(open(os.path.join(DATA, "training", "beat_data", "rekordbox_fusion.json")))
    out = [tid for tid, v in fusion.items()
           if (v.startswith("disagree") or v.startswith("review")) and os.path.exists(os.path.join(RB, tid + ".json"))
           and bt_labels(tid) is not None]
    out.sort(key=lambda t: (not os.path.exists(os.path.join(DATA, "training", "beat_data", "lib_" + t + ".npz")), t))
    return out


_items = []
_items_lock = threading.Lock()


def get_items():
    """The disputed songs. Slow the first time, so the server starts without waiting for it."""
    with _items_lock:
        if not _items:
            _items.extend(items())
        return _items


def title(tid):
    info = os.path.join(DATA, "songs", "library", "info", tid + ".info.json")
    if os.path.exists(info):
        j = json.load(open(info, encoding="utf-8"))
        return (j.get("uploader") or "") + " - " + (j.get("title") or "")
    w = load_web().get(tid) or {}
    return w.get("query") or tid


BP = os.path.join(DATA, "groundtruth", "beatport.json")
_bp = []


def bp_tracks():
    """All tracks to look up on Beatport, the disputed ones first."""
    with bp_lock:
        return _bp_tracks()


bp_lock = threading.Lock()


def _bp_tracks():
    if not _bp:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "model"))
        import bpm_lookup
        ts = bpm_lookup.tracks()
        first = set(get_items())
        ts.sort(key=lambda t: t["id"] not in first)
        _bp.extend(ts)
    return _bp


def _norm(s):
    import re
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def bp_match(r):
    """Pick the Beatport result for one of our tracks: same ISRC, else length within 6 s and the title's words."""
    t = next((x for x in bp_tracks() if x["id"] == r["id"]), {})
    res = r.get("results") or []
    best = None
    for x in res:
        if t.get("isrc") and x.get("isrc") == t["isrc"]:
            best, how = x, "isrc"
            break
    if best is None:
        q = set(_norm(t.get("query")).split())
        for x in res:
            words = set(_norm(x.get("name", "") + " " + " ".join(x.get("artists", []))).split())
            dur_ok = t.get("dur") and x.get("len") and abs(x["len"] / 1000 - t["dur"]) <= 6
            if dur_ok and len(words & q) >= max(1, len(words) // 2):
                best, how = x, "length+title"
                break
    if best is None:
        return {"bpm": None, "n": len(res)}
    return {"bpm": best.get("bpm"), "key": best.get("key"), "name": best.get("name"), "mix": best.get("mix"),
            "artists": best.get("artists"), "len": best.get("len"), "isrc": best.get("isrc"), "how": how}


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
        if p in ("/", "/check", "/picked"):
            return self.send(PAGE(), "text/html; charset=utf-8")
        if p == "/sections" or p.startswith("/api/sec/"):
            return section_review.get(self, p)
        if p == "/api/check/list":
            return self.send(djay_check.listing())
        if p == "/api/picked/list":
            pk, a, web = json.load(open(PICKED, encoding="utf-8")) if os.path.exists(PICKED) else {}, answers(), load_web()
            return self.send({"items": list(pk), "notes": pk, "status": {t: resolve(t, web)["status"] for t in pk}, "auto": 0,
                              "answers": {t: a[t] for t in pk if t in a}})
        if p == "/api/check/result":
            return self.send(djay_check.result())
        if p == "/api/bp_todo":
            db = json.load(open(BP, encoding="utf-8")) if os.path.exists(BP) else {}
            return self.send([t for t in bp_tracks() if t["id"] not in db])
        if p == "/api/prefs":
            return self.send(json.load(open(PREFS)) if os.path.exists(PREFS) else {})
        if p == "/api/list":
            web = load_web()
            st, shown, auto = {}, [], 0
            os.makedirs(LAB, exist_ok=True)
            done, by_djay = answers(), json.load(open(SETTLED)) if os.path.exists(SETTLED) else {}
            for t in get_items():
                if t in by_djay and t not in done:
                    auto += 1
                    continue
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
        if p.startswith(("/api/track/", "/api/check/track/")):
            tid = os.path.basename(p)
            r = resolve(tid, load_web())
            if p.startswith("/api/check/"):
                r = djay_check.blind(tid, r)
            sp = None
            q = npz_for(tid)
            if q:
                x = np.load(q)["x"].astype(np.float32)
                lo, hi = np.percentile(x, 2), np.percentile(x, 99.5)
                sp = base64.b64encode(np.clip((x - lo) / (hi - lo + 1e-6) * 255, 0, 255).astype(np.uint8).tobytes()).decode()
            rd = lambda v: np.round(np.asarray(v, float), 4).tolist()
            dg = drop_guess(tid, r["Ad"])
            return self.send({"id": tid, "title": title(tid), "A": rd(r["A"]), "Ad": rd(r["Ad"]), "B": rd(r["B"]), "Bd": rd(r["Bd"]),
                              "fa": r["fa"], "fb": r["fb"], "fw": r["fw"], "rawA": r["rawA"], "rawB": r["rawB"],
                              "web": r["web"], "status": r["status"], "agree": r["agree"], "why": r["why"],
                              "spec": sp, "bands": 64, "fps": 100, "drops": dg[0], "drop_src": dg[1]})
        if p.startswith("/audio/"):
            tid = os.path.basename(p)
            g = json.load(open(os.path.join(RB, tid + ".json")))
            data = open(lib_path(g["path"]), "rb").read()
            return self.send(data, "audio/mp4" if g["path"].endswith(".m4a") else "audio/mpeg")
        self.send({"error": "not found"}, code=404)

    # ---- Beatport lookup relay: a loop running in the user's signed-in beatport.com tab fetches search pages
    # itself (about one every 2.5 s) and posts the results here. No token leaves the browser.
    def cors(self):
        self.send_header("Access-Control-Allow-Origin", "https://www.beatport.com")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Private-Network", "true")

    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.end_headers()

    def end_headers(self):
        if self.path.startswith("/api/bp_"):
            self.send_header("Access-Control-Allow-Origin", "https://www.beatport.com")
            self.send_header("Access-Control-Allow-Private-Network", "true")
        super().end_headers()

    def do_POST(self):
        if self.path == "/api/bp_result":
            r = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            with lock:
                db = json.load(open(BP, encoding="utf-8")) if os.path.exists(BP) else {}
                db[r["id"]] = bp_match(r)
                json.dump(db, open(BP, "w", encoding="utf-8"), ensure_ascii=False)
            return self.send({"ok": True, "n": len(db), "match": db[r["id"]].get("bpm")})
        if self.path.startswith("/api/sec/"):
            return section_review.post(self, self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        if self.path == "/api/prefs":
            json.dump(json.loads(self.rfile.read(int(self.headers["Content-Length"]))), open(PREFS, "w"))
            return self.send({"ok": True})
        if self.path not in ("/api/answer", "/api/check/answer"):
            return self.send({"error": "not found"}, code=404)
        r = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/check/answer":
            r = djay_check.unblind(r)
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


sys.modules.setdefault("beat_review", sys.modules[__name__])  # section_review imports this module back
import djay_check  # noqa: E402
import section_review  # noqa: E402

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"open http://127.0.0.1:{port} (drops) or http://127.0.0.1:{port}/sections (sections)", flush=True)
    threading.Thread(target=bp_tracks, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
