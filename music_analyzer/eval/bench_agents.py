"""Reference Python of engine/src/beat_agents.cpp (bench.py tracker). With the dedicated beat model
(label shift 3) pass DELAY=-0.026.

Multi-hypothesis constant-tempo grid beat tracker (causal, predictive).

A pool of agents, each a grid (anchor B, period P, next predicted beat E = B + P). Each agent
corrects its phase and period from the nn_beat peak inside the window around each predicted beat
(PLL style), and accumulates evidence: activation at its beat minus THETA (so absent beats are
penalised, which separates octave and off-beat variants that the plain 'beat minus between'
score cannot). Scores decay slowly (tau seconds). Agents are spawned from pairs of recent onsets
(nn_beat / nn_kick peaks) and from octave / ratio / off-beat variants of the leader; duplicates and
losers are removed. The leader's grid announces beats. Leader changes need a margin that grows
with how long the leader has held, plus a hold time.
"""
import math

PARAMS = dict(
    W=0.06,        # half window around a predicted beat for peak search (s)
    DELAY=0.007,   # nn_beat peaks ~7 ms after the beat
    A=0.35,         # phase correction gain
    BET=0.01,      # period correction gain (s per s of phase error)
    THETA=0.2,    # hit threshold on nn_beat: above it the beat scores +1, below -1 (scaled by SC)
    SC=0.15,    # activation expected at a beat; below it the beat counts as a miss
    KAPPA=0.0,     # if >0: window activation = max(nn_beat, KAPPA*nn_kick)
    LSQ=8,         # if >0: fit grid (phase, period) by least squares over the last LSQ peaks
    LSQ_MAXD=0.03,
    EDGE=1,        # if 1: a window maximum on its edge is not a beat (counts as a miss)
    RESEED=0,      # if >0: max leader-period agents seeded at recent onset phases per round
    RESEED_WIN=1.0,
    CEN=0.0,       # if >0: phase from activation centroid of samples >= CEN*peak
    PEAKMIN=0.10,  # below this the window has no peak: no correction
    TAU=4.0,       # score decay time constant (s)
    POOL=30,
    SPAWN_EVERY=25,  # hops between pool maintenance
    PK_THR=0.30,   # onset-peak threshold for spawning from pairs
    PK_WIN=4.0,    # recent-peak window for pair spawning (s)
    PK_TOP=8,      # strongest recent peaks used for pairs
    PLO=0.316, PHI=0.75,  # leader period range (s): 80-190 BPM prior
    M0=0.5,        # base margin for leader change
    REL=0.1,      # margin as a fraction of leader score
    AGE_S=10.0,    # leader age (s) at which the age factor saturates
    AGE_MAX=3.0,
    HOLD=1.0,      # challenger must stay ahead this long (s)
    KILL_FRAC=0.2, # kill agents below this fraction of the best score after KILL_AGE
    KILL_AGE=3.0,
    PMIN=0.2, PMAX=1.5,
)


class Agent:
    __slots__ = ("P", "B", "E", "n", "S", "tlast", "born", "db", "hist")

    def __init__(self, P, B, t):
        self.P = P
        self.B = B
        self.E = B + P
        self.n = 0
        self.S = 0.0
        self.tlast = t
        self.born = t
        self.db = [0.0, 0.0, 0.0, 0.0]
        self.hist = []


