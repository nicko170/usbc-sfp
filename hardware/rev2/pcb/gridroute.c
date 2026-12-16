/* Grid maze router kernel for pcb/gridroute.py (MIT).
 *
 * State = (layer, y, x) on a W x H raster per routing layer. Usability of a cell for net `net`:
 *   fixed[l][c]  0 free, a net id (that net's clearance halo), -1 blocked: pre-existing copper / keep-outs
 *   rc[l][c], rx[l][c]  number of router-placed nets whose halo covers the cell and the XOR of their ids
 * A cell is usable when fixed is 0 or `net`, and rc is 0 or (rc == 1 and rx == net). With soft > 0 cells
 * covered by other router nets are usable at `soft` extra cost per cell (rip-up probing).
 * A layer change at a cell needs the via rasters likewise (vfixed / vrc / vrx) and no router via hole
 * nearby (hrc == 0, hole-to-hole).
 * Multi-source A*; targets either a dst mask or (plane != NULL) any via-legal cell of the plane mask.
 * prox: per-state net id of a pad's surroundings; other nets pay `ppen` per cell there (escape room).
 */
#include <math.h>
#include <stdint.h>
#include <stdlib.h>

typedef struct { float f; int32_t s; } hn_t;
static hn_t *heap;
static long hn, hcap;

