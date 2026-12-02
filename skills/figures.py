"""Figures for documents: computed, never made up.

A document asks for a figure with a ```figure block (JSON). Two families:

- Engineering figures from a real calculation: a 2D topology optimisation
  (SIMP, as in the classic 88-line code: plane-stress four-node elements, a
  density filter, the optimality-criteria update) of a preset problem, and
  from its result the von Mises stress map (MPa, for the named material,
  load and thickness), a steady-state temperature map, the convergence
  history and a 3D view; plus a schematic of the same problem's design
  space, kept regions, keep-out zones, supports and loads.
- Diagrams: a flowchart of steps.

Data charts are documents.chart_png.

Why this exists: on 2 Dec 2026 a brake-caliper document came out full of
empty "[Insert figure]" slots, and, asked for images, JARVIS improvised
matplotlib scripts that drew a heart labelled "stress flow mockup" and a
stress plot of invented numbers. Here every figure comes from a computation
whose assumptions are printed on it.
"""

from __future__ import annotations

import json
import math
import re
import textwrap
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

KINDS = ("flowchart", "design_space", "topology", "stress", "thermal", "convergence", "render3d")
ENGINEERING = KINDS[1:]
PROBLEMS = ("caliper", "bracket", "cantilever", "bridge", "mbb")

# name, E (MPa), Poisson's ratio, density (kg/m3), yield (MPa), conductivity (W/mK):
# typical handbook values.
MATERIALS = {
    "ti64": ("Ti-6Al-4V", 113_800, 0.342, 4430, 880, 6.7),
    "al6061": ("Al 6061-T6", 68_900, 0.33, 2700, 276, 167),
    "al7075": ("Al 7075-T6", 71_700, 0.33, 2810, 503, 130),
    "a356": ("A356-T6 cast aluminium", 72_400, 0.33, 2670, 165, 151),
    "alli": ("Al-Li 2099-T83", 78_000, 0.33, 2630, 520, 84),
    "az91": ("Mg AZ91D", 45_000, 0.35, 1810, 160, 72),
    "steel": ("AISI 4340 steel", 205_000, 0.29, 7850, 710, 44.5),
    "in718": ("Inconel 718", 200_000, 0.29, 8190, 1034, 11.4),
}
_ALIASES = [("ti64", ("ti-6al-4v", "ti6al4v", "titanium", "grade 5")),
            ("al7075", ("7075",)),
            ("alli", ("2099", "al-li", "aluminium-lithium", "aluminum-lithium", "lithium")),
            ("a356", ("a356", "cast aluminium", "cast aluminum")),
            ("az91", ("az91", "magnesium")),
            ("in718", ("inconel", "in718")),
            ("steel", ("4340", "steel")),
            ("al6061", ("6061", "aluminium", "aluminum"))]

_runs: dict[str, dict] = {}         # optimisation results, so stress/thermal reuse one run
_runs_lock = threading.Lock()


def material_key(text: str) -> str:
    """The material named earliest in `text` (a spec field or a whole
    brief); aluminium 6061-T6 when none is."""
    t = (text or "").lower()
    best = (len(t) + 1, "al6061")
    for key, words in _ALIASES:
        for w in words:
            i = t.find(w)
            if i >= 0 and i < best[0]:
                best = (i, key)
    return best[1]


def problem_from_text(text: str) -> str:
    t = (text or "").lower()
    for word, name in (("caliper", "caliper"), ("bracket", "bracket"), ("cantilever", "cantilever"),
                       ("bridge", "bridge"), ("beam", "mbb")):
        if word in t:
            return name
    return "bracket"


# ---------------------------------------------------------------------------
@dataclass
class Setup:
    name: str
    W: float
    H: float
    nelx: int
    nely: int
    thickness: float
    load_n: float
    volfrac: float
    fixed_dofs: np.ndarray = None
    loads: list = field(default_factory=list)      # per load case: (node ids, (dx, dy)), share of load_n
    solid: np.ndarray = None
    void: np.ndarray = None
    heat_nodes: np.ndarray = None
    sink_nodes: np.ndarray = None
    shapes: list = field(default_factory=list)     # for the schematic
    supports: list = field(default_factory=list)   # (x, y) mm
    arrows: list = field(default_factory=list)     # (x, y, dx, dy, label) mm
    load_text: str = ""

    @property
    def h(self) -> float:
        return self.W / self.nelx


def _grid(nelx: int, nely: int, W: float, H: float):
    h = W / nelx
    elx = np.repeat(np.arange(nelx), nely)
    ely = np.tile(np.arange(nely), nelx)
    xc, yc = (elx + 0.5) * h, H - (ely + 0.5) * h
    i = np.repeat(np.arange(nelx + 1), nely + 1)
    j = np.tile(np.arange(nely + 1), nelx + 1)
    return xc, yc, i * h, H - j * h


