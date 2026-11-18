# MicroMeasure Phase 6.4C — Interactive Workstation Observation Log

## 1. Workstation Environment & Build Preflight (Observed)

| Parameter | Observed Value | Status |
|---|---|---|
| **Operating System** | Windows (Python `3.14.3`, PySide6 Qt6) | Verified |
| **Detected Primary Screen Logical Size** | `1536 × 864` logical px (`1920 × 1080` native panel) | Verified |
| **Detected Device Pixel Ratio (`DPR`)** | `1.25` (**125% Windows Display Scaling active on host**) | Verified |
| **Detected Logical DPI** | `96.0` | Verified |
| **Validation Build Preflight (Task 1)** | `btn_osnap_toggle`, `btn_osnap_modes`, `btn_ortho_toggle` (`F9`), `btn_ost_toggle` (`F11`), `chk_meas_snap_enabled`, `lbl_osnap`, `lbl_ortho`, `lbl_ost`, and `viewport.commit_audit_log` all present and synchronized | **Tested and passed** |
| **Automated Regression Baseline** | `251 passed` (`0` failed, `0` skipped); Startup Smoke Test: `SMOKE_OK` | **Tested and passed** |

---

## 2. Display Scaling Validation Log (Task 2)

Status categories:
- `Tested and passed`
- `Tested and failed`
- `Not tested`
- `Blocked by workstation conditions`

| Check ID | Scaling / DPI Condition | Target Inspection Item | Programmatic / Widget Verification | Human Visual Observation Status | Notes |
|---|---|---|---|---|---|
| **DPI-100-A..F** | **Windows 100% DPI (`DPR = 1.0`)** | Marker size, guide thickness, badge clipping, toolbar/dock layout, cursor hotspot | Logical layout widths verified in `test_sidebar_layout.py` (`3 passed`) | **Blocked by workstation conditions** | Host OS is currently set to `125%` scaling (`DPR = 1.25`); switching Windows OS display scaling to `100%` and visually inspecting requires a human operator |
| **DPI-125-A** | **Windows 125% DPI (`DPR = 1.25`)** | Snap marker size (`11 × 11` logical px) across `0.25x–10x` zoom | Rendered cleanly to `QImage` / `MicroscopeViewport` on `DPR = 1.25` host | **Not tested** (Human visual check pending) | Requires human eye verification on physical monitor |
| **DPI-125-B** | **Windows 125% DPI (`DPR = 1.25`)** | OST `+` marker & dashed guide clarity | Rendered without errors in offscreen/widget tests | **Not tested** (Human visual check pending) | Requires human eye verification over noisy specimen image |
| **DPI-125-C** | **Windows 125% DPI (`DPR = 1.25`)** | Ortho dashed guide (`1.2 px`) & `ORTHO: H/V` badge | Rendered without errors in offscreen/widget tests | **Not tested** (Human visual check pending) | Requires human eye verification |
| **DPI-125-D** | **Windows 125% DPI (`DPR = 1.25`)** | Badge boundary flipping near viewport top/right edges | Boundary clamp logic verified in `SnapFeedbackRenderer`, `OrthoFeedbackRenderer`, `TrackingFeedbackRenderer` | **Not tested** (Human visual check pending) | Requires interactive drag/hover at screen borders |
| **DPI-125-E** | **Windows 125% DPI (`DPR = 1.25`)** | Left/Right toolbars, Status Bar segments, and Geometry Inspector dock alignment | Verified non-overlapping splitter/sidebar geometry (`test_sidebar_layout.py`, `test_geometry_inspector_ui.py`) | **Not tested** (Human visual check pending) | Requires visual check of `Modes ▾` popup on physical monitor |
| **DPI-125-F** | **Windows 125% DPI (`DPR = 1.25`)** | Physical cursor crosshair hotspot vs. snap marker center | Floating-point `QPointF` parity verified (`ZDP-04`, $\delta_{\text{pc}} = 0.0\text{ px}$) | **Not tested** (Human visual check pending) | OS cursor sprite alignment requires physical monitor observation |

