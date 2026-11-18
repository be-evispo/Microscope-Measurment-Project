# MicroMeasure Phase 6.4 — Physical Microscope Validation Protocol

## 1. Objective & Fundamental Distinction
This protocol governs physical validation of MicroMeasure's **Drafting Assistance System** (`OSNAP`, `Ortho`, `OST`) on an actual digital microscope workstation.

### Interaction Accuracy vs. Physical Measurement Accuracy
To prevent confounding optical/calibration errors with software interaction behavior, this protocol strictly separates two metrics:
1. **Interaction Accuracy & Repeatability ($\varepsilon_{\text{px}}, \sigma_{\text{px}}$ — Source-Image Pixels)**:
   - Measures how accurately and repeatably the operator + drafting assistance places geometry vertices relative to target geometric features in **source-image pixel coordinates** (`Point2D`), independent of optical magnification or physical calibration.
2. **Physical Dimensional Accuracy ($\varepsilon_{\text{phys}}, \sigma_{\text{phys}}$ — $\mu\text{m}$ / $\text{mm}$)**:
   - Measures how accurately the resulting calibrated `GeometryDimension` physical value matches a certified physical reference artifact (stage micrometer / gauge block), which depends on **both** interaction placement and optical calibration (`scale_x_um_per_pixel`, `scale_y_um_per_pixel`, lens distortion, focus, and working distance).

---

## 2. Workstation & Optical Configuration Log (Required Metadata)
Before executing any physical trial, record the following mandatory metadata in the test log:

| Parameter | Value / Specification |
|---|---|
| **Date / Operator** | `YYYY-MM-DD` / Operator ID |
| **Camera Model & Sensor** | e.g., USB3 / HDMI C-mount sensor, native pixel size ($\mu\text{m}$) |
| **Camera Backend & Resolution** | e.g., `DSHOW` / `MSMF`, `1920 × 1080` (must match active calibration profile) |
| **Objective / Zoom Detent** | e.g., `2.0x` telecentric or zoom detent setting |
| **Working Distance ($WD$)** | Measured lens-to-specimen distance ($\text{mm}$) |
| **Illumination Mode** | Coaxial / Ring LED / Backlight intensity (%) |
| **Display Resolution & Windows DPI** | e.g., `1920 × 1080` at `100%` and `125%` scaling |
| **Stage Micrometer Artifact** | Certified pitch (e.g., $1.000\text{ mm}$ with $10\ \mu\text{m}$ subdivisions), serial number & calibration certificate ID |

---

## 3. Step-by-Step Physical Validation Procedure

### Stage 1 — Optical Calibration & Baseline Verification
1. Place the certified stage micrometer on the microscope stage at the target working distance ($WD$) and bring the graduations into sharp focus.
2. Capture a still reference frame (`F8`) and save the image for repeatability archiving.
3. Perform **Manual Reference Calibration** (or Hybrid Multi-Reference Calibration) across a certified span covering $\ge 60\%$ of the field of view.
4. Record the active `CalibrationProfile` ID, `scale_x_um_per_pixel`, `scale_y_um_per_pixel`, and verify that the status bar displays `Calibration: <Profile> (Valid)`.
5. Verify baseline physical accuracy by measuring 3 independent graduation intervals on the micrometer before testing drafting assistance.

### Stage 2 — Representative Specimen Selection
Select three representative specimen classes:
- **Specimen A (High-Contrast Geometric Datum)**: Stage micrometer or precision etched reticle with orthogonal crosshairs and concentric rings.
- **Specimen B (Machined / PCB Feature)**: PCB pad array or machined slot with parallel edges, circular vias/holes, and virtual corner intersections.
- **Specimen C (Low-Contrast / Noisy Surface)**: Brushed metal or textured polymer part where visual label/guide readability over background texture is challenged.

### Stage 3 — Assisted vs. Unassisted Repeatability Trial ($N = 10$ Repetitions)
For each specimen, execute **10 repeated placements** under two conditions:
- **Condition U (Unassisted Manual Placement)**: `OSNAP: OFF`, `ORTHO: OFF`, `OST: OFF`, `Edge Snap: OFF`. Operator zooms and places geometry manually.
- **Condition A (Assisted Placement)**: `OSNAP: ON`, `ORTHO: ON` (`F9`), `OST: ON` (`F11`).

#### Trial Tasks:
1. **Task T1 — Datum-to-Datum Line Placement (`OSNAP: Endpoint / Center`)**:
   - Place a reference `Circle` on Bore 1 and Bore 2, then construct a center-to-center `Line` 10 times.
   - Record committed `(start.x, start.y)`, `(end.x, end.y)`, pixel length, physical length ($\mu\text{m}$), and completion time ($t$).
2. **Task T2 — Orthogonal Datum Projection (`Ortho + OSNAP`)**:
   - Snap `p0` to a reference feature corner and project a horizontal/vertical datum `Line` across the specimen 10 times.
   - Verify exact orthogonal alignment ($\Delta y = 0.0\text{ px}$ or $\Delta x = 0.0\text{ px}$) and compare against `POINT_TO_LINE_DISTANCE`.
3. **Task T3 — Virtual Corner / Offset Alignment (`OST Two-Reference Intersection`)**:
   - Acquire two orthogonal feature endpoints (`250 ms` hover dwell) and place a `Point` or `Circle` center at their virtual intersection `(ref_a.x, ref_b.y)` 10 times without drawing construction lines.

---

## 4. Data Reduction & Reporting Formulas

For each 10-trial series $\{p_1, p_2, \dots, p_{10}\}$:
1. **Interaction Repeatability ($1\sigma$ in source-image pixels)**:
   $$\bar{x} = \frac{1}{N}\sum_{i=1}^N x_i, \quad \bar{y} = \frac{1}{N}\sum_{i=1}^N y_i, \quad \sigma_{\text{px}} = \sqrt{\frac{1}{N-1}\sum_{i=1}^N \left[(x_i - \bar{x})^2 + (y_i - \bar{y})^2\right]}$$
2. **Physical Dimensional Repeatability ($1\sigma$ in $\mu\text{m}$)** and **Bias ($\Delta_{\text{phys}}$)** against certified artifact value $D_{\text{cert}}$:
   $$\bar{D} = \frac{1}{N}\sum_{i=1}^N D_i, \quad \Delta_{\text{phys}} = \bar{D} - D_{\text{cert}}, \quad \sigma_{\text{phys}} = \sqrt{\frac{1}{N-1}\sum_{i=1}^N (D_i - \bar{D})^2}$$
3. **Operator Efficiency Gain (%)**:
   $$\text{Time Reduction} = \frac{\bar{t}_{\text{unassisted}} - \bar{t}_{\text{assisted}}}{\bar{t}_{\text{unassisted}}} \times 100\%$$
