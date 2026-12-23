"""Training arrays from the Yadati et al. 2018 expert labels (drops, build-ups, breaks).

DATA/groundtruth/yadati/labels.jsonl -> DATA/model_data/yd_<id>.npz with features and
only the structure targets (section, drop, time_to_drop) plus hype from the dataset's
timed comments. Other heads are masked out. Tracks whose id hashes to the test third
(md5 % 3 == 0) are skipped here and kept for music_analyzer/eval (set "yadati").
"""
import hashlib
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_dataset as B  # noqa: E402
import features as F  # noqa: E402
import sections as S  # noqa: E402

LABELS = os.path.join(B.DATA, "groundtruth", "yadati", "labels.jsonl")


def is_test(yid):
    return int(hashlib.md5(("yd_" + str(yid)).encode()).hexdigest(), 16) % 3 == 0


def build(d):
    tid = "yd_" + str(d["id"])
    out = os.path.join(B.OUT, tid + ".npz")
    if os.path.exists(out):
        return tid, "exists"
    mono = F.load_mono48(B.lib_path(d["path"]))
    x = F.features(mono)
    n = len(x)
    mix_db = B.frame_energy_db(mono)
    ev = d.get("events", [])
    ts = lambda k: sorted(e["t"] for e in ev if e["type"] == k)
    drops, bs, be, ks, ke = ts("drop"), ts("buildup_start"), ts("buildup_end"), ts("breakdown_start"), ts("breakdown_end")
    section = np.full(n, -100, np.int16)
    fr = lambda t: int(np.clip(t * B.FPS, 0, n))
    # Drop: from the drop to the next build / break start (at most 60 s).
    starts_after = sorted(bs + ks)
    for t in drops:
        nxt = next((s for s in starts_after if s > t + 4), t + 60)
        section[fr(t):fr(min(nxt, t + 60))] = 3
    for a in bs:  # build: start to its end, or to the next drop
        b = next((x for x in be if x >= a), None)
        b2 = next((x for x in drops if x >= a), None)
        end = min([v for v in (b, b2) if v is not None] or [a + 30])
        section[fr(a):fr(end)] = 2
    for a in ks:
        b = next((x for x in ke if x >= a), a + 30)
        section[fr(a):fr(b)] = np.where(section[fr(a):fr(b)] == 2, 2, 4)
    if drops:  # intro: before the first labelled event
        first = min(drops + bs + ks)
        section[:fr(first)] = np.where(section[:fr(first)] == -100, 1, section[:fr(first)])
    section[mix_db[:n] < -55] = 0
    drop_on = B.event_frames(drops, n)
    ttd = S.time_to_next(n, drops).astype(np.float16)
    hype = np.zeros(n, np.float16)
    have = {"sections": 1}
    tc = [c for c in (d.get("timed_comments") or []) if isinstance(c, (int, float))]
    if len(tc) >= 30:
        h = np.zeros(n)
        for t in tc:
            i = int((t - B.HYPE_DELAY_S) * B.FPS)
            if 0 <= i < n:
                h[i] += 1
        k = np.exp(-0.5 * (np.arange(-600, 601) / (B.HYPE_SIGMA_S * B.FPS)) ** 2)
        h = np.convolve(h, k, mode="same")
        hype = np.clip(h / max(np.percentile(h, 97), 1e-6), 0, 1.5).astype(np.float16)
        have["hype"] = 1
    z = lambda *s: np.zeros(s, np.float16)
    tmp = out[:-4] + ".partial"
    with open(tmp, "wb") as fh:
        np.savez_compressed(fh, x=x.astype(np.float16), onsets=np.zeros((n, 5), np.uint8), stem_now=z(n, 4),
                            future=z(n, 15), future_ok=np.zeros((n, 5), np.uint8),
                            bass_pc=np.full(n, 12, np.int8), lead_pc=np.full(n, 12, np.int8),
                            section=section, drop_on=drop_on, ttd=ttd, hype=hype, key=np.full(n, -100, np.int16),
                            have=json.dumps(have))
    os.replace(tmp, out)
    return tid, have


def _job(d):
    try:
        return build(d)
    except Exception as e:
        return "yd_" + str(d.get("id")), "FAILED " + repr(e)


def main():
    rows = [json.loads(l) for l in open(LABELS, encoding="utf-8")]
    rows = [r for r in rows if not is_test(r["id"]) and any(e["type"] == "drop" for e in r.get("events", []))]
    print(len(rows), "training tracks", flush=True)
    with Pool(4) as p:
        for tid, res in p.imap_unordered(_job, rows):
            print(tid, res, flush=True)


if __name__ == "__main__":
    main()
