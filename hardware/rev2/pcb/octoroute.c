/* Octilinear maze-router kernel for pcb/octoroute.py (MIT).
 *
 * Raster W x H per routing layer. A track centre of net `net` may use cell c of layer l when
 *   base[l][c] == 0 or == net      (keep-away of fixed copper, -1 = blocked for everybody)
 *   dyn[l][c]  == 0 or == net      (keep-away of copper the router laid; other values cost `soft` per cell
 *                                   when soft > 0: rip-up probing, otherwise they block)
 * A via needs vbase / vdyn likewise at the cell (all layers combined) and vhole == 0 (hole-to-hole).
 *
 * `heur` makes the search an A* (weighted by set_hweight).
 * State = (layer, cell, heading 0..7 or 8 = none yet, run 0..RUN): the path may only turn by 45 degrees, and
 * only after RUN straight steps, so every corner is a clean 45-degree mitre with a minimum leg. Step cost =
 * length x dcost[layer][heading] (preferred direction per layer) (+ turn / via cost).
 * Multi-source A* to a destination mask, or to any via-legal cell of `plane` (a via is dropped there).
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define RUN 2
#define NH 9
typedef struct { float f; int64_t s; } hn_t;
static hn_t *heap;
static long hn, hcap;
static void push(float f, int64_t s) {
    if (hn == hcap) { hcap = hcap ? hcap * 2 : (1 << 18); heap = realloc(heap, hcap * sizeof(hn_t)); }
    long i = hn++;
    while (i > 0) { long p = (i - 1) / 2; if (heap[p].f <= f) break; heap[i] = heap[p]; i = p; }
    heap[i].f = f; heap[i].s = s;
}
static hn_t pop(void) {
    hn_t r = heap[0], x = heap[--hn];
    long i = 0;
    for (;;) {
        long c = 2 * i + 1;
        if (c >= hn) break;
        if (c + 1 < hn && heap[c + 1].f < heap[c].f) c++;
        if (heap[c].f >= x.f) break;
        heap[i] = heap[c]; i = c;
    }
    heap[i] = x;
    return r;
}
static int MINRUN = RUN;
static float HWEIGHT = 1.0f;                      /* > 1: weighted A* (faster, slightly longer paths) */
void set_hweight(float w) { HWEIGHT = w; }
static const uint8_t *TIGHT;                     /* per cell: 1 = next to a fine-pitch part, corners may follow directly and be square */
void set_tight(const uint8_t *t) { TIGHT = t; }
static long EXPANDED;
long last_expanded(void) { return EXPANDED; }
void set_minrun(int v) { MINRUN = v < 1 ? 1 : (v > RUN ? RUN : v); }
static const int DX[8] = {1, 1, 0, -1, -1, -1, 0, 1}, DY[8] = {0, 1, 1, 1, 0, -1, -1, -1};

static inline float octile(int dx, int dy) {
    dx = abs(dx); dy = abs(dy);
    return (dx > dy) ? (dx - dy) + 1.41421356f * dy : (dy - dx) + 1.41421356f * dx;
}
static inline int use(const int32_t *b, const int32_t *d, long i, int net) {
    if (b[i] != 0 && b[i] != net) return 0;
    if (d[i] != 0 && d[i] != net) return 2;
    return 1;
}

/* out: triples (layer, cell, 0) per path node, source first; a trailing (-1, cell, 0) = via into the plane.
   returns the node count, -1 no path, -2 out buffer too small */
