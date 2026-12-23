"""Run Beat This! Live (Juhasz, Widmer & Schlueter, ISMIR 2026; MIT licence) over the eval
sets and score it against eval.py's beat references.

python btl_eval.py <set filter> [checkpoint name, default beat_this_live]
Needs the repository cloned to DATA/ext/beat_this_live and the checkpoint re-saved
without pickled paths as DATA/ext/btl_ckpt/<name>_clean.pt.

The model is causal (causal convolutions, sliding-window causal attention), so one pass
over the whole song gives the same activations streaming would. Writes, per track,
DATA/cache/btl_<name>/<id>.npz with the beat / downbeat logits at 50 fps, and prints the
scores of its own causal peak picker (Shifted Causal Local Max).
"""
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import eval as E  # noqa: E402

sys.path.insert(0, os.path.join(E.DATA, "work", "ext", "beat_this_live"))


def activations(model, spect_fn, wav, device):
    import torch
    import soundfile as sf
    import soxr
    x, sr = sf.read(wav, dtype="float64")
    if x.ndim > 1:
        x = x.mean(1)
    x = soxr.resample(x, sr, 22050)
    with torch.inference_mode():
        s = spect_fn(torch.tensor(x, dtype=torch.float32, device=device))
        out = model(s[None])
    return out["beat"][0].float().cpu().numpy(), out["downbeat"][0].float().cpu().numpy()


def main(only, name="beat_this_live"):
    import torch
    from beat_this.inference import BeatThis, replace_state_dict_key
    from beat_this.preprocessing import LogMelSpect
    from beat_this.model.postprocessor import Postprocessor
    import inspect
    import grid_proto as G
    device = "cuda" if torch.cuda.is_available() else "cpu"
    ck = torch.load(os.path.join(E.DATA, "work", "ext", "btl_ckpt", name + "_clean.pt"), map_location=device, weights_only=True)
    hp = {k: v for k, v in ck["hyper_parameters"].items() if k in set(inspect.signature(BeatThis).parameters)}
    model = BeatThis(**hp)
    model.load_state_dict(replace_state_dict_key(ck["state_dict"], "model.", ""))
    model = model.to(device).eval()
    shift = -int(ck["hyper_parameters"].get("label_shift", 0))
    spect_fn = LogMelSpect(device=device)
    post = Postprocessor(type="minimal", fps=50)
    out_dir = os.path.join(E.CACHE, "btl_" + name)
    os.makedirs(out_dir, exist_ok=True)
    rows = []
    for it in E.items():
        if only not in it["set"] or not os.path.exists(E.ref_path(it)) or not os.path.exists(E.wav_path(it)):
            continue
        ref = json.load(open(E.ref_path(it)))
        if not ref.get("beats") or ref.get("usable") is False:
            continue
        p = os.path.join(out_dir, it["id"] + ".npz")
        if os.path.exists(p):
            z = np.load(p)
            b, d = z["beat"], z["downbeat"]
        else:
            b, d = activations(model, spect_fn, E.wav_path(it), device)
            np.savez_compressed(p, beat=b, downbeat=d)
        eb, ed = post.shifted_causal_local_max(torch.tensor(b), torch.tensor(d), shift=max(shift, 1),
                                               sclm_lookahead_size=1 if shift > 1 else None)
        r = dict(set=it["set"], id=it["id"])
        r.update(G.score(ref, np.asarray(eb[0], float), np.asarray(ed[0], float)))
        rows.append(r)
        print(it["id"], {k: round(float(v), 3) for k, v in r.items() if k not in ("set", "id")}, flush=True)
    keys = ["f", "cmlt", "amlt", "off_ms", "abs_ms", "jit_ms", "down_f"]
    print(f"{'set':16s} {'n':>4s} " + " ".join(f"{k:>8s}" for k in keys))
    for s in sorted(set(r["set"] for r in rows)) + ["ALL"]:
        rs = [r for r in rows if s == "ALL" or r["set"] == s]
        print(f"{s:16s} {len(rs):4d} " + " ".join(f"{np.nanmean([r.get(k, np.nan) for r in rs]):8.3f}" for k in keys))


if __name__ == "__main__":
    main(*sys.argv[1:])
