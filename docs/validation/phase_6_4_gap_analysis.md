# MicroMeasure Phase 6.4 — Validation Gap Analysis & Code Inspection Findings

## 1. Existing Automated Validation Coverage (`244 Passed`)
Current automated test coverage across the Drafting Assistance and Geometry Overlay subsystems:
- **OSNAP Models, Settings, Engine & Resolver** ([test_snap_models.py](file:///d:/Microscope%20Measurment%20Project/tests/test_snap_models.py), [test_snap_settings.py](file:///d:/Microscope%20Measurment%20Project/tests/test_snap_settings.py), [test_snap_engine.py](file:///d:/Microscope%20Measurment%20Project/tests/test_snap_engine.py), [test_snap_resolver.py](file:///d:/Microscope%20Measurment%20Project/tests/test_snap_resolver.py) — `8 tests`):
  - All 8 snap modes (`ENDPOINT`, `MIDPOINT`, `CENTER`, `QUADRANT`, `INTERSECTION`, `PERPENDICULAR`, `TANGENT`, `NEAREST`), bounded segment projection (`t in [0,1]`), external-only tangent validation, hidden/locked/excluded filtering, priority ranking, zoom-invariant viewport tolerance, and deterministic tie-breaking.
- **OSNAP Viewport & UI Integration** ([test_object_snap_integration.py](file:///d:/Microscope%20Measurment%20Project/tests/test_object_snap_integration.py), [test_osnap_ui_controls.py](file:///d:/Microscope%20Measurment%20Project/tests/test_osnap_ui_controls.py) — `3 tests`):
  - `Point`, `Line`, `Circle`, `Rectangle` creation, `Escape` cancellation, `Modes ▾` popup, tolerance spinbox, bidirectional state sync, and `settings.json` persistence/fallback.
- **Ortho Tracking** ([test_ortho_tracking.py](file:///d:/Microscope%20Measurment%20Project/tests/test_ortho_tracking.py) — `4 tests`):
  - Horizontal/vertical constraint, `45°` tie-break, OSNAP priority over Ortho (`suspended_by_osnap`), Rectangle non-degeneracy, `F9` shortcut, and persistence.
- **Object Snap Tracking (OST)** ([test_object_snap_tracking.py](file:///d:/Microscope%20Measurment%20Project/tests/test_object_snap_tracking.py) — `4 tests`):
  - 5 eligible acquisition modes, rejection of `Nearest`/`Perpendicular`/`Tangent`, `250 ms` hover dwell, FIFO max-2 eviction, hidden/deleted invalidation, two-reference intersections, `OSNAP > OST > Ortho` priority, `F11` shortcut, and persistence.

---

## 2. Code-Verified Interaction Gaps & Recommended Minimal Fixes
Direct inspection of [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py) and [main_window.py](file:///d:/Microscope%20Measurment%20Project/ui/main_window.py) identified **five minor interaction discrepancies** that should be addressed or accounted for during validation:

### Gap 1 — Integer `toPoint()` Quantization in `mouseMoveEvent` vs. Floating-Point `event.position()` on Commit
- **Evidence**:
  - In [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1044-L1047) (`mousePressEvent`) and [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1237-L1238) (`mouseReleaseEvent`), cursor coordinates are converted from floating-point logical coordinates `pos_f = event.position()`.
  - In [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1122-L1124) (`mouseMoveEvent`) and [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1766-L1768) (`_draw_geometry_overlays`), `current_pos = event.position().toPoint()` rounds to integer logical viewport pixels before calling `self.transform.viewport_to_image(current_pos.x(), current_pos.y())`.
- **Impact**:
  - When an exact OSNAP vertex or OST intersection is active, both preview and commit resolve to the exact floating-point target (zero error).
  - However, for unconstrained raw cursor movement or along the free coordinate of an Ortho/OST single-axis guide at high zoom (`10x`) or `125%` DPI scaling, `toPoint()` introduces up to `0.5` logical viewport px (`0.05` image px at `10x` zoom, `2.0` image px at `0.25x` zoom) difference between `mouseMoveEvent` preview and `mousePressEvent` commit.
- **Smallest Corrective Action**:
  - In `mouseMoveEvent`, compute `pos_f = event.position()` and pass `self.transform.viewport_to_image(pos_f.x(), pos_f.y())` to `_resolve_osnap_point` / `update_hover`.

### Gap 2 — Raster Edge Snap Can Override OST or Ortho When Explicit OSNAP Did Not Snap
- **Evidence**:
  - In [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L766), `_resolve_osnap_point()` returns `(res.resolved_position, res.snapped)`, where `res.snapped` is `True` **only** when explicit OSNAP snapped (`res.tracked` and `res.ortho_applied` are ignored).
  - In [main_window.py](file:///d:/Microscope%20Measurment%20Project/ui/main_window.py#L270-L299), `_on_viewport_geometry_*` disables raster Edge Snap only when `self.viewport.last_commit_used_osnap` is `True`.
- **Impact**:
  - If the operator enables **both** Raster Sub-Pixel Edge Snapping (Right Toolbar) and **Ortho** or **OST**, and places a point constrained by Ortho or OST (without an explicit OSNAP hit), `last_commit_used_osnap` is `False`. `GeometryController` then runs `snap_point_optional()`, which can pull the Ortho-constrained or OST-aligned coordinate off its horizontal/vertical axis onto a nearby image gradient.
  - Furthermore, for two-point tools (`Line`, `Circle`, `Rectangle`), a single boolean `last_commit_used_osnap` disables Edge Snap for **both** endpoints if either endpoint snapped.
- **Smallest Corrective Action**:
  - Treat any active drafting constraint (`res.snapped or res.tracked or res.ortho_applied`) as authoritative for that point, and track `(p0_assisted, p1_assisted)` per endpoint.

### Gap 3 — Drag-Release Two-Point Commit Overwrites `p0` OSNAP Flag
- **Evidence**:
  - In two-click creation ([viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1368)), `self._last_commit_used_osnap = bool(self._last_commit_used_osnap or snapped)`.
  - In click-drag-release creation ([viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1240)), `self._last_commit_used_osnap = snapped_p1` overwrites the `p0` flag.
- **Impact**:
  - If an operator click-drags a `Line` or `Rectangle` starting on an OSNAP vertex (`p0` snapped) and releases in free space (`p1` unsnapped) while Raster Edge Snap is ON, `last_commit_used_osnap` becomes `False` and Edge Snap may shift `p0` off its snapped vertex.
- **Smallest Corrective Action**:
  - Change line 1240 of `ui/viewport.py` to `self._last_commit_used_osnap = bool(self._last_commit_used_osnap or snapped_p1)`.

### Gap 4 — OST Hover Dwell (`250 ms`) Is Event-Driven Rather Than Timer-Driven
- **Evidence**:
  - [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1178) invokes `self._tracking_manager.update_hover(...)` inside `mouseMoveEvent`.
- **Impact**:
  - If an operator moves the cursor onto a target vertex in a single motion and holds the mouse completely motionless (zero subsequent `mouseMoveEvent`s), `update_hover` will not fire its second check until the next micro-movement of the mouse within the `8.0` px acquisition zone.
- **Smallest Corrective Action**:
  - Start a single-shot `250 ms` `QTimer` in `MicroscopeViewport` whenever `_tracking_manager._hover_pending` is set so stationary dwell acquires and repaints immediately at `250 ms`.

### Gap 5 — Right-Click Cancel & Cursor Restoration on Active Creation Tool
- **Evidence**:
  - [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L981) (`Key_Escape`) and [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1062-L1069) (Right-Click) set `self.setCursor(Qt.CursorShape.ArrowCursor)` after `cancel_geometry_interaction()`, even when `_geometry_tool` is still an active creation tool (`POINT`, `LINE`, `CIRCLE`, `RECTANGLE`), and Right-Click omits `or self._tracking_manager.references`.
- **Smallest Corrective Action**:
  - Add `or self._tracking_manager.references` to the right-click cancel check and restore `CrossCursor` when `self._is_geometry_creation_tool()` is `True`.

---

## 3. Summary of Validation Status by Category

| Category | Status | Details |
|---|---|---|
| **Core Mathematical & Priority Unit Tests** | **COMPLETED** | `244 passed` across 30 test modules (`19` dedicated Drafting Assistance tests) |
| **Additional Automated Tests (Gaps 1–5)** | **RECOMMENDED** | 5 targeted tests recommended once Fixes 1–5 are approved |
| **Manual UI & Display DPI (`100%` / `125%`)** | **OUTSTANDING** | Requires interactive operator execution on physical display |
| **Physical Microscope & Stage Micrometer Trials** | **OUTSTANDING** | Requires physical camera, optics, and certified stage micrometer per [phase_6_4_physical_protocol.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4_physical_protocol.md) |

---

## 4. Readiness Conclusion
- **Controlled Physical Validation Readiness**: **READY WITH DOCUMENTED PRECONDITIONS**.
  - For workflows with **Raster Sub-Pixel Edge Snapping OFF** (standard CAD-assisted geometry drafting), the current implementation is mathematically sound, zoom/DPI-consistent in source-image space, and ready for controlled physical microscope validation immediately.
  - Before running combined **Raster Edge Snap ON + Ortho/OST** physical trials, applying the minimal fixes for **Gaps 1–5** (approximately 20 lines of code in `ui/viewport.py` and `ui/main_window.py`) is recommended.