def _setup(problem: str, spec: dict) -> Setup:
    defaults = {"caliper": (15000, 30, 0.35), "bracket": (3000, 10, 0.35),
                "cantilever": (2000, 10, 0.40), "bridge": (10000, 10, 0.30),
                "mbb": (5000, 10, 0.40)}[problem]
    load = float(spec.get("load_n") or defaults[0])
    thick = float(spec.get("thickness_mm") or defaults[1])
    vf = min(0.6, max(0.15, float(spec.get("volume_fraction") or defaults[2])))
    dims = {"caliper": (120, 60, 96, 48), "bracket": (100, 100, 72, 72),
            "cantilever": (120, 60, 96, 48), "bridge": (160, 40, 128, 32),
            "mbb": (150, 50, 120, 40)}[problem]
    s = Setup(problem, dims[0], dims[1], dims[2], dims[3], thick, load, vf)
    W, H, h = s.W, s.H, s.h
    xc, yc, xn, yn = _grid(s.nelx, s.nely, W, H)
    nodes = np.arange(len(xn))
    near = lambda x0, y0, r: nodes[(xn - x0) ** 2 + (yn - y0) ** 2 <= r * r]  # noqa: E731
    both = lambda ids: np.concatenate([2 * ids, 2 * ids + 1])                 # noqa: E731
    solid = np.zeros(s.nelx * s.nely, bool)
    void = np.zeros_like(solid)
    s.shapes.append(("rect", 0, 0, W, H, "design"))

    if problem == "caliper":
        # A C-shaped clamp around the disc: bolted on the inboard (left)
        # side, pad reactions push the two halves apart, drag pulls down.
        x1, x2, top = 0.42 * W, 0.58 * W, 0.62 * H
        void |= (xc > x1) & (xc < x2) & (yc < top)
        strip_l = (xc > x1 - 3 * h) & (xc <= x1) & (yc < 0.5 * H)
        strip_r = (xc >= x2) & (xc < x2 + 3 * h) & (yc < 0.5 * H)
        bolts = [(0.10 * W, 0.22 * H), (0.10 * W, 0.72 * H)]
        bosses = np.zeros_like(solid)
        for bx, by in bolts:
            bosses |= (xc - bx) ** 2 + (yc - by) ** 2 <= 7.5 ** 2
        solid |= strip_l | strip_r | bosses
        fixed = np.concatenate([near(bx, by, 3.6) for bx, by in bolts])
        span = (yn >= 0.05 * H) & (yn <= 0.45 * H)
        left = nodes[(np.abs(xn - x1) < h / 2) & span]
        right = nodes[(np.abs(xn - x2) < h / 2) & span]
        s.fixed_dofs = both(fixed)
        s.loads = [[(left, (-1, 0)), (right, (1, 0))],          # clamping
                   [(left, (0, -0.4)), (right, (0, -0.4))]]     # drag, friction 0.4
        s.heat_nodes, s.sink_nodes = np.concatenate([left, right]), fixed
        s.shapes += [("rect", x1, 0, x2 - x1, top, "keepout"),
                     ("rect", x1 - 3 * h, 0, 3 * h, 0.5 * H, "keep"),
                     ("rect", x2, 0, 3 * h, 0.5 * H, "keep")]
        s.shapes += [("circle", bx, by, 7.5, None, "keep") for bx, by in bolts]
        s.supports = bolts
        s.arrows = [(x1, 0.25 * H, -12, 0, "pad reaction"), (x2, 0.25 * H, 12, 0, "pad reaction"),
                    (x1 - 6, 0.08 * H, 0, -9, "drag"), (x2 + 6, 0.08 * H, 0, -9, "drag")]
        s.load_text = f"{load / 1000:g} kN clamping per side, drag 0.4 x clamping"
    elif problem == "cantilever":
        fixed = nodes[xn < 1e-9]
        tip = nodes[(np.abs(xn - W) < 1e-9) & (np.abs(yn - H / 2) <= 1.6 * h)]
        solid |= (xc > W - 2 * h) & (np.abs(yc - H / 2) < 2 * h)
        s.fixed_dofs = both(fixed)
        s.loads = [[(tip, (0, -1))]]
        s.heat_nodes, s.sink_nodes = tip, fixed
        s.supports = [(0, y) for y in np.linspace(0.1 * H, 0.9 * H, 5)]
        s.arrows = [(W, H / 2, 0, -12, "load")]
        s.load_text = f"{load / 1000:g} kN at the free end"
    elif problem == "bridge":
        lft = nodes[(xn <= 2 * h) & (yn < 1e-9)]
        rgt = nodes[(xn >= W - 2 * h) & (yn < 1e-9)]
        deck = nodes[np.abs(yn - H) < 1e-9]
        solid |= yc > H - 2 * h
        s.fixed_dofs = np.concatenate([both(lft), both(rgt)])
        s.loads = [[(deck, (0, -1))]]
        s.heat_nodes, s.sink_nodes = deck, np.concatenate([lft, rgt])
        s.shapes.append(("rect", 0, H - 2 * h, W, 2 * h, "keep"))
        s.supports = [(h, 0), (W - h, 0)]
        s.arrows = [(x, H, 0, -8, "load" if k == 0 else "") for k, x in
                    enumerate(np.linspace(0.1 * W, 0.9 * W, 5))]
        s.load_text = f"{load / 1000:g} kN spread over the deck"
    elif problem == "bracket":
        void |= (xc > 0.4 * W) & (yc > 0.4 * H)
        fixed = nodes[(np.abs(yn - H) < 1e-9) & (xn <= 0.4 * W + 1e-9)]
        tip = nodes[(np.abs(xn - W) < 1e-9) & (yn >= 0.25 * H) & (yn <= 0.35 * H)]
        solid |= (xc > W - 2 * h) & (yc > 0.22 * H) & (yc < 0.38 * H)
        s.fixed_dofs = both(fixed)
        s.loads = [[(tip, (0, -1))]]
        s.heat_nodes, s.sink_nodes = tip, fixed
        s.shapes.append(("rect", 0.4 * W, 0.4 * H, 0.6 * W, 0.6 * H, "keepout"))
        s.supports = [(x, H) for x in np.linspace(0.05 * W, 0.35 * W, 4)]
        s.arrows = [(W, 0.3 * H, 0, -12, "load")]
        s.load_text = f"{load / 1000:g} kN at the tip"
    else:                               # mbb: half of a simply supported beam
        sym = nodes[xn < 1e-9]
        sup = nodes[(np.abs(xn - W) < 1e-9) & (yn < 1e-9)]
        tip = nodes[(xn <= h + 1e-9) & (np.abs(yn - H) < 1e-9)]
        solid |= (xc < 2 * h) & (yc > H - 2 * h)
        s.fixed_dofs = np.concatenate([2 * sym, 2 * sup + 1])
        s.loads = [[(tip, (0, -1))]]
        s.heat_nodes, s.sink_nodes = tip, sup
        s.supports = [(W, 0)] + [(0, y) for y in np.linspace(0.15 * H, 0.85 * H, 3)]
        s.arrows = [(0, H, 0, -10, "load")]
        s.load_text = f"{load / 1000:g} kN at mid-span (half model)"
    s.solid, s.void = solid & ~void, void
    return s


