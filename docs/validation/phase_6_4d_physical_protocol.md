# MicroMeasure Phase 6.4D — Physical Microscope Validation Protocol (Rev 6.4D.2)

## Revision Summary (Phase 6.4D.1 & 6.4D.2 Refinements)
- **What Changed**:
  1. Separated **initial datum geometry establishment** from **drafting-assisted point acquisition** in Scenarios `T1`, `T2`, and `T3`, using shared locked baseline geometry (`locked=True`).
  2. Upgraded the 20-trial schedule in **Rev 6.4D.2** from `UAAU-AUUA-UAAU-AUUA-UAAU` (which placed `U` at both `Seq 1` and `Seq 20` and had asymmetric `U->U` [2] vs. `A->A` [3] consecutive transitions) to the **balanced 5-block schedule `UAAU | AUUA | UAAU | UAAU | AUUA`**, achieving $\bar{k}_U = \bar{k}_A = 10.5$, 5/5 split in each half, `Seq 1 = U1` vs. `Seq 20 = A10`, and equal same-mode transition counts (`3 U->U` and `3 A->A`).
  3. Formalized **`T3` physical-to-image coordinate equivalence** ($\|\Delta P_{\text{rot}}\|_2 \approx \sqrt{L_V^2 + L_H^2}\,|\sin\Delta\theta|$), requiring stage alignment $|\Delta\theta_H|, |\Delta\theta_V - 90^\circ| \le 0.10^\circ$ so that image-axis `OST: INT` $(x_V, y_H)$ and physical datum edge extensions coincide within $\le 0.25\text{ px}$.
  4. Added pre-execution **Invalid Trial & Exclusion Rules (`EX-1..4`)** and **Specimen-Level Reference Traceability** requirements.
- **Why It Changed & Risks Addressed**: Eliminates datum-fitting confounding, boundary/transition sequence bias, rotated-specimen `T3` non-equivalence, and selective trial discarding.
- **Document Status**: **PREPARED — PHYSICAL EXECUTION PENDING** (No physical measurements have been fabricated or marked as passed).

---

## 1. Objective & Separation of Error Domains
This protocol governs physical microscope validation of MicroMeasure's Drafting Assistance System (`OSNAP`, `Ortho`, `OST`) and Geometry Overlay measurement engine.

To maintain strict experimental validity, three distinct error contributions are separated:
1. **Datum Geometry Establishment Error ($\varepsilon_{\text{datum}}$)**: How closely the initial baseline geometry objects (`Circle 1/2`, `Line A/B`, `Line V/H`, `Point F`) match the physical specimen boundaries in the captured image.
2. **Interaction Acquisition & Constraint Error ($\varepsilon_{\text{int}}, s_{\text{px}}$ — Source-Image Pixels)**: How accurately and repeatably the operator + drafting assistance acquires or projects points relative to the established baseline geometry in source-image pixel coordinates (`Point2D`).
3. **Physical Dimensional Error & Uncertainty ($e_i, \bar{e}_{\text{signed}}, s_{\text{phys}}, U_{\text{sys}}$ — $\mu\text{m}$ / $\text{mm}$)**: How accurately the resulting calibrated physical measurement (`GeometryDimension.physical_value`) agrees with the certified physical reference dimension $R$.

---

## 2. Task 1 — Mandatory vs. Optional Optical Configuration Parameters

Complete Section 1 of [phase_6_4d_measurement_record.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4d_measurement_record.md) before capturing any images:

