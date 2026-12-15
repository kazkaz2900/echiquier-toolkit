"""Target Motion Analysis (TMA): locating a target from bearings alone.

Passive sensors (sonar, ESM) give a bearing but no range. With a constant-velocity target
and a maneuvering observer, the four unknowns (x0, y0, vx, vy) become observable.

This module provides

* :func:`solve` — a batch bearings-only estimator: pseudo-linear least squares for a first
  guess, refined by Gauss-Newton maximum likelihood, with the covariance of the solution;
* :func:`cross_fix` — position from two simultaneous bearings (and its error ellipse);
* :func:`ekelund_range` — the classic submariner's range estimate across an own-ship turn;
* :func:`simulate` — synthetic noisy bearings for a target / observer scenario;
* :func:`game_tma_uncertainty` — the simplified convergence model the game itself uses.

Frame: x east, y north, nautical miles; time in seconds; bearings in degrees true.
Pure Python (no NumPy needed).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Sequence

from .geo import ang_diff, clamp, norm_deg
from .rng import Rng

Vec = list[float]
Mat = list[list[float]]


# ------------------------------------------------------------------ small linear algebra
def _solve_linear(A: Mat, b: Vec) -> Vec:
    """Solve A x = b by Gaussian elimination with partial pivoting."""
    n = len(A)
    M = [row[:] + [b[i]] for i, row in enumerate(A)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(M[r][c]))
        if abs(M[p][c]) < 1e-14:
            raise ValueError("singular system: the geometry does not make the target observable")
        M[c], M[p] = M[p], M[c]
        for r in range(c + 1, n):
            f = M[r][c] / M[c][c]
            for k in range(c, n + 1):
                M[r][k] -= f * M[c][k]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (M[r][n] - sum(M[r][k] * x[k] for k in range(r + 1, n))) / M[r][r]
    return x


def _inverse(A: Mat) -> Mat:
    n = len(A)
    cols = [_solve_linear(A, [1.0 if i == j else 0.0 for i in range(n)]) for j in range(n)]
    return [[cols[j][i] for j in range(n)] for i in range(n)]


def _normal(J: Mat, r: Vec, w: Vec) -> tuple[Mat, Vec]:
    n = len(J[0])
    JTJ = [[0.0] * n for _ in range(n)]
    JTr = [0.0] * n
    for row, ri, wi in zip(J, r, w):
        for i in range(n):
            JTr[i] += row[i] * ri * wi
            for k in range(n):
                JTJ[i][k] += row[i] * row[k] * wi
    return JTJ, JTr


def _cond(A: Mat) -> float:
    """Rough condition number (ratio of extreme diagonal-scaled pivots)."""
    try:
        inv = _inverse(A)
    except ValueError:
        return float("inf")
    na = max(sum(abs(v) for v in row) for row in A)
    ni = max(sum(abs(v) for v in row) for row in inv)
    return na * ni


# ------------------------------------------------------------------ data
@dataclass
class Bearing:
    t: float  # seconds
    ox: float  # observer position (nm)
    oy: float
    brg: float  # measured bearing, degrees true
    sigma: float = 1.0  # standard deviation (deg)


@dataclass
class Solution:
    x0: float  # target position at t_ref (nm)
    y0: float
    vx: float  # kts
    vy: float
    t_ref: float
    cov: Mat = field(repr=False)
    rms_deg: float = 0.0
    iterations: int = 0
    observable: bool = True
    condition: float = 0.0

    @property
    def course(self) -> float:
        return norm_deg(math.degrees(math.atan2(self.vx, self.vy)))

    @property
    def speed(self) -> float:
        return math.hypot(self.vx, self.vy)

    def position(self, t: float) -> tuple[float, float]:
        h = (t - self.t_ref) / 3600
        return self.x0 + self.vx * h, self.y0 + self.vy * h

    def range_from(self, ox: float, oy: float, t: float | None = None) -> float:
        x, y = self.position(self.t_ref if t is None else t)
        return math.hypot(x - ox, y - oy)

    def position_sigma(self) -> tuple[float, float, float]:
        """1-sigma error ellipse at t_ref: (semi-major, semi-minor, orientation deg true)."""
        a, b, c = self.cov[0][0], self.cov[0][1], self.cov[1][1]
        tr, det = a + c, a * c - b * b
        disc = math.sqrt(max(0.0, tr * tr / 4 - det))
        l1, l2 = tr / 2 + disc, max(0.0, tr / 2 - disc)
        ang = 0.5 * math.degrees(math.atan2(2 * b, a - c))  # from +x (east)
        return math.sqrt(l1), math.sqrt(l2), norm_deg(90 - ang)

    def cep(self) -> float:
        """Circular error probable of the position (nm), approximation 0.59 (σ1 + σ2)."""
        s1, s2, _ = self.position_sigma()
        return 0.59 * (s1 + s2)


def _predict(state: Vec, b: Bearing, t_ref: float) -> tuple[float, float, float]:
    h = (b.t - t_ref) / 3600
    dx = state[0] + state[2] * h - b.ox
    dy = state[1] + state[3] * h - b.oy
    return dx, dy, norm_deg(math.degrees(math.atan2(dx, dy)))


# ------------------------------------------------------------------ estimators
def pseudo_linear(obs: Sequence[Bearing], t_ref: float | None = None) -> Vec:
    """Pseudo-linear estimator: cos β (xt − xo) − sin β (yt − yo) = 0 is linear in the state.

    (β is measured from north, so the line of sight is (sin β, cos β) and its normal (cos β, −sin β).)
    The estimate is biased with noisy bearings; :func:`solve` uses it only as a starting point.
    """
    if len(obs) < 4:
        raise ValueError("at least 4 bearings are needed")
    t_ref = obs[0].t if t_ref is None else t_ref
    J, r = [], []
    for b in obs:
        s, c = math.sin(math.radians(b.brg)), math.cos(math.radians(b.brg))
        h = (b.t - t_ref) / 3600
        J.append([c, -s, c * h, -s * h])
        r.append(c * b.ox - s * b.oy)
    A, y = _normal(J, r, [1.0] * len(r))
    return _solve_linear(A, y)


def _lm(obs: Sequence[Bearing], w: Vec, t_ref: float, x: Vec, max_iter: int, tol: float) -> tuple[Vec, float, int]:
    """Levenberg-Marquardt on the bearing residuals from one starting point → (state, cost, iterations)."""

    def residuals(state: Vec) -> tuple[Vec, Mat]:
        res, J = [], []
        for b in obs:
            dx, dy, pb = _predict(state, b, t_ref)
            r2 = max(dx * dx + dy * dy, 1e-9)
            h = (b.t - t_ref) / 3600
            # d(atan2(dx, dy))/d(dx) = dy / r², d/d(dy) = −dx / r²
            gx, gy = dy / r2, -dx / r2
            J.append([gx, gy, gx * h, gy * h])
            res.append(math.radians(ang_diff(pb, b.brg)))
        return res, J

    def cost(state: Vec) -> float:
        return sum(ri * ri * wi for ri, wi in zip(residuals(state)[0], w))

    c0 = cost(x)
    lam = 1e-3
    it = 0
    for it in range(1, max_iter + 1):
        r, J = residuals(x)
        A, g = _normal(J, r, w)
        diag = [max(A[i][i], 1e-12) for i in range(4)]
        improved = False
        while lam < 1e10:
            Ad = [row[:] for row in A]
            for i in range(4):
                Ad[i][i] += lam * diag[i]
            try:
                step = _solve_linear(Ad, g)
            except ValueError:
                lam *= 10
                continue
            xn = [xi + di for xi, di in zip(x, step)]
            cn = cost(xn)
            if cn < c0:
                improved = True
                lam = max(lam / 3, 1e-9)
                break
            lam *= 4
        if not improved:
            break
        rel = (c0 - cn) / max(c0, 1e-12)
        x, c0 = xn, cn
        if rel < tol:
            break
    return x, c0, it


def solve(obs: Sequence[Bearing], t_ref: float | None = None, guess: Vec | None = None,
          max_iter: int = 60, tol: float = 1e-7) -> Solution:
    """Maximum-likelihood bearings-only solution.

    Levenberg-Marquardt on the bearing residuals, started from the pseudo-linear estimate and
    from a fan of ranges along the first bearing (the cost has local minima); the lowest-cost
    solution wins. Its covariance is the inverse Fisher information. Check
    ``Solution.observable``: a straight-line observer leaves range unobservable.
    """
    obs = sorted(obs, key=lambda b: b.t)
    if len(obs) < 4:
        raise ValueError("at least 4 bearings are needed")
    t_ref = obs[0].t if t_ref is None else t_ref
    w = [1 / (math.radians(b.sigma) ** 2) for b in obs]
    starts: list[Vec] = []
    if guess:
        starts.append(list(guess))
    pl: Vec | None
    try:
        pl = pseudo_linear(obs, t_ref)
        if all(math.isfinite(v) for v in pl):
            starts.append(pl)
    except ValueError:
        pl = None
    b0 = obs[0]
    s0, c0 = math.sin(math.radians(b0.brg)), math.cos(math.radians(b0.brg))
    for rng0 in (1.0, 2.5, 5.0, 10.0, 20.0, 40.0, 80.0):
        for v in ((0.0, 0.0), (pl[2], pl[3]) if pl else (0.0, 0.0)):
            starts.append([b0.ox + s0 * rng0, b0.oy + c0 * rng0, v[0], v[1]])
    best: tuple[Vec, float, int] | None = None
    for x0 in starts:
        x, c, it = _lm(obs, w, t_ref, x0, max_iter, tol)
        if best is None or c < best[1] - 1e-9:
            best = (x, c, it)
    assert best is not None
    x, _, it = best
    J, r = [], []
    for b in obs:
        dx, dy, pb = _predict(x, b, t_ref)
        r2 = max(dx * dx + dy * dy, 1e-9)
        h = (b.t - t_ref) / 3600
        J.append([dy / r2, -dx / r2, dy / r2 * h, -dx / r2 * h])
        r.append(math.radians(ang_diff(pb, b.brg)))
    A, _ = _normal(J, r, w)
    cond = _cond(A)
    try:
        cov = _inverse(A)
        observable = cond < 1e12 and all(cov[i][i] > 0 for i in range(4))
    except ValueError:
        cov = [[float("inf")] * 4 for _ in range(4)]
        observable = False
    rms = math.degrees(math.sqrt(sum(ri * ri for ri in r) / len(r)))
    sol = Solution(x[0], x[1], x[2], x[3], t_ref, cov, rms, it, observable, cond)
    if observable:
        # a usable solution: 1-sigma position error smaller than the range itself
        sol.observable = sol.position_sigma()[0] < sol.range_from(b0.ox, b0.oy, b0.t)
    return sol


def cross_fix(o1: tuple[float, float], b1: float, o2: tuple[float, float], b2: float,
              sigma1: float = 1.0, sigma2: float = 1.0) -> tuple[float, float, float]:
    """Intersection of two bearing lines → (x, y, CEP nm). Raises if the lines are nearly parallel."""
    s1, c1 = math.sin(math.radians(b1)), math.cos(math.radians(b1))
    s2, c2 = math.sin(math.radians(b2)), math.cos(math.radians(b2))
    den = s1 * c2 - c1 * s2
    if abs(den) < math.sin(math.radians(3)):
        raise ValueError("bearings cross at less than 3°: no usable fix")
    dx, dy = o2[0] - o1[0], o2[1] - o1[1]
    t1 = (dx * c2 - dy * s2) / den
    x, y = o1[0] + s1 * t1, o1[1] + c1 * t1
    r1 = math.hypot(x - o1[0], y - o1[1])
    r2 = math.hypot(x - o2[0], y - o2[1])
    e1, e2 = r1 * math.radians(sigma1), r2 * math.radians(sigma2)
    cep = 0.59 * (e1 + e2) / abs(den)
    return x, y, cep


def ekelund_range(own_speed_across_1: float, own_speed_across_2: float, bdot_1: float, bdot_2: float) -> float:
    """Ekelund range (nm): R = (U₁ − U₂) / (Ḃ₂ − Ḃ₁), with Ḃ in radians per hour.

    ``own_speed_across_*`` in knots (own-ship speed across the line of sight before/after the turn,
    positive to the right), ``bdot_*`` bearing rates in degrees per minute.
    """
    db = (bdot_2 - bdot_1) * math.pi / 180 * 60  # rad per hour
    if abs(db) < 1e-9:
        raise ValueError("no change in bearing rate across the maneuver")
    return abs((own_speed_across_1 - own_speed_across_2) / db)


def bearing_rate(obs: Sequence[Bearing]) -> float:
    """Least-squares bearing rate (deg/min) of a leg of bearings (unwrapped)."""
    if len(obs) < 2:
        raise ValueError("need 2 bearings")
    t0, b0 = obs[0].t, obs[0].brg
    xs = [(b.t - t0) / 60 for b in obs]
    ys = [ang_diff(b0, b.brg) for b in obs]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        raise ValueError("bearings at a single time")
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx


# ------------------------------------------------------------------ synthetic scenarios
@dataclass
class Leg:
    course: float  # degrees true
    speed: float  # kts
    duration: float  # seconds


def track(start: tuple[float, float], legs: Sequence[Leg], dt: float) -> list[tuple[float, float, float]]:
    """Positions (t, x, y) every ``dt`` seconds along successive legs."""
    x, y = start
    out = [(0.0, x, y)]
    t = 0.0
    for leg in legs:
        n = max(1, int(round(leg.duration / dt)))
        vx = math.sin(math.radians(leg.course)) * leg.speed / 3600
        vy = math.cos(math.radians(leg.course)) * leg.speed / 3600
        for _ in range(n):
            t += dt
            x += vx * dt
            y += vy * dt
            out.append((t, x, y))
    return out


def simulate(target_start: tuple[float, float], target_course: float, target_speed: float,
             observer_legs: Sequence[Leg], observer_start: tuple[float, float] = (0.0, 0.0),
             dt: float = 30.0, sigma: float = 1.0, seed: int = 1) -> list[Bearing]:
    """Noisy bearings from an observer flying ``observer_legs`` on a constant-velocity target."""
    rng = Rng(seed)
    out = []
    vx = math.sin(math.radians(target_course)) * target_speed / 3600
    vy = math.cos(math.radians(target_course)) * target_speed / 3600
    for t, ox, oy in track(observer_start, observer_legs, dt):
        tx, ty = target_start[0] + vx * t, target_start[1] + vy * t
        true = math.degrees(math.atan2(tx - ox, ty - oy))
        # Box-Muller from the game's generator
        u1, u2 = max(rng(), 1e-12), rng()
        noise = math.sqrt(-2 * math.log(u1)) * math.cos(2 * math.pi * u2) * sigma
        out.append(Bearing(t, ox, oy, norm_deg(true + noise), sigma))
    return out


# ------------------------------------------------------------------ the game's own model
def game_tma_uncertainty(d: float, elapsed: float, observer: str = "ship", observer_speed: float = 10.0,
                         cross: bool = False, cz_range_error: float | None = None) -> tuple[float, float]:
    """The game's simplified TMA: (solution quality 0-1, position uncertainty nm).

    ``observer``: air, ship, sub, fixed; the solution converges faster for a moving and
    close observer (aircraft ~150 s, moving ship/sub ~8 min, slow ~25 min, fixed ~30 min,
    up to 4× faster under 8 nm). ``cross``: cross-fix by two observers ≥ 20° apart.
    The game reports a solution as established at quality ≥ 0.6.
    """
    if observer == "fixed":
        rate = 1 / 1800
    elif observer == "air":
        rate = 1 / 150
    else:
        rate = 1 / 480 if observer_speed > 3 else 1 / 1500
    rate *= clamp(8 / max(d, 0.5), 1, 4)
    q = min(1.0, elapsed * rate)
    unc = d * 0.03 + 0.25 if cross else d * (0.35 - 0.27 * q) + 0.3
    if cz_range_error:
        unc = min(unc, cz_range_error)
    return q, unc


__all__ = [
    "Bearing", "Solution", "pseudo_linear", "solve", "cross_fix", "ekelund_range", "bearing_rate", "Leg", "track",
    "simulate", "game_tma_uncertainty",
]