# ---------------------------------------------------------------------------
_KE = None


def _ke(nu: float = 0.3) -> np.ndarray:
    k = np.array([1 / 2 - nu / 6, 1 / 8 + nu / 8, -1 / 4 - nu / 12, -1 / 8 + 3 * nu / 8,
                  -1 / 4 + nu / 12, -1 / 8 - nu / 8, nu / 6, 1 / 8 - 3 * nu / 8])
    i = [[0, 1, 2, 3, 4, 5, 6, 7], [1, 0, 7, 6, 5, 4, 3, 2], [2, 7, 0, 5, 6, 3, 4, 1],
         [3, 6, 5, 0, 7, 2, 1, 4], [4, 5, 6, 7, 0, 1, 2, 3], [5, 4, 3, 2, 1, 0, 7, 6],
         [6, 3, 4, 1, 2, 7, 0, 5], [7, 2, 1, 4, 3, 6, 5, 0]]
    return k[np.array(i)] / (1 - nu ** 2)


def _edofs(nelx: int, nely: int) -> np.ndarray:
    elx = np.repeat(np.arange(nelx), nely)
    ely = np.tile(np.arange(nely), nelx)
    n1 = (nely + 1) * elx + ely
    n2 = (nely + 1) * (elx + 1) + ely
    return np.stack([2 * n1 + 2, 2 * n1 + 3, 2 * n2 + 2, 2 * n2 + 3,
                     2 * n2, 2 * n2 + 1, 2 * n1, 2 * n1 + 1], axis=1)


def _filter(nelx: int, nely: int, rmin: float):
    from scipy.sparse import coo_matrix

    R = int(math.ceil(rmin)) - 1
    elx = np.repeat(np.arange(nelx), nely)
    ely = np.tile(np.arange(nely), nelx)
    rows, cols, vals = [], [], []
    for di in range(-R, R + 1):
        for dj in range(-R, R + 1):
            w = rmin - math.hypot(di, dj)
            if w <= 0:
                continue
            ok = (elx + di >= 0) & (elx + di < nelx) & (ely + dj >= 0) & (ely + dj < nely)
            rows.append((ely + elx * nely)[ok])
            cols.append(((ely + dj) + (elx + di) * nely)[ok])
            vals.append(np.full(ok.sum(), w))
    H = coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))),
                   shape=(nelx * nely, nelx * nely)).tocsr()
    return H, np.asarray(H.sum(1)).ravel()


