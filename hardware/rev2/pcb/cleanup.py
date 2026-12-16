"""Post-route clean-up (Task 15, MIT): the grid router joins an island anywhere on its copper, so a fan-out
escape can end in a via or stub that nothing uses any more (DRC via_dangling / track_dangling). Remove such
dead ends at their source, sweeping until stable:

  * a via that connects fewer than two layers (tracks ending on it, pads it sits in, plane polygons of its
    net) is removed;
  * a track end that touches nothing is pulled back to the farthest connection point along the track (a
    T-junction of another track of the net, or a via); a track with none is removed.
Locked copper of the high-speed nets (pcb/route_hs.hs_nets) is never changed; unused fan-out escapes go.
"""
import math

import pcbnew

TOL = 0.002   # mm


def _xy(v):
    return (pcbnew.ToMM(v.x), pcbnew.ToMM(v.y))


def _proj(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1]), t


def _sweep_net(board, net, segs, vias, pads, zones, protect=frozenset()):
    """one pass over a net; returns True if something changed"""
    S = [(t, _xy(t.GetStart()), _xy(t.GetEnd()), t.GetLayer(), pcbnew.ToMM(t.GetWidth()) / 2) for t in segs]
    V = [(v, _xy(v.GetPosition()), pcbnew.ToMM(v.GetWidth(pcbnew.F_Cu)) / 2) for v in vias]
    for (v, c, r) in V:
        if v.IsLocked() and v.GetNetname() in protect:     # high-speed copper (route_hs) is never touched
            continue
        layers = set()
        for (t, a, b, L, hw) in S:
            if L in layers:
                continue
            if math.dist(a, c) <= r + TOL or math.dist(b, c) <= r + TOL or _proj(c, a, b)[0] <= hw + TOL:
                layers.add(L)
        vp = v.GetPosition()
        for p in pads:
            for L in (pcbnew.F_Cu, pcbnew.B_Cu):
                if p.IsOnLayer(L) and p.HitTest(vp, pcbnew.FromMM(r)):
                    layers.add(L)
        for z in zones:
            if z.Outline().Contains(vp):
                layers.add(z.GetLayer())
        if len(layers) < 2:
            board.Remove(v)
            return True
    for i, (t, a, b, L, hw) in enumerate(S):
        if t.IsLocked() and t.GetNetname() in protect:
            continue
        others = [s for j, s in enumerate(S) if j != i and s[3] == L]

        def connected(p):
            if any(math.dist(p, c) <= r + TOL for (_, c, r) in V):
                return True
            vp = pcbnew.VECTOR2I(pcbnew.FromMM(p[0]), pcbnew.FromMM(p[1]))
            if any(pd.IsOnLayer(L) and pd.HitTest(vp, pcbnew.FromMM(hw)) for pd in pads):
                return True
            return any(_proj(p, oa, ob)[0] <= ohw + TOL for (_, oa, ob, _, ohw) in others)
        for end, keep, is_start in ((a, b, True), (b, a, False)):
            if connected(end):
                continue
            pts = []
            for (_, oa, ob, _, _) in others:
                for q in (oa, ob):
                    d, tt = _proj(q, keep, end)
                    if d <= hw + TOL and tt > 1e-6:
                        pts.append(tt)
            for (_, c, r) in V:
                d, tt = _proj(c, keep, end)
                if d <= r and tt > 1e-6:
                    pts.append(tt)
            if not pts:
                board.Remove(t)
                return True
            tt = max(pts)
            if tt >= 1 - 1e-6:
                continue
            q = (keep[0] + (end[0] - keep[0]) * tt, keep[1] + (end[1] - keep[1]) * tt)
            newp = pcbnew.VECTOR2I(pcbnew.FromMM(q[0]), pcbnew.FromMM(q[1]))
            (t.SetStart if is_start else t.SetEnd)(newp)
            return True
    return False


def apply(board, protect=frozenset()):
    zones_all = [z for z in board.Zones() if not z.GetIsRuleArea()]
    pads_all = {}
    for p in board.GetPads():
        pads_all.setdefault(p.GetNetCode(), []).append(p)
    removed = 0
    dirty = None                       # nets to (re)check
    while True:
        bynet = {}
        for t in board.GetTracks():
            bynet.setdefault(t.GetNetCode(), ([], []))[t.GetClass() == "PCB_VIA"].append(t)
        nets = [n for n in bynet if n and (dirty is None or n in dirty)]
        dirty = set()
        for n in nets:
            segs, vias = bynet[n]
            while _sweep_net(board, n, segs, vias, pads_all.get(n, []),
                             [z for z in zones_all if z.GetNetCode() == n], protect):
                removed += 1
                mine = [t for t in board.GetTracks() if t.GetNetCode() == n]
                segs = [t for t in mine if t.GetClass() != "PCB_VIA"]
                vias = [t for t in mine if t.GetClass() == "PCB_VIA"]
                dirty.add(n)
        if not dirty:
            break
    return removed
