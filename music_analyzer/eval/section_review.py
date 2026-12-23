"""Section editor: check and correct the song structure that djay Pro found. Served by beat_review.py at /sections.

Queue:   groundtruth/section_queue.json, written by section_queue.py (the songs whose djay result looks wrong)
Answers: groundtruth/section_labels/<id>.json, one per song: every section (start, end, type, A/B letter), the beats and
         downbeats, and what djay had said.
"""
import base64
import json
import os
import subprocess
import time

import numpy as np

import beat_review as br

QUEUE = os.path.join(br.DATA, "groundtruth", "section_queue.json")
LABELS = os.path.join(br.DATA, "groundtruth", "section_labels")
GRIDS = os.path.join(br.DATA, "analysis", "djay", "grids")  # djay's exported beat grids, when there is one for the song
TYPES = ["Intro", "Verse", "Pre-Chorus", "Chorus", "Post-Chorus", "Buildup", "Drop", "Groove", "Break", "Breakdown",
         "Bridge", "Instrumental", "Outro"]
_q = {}


def queue():
    mt = os.path.getmtime(QUEUE) if os.path.exists(QUEUE) else 0
    if _q.get("mt") != mt:
        q = json.load(open(QUEUE, encoding="utf-8")) if mt else []
        _q.update(mt=mt, order=[x["id"] for x in q], by={x["id"]: x for x in q})
    return _q


def grid_from_sections(times, bpm, dur):
    """djay puts sections on its own beat grid, so its beats can be rebuilt: whole beats between one section and the next,
    bars counted from each section start."""
    beat = 60.0 / bpm
    ts = sorted(times) or [0.0]
    beats, downs = [], []
    n = int(ts[0] / beat + 1e-6)
    for k in range(n, 0, -1):
        beats.append(ts[0] - k * beat)
        if k % 4 == 0:
            downs.append(beats[-1])
    for a, b in zip(ts, ts[1:] + [None]):
        m = max(1, int(round((b - a) / beat))) if b is not None else max(1, int((dur - a) / beat))
        step = (b - a) / m if b is not None else beat
        for k in range(m):
            beats.append(a + k * step)
            if k % 4 == 0:
                downs.append(beats[-1])
    return beats, downs


def grids(tid, it):
    """Every beat grid we have for the song, folded into 120-180 BPM."""
    out = []

    def add(name, beats, downs):
        if len(beats) < 8:
            return
        f, k = br.fold_bpm(br.bpm_of(beats))
        if abs(k - 1) > 1e-6:
            beats, downs = br.fold_grid(beats, downs, k)
        out.append({"name": name, "bpm": round(f, 2), "beats": np.round(beats, 4).tolist(), "downs": np.round(downs, 4).tolist()})

    fp = os.path.join(GRIDS, tid + ".json")
    if os.path.exists(fp):
        g = json.load(open(fp))
        add("djay", g["beats"], g["downbeats"])
    else:
        add("djay", *grid_from_sections([t for t, _ in it["sections"]], it["bpm"], it["duration"]))
    fp = os.path.join(br.RB, tid + ".json")
    if os.path.exists(fp):
        g = json.load(open(fp))
        add("rekordbox", np.array(g["beats"]) + br.RB_SHIFT, np.array(g["downbeats"]) + br.RB_SHIFT)
    b = br.bt_labels(tid)
    if b:
        add("Beat This!", *b)
    return out


def spectrogram(tid, path):
    q = br.npz_for(tid)
    if q:
        return np.load(q)["x"].astype(np.float32)
    sr, n = 22050, 2048
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", path, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    y = np.frombuffer(r.stdout, np.float32)
    if len(y) < n:
        return None
    e = np.geomspace(30, 10000, 66) / (sr / n)
    e = np.maximum.accumulate(np.maximum(e, np.arange(66) * 0.9 + 1))  # at least about one bin per band
    y = np.pad(y, n // 2)
    out, w, at = [], np.hanning(n), np.arange(0, len(y) - n, sr / 100).astype(int)
    for a in range(0, len(at), 2000):
        p = np.abs(np.fft.rfft(y[at[a:a + 2000, None] + np.arange(n)] * w, axis=1)) ** 2
        c = np.pad(np.cumsum(p, axis=1), ((0, 0), (1, 0)))
        lo = e[:64].astype(int)
        hi = np.maximum(e[2:].astype(int), lo + 1)
        out.append(np.log((c[:, hi] - c[:, lo]) / (hi - lo) + 1e-4))
    return np.concatenate(out).astype(np.float32)


def label_path(tid):
    return os.path.join(LABELS, tid + ".json")


def get(h, p):
    if p == "/sections":
        page = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "section_review.html"), encoding="utf-8").read()
        return h.send(page, "text/html; charset=utf-8")
    q = queue()
    if p == "/api/sec/list":
        return h.send({"types": TYPES, "items": [
            {"id": t, "reasons": q["by"][t]["reasons"], "done": os.path.exists(label_path(t))} for t in q["order"]]})
    tid = os.path.basename(p)
    it = q["by"].get(tid)
    if it is None:
        return h.send({"error": "not in the list"}, code=404)
    if p.startswith("/api/sec/audio/"):
        ext = os.path.splitext(it["file"])[1].lower()
        return h.send(open(br.lib_path(it["file"]), "rb").read(), {".m4a": "audio/mp4", ".flac": "audio/flac"}.get(ext, "audio/mpeg"))
    if p.startswith("/api/sec/track/"):
        x, sp = spectrogram(tid, br.lib_path(it["file"])), None
        if x is not None:
            lo, hi = np.percentile(x, 2), np.percentile(x, 99.5)
            sp = base64.b64encode(np.clip((x - lo) / (hi - lo + 1e-6) * 255, 0, 255).astype(np.uint8).tobytes()).decode()
        ans = json.load(open(label_path(tid), encoding="utf-8")) if os.path.exists(label_path(tid)) else None
        name = br.title(tid)
        if name == tid and it.get("title"):
            name = (it["artist"] + " - " if it.get("artist") else "") + it["title"]
        return h.send({"id": tid, "title": name, "reasons": it["reasons"], "sections": it["sections"], "letters": it.get("letters"),
                       "his_drop": it.get("his_drop"), "grids": grids(tid, it), "spec": sp, "answer": ans})
    return h.send({"error": "not found"}, code=404)


def post(h, p, r):
    it = queue()["by"].get(str(r.get("id")))
    if p != "/api/sec/answer" or it is None:
        return h.send({"error": "not in the list"}, code=404)
    sec = r.get("sections") or []
    if any(s["type"] not in TYPES for s in sec) or [s["start"] for s in sec] != sorted(s["start"] for s in sec):
        return h.send({"error": "bad sections"}, code=400)
    r.update(djay=it["sections"], reasons=it["reasons"], saved=time.strftime("%Y-%m-%d %H:%M:%S"))
    os.makedirs(LABELS, exist_ok=True)
    fp = label_path(it["id"])
    with br.lock:
        with open(fp + ".tmp", "w", encoding="utf-8") as f:
            json.dump(r, f)
        os.replace(fp + ".tmp", fp)
    return h.send({"ok": True})
