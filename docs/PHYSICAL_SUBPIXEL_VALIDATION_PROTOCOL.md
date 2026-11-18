# MicroMeasure — Physical Sub-Pixel Localization Validation Protocol & Result Template

**Document ID:** `MM-VAL-SUBPIXEL-001`  
**Applicable Software:** MicroMeasure (`v1.1.0` / `v1.1.1`)  
**Status:** **Protocol & Template Ready — Physical Execution Pending** *(No physical test data has been fabricated or pre-filled.)*

---

## 1. Purpose & Metrology Principles

Synthetic image benchmarks establish algorithmic localization behavior under idealized mathematical edge models; they **do not** establish physical metrological accuracy on real optical hardware.

This protocol defines a controlled physical validation procedure using a calibrated dimensional reference artifact to compare **Manual Pixel Selection** (Edge Snapping OFF) against **Sub-Pixel Edge Snapping** (Edge Snapping ON) under real microscope imaging conditions.

### Distinction of Metrological Terms
1. **Localization Precision**: Consistency of pixel/sub-pixel edge coordinate placement on an image boundary.
2. **Repeatability ($s_r$)**: Closeness of agreement between successive measurements of the *same* physical feature under identical optical, illumination, and operator conditions.
3. **Measurement Accuracy**: Closeness of agreement between a measured physical dimension and the certified true value of the reference artifact.
4. **Calibration Uncertainty ($U_{\text{cal}}$)**: Combined uncertainty propagated from the reference artifact's calibration certificate, optical distortion, pixel quantization, and calibration scale determination.

---

## 2. Equipment & Reference Artifact Specification

| Item | Field | Recorded Value |
|---|---|---|
| **Microscope / Optical Head** | Model, Serial Number, Lens / Objective | `[Enter Model / Lens]` |
| **USB Camera / Sensor** | Device ID, Sensor Type, Native Pixel Pitch | `[Enter Camera ID / Pitch]` |
| **Image Resolution** | Width × Height (pixels) | `[e.g., 1280 × 800]` |
| **Mounting & Stage** | Stand Rigidity, Vibration Isolation, XY Stage | `[Enter Stand / Stage Details]` |
| **Illumination** | Ring / Transmitted / Coaxial, Intensity Setting | `[Enter Lighting Setup]` |
| **Reference Artifact** | Calibrated Stage Micrometer / Line-Width Standard | `[Enter Artifact Model & S/N]` |
| **Artifact Certificate** | Calibration Lab, Certificate ID, Expiration Date | `[Enter Cert ID & Due Date]` |
| **Artifact Stated Uncertainty** | Expanded Uncertainty ($k = 2$, 95% confidence) | `[e.g., ±0.5 µm]` |
| **Artifact Calibration Status** | Valid / Within Calibration Interval | `[Verify Before Testing]` |

---

## 3. Environmental & Optical Configuration

| Parameter | Recorded Value |
|---|---|
| **Ambient Temperature (°C)** | `[e.g., 22.0 ± 1.0 °C]` |
| **Relative Humidity (%)** | `[Optional]` |
| **Working Distance (mm)** | `[Measure & Enter WD]` |
| **Digital Zoom / Crop State** | `1.0× / Uncropped (Verify in Optical Config)` |
| **Measurement Plane Stability** | Specimen flat & perpendicular to optical axis |
| **MicroMeasure Calibration Profile ID** | `[Enter Active Profile ID]` |
| **Calibrated Scale ($\mu\text{m}/\text{px}$)** | `[Enter X / Y Scale]` |
| **Edge Snapping Operator & Radius** | `Scharr 3×3 (Default), Search Radius = 5 px, Min Conf = 0.55` |

> **Calibration Independence Notice:** Do **not** use the exact same captured image exclusively for both establishing calibration and claiming independent measurement accuracy verification. If the same stage micrometer is used, capture separate frames at different stage translations/orientations for verification, and explicitly document any shared-artifact uncertainty limitation.

---

## 4. Physical Validation Procedure

