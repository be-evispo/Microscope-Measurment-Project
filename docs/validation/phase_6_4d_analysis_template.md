# MicroMeasure Phase 6.4D — Statistical Analysis & GUM Uncertainty Template (Rev 6.4D.2)

## 1. Task 4 — Error, Bias & Repeatability Definitions (Derived Strictly from Raw Valid Trials)

For the $n = 10$ valid measurements $\{M_1, M_2, \dots, M_n\}$ of a given mode ($U$ or $A$) in [phase_6_4d_measurement_record.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4d_measurement_record.md) against certified reference dimension $R$ and locked baseline datum value $D_{\text{datum}}$:

1. **Sample Mean ($\bar{x}$)**:
   $$\bar{x} = \frac{1}{n}\sum_{i=1}^n M_i$$
2. **Individual Measurement Error ($e_i$) & Absolute Error ($E_i$)**:
   $$e_i = M_i - R, \quad E_i = |M_i - R|, \quad E_i\% = \frac{|M_i - R|}{R}\times 100$$
3. **Measurement Bias (Mean Signed Error, $\bar{e}_{\text{signed}}$) — Decomposed**:
   $$\bar{e}_{\text{signed}} = \bar{x} - R = \underbrace{(D_{\text{datum}} - R)}_{e_{\text{datum}}\text{ (Datum Bias)}} + \underbrace{(\bar{x} - D_{\text{datum}})}_{\bar{e}_{\text{int}}\text{ (Interaction Bias)}}$$
4. **Mean Absolute Error ($\bar{E}$) & Maximum Absolute Error ($E_{\max}$)**:
   $$\bar{E} = \frac{1}{n}\sum_{i=1}^n |M_i - R|, \quad E_{\max} = \max_{1 \le i \le n} |M_i - R|$$
5. **Measurement Repeatability (Sample Standard Deviation, $s$)**:
   $$s = \sqrt{\frac{\sum_{i=1}^n (M_i - \bar{x})^2}{n - 1}} \quad (\text{degrees of freedom } \nu_{\text{rep}} = n - 1 = 9)$$

---

## 2. Task 5 — GUM-Compliant Measurement Model & Uncertainty Budget (Double-Counting Reviewed)

### 2.1 Explicit Measurement Model & Sensitivity Coefficients
A calibrated linear dimension $M$ in physical units ($\mu\text{m}$) is related to the measured image-space pixel length $L_{\text{px}}$, the calibrated scale factor $S = R_{\text{cal}} / L_{\text{cal, px}}$ ($\mu\text{m}/\text{px}$, with mean $\overline{\text{scale}} = p_{\text{eff}}$), and additive zero-mean correction terms for optical distortion ($\delta_{\text{opt}}$), datum boundary localization ($\delta_{\text{datum}}$), and operator/interaction placement ($\delta_{\text{int}}$):
$$M = S \cdot L_{\text{px}} + \delta_{\text{opt}} + \delta_{\text{datum}} + \delta_{\text{int}}$$

Comparing $M$ against an independent certified specimen reference $R$ introduces the specimen reference uncertainty ($\delta_{\text{ref, spec}}$). First-order Taylor linearization around nominal length $R \approx p_{\text{eff}} \cdot L_{\text{px}}$ yields sensitivity coefficients:
$$c_S = \frac{\partial M}{\partial S} = L_{\text{px}} \approx \frac{R}{p_{\text{eff}}}, \qquad c_L = \frac{\partial M}{\partial L_{\text{px}}} = p_{\text{eff}}$$

### 2.2 Standard Uncertainty Components (Converted to Compatible $1\sigma$ Units in $\mu\text{m}$)
**Expanded uncertainties must never be combined directly with standard uncertainties.** All components below are converted to $1\sigma$ standard uncertainties in $\mu\text{m}$ prior to root-sum-square combination:

