"""Where the training library is. It lives on an external drive, in <drive>:/LEDJacket_music (see the README.md there).

  from lj_data import DATA, lib_path

DATA is the library's folder on whichever drive letter it got; LJ_DATA overrides it. When the drive is not attached this
stops with a message asking for it, so nothing starts on a missing or half library. lib_path() turns a path saved before
the move (or under another drive letter) into the file's place now.
"""
import os
import string
import sys

NAME = "LEDJacket_music"
MARKER = "library_id.txt"  # only a complete library has it
GROUP = {}
for _g, _n in {"songs": "library library_more giantsteps mshoxxdb extra live_sets",
               "training": "beat_data beat_data_excluded model_data slow_data slow_data_v0 slow_data_v1 tension_data tension_data_eng "
                           "tension_review teacher teacher_gt",
               "analysis": "djay rekordbox", "work": "cache bench experiments scripts ext"}.items():
    for _x in _n.split():
        GROUP[_x] = _g


def find():
    env = os.environ.get("LJ_DATA") or os.environ.get("LJ_MUSIC_DATA")
    for r in [env] if env else [d + ":/" + NAME for d in "E" + string.ascii_uppercase.replace("E", "")]:
        if os.path.exists(os.path.join(r, MARKER)):
            return r.replace("\\", "/").rstrip("/")
    return None


DATA = find()
if DATA is None:
    sys.exit("The training library is not here. Attach the external drive (E:, folder " + NAME + ") and try again.")


def lib_path(path):
    p = path.replace("\\", "/")
    if "/" + NAME + "/" in p:
        return DATA + "/" + p.split("/" + NAME + "/", 1)[1]
    if "/LEDJacket_music_data/" not in p:
        return path
    r = p.split("/LEDJacket_music_data/", 1)[1]
    if r.startswith("djay/in/library/"):  # were hard links to the songs
        n = r.rsplit("/", 1)[1]
        for d in ("library", "library_more"):
            q = "/".join((DATA, "songs", d, "audio", n))
            if os.path.exists(q):
                return q
        return q
    top = r.split("/", 1)[0]
    return DATA + "/" + (GROUP[top] + "/" if top in GROUP else "") + r