1. **System Warm-Up & Stabilization**: Power on the USB microscope and illumination for at least 15 minutes to stabilize sensor and thermal drift.
2. **Record Hardware & Optical State**: Document camera ID, resolution, objective/lens detent, working distance, and illumination settings in Sections 2 and 3.
3. **Establish & Verify Calibration**: Perform calibration in MicroMeasure using the reference artifact and verify status is `VALID` (`CalibrationStatus.VALID`).
4. **Capture Independent Verification Frames**: Position the calibrated reference artifact across multiple field locations and orientations (`0°` vertical edges, `90°` horizontal edges, `45°` diagonal edges) and capture raw frames without digital enhancement.
5. **Baseline Manual Measurements (Edge Snapping OFF)**:
   - Disable Sub-Pixel Edge Snapping (`chk_meas_snap_enabled = False`).
   - Measure each target reference span $N \ge 10$ times by manually clicking the boundary edges.
   - Export results via Excel (`.xlsx`) / PDF (`.pdf`).
6. **Sub-Pixel Snapped Measurements (Edge Snapping ON)**:
   - Enable Sub-Pixel Edge Snapping (`chk_meas_snap_enabled = True`).
   - Repeat measurements on the same target boundaries ($N \ge 10$ trials), recording whether each snap was `ACCEPTED` or rejected/preserved due to low confidence.
7. **Orientation, Contrast & Focus Sensitivity Checks**:
   - Repeat trials across horizontal, vertical, and diagonal (`45°`) edge orientations.
   - Repeat under reduced illumination contrast and slight defocus ($\pm 1$ focus step) to verify low-confidence rejection behavior.
8. **Compare Against Certified Reference Dimension**: Compute all error and repeatability metrics in Section 5.

---

## 5. Acceptance Criteria *(Configurable — Requires Engineering Approval)*

> **Notice:** Acceptance limits below are configurable placeholders and **must not** be treated as approved pass/fail specifications without formal metrology engineering sign-off.

| Criterion | Target Limit | Approval Status |
|---|---|---|
| **Maximum Relative Error (%)** | `[Configurable, e.g., <= ___ %]` | `[REQUIRES ENGINEERING APPROVAL]` |
| **Maximum Mean Absolute Error ($\mu\text{m}$)** | `[Configurable, e.g., <= ___ µm]` | `[REQUIRES ENGINEERING APPROVAL]` |
| **Snapped vs. Manual Repeatability ($\sigma$)** | `[Configurable: σ_snapped <= σ_manual]` | `[REQUIRES ENGINEERING APPROVAL]` |
| **Minimum Snap Acceptance Rate (High Contrast)** | `[Configurable, e.g., >= ___ %]` | `[REQUIRES ENGINEERING APPROVAL]` |

---

## 6. Validation Results Template *(Fill After Physical Execution)*

| Test Case / Orientation | Contrast / Focus | Reference Dim ($\mu\text{m}$) | Manual Mean ($\mu\text{m}$) | Manual MAE ($\mu\text{m}$) | Manual $\sigma$ ($\mu\text{m}$) | Snapped Mean ($\mu\text{m}$) | Snapped MAE ($\mu\text{m}$) | Snapped RMSE ($\mu\text{m}$) | Snapped $\sigma$ ($\mu\text{m}$) | Rel. Error (%) | $\Delta$ (Snapped − Manual) ($\mu\text{m}$) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `0°` Vertical Edge | Nominal | `[Ref]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` |
| `90°` Horizontal Edge | Nominal | `[Ref]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` |
| `45°` Diagonal Edge | Nominal | `[Ref]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` |
| Low-Contrast Boundary | Reduced | `[Ref]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` |
| Slight Defocus | Off-Focus | `[Ref]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` | `[—]` |

---

## 7. Known Limitations & Sign-Off

- **Optical Resolution Limit**: Sub-pixel coordinate refinement cannot resolve physical features below the optical diffraction limit or compensate for chromatic aberration, radial lens distortion, or out-of-plane specimen tilt.
- **Artifact Uncertainty Floor**: Reported physical accuracy cannot exceed the certified uncertainty ($U_{\text{cal}}$) of the reference stage micrometer.
- **Asymmetric Illumination / Glare**: Non-uniform lighting or specular reflections near an edge can bias gradient peak symmetry.

| Role | Name | Signature | Date |
|---|---|---|---|
| **Test Operator** | `[Enter Name]` | `[ ]` | `[YYYY-MM-DD]` |
| **Metrology Reviewer** | `[Enter Name]` | `[ ]` | `[YYYY-MM-DD]` |