| # | Uncertainty Component | Symbol | Type & Distribution | Standard Uncertainty Formula $u_j$ ($\mu\text{m}$) | Sensitivity $c_j$ | Degrees of Freedom $\nu_j$ |
|---|---|---|---|---|---|---|
| **1a** | **Stage-Micrometer Certificate (Scale $S$)** | $u_{\text{cert, cal}}(R)$ | Type B (Normal) | $\dfrac{R}{R_{\text{cal}}}\cdot \dfrac{U_{\text{cert, cal}}}{k_{\text{cal}}}$ | $c_S$ applied | $\infty$ |
| **1b** | **Specimen Reference Certificate ($R$)** | $u_{\text{ref, spec}}$ | Type B (Normal) | $\dfrac{U_{\text{ref, spec}}}{k_{\text{spec}}}$ *(omit if specimen IS the same stage micrometer interval to avoid double-counting 1a)* | $1.0$ | $\infty$ |
| **2** | **Calibration Scale Repeatability** | $u_{\text{cal, rep}}(R)$ | Type A (Normal) | $R \cdot \dfrac{s_{\text{cal}}}{\overline{\text{scale}}}$ (from $n_{\text{cal}} = 5$ independent calibration runs) | $c_S$ applied | $\nu_{\text{cal}} = n_{\text{cal}} - 1 = 4$ |
| **3** | **Optical Linearity / Field Distortion** | $u_{\text{opt}}(R)$ | Type B (Rectangular) | $\dfrac{a_{\text{opt}}(R)}{\sqrt{3}}$, where $a_{\text{opt}}(R) = d_{\text{opt}}\cdot R$ is the half-width of uncorrected distortion across $R_S, R_M, R_L$ *(pending Task 2 execution)* | $1.0$ | $\infty$ |
| **4** | **Datum Boundary Establishment** | $u_{\text{datum}}$ | Type B (Normal) | $\sqrt{2}\cdot k_{\text{px}}\cdot p_{\text{eff}}$ (for 2 locked datum features localized with std uncertainty $k_{\text{px}}$ in $\text{px}$); for `T3`, include $\sqrt{L_V^2 + L_H^2}\,\sin(|\Delta\theta|)\cdot p_{\text{eff}}/\sqrt{3}$ | $c_L$ applied | $\infty$ |
| **5a** | **Interaction Repeatability (Single Measurement)** | $u_{\text{rep, single}}$ | Type A (Normal) | $s_{\text{phys}}$ (sample std dev of $n = 10$ valid trials on the locked datum frame) | $1.0$ | $\nu_{\text{rep}} = n - 1 = 9$ |
| **5b** | **Interaction Repeatability (10-Trial Mean)** | $u_{\text{rep, mean}}$ | Type A (Normal) | $\dfrac{s_{\text{phys}}}{\sqrt{n}} = \dfrac{s_{\text{phys}}}{\sqrt{10}}$ (used **only** when evaluating uncertainty of the 10-trial mean bias $\bar{e}_{\text{signed}}$) | $1.0$ | $\nu_{\text{rep}} = n - 1 = 9$ |

### 2.3 Double-Counting & Covariance Prevention Rules
1. **Single-Measurement Uncertainty vs. Sample-Mean Uncertainty**: Never include both $u_{\text{rep, single}}$ (5a) and $u_{\text{rep, mean}}$ (5b) in the same equation. Use **5a ($s_{\text{phys}}$)** for production single-measurement capability $U_{\text{sys, single}}(R)$, and **5b ($s_{\text{phys}}/\sqrt{10}$)** for the 10-trial mean bias test $U_{\text{bias}}(R)$.
2. **Locked-Datum Trials vs. Re-Established Datum Trials**: Because Scenarios `T1–T3` lock the baseline datum geometry (`C1/C2`, `Line A/B`, `Line V/H`) on a single frame across all 10 trials, $s_{\text{phys}}$ captures **only** operator/assisted point-acquisition scatter ($u_{\text{rep}}$) and has zero covariance with $u_{\text{datum}}$, $u_{\text{cal, rep}}$, or $u_{\text{opt}}$. If a supplementary protocol re-captures the image and re-fits the datum geometry on every trial, then $s_{\text{phys}}$ already contains random datum-establishment variance—in that case, **set $u_{\text{datum}} = 0$** to prevent double-counting.
3. **Stage-Micrometer Self-Verification**: During Task 2 calibration verification on the stage micrometer itself, set $u_{\text{ref, spec}} = 0$ so the stage micrometer certificate uncertainty $u_{\text{cert, cal}}$ is counted once.