| Parameter | Requirement Level | Metrological Rationale |
|---|---|---|
| **Microscope Manufacturer / Model** | **Mandatory** | Identifies mechanical stage, optical tube, and zoom body |
| **Camera Manufacturer / Model** | **Mandatory** | Identifies sensor architecture and physical pixel pitch |
| **Native Sensor Resolution (`W × H px`)** | **Mandatory** | Establishes native sensor pixel grid |
| **Lens Manufacturer / Model** | **Mandatory** | Identifies objective / telecentric / zoom optics |
| **Lens Magnification / Detent Setting** | **Mandatory** | Directly determines optical scale ($\mu\text{m}/\text{px}$) |
| **Working Distance ($WD$, $\text{mm}$)** | **Mandatory** | Non-telecentric lenses change magnification with working distance |
| **Active Camera Capture Resolution (`W × H px`)** | **Mandatory** | Must match `CalibrationProfile` resolution; binning/scaling alters $\mu\text{m}/\text{px}$ |
| **Image Crop State** | **Mandatory** | Cropping alters `ImageMetadata.width/height` and invalidates full-frame identity checks |
| **Camera Hardware / Driver Digital Zoom** | **Mandatory** | Must be locked (`1.0x` / OFF); driver digital zoom invalidates pixel scale |
| **Illumination Configuration** | **Mandatory** | Ring / Coaxial / Backlight settings alter apparent edge boundaries |
| **Calibration Date & Timestamp** | **Mandatory** | Audit traceability |
| **Calibration Reference Artifact ID & Cert #** | **Mandatory** | Serial number, certified pitch, certificate uncertainty $U_{\text{cert}}$, and coverage factor $k_{\text{cert}}$ |
| **Calibration Result ($\mu\text{m}/\text{pixel}$)** | **Mandatory** | Active `scale_x_um_per_pixel` and `scale_y_um_per_pixel` |
| **Operator Identification** | **Mandatory** | Operator ID for repeatability / reproducibility tracking |
| **Ambient Temperature ($^\circ\text{C}$)** | *Optional* | Useful for high-magnification thermal drift tracking |
| **Camera Exposure / Gain (`ms` / `dB`)** | *Optional* | Useful for reproducing edge contrast in sub-pixel edge snap trials |

---

## 3. Task 2 — Stage-Micrometer Calibration Verification vs. Specimen Traceability

### 3.1 Distinction Between Calibration Verification and Specimen Verification
- **Stage-Micrometer Calibration Verification** establishes and verifies the optical pixel-to-physical scale factor ($\mu\text{m}/\text{px}$), scale repeatability ($s_{\text{cal}}$), and field-of-view optical linearity ($R_S, R_M, R_L$) on a planar glass/chrome reference scale.
- **Specimen-Level Dimensional Verification (`T1–T3`)** evaluates end-to-end geometric measurement on actual 3D/2D specimen features (bores, slots, chamfered corners), which additionally includes specimen edge relief, illumination shadow, datum geometry fitting, and operator/assisted vertex placement.

### 3.2 Stage-Micrometer Calibration Procedure
1. **Mount & Focus**: Place the certified stage micrometer on the stage at the locked working distance ($WD$). Adjust focus and illumination for sharp graduation edges without saturation.
2. **Capture Reference Frame**: Capture a static frame (`F8`) at the locked camera resolution and save as `cal_ref_01.png`.
3. **Perform MicroMeasure Calibration**:
   - Open `Tools -> Manual Reference Calibration...` (or Hybrid Multi-Reference Calibration).
   - Calibrate across a primary certified interval spanning $\ge 60\%$ of the horizontal field of view ($R_{\text{cal}}$).
   - Save the `CalibrationProfile` and record `scale_x_um_per_pixel` and `scale_y_um_per_pixel`.
4. **Multi-Interval Linearity Verification**:
   - Measure **Short ($R_S$, ~15% FOV)**, **Medium ($R_M$, ~50% FOV)**, and **Long ($R_L$, ~80% FOV)** certified intervals.
   - Calculate signed error $e = M - R$, absolute error $E = |M - R|$, and percentage error $E\% = \frac{|M - R|}{R}\times 100$.
5. **Calibration Repeatability ($n = 5$)**:
   - Repeat steps 2–4 five times (including re-seating the stage micrometer) and compute mean scale $\overline{\text{scale}}$ and sample standard deviation $s_{\text{cal}}$.