def optimise(s: Setup, penal: float = 3.0, rmin: float = 1.5, max_iter: int = 70) -> dict:
    """SIMP compliance minimisation, every load case at once (their
    compliances summed). Loads are unit totals; results are scaled to the
    real load afterwards. A few seconds for these grids."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import splu

    key = json.dumps([s.name, s.nelx, s.nely, round(s.volfrac, 3), penal, rmin])
    with _runs_lock:
        if key in _runs:
            return _runs[key]
    nelx, nely = s.nelx, s.nely
    n, ndof = nelx * nely, 2 * (nelx + 1) * (nely + 1)
    KE, edof = _ke(), _edofs(nelx, nely)
    iK = np.kron(edof, np.ones((8, 1), int)).ravel()
    jK = np.kron(edof, np.ones((1, 8), int)).ravel()
    F = np.zeros((ndof, len(s.loads)))
    for c, case in enumerate(s.loads):
        for ids, (dx, dy) in case:
            F[2 * ids, c] += dx / len(ids)
            F[2 * ids + 1, c] += dy / len(ids)
    free = np.setdiff1d(np.arange(ndof), np.unique(s.fixed_dofs))
    Hf, Hs = _filter(nelx, nely, rmin)
    x = np.full(n, s.volfrac)
    x[s.solid], x[s.void] = 1.0, 0.0
    emin, history, U = 1e-9, [], np.zeros_like(F)

    def physical(v):
        p = (Hf @ v) / Hs
        p[s.solid], p[s.void] = 1.0, 0.0
        return p

    xp = physical(x)
    for it in range(max_iter):
        stiff = emin + xp ** penal * (1 - emin)
        K = coo_matrix(((KE.ravel()[None].T * stiff).ravel(order="F"), (iK, jK)),
                       shape=(ndof, ndof)).tocsc()
        U[free] = splu(K[free][:, free]).solve(F[free])
        ce = sum((U[edof, c] @ KE * U[edof, c]).sum(1) for c in range(F.shape[1]))
        history.append((float((stiff * ce).sum()), float(xp.mean())))
        dc = Hf @ ((-penal * xp ** (penal - 1) * (1 - emin) * ce) / Hs)
        dv = Hf @ (np.ones(n) / Hs)
        lo, hi = 0.0, 1e9
        while (hi - lo) / (hi + lo + 1e-30) > 1e-4:
            mid = 0.5 * (lo + hi)
            xn = np.clip(x * np.sqrt(np.maximum(-dc, 0) / dv / mid),
                         np.maximum(0, x - 0.2), np.minimum(1, x + 0.2))
            xn[s.solid], xn[s.void] = 1.0, 0.0
            if physical(xn).mean() > s.volfrac:
                lo = mid
            else:
                hi = mid
        change = float(np.abs(xn - x).max())
        x, xp = xn, physical(xn)
        if it >= 25 and change < 0.01:
            break
    run = {"x": xp, "U": U, "history": history, "edof": edof, "iterations": len(history)}
    with _runs_lock:
        if len(_runs) >= 6:
            _runs.pop(next(iter(_runs)))
        _runs[key] = run
    return run


def von_mises(s: Setup, run: dict) -> np.ndarray:
    """Element stresses in MPa for the real load and thickness (plane
    stress; the larger of the load cases). Stress doesn't depend on E."""
    nu = 0.3
    B = 0.5 * np.array([[-1, 0, 1, 0, 1, 0, -1, 0],
                        [0, -1, 0, -1, 0, 1, 0, 1],
                        [-1, -1, -1, 1, 1, 1, 1, -1]], float)
    D = np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]]) / (1 - nu ** 2)
    worst = np.zeros(s.nelx * s.nely)
    for c in range(run["U"].shape[1]):
        sx, sy, txy = (D @ B @ run["U"][run["edof"], c].T)
        vm = np.sqrt(sx ** 2 - sx * sy + sy ** 2 + 3 * txy ** 2)
        worst = np.maximum(worst, vm)
    return worst * s.load_n / (s.thickness * s.h)