### 2.4 Combined Standard Uncertainty & Expanded Uncertainty
Assuming independent components under the locked-datum protocol:
- **Single-Measurement Combined Standard Uncertainty ($u_{c,\text{single}}(R)$ — for Gauge Capability)**:
  $$u_{c,\text{single}}(R) = \sqrt{u_{\text{cert, cal}}^2(R) + u_{\text{cal, rep}}^2(R) + u_{\text{opt}}^2(R) + u_{\text{datum}}^2 + s_{\text{phys}}^2}$$
- **Mean-Bias Verification Combined Standard Uncertainty ($u_{c,\text{bias}}(R)$ — for Bias Significance)**:
  $$u_{c,\text{bias}}(R) = \sqrt{u_{\text{ref, spec}}^2 + u_{\text{cert, cal}}^2(R) + u_{\text{cal, rep}}^2(R) + u_{\text{opt}}^2(R) + u_{\text{datum}}^2 + \frac{s_{\text{phys}}^2}{n}}$$
- **Effective Degrees of Freedom (Welch–Satterthwaite)** and **Expanded Uncertainty ($k = t_{0.95, \nu_{\text{eff}}}$)**:
  $$\nu_{\text{eff}} = \frac{u_c^4(R)}{\dfrac{u_{\text{cal, rep}}^4(R)}{4} + \dfrac{u_{\text{rep}}^4}{9}}, \qquad U_{\text{sys, single}}(R) = k_{\text{single}}\cdot u_{c,\text{single}}(R), \qquad U_{\text{bias}}(R) = k_{\text{bias}}\cdot u_{c,\text{bias}}(R)$$

---

## 3. Separated Statistical Summary Tables (Fill From Raw Records)

### 3.1 Domain A — Pure Interaction Acquisition Summary (Source-Image Pixels, `px`)
*Evaluates `OSNAP`, `Ortho`, and `OST` acquisition relative to the locked baseline datum geometry ($D_{\text{datum, px}}$), completely isolated from datum-fitting error and optical calibration error.*

| Scenario | Mode ($n=10$) | Baseline $D_{\text{datum, px}}$ (`px`) | Mean $\bar{x}_{\text{px}}$ (`px`) | Interaction Bias $\bar{e}_{\text{int, px}} = \bar{x}_{\text{px}} - D_{\text{datum, px}}$ (`px`) | Interaction Repeatability $s_{\text{px}}$ (`px`) | Mean Axial / Target Residual (`px`) | Mean Time $\bar{t}$ (`s`) |
|---|---|---|---|---|---|---|---|
| **T1 (Datum-to-Datum)** | Unassisted ($U$) | `[        ]` | `[        ]` | `[            ]` | `[        ]` | `[        ]` | `[      ]` |
| **T1 (Datum-to-Datum)** | Assisted ($A$, `OSNAP`) | `[        ]` | `[        ]` | `[            ]` | `[        ]` | `[        ]` | `[      ]` |
| **T2 (Ortho Projection)** | Unassisted ($U$) | `[        ]` | `[        ]` | `[            ]` | `[        ]` | `[        ]` | `[      ]` |
| **T2 (Ortho Projection)** | Assisted ($A$, `Ortho`) | `[        ]` | `[        ]` | `[            ]` | `[        ]` | `[        ]` | `[      ]` |
| **T3 (OST Virtual Corner)** | Unassisted ($U$) | `[        ]` | `[        ]` | `[            ]` | `[        ]` | `[        ]` | `[      ]` |
| **T3 (OST Virtual Corner)** | Assisted ($A$, `OST`) | `[        ]` | `[        ]` | `[            ]` | `[        ]` | `[        ]` | `[      ]` |