---

## 3. Interactive Scenario Observation Log (`UI-01` to `UI-06` — Task 3 & Task 5)

| Scenario ID | Scenario Name | Specimen / Test Image | Zoom / DPI | Enabled Settings | Digital / Programmatic Audit Result | Manual Operator Execution Status | Observed Usability Issues |
|---|---|---|---|---|---|---|---|
| **UI-01** | **Endpoint Snapping** | Synthetic Reticle / Specimen | `1.0x`, `4.0x` @ `125%` DPI | `OSNAP: ON`, `ORTHO: OFF`, `OST: OFF`, `Edge: OFF` | **Tested and passed** (`DCV-01`, $\varepsilon_{\text{px}} = 0.0\text{ px}$, audit verified) | **Not tested** (Pending human operator) | Pending manual session |
| **UI-02** | **Circle Center Snapping** | Synthetic Reticle / Specimen | `1.0x`, `2.0x` @ `125%` DPI | `OSNAP: ON`, `ORTHO: OFF`, `OST: OFF`, `Edge: OFF` | **Tested and passed** (`DCV-03`, $\varepsilon_{\text{px}} = 0.0\text{ px}$, audit verified) | **Not tested** (Pending human operator) | Pending manual session |
| **UI-03** | **Ortho Tracking** | Synthetic Reticle / Specimen | `1.0x` @ `125%` DPI | `OSNAP: ON`, `ORTHO: ON (F9)`, `OST: OFF`, `Edge: OFF` | **Tested and passed** (`DCV-06/07`, $r_H = r_V = 0.0\text{ px}$, audit verified) | **Not tested** (Pending human operator) | Pending manual session |
| **UI-04** | **OST Virtual Intersection** | Synthetic Reticle / Specimen | `1.0x` @ `125%` DPI | `OSNAP: ON`, `ORTHO: OFF`, `OST: ON (F11)`, `Edge: OFF` | **Tested and passed** (`DCV-10`, $\varepsilon_{\text{px}} = 0.0\text{ px}$, timer dwell & audit verified) | **Not tested** (Pending human operator) | Pending manual session |
| **UI-05** | **Combined Constraint Priority** | Synthetic Reticle / Specimen | `1.0x` @ `125%` DPI | `OSNAP: ON`, `ORTHO: ON`, `OST: ON`, `Edge: OFF` | **Tested and passed** (`PRV-01..03`, `OSNAP > OST > Ortho` verified) | **Not tested** (Pending human operator) | Pending manual session |
| **UI-06** | **Raster Edge Snap Coexistence** | Synthetic Reticle / Specimen | `2.0x` @ `125%` DPI | `OSNAP: ON`, `ORTHO: ON`, `OST: ON`, `Edge: ON` | **Tested and passed** (`PRV-04..08`, zero constraint violation, audit verified) | **Not tested** (Pending human operator) | Pending manual session |

---

## 4. Operator Usability Evaluation Log (Task 4)

| Usability Criterion | Status | Observation Notes |
|---|---|---|
| **1. Snap Marker Recognizability** | **Not tested** | Requires human operator visual evaluation during live mouse movement |
| **2. Specimen Detail Obstruction** | **Not tested** | Requires human operator visual evaluation over textured/noisy microscope specimen imagery |
| **3. OST `250 ms` Dwell Feel** | **Not tested** | Timer-driven acquisition verified in software (`test_task4_timer_driven_ost_dwell_and_lifecycle_guards`); subjective feel requires human operator |
| **4. Snap / Constraint Reason Clarity** | **Not tested** | Requires human operator feedback on badge legibility |
| **5. Accidental Snapping in Dense Scenes** | **Not tested** | Requires human operator trial on crowded features |
| **6. Toggle & Shortcut Convenience (`F9`, `F11`, `Modes ▾`)** | **Not tested** | Shortcuts and popup verified functionally; ergonomic assessment requires human operator |
