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
_GRAVE = []


def _xy(v):
    return (pcbnew.ToMM(v.x), pcbnew.ToMM(v.y))


def _proj(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(a[0] + t * dx - p[0], a[1] + t * dy - p[1]), t


def _clean_net(segs, vias, pads, zones, protect_locked):
    """work on plain data; segs: [a, b, layer, hw, locked, alive], vias: [c, r, locked, alive]; returns changes"""
    changed = 0
    while True:
        hit = False
        for v in vias:
            if not v[3] or (v[2] and protect_locked):
                continue
            c, r = v[0], v[1]
            layers = set()
            for o in segs:
                a, b, L, hw, alive = o[0], o[1], o[2], o[3], o[5]
                if alive and L not in layers and (math.dist(a, c) <= r + TOL or math.dist(b, c) <= r + TOL or
                                                  _proj(c, a, b)[0] <= hw + TOL):
                    layers.add(L)
            for (x0, y0, x1, y1, pl) in pads:
                if x0 - r <= c[0] <= x1 + r and y0 - r <= c[1] <= y1 + r:
                    layers |= pl
            for (L, contains) in zones:
                if contains(c):
                    layers.add(L)
            if len(layers) < 2:
                v[3] = False
                hit = True
        for i, sg in enumerate(segs):
            if not sg[5] or (sg[4] and protect_locked):
                continue
            a, b, L, hw = sg[0], sg[1], sg[2], sg[3]
            others = [o for j, o in enumerate(segs) if j != i and o[5] and o[2] == L]

            def connected(p):
                if any(v[3] and math.dist(p, v[0]) <= v[1] + TOL for v in vias):
                    return True
                if any(L in pl and x0 - hw <= p[0] <= x1 + hw and y0 - hw <= p[1] <= y1 + hw for (x0, y0, x1, y1, pl) in pads):
                    return True
                if any(zl == L and contains(p) for (zl, contains) in zones):      # ends in a plane / pour of its net
                    return True
                return any(_proj(p, o[0], o[1])[0] <= o[3] + TOL for o in others)
            for k, (end, keep) in enumerate(((a, b), (b, a))):
                if connected(end):
                    continue
                pts = []
                for o in others:
                    for q in (o[0], o[1]):
                        d, tt = _proj(q, keep, end)
                        if d <= hw + TOL and tt > 1e-6:
                            pts.append(tt)
                for v in vias:
                    if v[3]:
                        d, tt = _proj(v[0], keep, end)
                        if d <= v[1] and tt > 1e-6:
                            pts.append(tt)
                if not pts:
                    sg[5] = False
                    hit = True
                    break
                tt = max(pts)
                if tt >= 1 - 1e-6:
                    continue
                q = (keep[0] + (end[0] - keep[0]) * tt, keep[1] + (end[1] - keep[1]) * tt)
                sg[k] = q
                sg[6] = True
                a, b = sg[0], sg[1]
                hit = True
        if not hit:
            return changed
        changed += 1


def apply(board, protect=frozenset()):
    """returns the number of items removed or trimmed"""
    bynet = {}
    for t in list(board.GetTracks()):
        d = bynet.setdefault(t.GetNetname(), ([], [], []))
        if t.GetClass() == "PCB_VIA":
            d[1].append([_xy(t.GetPosition()), pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu)) / 2, t.IsLocked(), True, t])
        elif t.GetClass() == "PCB_TRACK":
            d[0].append([_xy(t.GetStart()), _xy(t.GetEnd()), t.GetLayer(), pcbnew.ToMM(t.GetWidth()) / 2, t.IsLocked(), True,
                         False, t])
    pads = {}
    for p in board.GetPads():
        bb = p.GetBoundingBox()
        ls = set(range(64)) if p.GetDrillSize().x > 0 else {L for L in (pcbnew.F_Cu, pcbnew.B_Cu) if p.IsOnLayer(L)}
        pads.setdefault(p.GetNetname(), []).append((pcbnew.ToMM(bb.GetLeft()), pcbnew.ToMM(bb.GetTop()),
                                                    pcbnew.ToMM(bb.GetRight()), pcbnew.ToMM(bb.GetBottom()), ls))
    zones = {}
    for z in board.Zones():
        if z.GetIsRuleArea() or z.GetZoneName().startswith("$teardrop"):
            continue
        ol = z.Outline()
        zones.setdefault(z.GetNetname(), []).append(
            (z.GetLayer(), lambda c, ol=ol: ol.Contains(pcbnew.VECTOR2I(pcbnew.FromMM(c[0]), pcbnew.FromMM(c[1])))))
    n = 0
    kill, trim = [], []
    for netname, (segs, vias, _) in bynet.items():
        if not netname:
            continue
        _clean_net(segs, vias, pads.get(netname, []), zones.get(netname, []), netname in protect)
        kill += [v[4] for v in vias if not v[3]] + [s[7] for s in segs if not s[5]]
        trim += [s for s in segs if s[5] and s[6]]
    for s in trim:
        s[7].SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(s[0][0]), pcbnew.FromMM(s[0][1])))
        s[7].SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(s[1][0]), pcbnew.FromMM(s[1][1])))
    for t in kill:
        board.Remove(t)
    _GRAVE.extend(kill)        # keep the wrappers alive: collecting a removed item breaks pcbnew's SWIG types
    return len(kill) + len(trim)
