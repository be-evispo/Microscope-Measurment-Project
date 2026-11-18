# MicroMeasure Phase 6.4 — Precision Interaction Validation Test Matrix

## Legend — Verification Status
- **AUTO-PASS**: Covered and passing in current automated suite (`244 passed`).
- **AUTO-REC**: Recommended additional automated test prior to physical trials (see [phase_6_4_gap_analysis.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4_gap_analysis.md)).
- **MANUAL-UI**: Requires interactive operator verification on physical display (`100%` / `125%` DPI).
- **PHYSICAL**: Requires microscope optical hardware and reference artifact.

---

## 1. Object Snap (OSNAP) Validation Scenarios

| ID | Scenario | Preconditions | Procedure | Expected Behavior | Observable Result | Pass / Fail Criteria | Status |
|---|---|---|---|---|---|---|---|
| **OSN-01** | **Endpoint** (Line & Rectangle corners) | Image loaded; `L1 (100,100)->(300,100)` and `R1 (50,50,40,30)` visible; `OSNAP: ON`; tool = `Point` | Move cursor within `<= 8.0` vp px of `(100,100)` or any `R1` corner and click | Resolves exact endpoint/corner coordinate | Amber **Square** marker + `Endpoint` badge; committed point at exact vertex | $\varepsilon_{\text{px}} \le 10^{-6}\text{ px}$; marker visible before click | `AUTO-PASS` / `MANUAL-UI` |
| **OSN-02** | **Midpoint** (Line & Rectangle edges) | `L1 (100,100)->(300,100)` visible; `OSNAP: ON`; tool = `Point` | Move cursor to `(203, 98)` (`<= 8.0` vp px from `(200,100)`) and click | Resolves exact midpoint `(200.0, 100.0)` | Amber **Triangle** marker + `Midpoint` badge | Committed point at `(200.0, 100.0)` ($\varepsilon_{\text{px}} \le 10^{-6}$) | `AUTO-PASS` / `MANUAL-UI` |
| **OSN-03** | **Center** (Circle & Rectangle) | `C1` center `(300,200), r=40`; `R1` origin `(100,100), w=80, h=40`; `OSNAP: ON` | Hover within `<= 8.0` vp px of `(300,200)` or `(140,120)` and commit | Resolves exact circle or rectangle center | Amber **Circle** marker + `Center` badge | Committed point equals `(300,200)` or `(140,120)` | `AUTO-PASS` / `MANUAL-UI` |
| **OSN-04** | **Quadrant** (`0°`, `90°`, `180°`, `270°`) | `C1` center `(300,100), r=25` visible; `OSNAP: ON` | Hover near `(325,100)`, `(300,125)` (`+Y` down), `(275,100)`, `(300,75)` | Resolves each cardinal point; rejects `r=0` circle | Amber **Diamond** marker + `Quadrant` badge | All 4 cardinal points resolve with $\varepsilon_{\text{px}} \le 10^{-6}$ | `AUTO-PASS` / `MANUAL-UI` |
| **OSN-05** | **Intersection** (Line-Line, Line-Rect, Line-Circle, Circle-Circle) | Intersecting `L1`/`L2`, `L1`/`C1`, and `C1`/`C2` visible; `OSNAP: ON` | Hover within `<= 8.0` vp px of each true geometric intersection | Resolves exact intersection; outranks `Endpoint` and `Nearest` at same tolerance; rejects parallel/disjoint/concentric | Amber **X** marker + `Intersection` badge | Intersection wins priority rank 0; $\varepsilon_{\text{px}} \le 10^{-6}$ | `AUTO-PASS` / `MANUAL-UI` |
| **OSN-06** | **Perpendicular** (Bounded segment projection) | `L1 (0,0)->(100,0)` visible; `OSNAP: ON` | 1) Hover at `(50, 4)` (within segment). 2) Hover at `(120, 4)` (past segment end) | 1) Projects to `(50,0)`. 2) Does **not** generate infinite-line perpendicular snap outside `[0,1]` | Amber **Right-Angle** marker + `Perpendicular` badge for (1); no Perpendicular marker for (2) | `t in [0,1]` strictly enforced | `AUTO-PASS` / `MANUAL-UI` |
| **OSN-07** | **Tangent** (External reference to Circle) | `C1` center `(50,50), r=30`; tool = `Line`; `OSNAP: ON` | 1) Click `p0` at `(150,50)` (outside `C1`), hover near tangent point on `C1`. 2) Repeat with `p0` at `(55,50)` (inside `C1`) | 1) Resolves exact tangent point where $(T - C) \cdot (T - P_0) = 0$. 2) Emits no tangent candidate when $p_0$ is inside $C_1$ | Amber **Tangent** marker + `Tangent` badge for (1); none for (2) | Dot product $|(T-C)\cdot(T-P_0)| < 10^{-6}$; zero invalid tangents | `AUTO-PASS` / `MANUAL-UI` |
| **OSN-08** | **Nearest** (Lowest-priority point on curve/edge) | `L1 (0,0)->(100,0)` visible; `OSNAP: ON` (`Perpendicular` OFF or away from higher-priority snaps) | Hover within `<= 8.0` vp px of segment interior away from Endpoint/Midpoint | Projects to closest point on segment/circumference without overriding higher-priority modes | Amber **Cross (`+`)** marker + `Nearest` badge | Never overrides Endpoint/Midpoint/Center within tolerance | `AUTO-PASS` / `MANUAL-UI` |