def temperatures(s: Setup, run: dict) -> np.ndarray:
    """Steady-state conduction through the optimised material: heat in where
    the load goes in, out at the supports. Node temperatures, relative
    (0 at the supports, 1 at the hottest point)."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.linalg import spsolve

    nelx, nely = s.nelx, s.nely
    kt = np.array([[4, -1, -2, -1], [-1, 4, -1, -2], [-2, -1, 4, -1], [-1, -2, -1, 4]]) / 6
    e = run["edof"]
    nodes = np.stack([e[:, 0] // 2, e[:, 2] // 2, e[:, 4] // 2, e[:, 6] // 2], axis=1)
    cond = 1e-3 + run["x"] ** 3 * (1 - 1e-3)
    nn = (nelx + 1) * (nely + 1)
    K = coo_matrix(((kt.ravel()[None].T * cond).ravel(order="F"),
                    (np.kron(nodes, np.ones((4, 1), int)).ravel(),
                     np.kron(nodes, np.ones((1, 4), int)).ravel())), shape=(nn, nn)).tocsc()
    q = np.zeros(nn)
    q[s.heat_nodes] = 1.0 / len(s.heat_nodes)
    free = np.setdiff1d(np.arange(nn), s.sink_nodes)
    T = np.zeros(nn)
    T[free] = spsolve(K[free][:, free], q[free])
    return T / (T.max() or 1.0)


# ---------------------------------------------------------------------------
def _figure(s: Setup, extra_w: float = 0.0):
    from matplotlib.figure import Figure

    aspect = s.H / s.W
    w = 7.0 + extra_w
    return Figure(figsize=(w, max(3.0, 6.2 * aspect + 1.3)), dpi=150)


def _decorate(ax, s: Setup, arrows: bool = True):
    ax.set_xlim(-0.06 * s.W, 1.06 * s.W)
    ax.set_ylim(-0.08 * s.H, 1.08 * s.H)
    ax.set_aspect("equal")
    ax.set_xlabel("mm")
    for x, y in s.supports:
        ax.plot(x, y, marker="^" if s.name != "caliper" else "o", ms=7, color="#1B7F3B",
                mec="black", mew=0.6, zorder=5)
    if arrows:
        for x, y, dx, dy, _label in s.arrows:
            ax.annotate("", xy=(x + dx, y + dy), xytext=(x, y),
                        arrowprops=dict(arrowstyle="-|>", color="#C00000", lw=1.6), zorder=6)


def _note(fig, text: str):
    """The assumptions, small, under the plot, wrapped to the figure's width."""
    width = int(fig.get_figwidth() * 19)
    fig.text(0.01, 0.01, textwrap.fill(text, width), fontsize=6.5, color="#555555",
             ha="left", va="bottom", linespacing=1.3)


def _image(s: Setup, field_el: np.ndarray) -> np.ndarray:
    return field_el.reshape(s.nelx, s.nely).T          # rows top to bottom


def Figure_(w: float, h: float):                       # noqa: N802
    from matplotlib.figure import Figure

    return Figure(figsize=(w, h), dpi=150)


def _extruded(s: Setup, density: np.ndarray) -> np.ndarray:
    """An oblique (cabinet) view of the layout extruded through its
    thickness, composed as an RGB image: the shape stacked back to front in
    a darker side colour, then the lit front face with a dark outline.
    Matplotlib's 3D voxels took 6-11 s for the same part; this ~0.2 s."""
    from scipy.ndimage import binary_erosion, zoom

    up = 6                                            # smooth edges: upsample the density
    face = zoom(_image(s, density), up, order=1) >= 0.5
    rows, cols = face.shape
    depth = max(8, int(cols * (s.thickness / s.W) * 0.5))   # cabinet: half the true depth
    dx, dy = depth * 0.7071, depth * 0.7071
    pad = 4
    canvas = np.ones((rows + int(dy) + 2 * pad, cols + int(dx) + 2 * pad, 3))
    side_far, side_near = np.array([0.33, 0.39, 0.47]), np.array([0.55, 0.62, 0.71])
    for k in range(depth, 0, -1):                     # back to front
        ox, oy = int(round(k * 0.7071)), int(round(k * 0.7071))
        r0, c0 = pad + int(dy) - oy, pad + ox
        tone = side_near + (side_far - side_near) * (k / depth)
        canvas[r0:r0 + rows, c0:c0 + cols][face] = tone
    r0, c0 = pad + int(dy), pad
    region = canvas[r0:r0 + rows, c0:c0 + cols]
    region[face] = np.array([0.70, 0.77, 0.85])       # the front face
    edge = face & ~binary_erosion(face, iterations=2)
    region[edge] = np.array([0.20, 0.25, 0.32])
    return canvas


