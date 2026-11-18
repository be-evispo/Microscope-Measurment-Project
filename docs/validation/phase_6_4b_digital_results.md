# MicroMeasure Phase 6.4B — Controlled Digital Validation Results

## 1. Executive Summary
This document reports the controlled digital validation results for MicroMeasure's Drafting Assistance System (`OSNAP`, `Ortho`, `OST`, and `ConstraintPipeline`) executed against deterministic synthetic geometry in [test_phase_6_4b_controlled_digital_validation.py](file:///d:/Microscope%20Measurment%20Project/tests/test_phase_6_4b_controlled_digital_validation.py) and [test_phase_6_4a_corrective_patch.py](file:///d:/Microscope%20Measurment%20Project/tests/test_phase_6_4a_corrective_patch.py).

- **Automated Digital Scenarios Executed**: `24` scenarios across coordinate placement, priority hierarchy, Raster Edge Snap coexistence, zoom scaling (`0.25x`, `1.0x`, `10.0x`), and lifecycle/audit integrity.
- **Automated Result**: **`100% PASS`** (`0` failures; Euclidean and axial constraint residuals $= 0.000000\text{ px}$ within IEEE-754 double precision $\le 10^{-12}\text{ px}$).
- **Manual Display / Physical Microscope Scope**: Physical `125%` Windows monitor DPI visual check and stage-micrometer optical validation remain designated as manual/physical tests (Phase 6.4C).

---

## 2. Controlled Coordinate Validation Matrix (Task 2)

**Synthetic Reference Scene (`600 × 400 px`, `zoom = 1.0x`, `pan = (0.0, 0.0)`):**
- `L1`: `LineGeometry` from `(100.0, 100.0)` to `(300.0, 100.0)` (midpoint `(200.0, 100.0)`)
- `L2`: `LineGeometry` from `(240.0, 40.0)` to `(240.0, 180.0)` (intersects `L1` at `(240.0, 100.0)`)
- `C1`: `CircleGeometry` centered at `(350.0, 220.0)`, radius `40.0` (`0°` quadrant at `(390.0, 220.0)`)

