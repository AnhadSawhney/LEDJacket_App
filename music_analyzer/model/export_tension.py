"""Export a trained TensionNet checkpoint (tension_train.py) to the .ljslow file the C++ core loads
with Analyzer::load_tension_model.

python export_tension.py <checkpoint.pt> <out.ljslow> [temper]

The header carries what the countdown tracker needs: the beats-to-go class edges, how often
each class occurs in training (the tracker divides the net's probabilities by this), and how
strongly to do so (`temper`, see tension_eval.py). Check the C++ side with check_tension.py.
"""
import glob
import os
import struct
import sys

import torch

import slow_dataset as D
import tension_data as T
import tension_eval as E
import tension_train as M


def main(ckpt_path, out_path, temper=1.0):
    ck = torch.load(ckpt_path, map_location="cpu", weights_only=False)
    n_out = ck.get("n_out", M.N_OUT)
    net = M.TensionNet(ck["n_in"], ck["hidden"], n_out=n_out)
    net.load_state_dict(ck["state"])
    net.eval()
    assert ck["n_in"] == D.N_FEAT + 2 * len(M.CLOCK), (ck["n_in"], D.N_FEAT)
    train = [t for t in (M.load(p) for p in sorted(glob.glob(os.path.join(M.DATA, "training", "tension_data", "*.npz")))) if t["split"] == "train"]
    pd, pr = E.class_prior(train, "ttd"), E.class_prior(train, "ttr")
    header = "\n".join([
        "kind=tension", f"n_feat={ck['n_in']}", f"proj={net.inp.out_features}", f"hidden={ck['hidden']}", f"n_out={n_out}", f"n_aux={n_out - M.N_OUT}",
        f"drop_threshold={ck['thr']}", f"release_threshold={ck['thr_rel']}", f"temper={temper}",
        f"n_slot={D.N_SLOT}", f"n_build={D.N_BUILD}", "bands=" + ",".join(f"{lo}:{hi}" for lo, hi in D.BANDS), "fps=100",
        "clock=" + ",".join(str(c) for c in M.CLOCK), "tt_edges=" + ",".join(str(int(e)) for e in T.TT_EDGES),
        "prior_ttd=" + ",".join("%.6g" % v for v in pd), "prior_ttr=" + ",".join("%.6g" % v for v in pr),
    ]).encode()
    tensors = {k: v.detach().float().numpy().ravel() for k, v in net.state_dict().items()}
    with open(out_path, "wb") as f:
        f.write(b"LJSN")
        f.write(struct.pack("<I", 1))
        f.write(struct.pack("<I", len(header)))
        f.write(header)
        f.write(struct.pack("<I", len(tensors)))
        for name, arr in tensors.items():
            nb = name.encode()
            f.write(struct.pack("<I", len(nb)))
            f.write(nb)
            f.write(struct.pack("<I", arr.size))
            f.write(arr.astype("<f4").tobytes())
    print("wrote", out_path, sum(a.size for a in tensors.values()), "params")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 1.0)