### 3.3 Mandatory Recalibration Triggers
Recalibration is **mandatory** whenever any of the following change:
- Working distance ($WD$) or stage/head focus height on non-telecentric optics.
- Lens magnification or zoom detent.
- Camera capture resolution (`W × H`).
- Image crop or ROI binning.
- Camera driver / hardware digital zoom (MicroMeasure's *viewport display zoom* via `CoordinateTransform` does **not** alter source-image coordinates or calibration).

---

## 4. Task 3 — Physical Measurement Scenarios (`T1`, `T2`, `T3`)

### 4.1 Counterbalanced Trial Sequence & Invalid Trial / Exclusion Rules
To prevent learning, fatigue, and sequence bias, **do not** run all 10 Unassisted ($U$) trials followed by all 10 Assisted ($A$) trials.
- Each scenario requires **10 valid Unassisted ($U$) repetitions** and **10 valid Assisted ($A$) repetitions** ($20$ valid trials total) executed in the **mathematically balanced 5-block `ABBA` schedule (`UAAU | AUUA | UAAU | UAAU | AUUA`)**:
  $$\text{Run Order: } \underbrace{(U_1, A_1, A_2, U_2)}_{\text{Block 1}},\ \underbrace{(A_3, U_3, U_4, A_4)}_{\text{Block 2}},\ \underbrace{(U_5, A_5, A_6, U_6)}_{\text{Block 3}},\ \underbrace{(U_7, A_7, A_8, U_8)}_{\text{Block 4}},\ \underbrace{(A_9, U_9, U_{10}, A_{10})}_{\text{Block 5}}$$
- **Mathematical Balance Properties of This Schedule**:
  1. **Exact Local & Global Linear Rank Balance**: Within every 4-trial block $b \in \{1..5\}$, mean sequence index is identical for $U$ and $A$ ($2.5, 6.5, 10.5, 14.5, 18.5$). Globally, $\sum_{i \in U} k_i = \sum_{i \in A} k_i = 105$ ($\bar{k}_U = \bar{k}_A = 10.50$).
  2. **First-Half / Second-Half Symmetry**: Trials `1..10` contain exactly `5 U` and `5 A`; Trials `11..20` contain exactly `5 U` and `5 A`.
  3. **Start / End Boundary Balance**: `Seq 1` starts with `U1` while `Seq 20` ends with `A10` (avoiding placing the same mode at both the start and end of the session, which occurred in naive alternating `UAAU-AUUA-UAAU-AUUA-UAAU`).
  4. **Equal Consecutive Same-Mode Transition Counts**: Across the 19 trial-to-trial transitions, `U -> U` occurs **3 times** (`6->7`, `12->13`, `18->19`) and `A -> A` occurs **3 times** (`2->3`, `10->11`, `14->15`), with maximum run length $\le 2$.
  5. **Remaining Limitations**: Because $20 = 5 \times 4$ has an odd number of 4-trial blocks, `UAAU` occurs 3 times and `AUUA` occurs 2 times ($\sum_U k^2 = 1431$ vs. $\sum_A k^2 = 1439$), and because all 20 trials occur on the same locked datum image, an operator may memorize the visual target location across trials (mitigated by limiting run length to $\le 2$ and enforcing a 5-second visual reset between trials).
- **Strict Non-Discard Rule**: Operators must **never** discard or repeat a trial because the measured dimensional value appears high, low, or unfavorable.
- **Permitted Pre-Defined Exclusion Reasons**: A trial may be marked `EXCLUDED` **only** if an objective procedural fault occurs *before* reading the dimensional result:
  - `EX-1`: Accidental mouse click/release during cursor transit (e.g., unintended double-click).
  - `EX-2`: Wrong tool or wrong mode toggle active relative to the assigned trial row.
  - `EX-3`: External mechanical bump, vibration, or illumination flicker during live capture.
  - `EX-4` (Mode $A$ only): Operator clicked before acquiring the required OST reference(s) or outside the `8.0 px` OSNAP capture zone (evidenced by `DraftingCommitAuditRecord.winning_constraint == "raw"`). *Note: Such occurrences must also be tallied in the Snap Acquisition Reliability metric!*
- **Replacement & Audit Preservation Rule**: Every excluded trial must remain permanently in its original sequence row (`Seq 1..20`) with `Validity = EXCL` and its `EX-1..4` code, and must also be logged in Section 7 of `phase_6_4d_measurement_record.md` with a cross-reference to its replacement row (`R1`, `R2`, ...) appended at the end of the table.

---

### 4.2 Scenario `T1` — Datum-to-Datum Distance (Clarified 4-Stage Process)
`OSNAP: Center` snaps to an existing `CircleGeometry` object's mathematical center; it does **not** optically detect physical bore boundaries. To avoid attributing initial circle-fitting error to `OSNAP`, `T1` is separated into four stages:

1. **Stage 1 — Physical Feature Identification**:
   - Capture and lock the specimen image containing two circular datum bores (`Bore 1` and `Bore 2`) with certified center-to-center pitch $R_{T1}$.
2. **Stage 2 — Shared Baseline Circle Geometry Establishment (Common to Both Modes)**:
   - Construct `Circle 1` (`C1`) on Bore 1 and `Circle 2` (`C2`) on Bore 2 (using Sub-Pixel Edge Snapping or high-zoom careful fitting).
   - Set **`C1.locked = True`** and **`C2.locked = True`** in the Geometry Inspector so neither circle can be accidentally moved during the 20 trials.
   - Record the baseline intrinsic `CIRCLE_CENTER_DISTANCE` ($D_{\text{datum}}$ in $\text{px}$ and $\mu\text{m}$). The difference $e_{\text{datum}} = D_{\text{datum}} - R_{T1}$ is the **Datum Establishment Error**, recorded once and held strictly constant across all 20 trials.
3. **Stage 3 — Circle-Center Acquisition (`20` Counterbalanced Trials)**:
   - **Mode U (`OSNAP: OFF`, `ORTHO: OFF`, `OST: OFF`)**: Select `Line` tool, visually target the center of `C1` for `p0` and the center of `C2` for `p1`, and commit.
   - **Mode A (`OSNAP: ON [Center enabled]`, `ORTHO: OFF`, `OST: OFF`)**: Select `Line` tool, move within `<= 8.0` vp px of `C1` center until the Amber **Circle** marker (`Center`) appears, click `p0`, move to `C2` center until `Center` appears, and click `p1`.
4. **Stage 4 — Center-to-Center Dimension Calculation**:
   - Record the committed line's `LINE_LENGTH` ($M_{\text{px}, i}$ and $M_{\text{phys}, i}$), the `DraftingCommitAuditRecord` ID, and the pure center-acquisition residual $\varepsilon_{\text{acq}, i} = |M_{\text{px}, i} - D_{\text{datum, px}}|$.

---

### 4.3 Scenario `T2` — Orthogonal Projection (Clarified 5-Stage Process)
`T2` evaluates `OSNAP: Endpoint` + `Ortho` (`F9`) for measuring perpendicular slot/step separation $R_{T2}$:

1. **Stage 1 — Reference Edge Identification**:
   - Capture and lock the specimen image containing Reference Edge A (with datum corner $P_0$) and parallel Target Edge B separated by certified distance $R_{T2}$.
2. **Stage 2 — Shared Baseline Reference Geometry Establishment (Common to Both Modes)**:
   - Construct datum `Line A` along Reference Edge A with its start vertex at the datum corner $P_0 = (x_0, y_0)$, and datum `Line B` along Target Edge B.
   - Lock both baseline lines (**`Line A.locked = True`**, **`Line B.locked = True`**).
   - Record the baseline `POINT_TO_LINE_DISTANCE` from $P_0$ to `Line B` ($D_{\text{datum, T2}}$) as the datum reference.
3. **Stage 3 — Starting Endpoint Acquisition ($p_0$)**:
   - **Mode U (`OSNAP: OFF`, `ORTHO: OFF`)**: Select `Line` tool and manually click on vertex $P_0$.
   - **Mode A (`OSNAP: ON`, `ORTHO: ON`)**: Select `Line` tool, hover near $P_0$ until the Amber **Square** (`Endpoint`) marker locks onto $P_0$, and click `p0`.
4. **Stage 4 — Orthogonal Constraint Application & Target Termination ($p_1$)**:
   - **Mode U (`ORTHO: OFF`)**: Visually project perpendicular to Edge B and click `p1` on Edge B.
   - **Mode A (`ORTHO: ON` [`F9`], `OSNAP: Nearest/Intersection` or `Raster Edge Snap` on Edge B)**: Move cursor toward Edge B along the constrained horizontal/vertical Ortho guide (`ORTHO: H` or `ORTHO: V`) and click `p1` on Edge B.
5. **Stage 5 — Final Measurement Calculation**:
   - Record the committed line's axial residual ($r_H = |y_{p_1} - y_{p_0}|$ or $r_V = |x_{p_1} - x_{p_0}|$ in $\text{px}$), pixel length, and calibrated physical length $M_i$ ($\mu\text{m}$).

---

### 4.4 Scenario `T3` — OST Virtual Corner Construction & Coordinate Equivalence (Clarified 5-Stage Process)
`T3` evaluates two-reference Object Snap Tracking (`OST: INT`, `F11`) on a chamfered/filleted orthogonal shoulder at certified distance $R_{T3}$ from a reference fiducial.

#### Physical vs. Image Coordinate Equivalence Analysis
- **Physical Datum Coordinate System**: On the physical specimen (and its CMM/calibration certificate), the virtual corner $P_{\text{datum}}^*$ is defined as the intersection of the infinite straight lines extending physical Datum Edge $V$ (tangent angle $\theta_V$) and Datum Edge $H$ (tangent angle $\theta_H$, where $\theta_V - \theta_H \approx 90^\circ$).
- **OST Image-Axis Coordinate System**: MicroMeasure's `TrackingEngine` projects horizontal ($\theta = 0^\circ$) and vertical ($\theta = 90^\circ$) guides parallel to the **source-image pixel axes** (`+X` right, `+Y` down) from the acquired endpoints $E_V = (x_V, y_{V0})$ and $E_H = (x_{H0}, y_H)$, resolving:
  $$P_{\text{OST}} = (x_V,\ y_H)$$
- **Effect of Stage Rotation ($\Delta\theta$)**: If the specimen is rotated by angle $\Delta\theta$ relative to the camera sensor's X/Y axes, and the chamfer setbacks from the corner to $E_V$ and $E_H$ are $L_V = |y_{V0} - y^*|$ and $L_H = |x_{H0} - x^*|$, then $P_{\text{OST}} = (x_V, y_H)$ deviates from the true edge-extension intersection $P_{\text{datum}}^*$ by:
  $$\varepsilon_{\text{rot}} = \|P_{\text{OST}} - P_{\text{datum}}^*\|_2 \approx \sqrt{L_V^2 + L_H^2}\,|\sin\Delta\theta|$$
  Moreover, in **Mode U**, an operator visually extending the physical edges estimates $P_{\text{datum}}^*$, whereas **Mode A (`OST: INT`)** resolves $P_{\text{OST}}$. If $\Delta\theta$ is unconstrained, Mode U and Mode A would measure different geometric points.
- **Mandatory Stage-Alignment Control**:
  1. Before capturing/locking the `T3` specimen image, align the specimen on the microscope stage using the viewport crosshair/grid overlay (`View -> Show Crosshair`) and verify via the Geometry Inspector's `LINE_ORIENTATION` readout on `Line H` and `Line V` that:
     $$|\theta_H - 0^\circ| \le 0.10^\circ \quad \text{and} \quad |\theta_V - 90^\circ| \le 0.10^\circ$$
     (For chamfer setbacks $L_V, L_H \le 100\text{ px}$, $|\Delta\theta| \le 0.10^\circ$ bounds $\varepsilon_{\text{rot}} \le 0.25\text{ px}$.)
  2. Record both the true line-line intersection $P_{\text{datum}}^*$ of `Line V` and `Line H` and the image-axis intersection $P_{\text{OST}} = (x_V, y_H)$ in the measurement record so any residual $\varepsilon_{\text{rot}}$ is explicitly quantified prior to the 20 trials.

#### Execution Stages
1. **Stage 1 — Baseline Reference Geometry Establishment (Common to Both Modes)**:
   - Construct and lock **`Line V`** (vertical datum edge terminating at $E_V = (x_V, y_{V0})$ before the chamfer), **`Line H`** (horizontal datum edge terminating at $E_H = (x_{H0}, y_H)$ before the chamfer), and **`Point F`** at the reference fiducial $(x_F, y_F)$.
   - Verify $|\theta_H| \le 0.10^\circ$ and $|\theta_V - 90^\circ| \le 0.10^\circ$, and record $P_{\text{OST}} = (x_V, y_H)$, $P_{\text{datum}}^*$, $\varepsilon_{\text{rot}}$, and baseline distance $D_{\text{datum, T3}} = \|P_{\text{OST}} - F\|_2$.
2. **Stage 2 — Virtual Corner Placement (`20` Counterbalanced Trials)**:
   - **Mode U (Unassisted Visual Estimation — `OSNAP: OFF`, `OST: OFF`, `ORTHO: OFF`)**: Select `Point` tool. Without drawing construction lines, visually project the extensions of `Line V` and `Line H` (which are aligned with the image axes within $\le 0.10^\circ$) to place corner point $P_{U, i}$.
   - **Mode A (Assisted `OST: INT` — `OSNAP: ON`, `OST: ON` [`F11`])**: Select `Point` tool. Dwell $\ge 250\text{ ms}$ on $E_V$ (acquires first cyan `+` marker), dwell $\ge 250\text{ ms}$ on $E_H$ (acquires second cyan `+` marker), move to the cyan guide intersection (`OST: INT`), and click to commit $P_{A, i}$.
3. **Stage 3 — Fiducial Selection & Distance Calculation**:
   - Create a `POINT_TO_POINT_DISTANCE` dimension definition between the placed virtual corner point $P_i$ and the locked fiducial `Point F`.
   - Record placed corner coordinates $(x_i, y_i)$, virtual-corner placement error $\varepsilon_{\text{corner}, i} = \sqrt{(x_i - x_V)^2 + (y_i - y_H)^2}$, and measured physical distance $M_i$ ($\mu\text{m}$) to `Point F`.
