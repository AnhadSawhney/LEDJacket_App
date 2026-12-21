"""The small causal multi-task model ("LJ music net").

Designed to run on a phone inside the analysis thread, one frame every 10 ms:
about 150k parameters and 0.3 MFLOP per frame. Everything is causal (no lookahead),
and the architecture is deliberately plain so the C++ side can implement it by hand:

    x_t (64 log-mel, gain normalised)
    -> causal Conv1d(64 -> C, k=5)            + ReLU
    -> causal Conv1d(C -> C, k=3, dilation=2) + ReLU
    -> GRU(C -> H), one step per frame
    -> Linear(H -> outputs)

Outputs are listed in HEADS: (name, size, kind). Kinds: "logit" (sigmoid, BCE),
"reg" (regression), "class" (softmax).
"""
import torch
import torch.nn as nn

HEADS = [
    # Instant events (frame where the sound starts).
    ("kick", 1, "logit"),
    ("snare", 1, "logit"),
    ("hat", 1, "logit"),
    ("beat", 1, "logit"),
    ("downbeat", 1, "logit"),
    # What each stem is doing now: level relative to the mix's running level.
    ("stem_now", 4, "reg"),          # drums, bass, vocals, other
    # Prediction: future levels of drums, bass and the whole mix at 0.5, 1, 2, 4, 8 s.
    ("future", 15, "reg"),
    # Pitch classes: bass note and lead (melody) note, 12 classes + "none".
    ("bass_pc", 13, "class"),
    ("lead_pc", 13, "class"),
    # Structure: section now (silence, intro, build, drop, break, outro), drop start
    # event, and time until the next drop start (seconds / 32, 1 = none within 32 s).
    ("section", 6, "class"),
    ("drop", 1, "logit"),
    ("time_to_drop", 1, "reg"),
    # Listener excitement: where SoundCloud listeners comment (0..1.5).
    ("hype", 1, "reg"),
    # Key: tonic * 2 + minor (C major = 0, C minor = 1, ...).
    ("key", 24, "class"),
]
FUTURE_HORIZONS_S = [0.5, 1.0, 2.0, 4.0, 8.0]
STEMS = ["drums", "bass", "vocals", "other"]
N_OUT = sum(n for _, n, _ in HEADS)


def head_slices():
    out, a = {}, 0
    for name, n, kind in HEADS:
        out[name] = (slice(a, a + n), kind)
        a += n
    return out


class CausalConv(nn.Module):
    def __init__(self, cin, cout, k, dilation=1):
        super().__init__()
        self.pad = (k - 1) * dilation
        self.conv = nn.Conv1d(cin, cout, k, dilation=dilation)

    def forward(self, x):  # (B, C, T)
        return self.conv(nn.functional.pad(x, (self.pad, 0)))


class LJMusicNet(nn.Module):
    def __init__(self, n_mel=64, channels=96, hidden=128):
        super().__init__()
        self.c1 = CausalConv(n_mel, channels, 5)
        self.c2 = CausalConv(channels, channels, 3, dilation=2)
        self.gru = nn.GRU(channels, hidden, batch_first=True)
        self.out = nn.Linear(hidden, N_OUT)
        self.channels, self.hidden, self.n_mel = channels, hidden, n_mel

    def forward(self, x, h0=None):  # x: (B, T, n_mel)
        y = torch.relu(self.c1(x.transpose(1, 2)))
        y = torch.relu(self.c2(y))
        y, h = self.gru(y.transpose(1, 2), h0)
        return self.out(y), h

    def n_params(self):
        return sum(p.numel() for p in self.parameters())