### 3.2 Domain B — Physical Metrology & Uncertainty Summary ($\mu\text{m}$)
*Evaluates end-to-end physical measurement against certified reference $R$.*

| Scenario | Mode ($n=10$) | Ref $R$ ($\mu\text{m}$) | Datum Bias $e_{\text{datum}}$ ($\mu\text{m}$) | Mean $\bar{x}$ ($\mu\text{m}$) | Mean Signed Bias $\bar{e}_{\text{signed}}$ ($\mu\text{m}$) | Mean Abs Error $\bar{E}$ ($\mu\text{m}$) | Max Abs Error $E_{\max}$ ($\mu\text{m}$) | Repeatability $s_{\text{phys}}$ ($\mu\text{m}$) | Combined $u_c(R)$ ($\mu\text{m}$) | Expanded $U_{\text{sys}}(R)$ ($\mu\text{m}$) |
|---|---|---|---|---|---|---|---|---|---|---|
| **T1** | Unassisted ($U$) | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` |
| **T1** | Assisted ($A$) | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` |
| **T2** | Unassisted ($U$) | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` |
| **T2** | Assisted ($A$) | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` |
| **T3** | Unassisted ($U$) | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` |
| **T3** | Assisted ($A$) | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` | `[      ]` |

---

## 4. Error Source Classification Matrix

| Error Category | Diagnostic Signature in Data | Primary Suspected Root Causes | Required Verification / Evidence |
|---|---|---|---|
| **1. Optical Configuration** | Non-zero signed bias $\bar{e}_{\text{signed}}$ scaling non-linearly from $R_S$ to $R_L$, while $s_{\text{px}} = 0$ | Lens distortion; non-telecentric working distance ($WD$) shift; specimen tilt | Compare $E\%$ across $R_S, R_M, R_L$ on stage micrometer; verify $WD$ |
| **2. Calibration** | Constant proportional error $E\%$ across all intervals and scenarios, while $s_{\text{px}} = 0$ | Scale factor offset; resolution/crop mismatch; anisotropic pixel pitch | Inspect `CalibrationProfile` (`scale_x`, `scale_y`), $R_{\text{cert}}$, and $s_{\text{cal}}$ |
| **3. Image Acquisition** | High variance in edge-based datum construction across frames, while single-frame $s_{\text{px}} = 0$ | Defocus blur; illumination bloom/glare; vibration | Inspect edge gradient profile, exposure/gain, and illumination |
| **4. Datum Geometry Establishment** | Assisted interaction bias $\bar{e}_{\text{int, px}} = 0$ and $s_{\text{px}, A} = 0$, but datum bias $e_{\text{datum}} = D_{\text{datum, phys}} - R \ne 0$ | Locked baseline geometry (`C1/C2`, `Line A/B`, `Line V/H`) was fitted slightly off the physical specimen boundary | Inspect baseline datum fit against specimen edge; in `T3`, check $\theta_V, \theta_H$ orthogonality |
| **5. Operator / Interaction Acquisition** | Unassisted $s_{\text{px}, U} \gg s_{\text{px}, A}$, or $\bar{e}_{\text{int, px}} \ne 0$ when clicking outside `8.0 px` capture zone | Manual eye-hand scatter (Mode $U$); premature click before snap badge appears (`EX-4`) | Inspect `DraftingCommitAuditRecord.winning_constraint` and `raw_cursor_img` vs. `resolved_img` |
| **6. Mechanical / Thermal Repeatability** | Drift in $\bar{x}$ across multi-frame re-seated runs while static-frame $s_{\text{px}} = 0$ | Stage backlash, focus creep, or thermal drift | Compare static-frame repeatability vs. re-seated multi-capture repeatability |
