# MicroMeasure Phase 6.4 — Precision Interaction Validation Plan

## 1. Purpose & Scope
This validation plan establishes the engineering readiness package for evaluating the **Drafting Assistance System** implemented across Phases 6.1–6.3:
- **Phase 6.1 / 6.1.1**: Object Snap Engine (**OSNAP**) & UI Controls (`Endpoint`, `Midpoint`, `Center`, `Quadrant`, `Intersection`, `Perpendicular`, `Tangent`, `Nearest`)
- **Phase 6.2**: Ortho Tracking (**Ortho**) (`HORIZONTAL`, `VERTICAL`, `F9` toggle)
- **Phase 6.3**: Object Snap Tracking (**OST**) (temporary reference acquisition, horizontal/vertical alignment guides, two-reference virtual intersections, `F11` toggle)

The validation program is divided into four distinct tiers:
1. **Automated Regression & Unit Validation (Completed — 244 Passing Tests)**: Deterministic headless and Qt widget verification of math, priority resolution, state machines, and persistence.
2. **Additional Automated Validation Recommended (Pre-Physical Gate)**: Targeted automated tests for 5 interaction edge cases identified during Phase 6.4 code inspection (see [phase_6_4_gap_analysis.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4_gap_analysis.md)).
3. **Manual UI & Display Scaling Validation (Outstanding)**: Interactive operator verification on physical monitors at `100%` and `125%` Windows DPI scaling across `0.25x`, `1.0x`, and `10.0x` viewport zoom.
4. **Physical Microscope & Reference Artifact Validation (Outstanding)**: End-to-end optical calibration and repeatable geometry placement using a certified stage micrometer and representative industrial specimens (see [phase_6_4_physical_protocol.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4_physical_protocol.md)).

---

## 2. System Under Test (SUT) Architecture Summary