---

## 2. Ortho Tracking Validation Scenarios

| ID | Scenario | Preconditions | Procedure | Expected Behavior | Observable Result | Pass / Fail Criteria | Status |
|---|---|---|---|---|---|---|---|
| **ORT-01** | **Horizontal Constraint** (`\|dx\| >= \|dy\|`) | `ORTHO: ON` (`F9`); `OSNAP: OFF`; tool = `Line` | Click `p0=(100,100)`; move cursor to `(160,115)` and click `p1` | Constrains `p1` to `(160.0, 100.0)` | Dashed emerald horizontal guide + `ORTHO: H` badge | `p1 == (160.0, 100.0)` in preview and commit | `AUTO-PASS` / `MANUAL-UI` |
| **ORT-02** | **Vertical Constraint** (`\|dy\| > \|dx\|`) | `ORTHO: ON`; `OSNAP: OFF`; tool = `Line` | Click `p0=(100,100)`; move cursor to `(110,170)` and click `p1` | Constrains `p1` to `(100.0, 170.0)` | Dashed emerald vertical guide + `ORTHO: V` badge | `p1 == (100.0, 170.0)` in preview and commit | `AUTO-PASS` / `MANUAL-UI` |
| **ORT-03** | **Axis Selection & Equal-Delta Tie-Break** | `ORTHO: ON`; `OSNAP: OFF`; tool = `Line` | Click `p0=(100,100)`; move cursor to exact diagonal `(125,125)` (`\|dx\| == \|dy\| = 25`) | Deterministically selects `HORIZONTAL` `(125.0, 100.0)` | `ORTHO: H` badge | Deterministic `HORIZONTAL` result on exact `45°` tie | `AUTO-PASS` |
| **ORT-04** | **Explicit OSNAP Priority over Ortho** | `ORTHO: ON`; `OSNAP: ON`; target point `P1=(250,180)`; tool = `Line` | Click `p0=(100,100)`; move cursor to `(249,179)` (`<= 8` vp px from `P1`) and click | Preserves exact OSNAP target `(250.0, 180.0)`; sets `suspended_by_osnap=True` | Emerald Ortho guide disappears; Amber OSNAP marker shown | Committed `p1 == (250.0, 180.0)` (not projected to `y=100`) | `AUTO-PASS` / `MANUAL-UI` |

---

## 3. Object Snap Tracking (OST) Validation Scenarios

