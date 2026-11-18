# MicroMeasure Phase 6.4C — Interactive Workstation Validation Protocol

## 1. Objective & Scope
This protocol defines the step-by-step interactive workstation validation procedure for MicroMeasure's Drafting Assistance System:
- **Object Snap (`OSNAP`)** (`Left Toolbar -> OSNAP: ON/OFF`, `Modes ▾` popup)
- **Ortho Tracking (`Ortho`)** (`Left Toolbar -> ORTHO: ON/OFF`, shortcut `F9`)
- **Object Snap Tracking (`OST`)** (`Left Toolbar -> OST: ON/OFF`, shortcut `F11`)
- **Sub-Pixel Raster Edge Snapping** (`Right Toolbar -> Enable Sub-Pixel Edge Snapping`)

This stage evaluates **visual feedback clarity, operator ergonomics, Windows DPI display scaling (`100%` and `125%`), and in-memory commit audit verification**. It does not establish physical optical measurement accuracy (which is covered in Phase 6.4D).

---

## 2. Task 1 — Pre-Test Build & Environment Checklist
Before starting interactive scenarios, verify the following build readiness conditions:

1. **Launch Application**:
   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```
2. **Independent Feature Accessibility**:
   - **Left Toolbar (`Geometry Overlay` panel)**:
     - `OSNAP: ON` / `OSNAP: OFF` button toggles global Object Snap.
     - `Modes ▾` button opens the 8-mode checklist (`Endpoint`, `Midpoint`, `Center`, `Quadrant`, `Intersection`, `Perpendicular`, `Tangent`, `Nearest`), `Tolerance (px)` spinbox (`8.0 px` default), and `Reset Defaults`.
     - `ORTHO: OFF` / `ORTHO: ON` button (and `F9` shortcut) toggles Ortho independently of OSNAP.
     - `OST: OFF` / `OST: ON` button (and `F11` shortcut) toggles Object Snap Tracking independently of OSNAP and Ortho.
   - **Right Toolbar (`Sub-Pixel Edge Snapping` group)**:
     - `Enable Sub-Pixel Edge Snapping` checkbox toggles raster gradient snapping independently of OSNAP, Ortho, and OST.
3. **Status Bar Synchronization**:
   - Confirm permanent status segments at the bottom-right display `OSNAP: ON (8.0 px)` / `OSNAP: OFF`, `ORTHO: ON` / `ORTHO: OFF`, and `OST: ON` / `OST: OFF` in real time.
4. **Reference Test Image**:
   - Load either a representative specimen image (`File -> Open...`) or the built-in synthetic reference reticle (`File -> Load Reference Reticle`, `Ctrl+R`, `1280 × 800 px`).

---

## 3. Task 2 — Windows Display Scaling (`100%` & `125%` DPI) Procedure

Execute this visual inspection at both **Windows 100% scaling (`DPR = 1.0`)** and **Windows 125% scaling (`DPR = 1.25`)**:

| Check ID | Component | Inspection Procedure | Acceptance Criterion |
|---|---|---|---|
| **DPI-A** | **OSNAP Markers** | Hover over line endpoints, midpoints, circle centers, quadrants, and intersections at `0.25x`, `1.0x`, and `10.0x` zoom | Amber markers (`11 × 11` logical px) remain crisp, constant in screen size across zoom levels, and centered on the feature vertex |
| **DPI-B** | **OST Markers & Guides** | Enable `OST: ON` (`F11`), dwell `250 ms` on two endpoints, and move cursor to their virtual intersection | Cyan `+` acquisition markers (`9 × 9` logical px), `1.0 px` dashed cyan guides, and `OST: H/V/INT` badges render cleanly without obscuring specimen edges |
| **DPI-C** | **Ortho Guides & Badges** | Enable `ORTHO: ON` (`F9`), start a `Line`, and move cursor horizontally and vertically | Dashed emerald guide (`1.2 px`) and `ORTHO: H` / `ORTHO: V` badge render sharply without flicker |
| **DPI-D** | **Badge Boundary Flipping** | Trigger OSNAP, Ortho, and OST near the top-right and bottom-right edges of the viewport | Badges automatically flip inward (`bx`, `by` clamped inside `painter.viewport()`) with zero text clipping |
| **DPI-E** | **Toolbar, Status Bar & Docks** | Toggle `Tools -> Geometry Inspector` and `Tools -> QC Tolerance & Inspection Workspace`; open `Modes ▾` popup | No overlapping buttons, truncated labels, or clipped spinboxes in Left/Right toolbars, Status Bar, or Inspector dock |
| **DPI-F** | **Cursor Hotspot Alignment** | Position the `CrossCursor` hairlines directly over a high-contrast corner at `10.0x` zoom | Crosshair center aligns with the resolved snap marker within $\le 1$ physical pixel |

---

## 4. Task 3 — Six Interactive Workstation Scenarios (`UI-01` to `UI-06`)

### `UI-01`: Endpoint Snapping
- **Settings**: `OSNAP: ON (8.0 px)`, `ORTHO: OFF`, `OST: OFF`, `Edge Snap: OFF`.
- **Zoom**: Test at `1.0x` and `4.0x`.
- **Operator Action**:
  1. Select `Line` tool and create a reference line across two specimen landmarks.
  2. Select `Point` (or `Line`) tool and approach both endpoints of the reference line from multiple angles within `~8` logical px, then click to commit.
- **Expected Behavior**: Amber **Square** marker and `Endpoint` badge appear upon entering the `8.0 px` capture zone; committed vertex lands on the exact reference endpoint.

### `UI-02`: Circle Center Snapping
- **Settings**: `OSNAP: ON (8.0 px)`, `ORTHO: OFF`, `OST: OFF`, `Edge Snap: OFF`.
- **Zoom**: `1.0x` and `2.0x`.
- **Operator Action**:
  1. Select `Circle` tool and create two separated reference circles over circular specimen features.
  2. Select `Line` tool, hover near Circle 1's center until the Amber **Circle** marker + `Center` badge appear, click `p0`, then hover near Circle 2's center and click `p1`.
- **Expected Behavior**: Both line endpoints snap exactly to the circle centers.

### `UI-03`: Ortho Tracking
- **Settings**: `OSNAP: ON`, `ORTHO: ON` (`F9`), `OST: OFF`, `Edge Snap: OFF`.
- **Zoom**: `1.0x`.
- **Operator Action**:
  1. Select `Line` tool and click `p0` on an existing endpoint.
  2. Move the cursor predominantly horizontally (`|dx| >= |dy|`), observe the emerald dashed guide and `ORTHO: H` badge, then move predominantly vertically (`|dy| > |dx|`), observe `ORTHO: V`, and click `p1` in free space.
- **Expected Behavior**: Preview and committed line remain strictly horizontal or vertical ($\Delta y = 0$ or $\Delta x = 0$).

### `UI-04`: OST Virtual Intersection
- **Settings**: `OSNAP: ON`, `ORTHO: OFF`, `OST: ON` (`F11`), `Edge Snap: OFF`.
- **Zoom**: `1.0x`.
- **Operator Action**:
  1. Select `Point` (or `Circle`) tool.
  2. Hover over Reference Endpoint A for $\ge 250\text{ ms}$ without clicking until the cyan `+` marker appears.
  3. Hover over Reference Endpoint B (not aligned with A) for $\ge 250\text{ ms}$ until the second cyan `+` marker appears.
  4. Move the cursor to the virtual corner `(A.x, B.y)` where the horizontal and vertical cyan dashed guides intersect, verify the `OST: INT` badge and target ring, and click to commit.
- **Expected Behavior**: Committed point is placed at `(A.x, B.y)` without drawing temporary construction lines; both cyan `+` references clear upon commit.

### `UI-05`: Combined Constraint Priority (`OSNAP > OST > Ortho`)
- **Settings**: `OSNAP: ON`, `ORTHO: ON` (`F9`), `OST: ON` (`F11`), `Edge Snap: OFF`.
- **Zoom**: `1.0x`.
- **Operator Action**:
  1. Select `Line` tool, click `p0` on a reference point.
  2. Acquire an OST reference on a second feature.
  3. Move cursor along the Ortho axis, then onto the OST guide (`OST: H/V` supersedes `ORTHO`), and finally onto an explicit off-axis OSNAP endpoint (`Endpoint` supersedes both `OST` and `Ortho`). Commit on the OSNAP endpoint.
- **Expected Behavior**: Visual feedback transitions cleanly (`Emerald Ortho` $\to$ `Cyan OST` $\to$ `Amber OSNAP`); explicit OSNAP target is committed without orthogonal projection distortion.

### `UI-06`: Raster Edge Snap Coexistence
- **Settings**: `OSNAP: ON`, `ORTHO: ON`, `OST: ON`, **`Sub-Pixel Edge Snapping: ON`** (Right Toolbar).
- **Zoom**: `2.0x`.
- **Operator Action**:
  1. Select `Line` tool, snap `p0` to an OSNAP endpoint near a high-contrast image edge.
  2. Move `p1` horizontally (`ORTHO: H`) across a vertical specimen edge and click to commit.
- **Expected Behavior**: `p0` remains locked to the exact OSNAP coordinate; `p1` preserves exact horizontal alignment ($y_{p_1} = y_{p_0}$) while allowing sub-pixel edge refinement along $x$.

---

## 5. Task 4 — Operator Usability Evaluation Criteria
During `UI-01` through `UI-06`, the operator grades each usability dimension (`Pass` / `Marginal` / `Fail` + notes):
1. **Marker Recognizability**: Are Square (`Endpoint`), Triangle (`Midpoint`), Circle (`Center`), Diamond (`Quadrant`), and X (`Intersection`) distinguishable at a glance?
2. **Specimen Visibility**: Do dashed Ortho/OST guides or dark label badges obscure fine specimen features at high zoom?
3. **OST Dwell Ergonomics (`250 ms`)**: Does the `250 ms` stationary dwell feel responsive without triggering accidental reference acquisitions during normal cursor transit?
4. **Constraint Transparency**: Does the active badge (`Endpoint`, `OST: INT`, `ORTHO: H`) make it unambiguous *why* the cursor locked to a coordinate?
5. **Accidental Snap Disruption**: When placing geometry near crowded features, does the `8.0 px` tolerance feel comfortable, or does it require frequent toggling?
6. **Toggle Convenience**: Are `F9` (`Ortho`), `F11` (`OST`), and the Left Toolbar `OSNAP` / `Modes ▾` controls easy to reach mid-workflow?

---

## 6. Task 5 — Post-Commit Audit Verification Procedure
After executing `UI-01` through `UI-06`, inspect `win.viewport.commit_audit_log` (via the interactive console or validation harness helper) and verify for each committed geometry:
1. `committed_geometry_id` matches the ID displayed in the **Geometry Inspector** (`Annotation / Object Properties`).
2. `raw_cursor_img` vs. `resolved_img` reflects the exact snap/constraint delta.
3. `winning_constraint` matches the observed badge (`osnap`, `ost_intersection`, `ost_guide`, `ortho`, or `raw`).
4. `viewport_zoom`, `osnap_enabled`, `ost_enabled`, `ortho_enabled`, and `edge_snap_enabled` match the active workstation state at the moment of click.