def _engineering(kind: str, spec: dict):
    problem = str(spec.get("problem") or "").lower()
    problem = problem if problem in PROBLEMS else problem_from_text(problem or json.dumps(spec))
    s = _setup(problem, spec)
    mat = MATERIALS[material_key(str(spec.get("material") or ""))]
    extent = (0, s.W, 0, s.H)
    model = f"2D plane-stress model of a {problem}, {s.W:g} x {s.H:g} mm, {s.thickness:g} mm thick"

    if kind == "design_space":
        from matplotlib.patches import Circle, Patch, Rectangle

        fig = _figure(s)
        ax = fig.add_subplot(111)
        # The usual generative-design colours: design space yellow, kept
        # (preserve) geometry green, obstacles red.
        colours = {"design": "#F6D96B", "keep": "#6DBE73", "keepout": "#E57373"}
        for shape in s.shapes:
            role = shape[-1]
            style = dict(facecolor=colours[role], edgecolor="#555555", lw=0.8,
                         hatch="//" if role == "keepout" else None)
            if shape[0] == "rect":
                ax.add_patch(Rectangle((shape[1], shape[2]), shape[3], shape[4], **style))
            else:
                ax.add_patch(Circle((shape[1], shape[2]), shape[3], **style))
        _decorate(ax, s)
        for x, y, dx, dy, label in s.arrows:
            if label:
                ax.text(x + dx * 1.15, y + dy * 1.15 + 1.5, label, fontsize=7, color="#C00000",
                        ha="center")
        handles = [Patch(facecolor=colours["design"], edgecolor="#555555", label="Design space"),
                   Patch(facecolor=colours["keep"], edgecolor="#555555", label="Non-design (kept)"),
                   Patch(facecolor=colours["keepout"], edgecolor="#555555", hatch="//",
                         label="Keep-out (obstacle)")]
        ax.legend(handles=handles, loc="upper center", bbox_to_anchor=(0.5, -0.13), ncol=3,
                  fontsize=7, frameon=False)
        ax.set_title("Design space, supports and loads", fontsize=10)
        _note(fig, f"{model}. Green circles: fixed supports. Red arrows: {s.load_text}.")
        fig.tight_layout(rect=(0, 0.13, 1, 0.96))  # legend, then the note, below; title room
        return fig, "Design space, non-design regions, keep-out zones, supports and loads"

    run = optimise(s)
    if kind == "topology":
        fig = _figure(s)
        ax = fig.add_subplot(111)
        ax.imshow(_image(s, run["x"]), cmap="Greys", vmin=0, vmax=1, extent=extent,
                  interpolation="bilinear")
        _decorate(ax, s)
        ax.set_title(f"Optimised material layout ({s.volfrac:.0%} of the design space)",
                     fontsize=10)
        _note(fig, f"{model}. SIMP topology optimisation, {run['iterations']} iterations; "
                   f"black is material. {s.load_text}.")
        fig.tight_layout(rect=(0, 0.075, 1, 1))
        return fig, "Optimised topology from the generative design run"
    if kind == "stress":
        vm = von_mises(s, run)
        solid = run["x"] >= 0.5
        shown = np.ma.masked_where(~solid, vm)
        top = float(np.percentile(vm[solid], 99.5)) if solid.any() else 1.0
        fig = _figure(s, extra_w=0.8)
        ax = fig.add_subplot(111)
        im = ax.imshow(_image(s, shown), cmap="turbo", vmin=0, vmax=top, extent=extent,
                       interpolation="nearest")
        _decorate(ax, s)
        bar = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
        bar.set_label("von Mises stress (MPa)", fontsize=8)
        peak = float(vm[solid].max()) if solid.any() else 0.0
        ax.set_title(f"Von Mises stress, {mat[0]}: peak {peak:,.0f} MPa, "
                     f"safety factor {mat[4] / max(peak, 1e-9):.1f} on yield ({mat[4]} MPa)",
                     fontsize=9)
        _note(fig, f"{model}, on the optimised layout. {s.load_text}. Colour scale capped at "
                   f"the 99.5th percentile; worst load case per element.")
        fig.tight_layout(rect=(0, 0.075, 1, 1))
        return fig, f"Von Mises stress distribution across the optimised {mat[0]} design"
    if kind == "thermal":
        T = temperatures(s, run)
        grid = T.reshape(s.nelx + 1, s.nely + 1).T
        el = 0.25 * (grid[:-1, :-1] + grid[1:, :-1] + grid[:-1, 1:] + grid[1:, 1:])
        shown = np.ma.masked_where(_image(s, run["x"]) < 0.5, el)
        fig = _figure(s, extra_w=0.8)
        ax = fig.add_subplot(111)
        im = ax.imshow(shown, cmap="inferno", vmin=0, vmax=1, extent=extent,
                       interpolation="bilinear")
        _decorate(ax, s, arrows=False)
        bar = fig.colorbar(im, ax=ax, fraction=0.035, pad=0.02)
        bar.set_label("relative temperature rise", fontsize=8)
        ax.set_title(f"Steady-state temperature through the optimised {mat[0]} structure",
                     fontsize=9)
        _note(fig, f"{model}. Heat enters where the loads act and leaves at the supports; "
                   f"0 = support temperature, 1 = hottest point (relative scale).")
        fig.tight_layout(rect=(0, 0.075, 1, 1))
        return fig, "Thermal gradient: heat flow through the optimised structure"
    if kind == "convergence":
        from matplotlib.figure import Figure

        comp = np.array([c for c, _ in run["history"]])
        vol = np.array([v for _, v in run["history"]])
        fig = Figure(figsize=(7, 3.6), dpi=150)
        ax = fig.add_subplot(111)
        ax.plot(np.arange(1, len(comp) + 1), comp / comp[0], color="#2F5597", lw=1.8,
                label="compliance (relative)")
        ax.set_xlabel("iteration")
        ax.set_ylabel("compliance / first iteration", color="#2F5597")
        ax.grid(alpha=0.3)
        ax2 = ax.twinx()
        ax2.plot(np.arange(1, len(vol) + 1), vol, color="#C55A11", lw=1.4, ls="--",
                 label="volume fraction")
        ax2.set_ylabel("volume fraction", color="#C55A11")
        ax2.set_ylim(0, 1)
        ax.set_title(f"Convergence of the topology optimisation ({len(comp)} iterations)",
                     fontsize=10)
        _note(fig, f"{model}. Compliance (inverse stiffness) falls as material moves to the "
                   f"load paths; volume held at {s.volfrac:.0%}.")
        fig.tight_layout(rect=(0, 0.075, 1, 1))
        return fig, "Convergence history of the topology optimisation"
    if kind == "render3d":
        fig = Figure_(7, 4.4)
        ax = fig.add_axes((0.02, 0.09, 0.96, 0.82))
        ax.imshow(_extruded(s, run["x"]), interpolation="lanczos")
        ax.set_axis_off()
        ax.set_title(f"3D view of the optimised {mat[0]} {problem}", fontsize=10)
        _note(fig, f"The optimised 2D layout extruded through the {s.thickness:g} mm thickness "
                   f"(oblique view; {model}). A smooth CAD interpretation would follow.")
        return fig, f"3D view of the optimised {problem} geometry"
    raise ValueError(f"unknown figure kind '{kind}'")