| ID | Scenario | Preconditions | Procedure | Expected Behavior | Observable Result | Pass / Fail Criteria | Status |
|---|---|---|---|---|---|---|---|
| **OST-01** | **Single-Reference Horizontal Tracking** | `OST: ON` (`F11`); reference acquired at `(100,50)`; tool = `Point` | Move cursor to `(150, 53)` (`\|dy\| = 3` vp px `<= 8`) | Resolves to `(150.0, 50.0)` | Cyan `+` at `(100,50)`, dashed cyan horizontal line, `OST: H` badge | `resolved.y == 50.0` | `AUTO-PASS` / `MANUAL-UI` |
| **OST-02** | **Single-Reference Vertical Tracking** | `OST: ON`; reference acquired at `(100,50)`; tool = `Point` | Move cursor to `(103, 140)` (`\|dx\| = 3` vp px `<= 8`) | Resolves to `(100.0, 140.0)` | Cyan `+` at `(100,50)`, dashed cyan vertical line, `OST: V` badge | `resolved.x == 100.0` | `AUTO-PASS` / `MANUAL-UI` |
| **OST-03** | **Two-Reference Virtual Intersection** | `OST: ON`; refs acquired at `A=(100,80)` and `B=(260,200)`; tool = `Point` | Move cursor near `(102, 198)` or `(258, 82)` and click | Resolves exact virtual intersection `(100.0, 200.0)` or `(260.0, 80.0)`; outranks single-axis guide | Both cyan dashed guides + target ring + `OST: INT` badge | Committed point equals `(100.0, 200.0)` ($\varepsilon_{\text{px}} \le 10^{-6}$) | `AUTO-PASS` / `MANUAL-UI` |
| **OST-04** | **Dwell Acquisition (`250 ms`) & Eligible Modes** | `OST: ON` (`dwell_ms=250`); `L1` visible | 1) Hover over endpoint for `< 250 ms` vs `>= 250 ms`. 2) Hover over segment interior (`Nearest`) | 1) Acquires only after `250 ms` dwell. 2) Never acquires `Nearest`/`Perpendicular`/`Tangent` | Cyan `+` appears after dwell on eligible target only | Zero false acquisitions on segment interiors | `AUTO-PASS` / `MANUAL-UI` |
| **OST-05** | **FIFO Eviction (Max 2 References)** | `OST: ON`; 3 distinct points `P1`, `P2`, `P3` visible | Acquire `P1`, then `P2`, then `P3` | `P1` is evicted when `P3` is acquired; active references are `[P2, P3]` | Maximum 2 cyan `+` markers visible at any time | `len(references) <= 2` invariant holds | `AUTO-PASS` |
| **OST-06** | **Reference Invalidation (Delete / Hide / Edit)** | `OST: ON`; reference acquired on `C1` | Hide, delete, or move `C1` before committing | Stale reference on `C1` is immediately removed | Cyan `+` marker and guides for `C1` disappear | `0` stale references retained | `AUTO-PASS` |
| **OST-07** | **Explicit OSNAP Priority over OST** | `OST: ON`; `OSNAP: ON`; refs at `(100,50)` and `(200,150)` (virtual int `(100,150)`); point `PS` at `(102,148)` | Hover at `(102, 149)` (within tolerance of both `PS` and `(100,150)`) | Explicit OSNAP target `PS (102,148)` wins; OST guide suppressed (`suspended_by_osnap=True`) | Amber OSNAP marker shown; cyan OST guides hidden | `resolved == (102.0, 148.0)` | `AUTO-PASS` |
| **OST-08** | **OST Priority over Ortho** | `OST: ON`; `ORTHO: ON`; ref at `A=(100,50)`; tool = `Line` | Click `p0=(50,120)`; move cursor to `(101, 90)` (near vertical guide `x=100`, not horizontal/vertical from `p0`) | OST vertical guide `(100.0, 90.0)` wins over Ortho (`superseded_by_ost`) | Cyan `OST: V` guide shown; emerald Ortho guide hidden | `p1 == (100.0, 90.0)` | `AUTO-PASS` |

---

## 4. Combined Workflows & Lifecycle Scenarios