int route(int W, int H, int NL, const int32_t *base, const int32_t *dyn, const int32_t *vbase, const int32_t *vdyn,
          const uint8_t *vhole, int net, const uint8_t *src, const uint8_t *dst, const uint8_t *plane,
          const float *dcost, const uint8_t *lallow, float viacost, float turncost, float soft,
          int bx0, int by0, int bx1, int by1, const float *heur, const float *extra,
          int32_t *out, int maxout) {
    int ww = bx1 - bx0 + 1, wh = by1 - by0 + 1;
    long WH = (long)ww * wh, HW = (long)W * H;
    long N = WH * NL * NH * (RUN + 1);
    float *g = malloc(N * sizeof(float));
    int64_t *par = malloc(N * sizeof(int64_t));
    uint8_t *closed = calloc(N, 1);
    if (!g || !par || !closed) { free(g); free(par); free(closed); return -3; }
    for (long i = 0; i < N; i++) g[i] = 1e30f;
    hn = 0;
    float cmin = 1e9f;
    for (int l = 0; l < NL; l++) if (lallow[l]) for (int k = 0; k < 8; k++) if (dcost[l * 8 + k] < cmin) cmin = dcost[l * 8 + k];
#define SID(l, wx, wy, h, r) ((((long)(l) * WH + (long)(wy) * ww + (wx)) * NH + (h)) * (RUN + 1) + (r))
/* heur: per cell, a lower bound of the remaining length in cells (Euclidean distance to the nearest target) */
#define HEUR(x, y) (HWEIGHT * cmin * heur[(long)(y) * W + (x)])
    for (int l = 0; l < NL; l++) {
        if (!lallow[l]) continue;
        for (int y = by0; y <= by1; y++)
            for (int x = bx0; x <= bx1; x++) {
                long c = (long)y * W + x;
                int u0 = src[l * HW + c] ? use(base + l * HW, dyn + l * HW, c, net) : 0;
                if (u0 == 1 || (u0 == 2 && soft > 0)) {
                    int64_t s = SID(l, x - bx0, y - by0, 8, RUN);
                    g[s] = 0; par[s] = -1; push(HEUR(x, y), s);
                }
            }
    }
    int64_t goal = -1;
    EXPANDED = 0;
    int goal_via = 0;
    while (hn) {
        hn_t e = pop();
        int64_t s = e.s;
        if (closed[s]) continue;
        closed[s] = 1;
        EXPANDED++;
        int r = s % (RUN + 1);
        long t = s / (RUN + 1);
        int h = t % NH;
        t /= NH;
        int l = t / WH;
        long wc = t % WH;
        int x = wc % ww + bx0, y = wc / ww + by0;
        long c = (long)y * W + x;
        int vc = 0;
        if ((vbase[c] == 0 || vbase[c] == net) && !vhole[c]) vc = (vdyn[c] == 0 || vdyn[c] == net) ? 1 : 2;
        if (vbase[c] == net && vhole[c] == 2) vc = 1;              /* an existing via / plated hole of this net */
        if (dst && dst[l * HW + c]) { goal = s; break; }
        if (plane && plane[c] && vc == 1 && (h == 8 || r >= 1)) { goal = s; goal_via = 1; break; }
        for (int k = 0; k < 8; k++) {
            int nr;
            float tc = 0;
            if (h == 8 || k == h) nr = (h == 8) ? 1 : (r < RUN ? r + 1 : RUN);
            else {
                int d = (k - h + 8) % 8;
                int tight = MINRUN == 1 || (TIGHT && TIGHT[c]);
                if (d != 1 && d != 7 && !(tight && (d == 2 || d == 6))) continue;   /* 45-degree turns; square corners only in the one-cell lanes at fine-pitch parts */
                if (r < (tight ? 1 : MINRUN)) continue;            /* minimum leg before the next corner */
                nr = 1; tc = turncost;
            }
            int nx = x + DX[k], ny = y + DY[k];
            if (nx < bx0 || nx > bx1 || ny < by0 || ny > by1) continue;
            long nc = (long)ny * W + nx;
            int u = use(base + l * HW, dyn + l * HW, nc, net);
            if (!u || (u == 2 && soft <= 0)) continue;
            if (k & 1) {                                           /* diagonal: both orthogonal neighbours passable */
                int u1 = use(base + l * HW, dyn + l * HW, (long)y * W + nx, net);
                int u2 = use(base + l * HW, dyn + l * HW, (long)ny * W + x, net);
                if (!u1 || !u2 || ((u1 == 2 || u2 == 2) && soft <= 0)) continue;
            }
            int64_t ns = SID(l, nx - bx0, ny - by0, k, nr);
            if (closed[ns]) continue;
            float step = ((k & 1) ? 1.41421356f : 1.0f) * dcost[l * 8 + k] + tc;
            if (u == 2) step += soft;
            if (extra) step += extra[l * HW + nc];
            float ng = g[s] + step;
            if (ng < g[ns]) { g[ns] = ng; par[ns] = s; push(ng + HEUR(nx, ny), ns); }
        }
        if (vc && (vc == 1 || soft > 0) && (h == 8 || r >= 1)) {
            for (int l2 = 0; l2 < NL; l2++) {
                if (l2 == l || !lallow[l2]) continue;
                int u = use(base + l2 * HW, dyn + l2 * HW, c, net);
                if (!u || (u == 2 && soft <= 0)) continue;
                int64_t ns = SID(l2, x - bx0, y - by0, 8, RUN);
                if (closed[ns]) continue;
                float ng = g[s] + ((vbase[c] == net && vhole[c] == 2) ? 0.5f : viacost) + (vc == 2 ? 8 * soft : 0) + (u == 2 ? soft : 0);
                if (ng < g[ns]) { g[ns] = ng; par[ns] = s; push(ng + HEUR(x, y), ns); }
            }
        }
    }
    int n = -1;
    if (goal >= 0) {
        n = 0;
        for (int64_t s = goal; s != -1; s = par[s]) n++;
        if ((n + goal_via) * 3 > maxout) n = -2;
        else {
            int64_t s = goal;
            for (int i = n - 1; i >= 0; i--) {
                long t = s / (RUN + 1) / NH;
                int l = t / WH;
                long wc = t % WH;
                out[3 * i] = l; out[3 * i + 1] = (int32_t)((wc / ww + by0) * (long)W + wc % ww + bx0); out[3 * i + 2] = 0;
                s = par[s];
            }
            if (goal_via) { out[3 * n] = -1; out[3 * n + 1] = out[3 * (n - 1) + 1]; out[3 * n + 2] = 0; n++; }
        }
    }
    free(g); free(par); free(closed);
    return n;
}

