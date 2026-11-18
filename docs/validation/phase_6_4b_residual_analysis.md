# MicroMeasure Phase 6.4B — Mathematical Residual & Error Analysis

## 1. Residual Definitions
For any committed or previewed drafting point $P_{\text{actual}} = (x_{\text{actual}}, y_{\text{actual}})$ in source-image pixel space relative to a known synthetic reference target $P_{\text{expected}} = (x_{\text{expected}}, y_{\text{expected}})$:

1. **Euclidean Placement Error (2D Point Constraints — `OSNAP`, `OST_INTERSECTION`)**:
   $$\varepsilon_{\text{px}} = \sqrt{(x_{\text{actual}} - x_{\text{expected}})^2 + (y_{\text{actual}} - y_{\text{expected}})^2}$$
2. **Horizontal Alignment Residual (1D Horizontal Constraints — `Ortho: H`, `OST: H`)**:
   $$r_H = \left|y_{\text{actual}} - y_{\text{ref}}\right|$$
3. **Vertical Alignment Residual (1D Vertical Constraints — `Ortho: V`, `OST: V`)**:
   $$r_V = \left|x_{\text{actual}} - x_{\text{ref}}\right|$$
4. **Preview-to-Commit Discrepancy ($\delta_{\text{pc}}$)**:
   $$\delta_{\text{pc}} = \left\|P_{\text{preview}} - P_{\text{commit}}\right\|_2$$

---

## 2. Residual Summary by Constraint Class

| Constraint Class | Degrees of Freedom Constrained | Governing Invariant | Measured Residual in Controlled Digital Validation | Numerical Bound (IEEE-754 float64) |
|---|---|---|---|---|
| **OSNAP (`ENDPOINT`, `MIDPOINT`, `CENTER`, `QUADRANT`, `INTERSECTION`)** | 2D ($x$ and $y$ locked to geometric primitive) | $P_{\text{actual}} = P_{\text{target}}$ | $\varepsilon_{\text{px}} = 0.000000\text{ px}$ | $\le 10^{-12}\text{ px}$ |
| **OST Virtual Intersection (`OST_INTERSECTION`)** | 2D ($x = x_{\text{ref},A},\ y = y_{\text{ref},B}$) | $P_{\text{actual}} = (x_{\text{ref},A}, y_{\text{ref},B})$ | $\varepsilon_{\text{px}} = 0.000000\text{ px}$ | $\le 10^{-12}\text{ px}$ |
| **OST Horizontal Guide (`OST_GUIDE: H`)** | 1D ($y$ locked to $y_{\text{ref}}$; $x$ free or Edge-Snap refined) | $r_H = \|y_{\text{actual}} - y_{\text{ref}}\| = 0$ | $r_H = 0.000000\text{ px}$ (with and without Edge Snap) | $\le 10^{-12}\text{ px}$ |
| **OST Vertical Guide (`OST_GUIDE: V`)** | 1D ($x$ locked to $x_{\text{ref}}$; $y$ free or Edge-Snap refined) | $r_V = \|x_{\text{actual}} - x_{\text{ref}}\| = 0$ | $r_V = 0.000000\text{ px}$ (with and without Edge Snap) | $\le 10^{-12}\text{ px}$ |
| **Ortho Horizontal (`ORTHO: H`)** | 1D ($y$ locked to $y_{p_0}$; $x$ free or Edge-Snap refined) | $r_H = \|y_{\text{actual}} - y_{p_0}\| = 0$ | $r_H = 0.000000\text{ px}$ (with and without Edge Snap) | $\le 10^{-12}\text{ px}$ |
| **Ortho Vertical (`ORTHO: V`)** | 1D ($x$ locked to $x_{p_0}$; $y$ free or Edge-Snap refined) | $r_V = \|x_{\text{actual}} - x_{p_0}\| = 0$ | $r_V = 0.000000\text{ px}$ (with and without Edge Snap) | $\le 10^{-12}\text{ px}$ |

---

## 3. Elimination of Integer Viewport Quantization Residual
Prior to Phase 6.4A, `MicroscopeViewport.mouseMoveEvent` converted `event.position()` via `.toPoint()` (integer rounding), which introduced a preview-to-commit discrepancy bounded by:
$$\delta_{\text{pc, pre-6.4A}} \le \frac{\sqrt{0.5^2 + 0.5^2}}{\text{zoom}} = \frac{0.7071}{\text{zoom}}\text{ source-image px}$$
At `0.25x` zoom, this could reach $2.83\text{ image px}$; at `10.0x` zoom, $0.071\text{ image px}$.

After preserving floating-point `QPointF` (`event.position()`) across `mouseMoveEvent`, `mousePressEvent`, `mouseReleaseEvent`, and preview rendering (`ZDP-04`), the preview-to-commit discrepancy for identical `QPointF` input is:
$$\delta_{\text{pc, post-6.4A}} = 0.000000\text{ source-image px} \quad (\le 10^{-12}\text{ px})$$

---

## 4. Constraint-Preserving Raster Edge Snap Residual Analysis
When Raster Sub-Pixel Edge Snapping is active simultaneously with a 1D directional/alignment constraint (`OST_GUIDE` or `ORTHO`), `ConstraintPipeline.apply_edge_snap_respecting_constraint()` projects the Edge-Snap-refined point $P_{\text{edge}} = (x_{\text{edge}}, y_{\text{edge}})$ onto the active constraint manifold:
- **Horizontal manifold ($y = y_0$)**:
  $$P_{\text{final}} = (x_{\text{edge}}, y_0) \implies r_H = |y_{\text{final}} - y_0| = 0.0\text{ px}$$
- **Vertical manifold ($x = x_0$)**:
  $$P_{\text{final}} = (x_0, y_{\text{edge}}) \implies r_V = |x_{\text{final}} - x_0| = 0.0\text{ px}$$

This guarantees zero axial alignment violation ($r_H = 0, r_V = 0$) while still allowing sub-pixel edge refinement along the unconstrained degree of freedom (`PRV-06`, `PRV-07`).