| ID | Scenario | Preconditions | Procedure | Expected Behavior | Observable Result | Pass / Fail Criteria | Status |
|---|---|---|---|---|---|---|---|
| **CMB-01** | **OSNAP + OST + Ortho Combined Line Creation** | `OSNAP: ON`, `OST: ON`, `ORTHO: ON`; existing `L1` and `C1` | Snap `p0` via OSNAP, track `p1` via OST or constrain via Ortho, then commit | Preview and committed geometry match identically | Seamless transition between Amber (OSNAP), Cyan (OST), and Emerald (Ortho) | Preview coordinate == committed coordinate | `AUTO-PASS` / `MANUAL-UI` |
| **CMB-02** | **Rectangle Non-Degeneracy under Ortho + OSNAP/OST** | `ORTHO: ON`, `OSNAP: ON`, `OST: ON`; tool = `Rectangle` | 1) Draw diagonal rectangle `(40,40)->(90,80)`. 2) Click `(120,120)` twice | 1) Creates `50x40` rectangle (no 1D Ortho collapse). 2) Rejects zero-width/height commit | Valid rectangle for (1); no degenerate object created for (2) | `width > 0` and `height > 0` always | `AUTO-PASS` |
| **CMB-03** | **Tool Switching Clears Temporary State** | Active draft `p0` and acquired OST references in `Line` tool | Switch to `Circle` or `Select` tool | Clears `_geometry_draft_points`, `_active_snap_result`, `_active_ortho_result`, and `tracking_manager` | All temporary guides/markers clear; global `OSNAP`/`ORTHO`/`OST` toggles stay unchanged | Zero leftover draft/tracking state | `AUTO-PASS` |
| **CMB-04** | **Image Switching Isolation** | Image A has geometry & acquired OST references | Switch to Image B via `switch_active_image` | Clears OST references and active previews; binds Image B geometry | Image A references cannot influence Image B placement | `tracking_manager.references == ()` on switch | `AUTO-PASS` |
| **CMB-05** | **Escape & Right-Click Cancellation** | Active draft or acquired OST references | Press `Escape` or Right-Click | Cancels draft and clears OST references without committing geometry | Preview disappears; cursor remains `CrossCursor` if creation tool is still active | No geometry added; cursor shape consistent | `AUTO-REC` (see Gap #3) |
| **CMB-06** | **Undo / Redo Integrity** | Create geometries using OSNAP, Ortho, and OST | Press `Ctrl+Z` (`undo`) and `Ctrl+Y` (`redo`) | Restores exact geometry states; does not resurrect temporary OST references | Geometry list and Inspector update cleanly | Exact state restoration | `AUTO-PASS` |
| **CMB-07** | **Locked vs. Hidden Geometry Reference Rules** | `G_lock` (`locked=True`), `G_hid` (`visible=False`) | Hover over `G_lock` and `G_hid` with `OSNAP: ON` and `OST: ON` | `G_lock` is snap/track eligible; `G_hid` is completely ignored | Markers appear on `G_lock`; nothing on `G_hid` | `0` snaps/references on hidden objects | `AUTO-PASS` |
| **CMB-08** | **Raster Edge Snap + OST/Ortho Coexistence** | Sub-Pixel Edge Snap ON; `ORTHO: ON` or `OST: ON` | Place a Line endpoint constrained by Ortho or OST near a high-gradient image edge | Raster Edge Snap must **not** pull an Ortho-constrained or OST-aligned point off its axis | Committed coordinate matches the Ortho/OST preview coordinate | Preview == commit even when Edge Snap is ON | `AUTO-REC` (see Gap #4 & #5) |

---

## 5. Coordinate, Zoom & Display DPI Scenarios

| ID | Scenario | Preconditions | Procedure | Expected Behavior | Observable Result | Pass / Fail Criteria | Status |
|---|---|---|---|---|---|---|---|
| **DPI-01** | **Zoom `0.25x`, `1.0x`, `10.0x` at `100%` DPI** | Windows scaling `100%`; `tolerance_px = 8.0` | Test OSNAP & OST capture distance at `0.25x` (`32` img px), `1.0x` (`8` img px), and `10.0x` (`0.8` img px) | Capture radius remains `8.0` logical viewport px at all zoom levels; marker sizes remain constant | Identical screen feel and marker size across `40x` zoom range | Capture radius == `8.0 / zoom` img px | `AUTO-PASS` / `MANUAL-UI` |
| **DPI-02** | **Zoom `0.25x`, `1.0x`, `10.0x` at `125%` DPI** | Windows scaling `125%` (`devicePixelRatioF = 1.25`) | Repeat `DPI-01` on a `125%` scaled display | Logical viewport tolerance (`8.0` dip) and badge layout remain unclipped and aligned with cursor hotspot | Sharp hi-DPI rendering; zero cursor-to-marker offset | Cursor hotspot aligns with snap marker within `<= 1` physical px | `MANUAL-UI` |
| **DPI-03** | **Sub-Pixel Preview vs. Commit Parity at `10.0x` Zoom** | Zoom = `10.0x`; `OSNAP: OFF`, `ORTHO: ON` | Move cursor slowly and click to commit | `mouseMoveEvent` preview and `mousePressEvent` commit use floating-point `event.position()` without integer `toPoint()` rounding jump | Zero sub-pixel jump between preview and committed vertex at `10x` zoom | $\|\text{preview} - \text{commit}\| \le 10^{-6}\text{ img px}$ | `AUTO-REC` (see Gap #1) |