class Tracker:
    def __init__(self, fps=100, **kw):
        self.p = dict(PARAMS)
        self.p.update(kw)
        self.fps = fps
        self.dt = 1.0 / fps
        self.N = 1024
        self.rb = [0.0] * self.N
        self.rk = [0.0] * self.N
        self.rd = [0.0] * self.N
        self.agents = []
        self.leader = None
        self.lead_since = 0.0
        self.chal = None
        self.chal_since = 0.0
        self.last_ann = -1e9
        self.peaks = []  # (t, v)
        self.hop = 0

    # ------------------------------------------------------------------ helpers
    def _peak_pass(self, k):
        # causal peak detection for hop k-1 on nn_beat and nn_kick
        p = self.p
        N = self.N
        for ring, w in ((self.rb, 1.0), (self.rk, 1.0)):
            x0, x1, x2 = ring[(k - 2) % N], ring[(k - 1) % N], ring[k % N]
            if x1 >= p["PK_THR"] and x1 > x0 and x1 >= x2:
                self.peaks.append(((k - 1) / self.fps, x1))
        t = k / self.fps
        if len(self.peaks) > 64:
            self.peaks = [q for q in self.peaks if q[0] >= t - p["PK_WIN"] * 2]

    def _evaluate(self, a, t):
        p = self.p
        fps = self.fps
        W = p["W"]
        E = a.E
        lo = int(round((E - W) * fps))
        hi = int(round((E + W) * fps))
        N = self.N
        best = -1.0
        bj = lo
        bd = 0.0
        kap = p["KAPPA"]
        for j in range(lo, hi + 1):
            v = self.rb[j % N]
            if kap:
                kv = kap * self.rk[j % N]
                if kv > v:
                    v = kv
            if v > best:
                best = v
                bj = j
            d = self.rd[j % N]
            if d > bd:
                bd = d
        tp_last = [0.0]
        if p["EDGE"] and (bj == lo or bj == hi):
            best = 0.0  # a monotone tail, not a beat: the window does not contain this beat
        if best >= p["PEAKMIN"]:
            if p["CEN"]:
                sw = 0.0
                sj = 0.0
                thr = p["CEN"] * best
                for j in range(lo, hi + 1):
                    v = self.rb[j % N]
                    if v >= thr:
                        sw += v
                        sj += v * j
                tp = sj / sw / fps
            else:
                tp = bj / fps
            e = tp - p["DELAY"] - E
            tp_last[0] = tp - p["DELAY"]
            if e > W:
                e = W
            elif e < -W:
                e = -W
            B = E + p["A"] * e
            P = a.P + p["BET"] * e
            P = min(max(P, p["PMIN"]), p["PMAX"])
        else:
            B = E
            P = a.P
        ev = (best - p["THETA"]) / p["SC"]
        ev = -1.0 if ev < -1.0 else (1.0 if ev > 1.0 else ev)
        a.S = a.S * math.exp(-(E - a.tlast) / p["TAU"]) + ev
        a.tlast = E
        q = a.n % 4
        for i in range(4):
            a.db[i] *= 0.98
        a.db[q] += bd
        K = p["LSQ"]
        if K and best >= p["PEAKMIN"]:
            a.hist.append((a.n, B - E + E))  # placeholder replaced below
            a.hist[-1] = (a.n, tp_last[0])
            if len(a.hist) > K:
                del a.hist[0]
            if len(a.hist) >= 3:
                m = len(a.hist)
                mn = sum(h[0] for h in a.hist) / m
                mt = sum(h[1] for h in a.hist) / m
                sxx = sum((h[0] - mn) ** 2 for h in a.hist)
                if sxx > 0:
                    sl = sum((h[0] - mn) * (h[1] - mt) for h in a.hist) / sxx
                    if abs(sl - a.P) < p["LSQ_MAXD"] * a.P and p["PMIN"] <= sl <= p["PMAX"]:
                        P = sl
                        B = mt + sl * (a.n - mn) - sl * 0.0
        a.n += 1
        a.B = B
        a.P = P
        a.E = B + P

    def _same(self, a, P, ph):
        # is there an agent with the same grid (period ~ P, phase ~ ph)?
        if abs(a.P - P) > 0.012 * P:
            return False
        d = (ph - a.E) % a.P
        d = min(d, a.P - d)
        return d < 0.03

    # ------------------------------------------------------------------ main
    def step(self, i, fr):
        p = self.p
        fps = self.fps
        t = fr["time"]
        k = int(round(t * fps))
        N = self.N
        self.rb[k % N] = fr["nn_beat"]
        self.rk[k % N] = fr["nn_kick"]
        self.rd[k % N] = fr["nn_downbeat"]
        self._peak_pass(k)

        # evaluate grid points whose window has closed
        for a in self.agents:
            if a.E < t - 1.0:  # stale (e.g. new agent or after a gap): skip ahead without evidence
                while a.E < t - 0.5:
                    a.E += a.P
                    a.n += 1
                    a.B = a.E - a.P
            while a.E + p["W"] <= t:
                self._evaluate(a, t)

        out = []
        if self.hop % p["SPAWN_EVERY"] == 0:
            self._maintain(t)
        self._choose_leader(t)
        L = self.leader
        if L is not None and L in self.agents:
            E = L.E
            if t - self.dt <= E < t + self.dt and E > self.last_ann + 0.05:
                q = L.n % 4
                is_down = max(range(4), key=lambda z: L.db[z]) == q
                out.append((E, is_down))
                self.last_ann = E
        self.hop += 1
        return out

    def _maintain(self, t):
        p = self.p
        # 1) spawn from pairs of recent onset peaks
        recent = [q for q in self.peaks if q[0] >= t - p["PK_WIN"]]
        recent.sort(key=lambda q: -q[1])
        recent = sorted(recent[:p["PK_TOP"]])
        cands = []
        for x in range(len(recent)):
            for y in range(x + 1, len(recent)):
                ta, va = recent[x]
                tb, vb = recent[y]
                d = tb - ta
                for m in (1, 2, 3, 4):
                    P = d / m
                    if p["PMIN"] <= P <= 1.1:
                        cands.append((va + vb, P, tb))
        cands.sort(reverse=True)
        spawned = 0
        for _, P, ph in cands:
            if spawned >= 4:
                break
            if any(self._same(a, P, ph) for a in self.agents):
                continue
            a = Agent(P, ph, t)
            while a.E < t - 0.5:
                a.E += a.P
            self.agents.append(a)
            spawned += 1
        # 2) octave / ratio / off-beat variants of the leader
        L = self.leader
        if L is not None and L in self.agents:
            for P, ph in ((2 * L.P, L.B), (L.P / 2, L.B), (1.5 * L.P, L.B),
                          (2.0 / 3 * L.P, L.B), (L.P, L.B + L.P / 2)):
                if not (p["PMIN"] <= P <= p["PMAX"]):
                    continue
                if any(self._same(a, P, ph) for a in self.agents):
                    continue
                a = Agent(P, ph, t)
                while a.E < t - 0.5:
                    a.E += a.P
                self.agents.append(a)
        # 2b) phase re-seeds: the leader's period at the phases of recent strong onsets
        #     (recovers a locked tempo whose phase has slipped outside the peak window)
        if L is not None and L in self.agents and p["RESEED"]:
            n_re = 0
            for tp_, v_ in reversed(self.peaks):
                if t - tp_ > p["RESEED_WIN"] or v_ < p["PK_THR"]:
                    continue
                ph = tp_ - p["DELAY"]
                if any(self._same(a, L.P, ph) for a in self.agents):
                    continue
                a = Agent(L.P, ph, t)
                while a.E < t - 0.5:
                    a.E += a.P
                self.agents.append(a)
                n_re += 1
                if n_re >= p["RESEED"]:
                    break
        # 3) kill losers and duplicates
        if self.agents:
            best = max(a.S for a in self.agents)
            keep = []
            for a in self.agents:
                if a is L:
                    keep.append(a)
                    continue
                age = t - a.born
                if age > p["KILL_AGE"] and (a.S < p["KILL_FRAC"] * best or a.S < 0):
                    continue
                keep.append(a)
            self.agents = keep
            # duplicates: keep the higher score, protect the leader
            keep = []
            for a in sorted(self.agents, key=lambda z: (z is L, z.S), reverse=True):
                if any(self._same(b, a.P, a.E) for b in keep):
                    continue
                keep.append(a)
            self.agents = keep
            if len(self.agents) > p["POOL"]:
                self.agents.sort(key=lambda z: (z is L, z.S), reverse=True)
                self.agents = self.agents[:p["POOL"]]

    def _choose_leader(self, t):
        p = self.p
        if not self.agents:
            return
        elig = [a for a in self.agents if p["PLO"] <= a.P <= p["PHI"]]
        if not elig:
            return
        best = max(elig, key=lambda a: a.S)
        if self.leader is None or self.leader not in self.agents or not (p["PLO"] <= self.leader.P <= p["PHI"]):
            self.leader = best
            self.lead_since = t
            self.chal = None
            return
        L = self.leader
        if best is L:
            self.chal = None
            return
        age = min((t - self.lead_since) / p["AGE_S"], p["AGE_MAX"])
        margin = (p["M0"] + p["REL"] * max(L.S, 0.0)) * (1.0 + age)
        if best.S - L.S > margin:
            if self.chal is not best:
                self.chal = best
                self.chal_since = t
            elif t - self.chal_since >= p["HOLD"]:
                self.leader = best
                self.lead_since = t
                self.chal = None
        else:
            self.chal = None