def _flowchart(spec: dict):
    from matplotlib.figure import Figure
    from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

    steps = [str(x).strip() for x in spec.get("steps") or [] if str(x).strip()]
    if len(steps) < 2:
        raise ValueError("a flowchart needs at least two steps")
    steps = steps[:10]
    per_row = len(steps) if len(steps) <= 4 else math.ceil(len(steps) / 2)
    rows = 1 if len(steps) <= 4 else 2
    bw, bh, gx, gy = 2.0, 1.05, 0.65, 0.9
    fig = Figure(figsize=(max(6.5, per_row * 2.25), 0.7 + rows * 1.4), dpi=150)
    ax = fig.add_subplot(111)
    ax.set_axis_off()
    centres = []
    for k in range(len(steps)):
        r, c = divmod(k, per_row)
        if r == 1:
            c = per_row - 1 - c                       # second row runs back: snake order
        centres.append((c * (bw + gx) + bw / 2, -r * (bh + gy) - bh / 2))
    for k, (cx, cy) in enumerate(centres):
        ax.add_patch(FancyBboxPatch((cx - bw / 2, cy - bh / 2), bw, bh,
                                    boxstyle="round,pad=0.02,rounding_size=0.12",
                                    facecolor="#DCE9F7", edgecolor="#2F5597", lw=1.2))
        ax.text(cx, cy, textwrap.fill(f"{k + 1}. {steps[k]}", 19, break_on_hyphens=False),
                ha="center", va="center", fontsize=8.2, color="#1F2D3D")
    for (x1, y1), (x2, y2) in zip(centres, centres[1:]):
        if abs(y1 - y2) < 1e-9:
            d = 1 if x2 > x1 else -1
            a, b = (x1 + d * bw / 2, y1), (x2 - d * bw / 2, y2)
        else:
            a, b = (x1, y1 - bh / 2), (x2, y2 + bh / 2)
        ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=12,
                                     color="#2F5597", lw=1.3))
    loop = spec.get("loop_back")
    top = 0.25
    if isinstance(loop, (list, tuple)) and len(loop) == 2:
        try:
            i, j = int(loop[0]) - 1, int(loop[1]) - 1
            (x1, y1), (x2, y2) = centres[i], centres[j]
            label = str(spec.get("loop_label") or "iterate")
            style = dict(arrowstyle="-|>", mutation_scale=12, color="#C55A11", lw=1.3, ls="--")
            if abs(y1 - y2) < 1e-9:     # same row: an arc over the boxes
                ax.add_patch(FancyArrowPatch((x1, y1 + bh / 2), (x2, y2 + bh / 2),
                                             connectionstyle="arc3,rad=0.45", **style))
                ax.text((x1 + x2) / 2, y1 + bh / 2 + 0.25 + 0.12 * abs(x1 - x2), label,
                        ha="center", fontsize=7.5, color="#C55A11")
                top = y1 + bh / 2 + 0.6 + 0.2 * abs(x1 - x2)
            else:                       # between the rows, never across a box
                lower, upper = ((x1, y1), (x2, y2)) if y1 < y2 else ((x2, y2), (x1, y1))
                start = (lower[0] + bw * 0.3, lower[1] + bh / 2)
                end = (upper[0] - bw * 0.3, upper[1] - bh / 2)
                if y1 > y2:             # the arrow runs from step i down to step j
                    start, end = (x1 - bw * 0.3, y1 - bh / 2), (x2 + bw * 0.3, y2 + bh / 2)
                ax.add_patch(FancyArrowPatch(start, end, connectionstyle="arc3,rad=0.2", **style))
                ax.text((start[0] + end[0]) / 2 + 0.35, (start[1] + end[1]) / 2, label,
                        ha="left", va="center", fontsize=7.5, color="#C55A11")
        except (ValueError, IndexError, TypeError):
            pass
    ax.set_xlim(-0.3, per_row * (bw + gx) - gx + 0.3)
    ax.set_ylim(-rows * (bh + gy) + gy - 0.3, top)
    ax.set_aspect("equal")
    fig.tight_layout()
    return fig, str(spec.get("title") or "Process overview")


