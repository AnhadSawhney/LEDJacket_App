"""Web tempo/key database for the user's tracks: DATA/groundtruth/web_bpm.json.

  python bpm_lookup.py [only_disputed]

For each track (library + library_more) it asks songbpm.com (search, then the song page: tempo, key, mode,
duration) and Deezer (by ISRC, else search: bpm). A songbpm hit is kept only if its duration is within 6 s
of our audio, so remixes and namesakes are rejected. Resumable: tracks already in the file are skipped.
Polite: about one request a second.
"""
import csv
import glob
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lj_data import DATA, lib_path  # noqa: E402,F401
OUT = os.path.join(DATA, "groundtruth", "web_bpm.json")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
jar = CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
opener.addheaders = [("User-Agent", UA)]
last = [0.0]


def get(url, data=None, gap=1.1):
    wait = last[0] + gap - time.time()
    if wait > 0:
        time.sleep(wait)
    last[0] = time.time()
    body = urllib.parse.urlencode(data).encode() if data else None
    for attempt in range(3):
        try:
            with opener.open(url, body, timeout=20) as r:
                return r.geturl(), r.read().decode("utf-8", "replace")
        except Exception as e:
            if getattr(e, "code", None) == 404:
                return url, ""
            time.sleep(5 * (attempt + 1))
    return url, ""


def text(html):
    html = re.sub(r"(?s)<(script|style).*?</\1>", " ", html)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&nbsp;", " ")


def mmss(s):
    m = re.match(r"(\d+):(\d\d)", s or "")
    return int(m.group(1)) * 60 + int(m.group(2)) if m else None


def clean(s):
    s = re.sub(r"\[[^\]]*\]", " ", s or "")
    s = re.sub(r"\((?:[^)]*(?:premiere|out now|free download|official)[^)]*)\)", " ", s, flags=re.I)
    s = re.sub(r"\b(free download|out now|premiere)\b", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" -|")


def songbpm(query, dur):
    if not jar:
        get("https://songbpm.com/")
    url, html = get("https://songbpm.com/searches", {"query": query})
    links = []
    for h in re.findall(r'href="(/@[^"/]+/[^"/]+)"', html):
        if h not in links:
            links.append(h)
    for h in links[:4]:
        _, page = get("https://songbpm.com" + h)
        t = text(page)
        bpm = re.search(r"Tempo \(BPM\) (\d+(?:\.\d+)?)", t)
        if not bpm:
            continue
        d = mmss((re.search(r"Duration (\d+:\d\d)", t) or [None, None])[1] if re.search(r"Duration (\d+:\d\d)", t) else None)
        if dur and d and abs(d - dur) > 6:
            continue
        key = re.search(r"Key ([A-G][♯#]?(?:/[A-G][♭b])?)", t)
        mode = re.search(r"a (major|minor) mode", t)
        return {"bpm": float(bpm.group(1)), "key": key.group(1) if key else None, "mode": mode.group(1) if mode else None,
                "dur": d, "url": "https://songbpm.com" + h, "dur_checked": bool(dur and d)}
    return None


def deezer(isrc, query, dur):
    try:
        if isrc:
            _, j = get("https://api.deezer.com/track/isrc:" + isrc, gap=0.2)
            t = json.loads(j or "{}")
            if t.get("id"):
                return {"bpm": float(t.get("bpm") or 0), "dur": t.get("duration"), "id": t["id"], "by": "isrc"}
        _, j = get("https://api.deezer.com/search?" + urllib.parse.urlencode({"q": query, "limit": 5}), gap=0.2)
        for r in json.loads(j or "{}").get("data", []):
            if dur and abs((r.get("duration") or 0) - dur) > 6:
                continue
            _, t = get("https://api.deezer.com/track/%d" % r["id"], gap=0.2)
            t = json.loads(t or "{}")
            return {"bpm": float(t.get("bpm") or 0), "dur": t.get("duration"), "id": r["id"], "by": "search"}
    except Exception:
        pass
    return None


def tracks():
    rows = {r["Soundcloud - id"]: r for r in csv.DictReader(open(os.path.join(DATA, "work", "logs", "soundcloud_library.csv"), encoding="utf-8-sig"))}
    out = []
    for g in sorted(glob.glob(os.path.join(DATA, "groundtruth", "rekordbox_grids", "*.json"))):
        tid = os.path.basename(g)[:-5]
        if "_" in tid:
            continue
        r = rows.get(tid, {})
        info = os.path.join(DATA, "songs", "library", "info", tid + ".info.json")
        j = json.load(open(info, encoding="utf-8")) if os.path.exists(info) else {}
        name = r.get("Track name") or j.get("title") or ""
        artist = r.get("Artist name") or ""
        if not artist and " - " not in name:
            artist = j.get("uploader") or ""
        dur = j.get("duration")
        if dur is None:
            for pre in ("lib_", "lm_"):
                for dd in ("beat_data", "beat_data_excluded"):
                    p = os.path.join(DATA, "training", dd, pre + tid + ".npz")
                    if os.path.exists(p):
                        import numpy as np
                        dur = len(np.load(p)["x"]) / 100.0
        out.append({"id": tid, "query": clean((artist + " " + name).strip()), "isrc": r.get("ISRC") or "", "dur": dur})
    return out


def main():
    db = json.load(open(OUT, encoding="utf-8")) if os.path.exists(OUT) else {}
    todo = tracks()
    if "only_disputed" in sys.argv:
        f = json.load(open(os.path.join(DATA, "training", "beat_data", "rekordbox_fusion.json")))
        todo = [t for t in todo if not f.get(t["id"], "").startswith("rekordbox")]
    n = 0
    for t in todo:
        if t["id"] in db:
            continue
        db[t["id"]] = {"query": t["query"], "dur": t["dur"], "songbpm": songbpm(t["query"], t["dur"]),
                       "deezer": deezer(t["isrc"], t["query"], t["dur"])}
        n += 1
        if n % 20 == 0:
            json.dump(db, open(OUT, "w", encoding="utf-8"), indent=0, ensure_ascii=False)
            hits = sum(1 for v in db.values() if v.get("songbpm"))
            print(time.strftime("%H:%M"), "looked up", len(db), "of", len(todo), "| songbpm hits", hits, flush=True)
    json.dump(db, open(OUT, "w", encoding="utf-8"), indent=0, ensure_ascii=False)
    print("done", len(db), "songbpm hits", sum(1 for v in db.values() if v.get("songbpm")), flush=True)


if __name__ == "__main__":
    main()