| Scenario ID | Mode / Constraint | Preconditions | Raw Cursor Input `(x, y)` | Expected Coordinate `(x, y)` | Actual Committed `(x, y)` | Euclidean Error $\varepsilon_{\text{px}}$ | Horizontal Residual $\|\Delta y\|$ | Vertical Residual $\|\Delta x\|$ | Result |
|---|---|---|---|---|---|---|---|---|---|
| **DCV-01** | `OSNAP: Endpoint` | `OSNAP: ON (8 px)`, `L1` visible, tool=`Point` | `(102.50, 98.50)` | `(100.0000, 100.0000)` | `(100.0000, 100.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-02** | `OSNAP: Midpoint` | `OSNAP: ON (8 px)`, `L1` visible, tool=`Point` | `(201.50, 102.00)` | `(200.0000, 100.0000)` | `(200.0000, 100.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-03** | `OSNAP: Center` | `OSNAP: ON (8 px)`, `C1` visible, tool=`Point` | `(352.00, 218.50)` | `(350.0000, 220.0000)` | `(350.0000, 220.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-04** | `OSNAP: Quadrant (0°)` | `OSNAP: ON (8 px)`, `C1` visible, tool=`Point` | `(391.50, 221.00)` | `(390.0000, 220.0000)` | `(390.0000, 220.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-05** | `OSNAP: Intersection` | `OSNAP: ON (8 px)`, `L1 × L2`, tool=`Point` | `(241.50, 99.00)` | `(240.0000, 100.0000)` | `(240.0000, 100.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-06** | `Ortho: Horizontal` | `ORTHO: ON`, `OSNAP: OFF`, `p0=(100,100)`, tool=`Line` | `(260.00, 114.00)` | `(260.0000, 100.0000)` | `(260.0000, 100.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-07** | `Ortho: Vertical` | `ORTHO: ON`, `OSNAP: OFF`, `p0=(100,100)`, tool=`Line` | `(112.00, 270.00)` | `(100.0000, 270.0000)` | `(100.0000, 270.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-08** | `OST: Horizontal Guide` | `OST: ON`, ref `(100,100)`, `OSNAP: OFF`, tool=`Point` | `(185.00, 102.50)` | `(185.0000, 100.0000)` | `(185.0000, 100.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-09** | `OST: Vertical Guide` | `OST: ON`, ref `(100,100)`, `OSNAP: OFF`, tool=`Point` | `(98.00, 230.00)` | `(100.0000, 230.0000)` | `(100.0000, 230.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |
| **DCV-10** | `OST: Virtual Intersection` | `OST: ON`, refs `(100,100)` & `(350,220)`, tool=`Point` | `(101.50, 218.50)` | `(100.0000, 220.0000)` | `(100.0000, 220.0000)` | `0.000000` | `0.000000` | `0.000000` | **PASS** (Auto) |

---

## 3. Constraint Priority & Raster Edge Snap Coexistence Matrix (Task 3)

Simulated Raster Edge Snap displacement: $\Delta_{\text{edge}} = (+7.0000, +9.0000)\text{ px}$.

| Scenario ID | Active Mechanisms | Raw Input `(x, y)` | Winning Constraint | Expected Committed `(x, y)` | Actual Committed `(x, y)` | Constrained Residual | Result |
|---|---|---|---|---|---|---|---|
| **PRV-01** | `OSNAP + OST + Ortho` (Point at `(102,148)`, OST int at `(100,150)`) | `(102.00, 149.00)` | `OSNAP` | `(102.0000, 148.0000)` | `(102.0000, 148.0000)` | $\varepsilon_{\text{px}} = 0.000000$ | **PASS** (Auto) |
| **PRV-02** | `OST Intersection + OST Guide + Ortho` | `(100.50, 151.00)` | `OST_INTERSECTION` | `(100.0000, 150.0000)` | `(100.0000, 150.0000)` | $\varepsilon_{\text{px}} = 0.000000$ | **PASS** (Auto) |
| **PRV-03** | `OST Guide + Ortho` (OST V-guide `x=100`, Ortho `p0=(50,120)`) | `(101.00, 90.00)` | `OST_GUIDE` | `(100.0000, 90.0000)` | `(100.0000, 90.0000)` | $\|\Delta x\| = 0.000000$ | **PASS** (Auto) |
| **PRV-04** | `OSNAP + Edge Snap` (`p0` at `(100,100)`) | `(101.00, 101.00)` | `OSNAP` | `(100.0000, 100.0000)` | `(100.0000, 100.0000)` | $\varepsilon_{\text{px}} = 0.000000$ | **PASS** (Auto) |
| **PRV-05** | `OST Intersection + Edge Snap` (`(100,160)`) | `(101.00, 159.00)` | `OST_INTERSECTION` | `(100.0000, 160.0000)` | `(100.0000, 160.0000)` | $\varepsilon_{\text{px}} = 0.000000$ | **PASS** (Auto) |
| **PRV-06** | `OST H-Guide (y=100) + Edge Snap (+7,+9)` | `(180.00, 101.00)` | `OST_GUIDE` | `(187.0000, 100.0000)` | `(187.0000, 100.0000)` | $\|\Delta y\| = 0.000000$ | **PASS** (Auto) |
| **PRV-07** | `Ortho H-Axis (y=100) + Edge Snap (+7,+9)` | `(300.00, 105.00)` | `ORTHO` | `(307.0000, 100.0000)` | `(307.0000, 100.0000)` | $\|\Delta y\| = 0.000000$ | **PASS** (Auto) |
| **PRV-08** | `Raw Cursor + Edge Snap (+7,+9)` | `(300.00, 250.00)` | `RAW` | `(307.0000, 259.0000)` | `(307.0000, 259.0000)` | $\varepsilon_{\text{px}} = 0.000000$ | **PASS** (Auto) |

---

## 4. Zoom & Display Scaling Validation (Task 4)

| Scenario ID | Zoom / Scaling | Input Offset | Expected Source-Image Capture Radius | Actual Resolved `(x, y)` | Residual $\varepsilon_{\text{px}}$ | Verification Mode | Result |
|---|---|---|---|---|---|---|---|
| **ZDP-01** | `0.25x` zoom (`pan=(20,15)`) | `+4.0` vp px (`+16.0` img px from `(100,100)`) | `32.00` img px (`8.0` vp px) | `(100.0000, 100.0000)` | `0.000000` | Automated | **PASS** |
| **ZDP-02** | `1.00x` zoom (`pan=(20,15)`) | `+4.0` vp px (`+4.0` img px from `(100,100)`) | `8.00` img px (`8.0` vp px) | `(100.0000, 100.0000)` | `0.000000` | Automated | **PASS** |
| **ZDP-03** | `10.0x` zoom (`pan=(20,15)`) | `+4.0` vp px (`+0.4` img px from `(100,100)`) | `0.80` img px (`8.0` vp px) | `(100.0000, 100.0000)` | `0.000000` | Automated | **PASS** |
| **ZDP-04** | `10.0x` zoom fractional preview/commit parity | `QPointF(333.4, 520.6)` (`pan=(25,15)`) | Preview `x = 30.8400` == Commit `x = 30.8400` | `(30.8400, 50.0000)` | `0.000000` | Automated | **PASS** |
| **ZDP-05** | `100%` & `125%` physical monitor DPI scaling | Interactive hover & click across `0.25x–10x` | Unclipped badges, `<= 1` physical px hotspot alignment | Pending physical display | N/A | **Manual UI** | **OUTSTANDING** |

---

## 5. Lifecycle & Audit Integrity Validation (Tasks 1 & 5)

| Scenario ID | Lifecycle Operation | Expected Behavior | Actual Result | Status |
|---|---|---|---|---|
| **LCV-01** | Single-point & two-point commits | Exactly `1` `DraftingCommitAuditRecord` per committed geometry with `committed_geometry_id` and post-Edge-Snap coordinates | `1` record per commit; `committed_geometry_id` populated | **PASS** (Auto) |
| **LCV-02** | Cancelled draft (`Escape` / Right-Click) | `0` audit records; OST references cleared; `CrossCursor` preserved for active creation tool | `0` records; `CrossCursor` active | **PASS** (Auto) |
| **LCV-03** | Rejected zero-dimension Rectangle | `0` geometries created; `0` audit records created | `0` geometries; `0` audit records | **PASS** (Auto) |
| **LCV-04** | Stationary OST dwell (`250 ms` timer) | Single `mouseMoveEvent` starts timer; timeout acquires reference without second move | Reference acquired on timeout | **PASS** (Auto) |
| **LCV-05** | OST disable / tool switch / candidate delete during pending dwell | `_ost_dwell_timer` stops or revalidates; `0` stale references acquired | `0` stale references | **PASS** (Auto) |
| **LCV-06** | Undo / Redo & Image Switching | Exact geometry restoration; `0` cross-image OST references retained | `0` cross-image references | **PASS** (Auto) |