def _from_caption(spec: dict) -> dict:
    """Settings the caption states but the spec leaves out. A drafted caption
    said "35,000 N clamping force" and "70% reduction in volume" while the
    spec had neither, so the figure was computed at the defaults (15 kN) and
    contradicted its own caption. Now the caption's numbers are used."""
    caption = str(spec.get("caption") or "")
    out = dict(spec)
    if not out.get("load_n"):
        m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(kN|N)\b", caption)
        if m:
            value = float(m.group(1).replace(",", ""))
            out["load_n"] = value * (1000 if m.group(2) == "kN" else 1)
    if not out.get("volume_fraction"):
        m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:\w+\s){0,2}?(?:reduction|less|lighter|saving)",
                      caption, re.I)
        if m:
            out["volume_fraction"] = 1 - float(m.group(1)) / 100
        else:
            m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*(?:of the )?(?:design space|volume|material)",
                          caption, re.I)
            if m:
                out["volume_fraction"] = float(m.group(1)) / 100
    if not out.get("material") and any(w in caption.lower() for _k, ws in _ALIASES for w in ws):
        out["material"] = caption           # material_key() finds the one named
    return out


def render(spec: dict, out_dir: Path) -> tuple[Path, str]:
    """Draw the figure a spec describes; returns (PNG, default caption).
    Raises ValueError for a spec that can't be drawn."""
    if not isinstance(spec, dict):
        raise ValueError("a figure needs a JSON object")
    spec = _from_caption(spec)
    kind = str(spec.get("kind") or "").strip().lower().replace(" ", "_").replace("-", "_")
    kind = {"design": "design_space", "boundary_conditions": "design_space",
            "von_mises": "stress", "temperature": "thermal", "3d": "render3d",
            "render": "render3d", "flow": "flowchart", "workflow": "flowchart"}.get(kind, kind)
    if kind == "flowchart":
        fig, default = _flowchart(spec)
    elif kind in ENGINEERING:
        fig, default = _engineering(kind, spec)
    else:
        raise ValueError(f"unknown figure kind '{kind}' (one of: {', '.join(KINDS)})")
    out_dir.mkdir(parents=True, exist_ok=True)
    png = out_dir / f"{kind}_{time.time_ns()}.png"
    fig.savefig(png)
    return png, default


# Caption words -> the computed figure that shows it, for figure slots
# written before figures existed, or by a writer that ignored them.
_SLOT_KINDS = [("flowchart", ("workflow", "process flow", "methodology", "flow chart",
                              "flowchart", "pipeline", "procedure", "process overview")),
               ("stress", ("von mises", "stress")),
               ("thermal", ("thermal", "temperature", "heat")),
               ("convergence", ("convergence", "iteration history")),
               ("render3d", ("render", "cad", "3d", "isometric", "final geometry", "final design")),
               ("design_space", ("design space", "non-design", "boundary condition", "load case",
                                 "keep-out", "keep out", "obstacle", "design region")),
               ("topology", ("topolog", "density", "material layout", "load path", "optimised",
                             "optimized", "generative"))]


def kind_for_caption(caption: str) -> str | None:
    c = (caption or "").lower()
    for kind, words in _SLOT_KINDS:
        if any(w in c for w in words):
            return kind
    return None