/* keep-away painting: every cell within r (cells, float) of the segment gets `net`
   (0 -> net, net -> net, anything else -> -1); net == -1 blocks outright */
void paint(int W, int H, int32_t *a, float x0, float y0, float x1, float y1, float r, int net) {
    int ax = (int)floorf(fminf(x0, x1) - r), bx = (int)ceilf(fmaxf(x0, x1) + r);
    int ay = (int)floorf(fminf(y0, y1) - r), by = (int)ceilf(fmaxf(y0, y1) + r);
    if (ax < 0) ax = 0; if (ay < 0) ay = 0; if (bx >= W) bx = W - 1; if (by >= H) by = H - 1;
    float dx = x1 - x0, dy = y1 - y0, L2 = dx * dx + dy * dy, r2 = r * r;
    for (int y = ay; y <= by; y++)
        for (int x = ax; x <= bx; x++) {
            float t = L2 > 0 ? ((x - x0) * dx + (y - y0) * dy) / L2 : 0;
            if (t < 0) t = 0; if (t > 1) t = 1;
            float ex = x - (x0 + t * dx), ey = y - (y0 + t * dy);
            if (ex * ex + ey * ey > r2) continue;
            int32_t *p = a + (long)y * W + x;
            if (net == -1) *p = -1;
            else if (*p == 0 || *p == net) *p = net;
            else *p = -1;
        }
}

/* the same for an axis-aligned rectangle grown by r (rounded corners) */
void paint_rect(int W, int H, int32_t *a, float x0, float y0, float x1, float y1, float r, int net) {
    int ax = (int)floorf(x0 - r), bx = (int)ceilf(x1 + r), ay = (int)floorf(y0 - r), by = (int)ceilf(y1 + r);
    if (ax < 0) ax = 0; if (ay < 0) ay = 0; if (bx >= W) bx = W - 1; if (by >= H) by = H - 1;
    for (int y = ay; y <= by; y++)
        for (int x = ax; x <= bx; x++) {
            float ex = x < x0 ? x0 - x : (x > x1 ? x - x1 : 0), ey = y < y0 ? y0 - y : (y > y1 ? y - y1 : 0);
            if (ex * ex + ey * ey > r * r) continue;
            int32_t *p = a + (long)y * W + x;
            if (net == -1) *p = -1;
            else if (*p == 0 || *p == net) *p = net;
            else *p = -1;
        }
}