static void push(float f, int32_t s) {
    if (hn == hcap) { hcap = hcap ? hcap * 2 : (1 << 16); heap = realloc(heap, hcap * sizeof(hn_t)); }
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

static inline float octile(int dx, int dy) {
    dx = abs(dx); dy = abs(dy);
    return (dx > dy) ? (dx - dy) + 1.41421356f * dy : (dy - dx) + 1.41421356f * dx;
}

/* 0 unusable, 1 free, 2 usable only by ripping another router net */
static inline int cell(const int32_t *fx, const int16_t *rc, const int32_t *rx, long i, int net) {
    if (fx[i] != 0 && fx[i] != net) return 0;
    if (rc[i] == 0 || (rc[i] == 1 && rx[i] == net)) return 1;
    return 2;
}

int route(int W, int H, int NL, const int32_t *fixed, const int16_t *rc, const int32_t *rx, const int32_t *vfixed,
          const int16_t *vrc, const int32_t *vrx, const int16_t *hrc, int net, const uint8_t *src,
          const uint8_t *dst, const uint8_t *plane, const float *lcost, const uint8_t *lallow, float viacost,
          float soft, int bx0, int by0, int bx1, int by1, int tx0, int ty0, int tx1, int ty1,
          const int32_t *prox, float ppen, int32_t *out, int maxout) {
    long HW = (long)W * H, N = HW * NL;
    float *g = malloc(N * sizeof(float));
    int32_t *par = malloc(N * sizeof(int32_t));
    uint8_t *closed = calloc(N, 1);
    for (long i = 0; i < N; i++) g[i] = 1e30f;
    hn = 0;
    float lmin = 1e9f;
    for (int l = 0; l < NL; l++) if (lallow[l] && lcost[l] < lmin) lmin = lcost[l];
#define CELL(l, c) (lallow[l] ? cell(fixed, rc, rx, (long)(l) * HW + (c), net) : 0)
#define USE(v) ((v) == 1 || ((v) == 2 && soft > 0))
#define HEUR(x, y) (plane ? 0.0f : lmin * octile((x) < tx0 ? tx0 - (x) : ((x) > tx1 ? (x) - tx1 : 0), \
                                                 (y) < ty0 ? ty0 - (y) : ((y) > ty1 ? (y) - ty1 : 0)))
    for (int l = 0; l < NL; l++)
        for (int y = by0; y <= by1; y++)
            for (int x = bx0; x <= bx1; x++) {
                long c = (long)y * W + x, s = l * HW + c;
                if (src[s] && CELL(l, c) == 1) { g[s] = 0; par[s] = -1; push(HEUR(x, y), (int32_t)s); }
            }
    static const int DX[8] = {1, -1, 0, 0, 1, 1, -1, -1}, DY[8] = {0, 0, 1, -1, 1, -1, 1, -1};
    int32_t goal = -1;
    int goal_via = 0;
    while (hn) {
        hn_t e = pop();
        long s = e.s;
        if (closed[s]) continue;
        closed[s] = 1;
        int l = s / HW;
        long c = s % HW;
        int x = c % W, y = c / W;
        int vc = 0;
        if (vfixed[c] == 0 || vfixed[c] == net) {
            vc = (vrc[c] == 0 || (vrc[c] == 1 && vrx[c] == net)) ? 1 : 2;
            if (hrc[c]) vc = 2;
        }
        if (dst && dst[s]) { goal = s; break; }
        if (plane && plane[c] && vc == 1) { goal = s; goal_via = 1; break; }
        for (int k = 0; k < 8; k++) {
            int nx = x + DX[k], ny = y + DY[k];
            if (nx < bx0 || nx > bx1 || ny < by0 || ny > by1) continue;
            long nc = (long)ny * W + nx, ns = l * HW + nc;
            if (closed[ns]) continue;
            int u = CELL(l, nc);
            if (!USE(u)) continue;
            if (k >= 4 && !(USE(CELL(l, (long)y * W + nx)) || USE(CELL(l, (long)ny * W + x)))) continue;
            float step = (k < 4 ? 1.0f : 1.41421356f) * lcost[l];
            if (u == 2) step += soft;
            if (prox && prox[ns] != 0 && prox[ns] != net) step += ppen;
            float ng = g[s] + step;
            if (ng < g[ns]) { g[ns] = ng; par[ns] = (int32_t)s; push(ng + HEUR(nx, ny), (int32_t)ns); }
        }
        if (USE(vc)) {
            for (int l2 = 0; l2 < NL; l2++) {
                if (l2 == l) continue;
                int u = CELL(l2, c);
                if (!USE(u)) continue;
                long ns = l2 * HW + c;
                if (closed[ns]) continue;
                float ng = g[s] + viacost + (vc == 2 ? 10 * soft : 0) + (u == 2 ? soft : 0);
                if (ng < g[ns]) { g[ns] = ng; par[ns] = (int32_t)s; push(ng + HEUR(x, y), (int32_t)ns); }
            }
        }
    }
    int n = -1;
    if (goal >= 0) {
        n = 0;
        for (long s = goal; s != -1; s = par[s]) n++;
        if (n + goal_via > maxout) n = -2;
        else {
            long s = goal;
            for (int i = n - 1; i >= 0; i--) { out[i] = (int32_t)s; s = par[s]; }
            if (goal_via) out[n++] = -1;          /* marker: drop a via at the end */
        }
    }
    free(g); free(par); free(closed);
    return n;
}

/* line of sight on one layer: every raster cell within one pitch of a sample (1/4 cell steps) along the
   segment is free for the net */
int los(int W, int H, const int32_t *fx, const int16_t *rc, const int32_t *rx, int net, float x0, float y0,
        float x1, float y1) {
    float dx = x1 - x0, dy = y1 - y0;
    int n = (int)(4 * sqrtf(dx * dx + dy * dy)) + 1;
    for (int i = 0; i <= n; i++) {
        float x = x0 + dx * i / n, y = y0 + dy * i / n;
        int xa = (int)floorf(x), ya = (int)floorf(y);
        for (int yy = ya; yy <= ya + 1; yy++)
            for (int xx = xa; xx <= xa + 1; xx++) {
                if (xx < 0 || yy < 0 || xx >= W || yy >= H) return 0;
                if (fabsf(xx - x) >= 1.0f || fabsf(yy - y) >= 1.0f) continue;
                if (cell(fx, rc, rx, (long)yy * W + xx, net) != 1) return 0;
            }
    }
    return 1;
}