| Component | Source File | Responsibility |
|---|---|---|
| `ObjectSnapEngine` | [snap_engine.py](file:///d:/Microscope%20Measurment%20Project/core/drafting_assistance/snap_engine.py) | Generates Qt-free source-image `SnapCandidate` objects across 8 modes |
| `SnapResolver` | [snap_resolver.py](file:///d:/Microscope%20Measurment%20Project/core/drafting_assistance/snap_resolver.py) | Filters candidates in logical viewport pixels (`CoordinateTransform.image_distance_to_viewport`) and resolves by priority rank + distance |
| `OrthoEngine` | [ortho_engine.py](file:///d:/Microscope%20Measurment%20Project/core/drafting_assistance/ortho_engine.py) | Constrains `cursor_img` horizontally (`abs(dx) >= abs(dy)`) or vertically relative to `reference_point` in source-image space |
| `TrackingManager` / `TrackingEngine` | [tracking_engine.py](file:///d:/Microscope%20Measurment%20Project/core/drafting_assistance/tracking_engine.py) | Acquires up to 2 FIFO references from 5 discrete OSNAP modes (`250 ms` dwell) and resolves two-reference intersections and single-axis guides |
| `ConstraintPipeline` | [constraint_pipeline.py](file:///d:/Microscope%20Measurment%20Project/core/drafting_assistance/constraint_pipeline.py) | Enforces deterministic precedence: **Explicit OSNAP > OST Intersection > OST Single-Axis Guide > Ortho > Raw Cursor** |
| `MicroscopeViewport` | [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py) | Converts Qt logical cursor events via `CoordinateTransform`, drives live previews and commits, and delegates rendering |
| Feedback Renderers | [snap_feedback_renderer.py](file:///d:/Microscope%20Measurment%20Project/ui/snap_feedback_renderer.py), [ortho_feedback_renderer.py](file:///d:/Microscope%20Measurment%20Project/ui/ortho_feedback_renderer.py), [tracking_feedback_renderer.py](file:///d:/Microscope%20Measurment%20Project/ui/tracking_feedback_renderer.py) | Stateless `QPainter` overlays in fixed logical viewport pixels |

---

## 3. Coordinate & Display Scaling Verification Architecture

### 3.1 Coordinate Spaces
1. **Source-Image Space (`Point2D`, floating-point pixels, `+X` right, `+Y` down)**:
   - Authoritative coordinate space for all `GeometryObject` models, `SnapCandidate` positions, `TrackingReference` anchors, `OrthoEngine` projections, and `GeometryCalculator` measurements.
2. **Logical Viewport Space (`QPointF`, Qt device-independent pixels)**:
   - Mapped via [coordinate_transform.py](file:///d:/Microscope%20Measurment%20Project/core/measurement/coordinate_transform.py):
     - `viewport_x = image_x * zoom + pan_x`
     - `viewport_y = image_y * zoom + pan_y`
     - `viewport_distance = image_distance * zoom`
   - All interaction tolerances (`SnapSettings.tolerance_px = 8.0`, `TrackingSettings.acquisition_tolerance_px = 8.0`, `TrackingSettings.tracking_tolerance_px = 8.0`, vertex/annotation hit-testing `8.0`) are evaluated in **logical viewport pixels**.
3. **Physical Display Space (device pixels)**:
   - Qt6 automatically scales logical viewport coordinates and `QPainter` pens/fonts by `QWidget.devicePixelRatioF()` (`1.0` at 100% scaling, `1.25` at 125% scaling).

### 3.2 Effective Source-Image Capture Radius by Zoom Level
With default `tolerance_px = 8.0` logical viewport pixels:

| Viewport Zoom | 100% Display Scaling (`dpr = 1.0`) | 125% Display Scaling (`dpr = 1.25`) | Effective Source-Image Capture Radius (`8.0 / zoom`) |
|---|---|---|---|
| `0.25x` | `8.0` logical px (`8.0` physical px) | `8.0` logical px (`10.0` physical px) | `32.00` source-image px |
| `1.00x` | `8.0` logical px (`8.0` physical px) | `8.0` logical px (`10.0` physical px) | `8.00` source-image px |
| `4.00x` | `8.0` logical px (`8.0` physical px) | `8.0` logical px (`10.0` physical px) | `2.00` source-image px |
| `10.00x` | `8.0` logical px (`8.0` physical px) | `8.0` logical px (`10.0` physical px) | `0.80` source-image px |

---

## 4. Minimal Validation Data Capture & Instrumentation Proposal

### 4.1 Current State
- `MicroscopeViewport` holds the latest transient resolution state in `active_snap_result`, `active_tracking_result`, `active_ortho_result`, and `tracking_manager.references`.
- However, once a geometry object is committed in [viewport.py](file:///d:/Microscope%20Measurment%20Project/ui/viewport.py#L1342-L1372), `_active_snap_result`, `_active_ortho_result`, `_active_tracking_result`, and `_tracking_manager` are immediately cleared, and `GeometryController.create_*` only records raster Edge Snap provenance in `GeometryObject.snap_provenance`.
- Consequently, there is no structured post-commit record of the exact `DraftingPointResolution` (raw cursor vs. resolved cursor, active constraint winner, OSNAP mode, OST reference IDs, viewport zoom, and placement error against a digital target) for validation trials.

### 4.2 Recommended Minimal Validation Instrumentation (Zero Production Overhead)
Do **not** log inside `mouseMoveEvent` or `paintEvent`. Instead, capture a single lightweight, opt-in `DraftingCommitAuditRecord` **only on geometry commit** (`mousePressEvent` / `mouseReleaseEvent` commit paths):

```python
@dataclass(frozen=True)
class DraftingCommitAuditRecord:
    timestamp_utc: str
    active_tool: str
    viewport_zoom: float
    osnap_enabled: bool
    ortho_enabled: bool
    ost_enabled: bool
    raw_cursor_img: Point2D
    resolved_cursor_img: Point2D
    winning_mechanism: str  # "osnap" | "ost_intersection" | "ost_guide" | "ortho" | "raw"
    snap_mode: str | None
    target_geometry_id: str | None
    tracking_reference_ids: tuple[str, ...]
    ortho_axis: str | None
```

- Store the most recent commit record on `MicroscopeViewport.last_commit_audit` (or emit an optional signal / append to an in-memory ring buffer when a validation session flag is enabled) so validation scripts and operator trial logs can compare `resolved_cursor_img` against known digital target coordinates `(x_ref, y_ref)` to compute exact placement error:
  $$\varepsilon_{\text{px}} = \sqrt{(x_{\text{resolved}} - x_{\text{ref}})^2 + (y_{\text{resolved}} - y_{\text{ref}})^2}$$

---

## 5. Proposed Engineering Acceptance Targets
*(All numerical limits below are **proposed engineering targets** pending formal sign-off.)*

| Metric | Proposed Target | Validation Method |
|---|---|---|
| **Snap Acquisition Reliability** | $\ge 99.0\%$ when cursor is within $\le 7.0$ logical viewport px of an unobstructed target | Automated + Manual UI trials (`N = 50` per mode) |
| **Accidental Snap Rate** | $0.0\%$ when cursor is $> 8.5$ logical viewport px from all eligible geometry | Automated + Manual dense-scene trials |
| **Digital Placement Accuracy (OSNAP / OST Intersection)** | $\varepsilon_{\text{px}} \le 10^{-6}\text{ px}$ in source-image space against synthetic reference targets | Automated + Validation audit capture |
| **Manual Assisted Placement Repeatability ($1\sigma$)** | $\sigma \le 0.25\text{ source-image px}$ across 10 repeated operator placements on the same feature | Physical / Manual operator repeatability protocol |
| **Operator Completion Time** | $\ge 25\%$ faster mean time-to-commit for aligned two-point / virtual-corner placement vs. unassisted manual zoom-and-place | Timed operator A/B trial (`N = 10` trials) |
| **Application Stability** | `0` unhandled exceptions, `0` UI freezes ($> 100\text{ ms}$ frame time), `0` stale cross-image references | Full regression + 30-minute physical session |
| **Geometry Integrity** | `0` silent mutations of existing geometry coordinates or historical QC snapshots during drafting | Automated + Persistence verification |
