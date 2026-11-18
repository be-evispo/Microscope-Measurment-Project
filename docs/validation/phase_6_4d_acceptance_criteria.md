# MicroMeasure Phase 6.4D — Physical Validation Acceptance Criteria Framework (Rev 6.4D.2)

## 1. Fundamental Principles

### 1.1 Parameterized Metrological Limits (No Universal Fixed Tolerance)
Physical dimensional accuracy depends on the optical magnification, sensor pixel pitch ($p_{\text{eff}}$ in $\mu\text{m}/\text{px}$), working distance stability, and reference artifact uncertainty ($U_{\text{ref}}$) of the specific microscope workstation. Therefore, physical acceptance limits are expressed as parameterized functions of the workstation's optical/metrological budget and the intended part tolerance ($T_{\text{part}}$), never as an arbitrary universal constant.

### 1.2 Measurement Uncertainty vs. Observed Measurement Error
In accordance with JCGM 100 (GUM) and ISO 14253-1, **measurement uncertainty** and **observed measurement error** are distinct acceptance dimensions and must both be evaluated:
1. **Observed Measurement Error ($e_i = M_i - R$, Bias $\bar{e}_{\text{signed}} = \bar{x} - R$, Max Error $E_{\max}$)**:
   - Quantifies the actual empirical offset between MicroMeasure's measured values and the certified reference value $R$ during validation trials. A system can have low scatter (small uncertainty) yet fail due to uncorrected systematic bias $\bar{e}_{\text{signed}}$, or have zero mean bias yet fail due to a large outlier $E_{\max}$.
2. **Expanded Measurement Uncertainty ($U_{\text{sys}}(R) = k \cdot u_c(R)$)**:
   - Quantifies the dispersion of values that could reasonably be attributed to the measurand, combining reference standard uncertainty $u_{\text{ref}} = U_{\text{ref}}/k_{\text{ref}}$, calibration repeatability $u_{\text{cal}}(R)$, optical field distortion $u_{\text{opt}}(R)$, datum establishment uncertainty $u_{\text{datum}}$, and interaction repeatability $u_{\text{rep}}$ (see Section 2 of [phase_6_4d_analysis_template.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4d_analysis_template.md)).
   - Determines whether the microscope measurement system is capable of inspecting a given industrial part tolerance $T_{\text{part}}$.

---

## 2. Eight-Dimension Acceptance Matrix (Proposed Targets vs. Approved Requirements)

> All limits in the **Proposed Engineering Target** column are engineering proposals and remain subject to formal metrological approval prior to final sign-off.

| # | Acceptance Dimension | Metric / Symbol | Proposed Engineering Target (Pending Approval) | Formally Approved Requirement (Sign-Off Blank) |
|---|---|---|---|---|
| **1** | **Calibration Validity** | Context & identity match (`CalibrationStatus`, resolution, locked $WD$ & magnification) | `CalibrationStatus == VALID`; capture resolution and lens detent match active `CalibrationProfile` with `0` uncalibrated or stale warnings | `[                          ]` |
| **2** | **Calibration Linearity** | Multi-interval error $E(R)$ across Short ($R_S$), Medium ($R_M$), and Long ($R_L$) stage-micrometer spans | $|M - R| \le \max\!\left(1.5\cdot p_{\text{eff}},\ U_{\text{ref}} + d_{\text{opt}}\cdot R\right)$ across all 3 intervals | `[                          ]` |
| **3** | **Calibration Repeatability** | Relative standard deviation of scale factor over $n_{\text{cal}} = 5$ independent runs | $\dfrac{s_{\text{cal}}}{\overline{\text{scale}}} \le 0.25\%$ at locked $WD$ and magnification | `[                          ]` |
| **4** | **Measurement Bias** | Mean signed error $\bar{e}_{\text{signed}} = \bar{x} - R$ (`T1–T3`, Mode $A$) and pure interaction bias $\bar{e}_{\text{int, px}} = \bar{x}_{\text{px}} - D_{\text{datum, px}}$ | Physical: $|\bar{e}_{\text{signed}, A}| \le U_{\text{bias}}(R) = k_{\text{bias}}\cdot u_{c,\text{bias}}(R)$ (using $u_{\text{rep, mean}} = s_{\text{phys}}/\sqrt{10}$ per Section 2.4 of `phase_6_4d_analysis_template.md`); Interaction: $|\bar{e}_{\text{int, px}, A}| \le 10^{-6}\text{ px}$ for 2D snaps (`T1`, `T3`) | `[                          ]` |
| **5** | **Measurement Repeatability** | Sample standard deviation $s_{\text{phys}, A}$ ($\mu\text{m}$) and $s_{\text{px}, A}$ ($\text{px}$) over $n = 10$ valid assisted trials | Static-frame 2D snap (`T1`, `T3`): $s_{\text{px}, A} \le 10^{-6}\text{ px}$; 1D Ortho/OST (`T2`): $s_{\text{phys}, A} \le \max\!\left(0.5\cdot p_{\text{eff}},\ u_{\text{cal, rep}}(R)\right)$ | `[                          ]` |
| **6** | **Maximum Measurement Error** | Worst-case individual absolute error $E_{\max, A} = \max_{1\le i\le 10}|M_{A,i} - R|$ | $E_{\max, A} \le |e_{\text{datum}}| + U_{\text{sys, single}}(R)$ and $E_{\max, A} \le E_{\max, U}$ | `[                          ]` |
| **7** | **Uncertainty vs. Part Tolerance** | Single-measurement gauge capability ratio $U_{\text{sys, single}}(R) / T_{\text{part}}$ | **Proposed Target**: $U_{\text{sys, single}}(R) = k_{\text{single}}\cdot u_{c,\text{single}}(R) \le 0.25 \cdot T_{\text{part}}$ ($25\%$ gauge capability ratio for intended part tolerance $T_{\text{part}}$) | `[                          ]` |
| **8** | **Interaction Performance** | (a) Repeatability ratio $s_{\text{px}, A} / s_{\text{px}, U}$; (b) Axial residual $r_H, r_V$; (c) Time reduction $\Delta \bar{t}\%$; (d) Valid snap rate | (a) $s_{\text{px}, A} \le 0.25\cdot s_{\text{px}, U}$; (b) $r_H, r_V \le 10^{-6}\text{ px}$; (c) $\bar{t}_A \le 0.80\cdot \bar{t}_U$; (d) $\le 1$ `EX-4` miss per 10 assisted trials ($\ge 90\%$ first-click capture) | `[                          ]` |

---

## 3. Four-Tier Readiness Assessment (Phase 6.4D.1)

| Readiness Tier | Current Status | Evidence & Remaining Prerequisites |
|---|---|---|
| **1. Documentation & Methodology Readiness** | **READY** | All 4 Phase 6.4D documents updated to Rev 6.4D.1 with 4/5-stage datum separation (`T1–T3`), counterbalanced `ABBA` 20-trial sequences, pre-defined `EX-1..4` exclusion rules, GUM standard-uncertainty propagation, and specimen traceability tables. |
| **2. Workstation Visual Validation Readiness** | **PROTOCOL READY — EXECUTION PENDING HUMAN OPERATOR** | Software build and `DPR = 1.25` widget layout verified (`251 passed`, `SMOKE_OK`); interactive human visual/ergonomic execution of `UI-01..06` and `100%`/`125%` DPI checks in [phase_6_4c_observation_log.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4c_observation_log.md) remains pending a human operator at the physical display. |
| **3. Physical Microscope Execution Readiness** | **PROTOCOL READY — HARDWARE & ARTIFACT EXECUTION PENDING** | Requires physical microscope workstation, locked optics/camera, certified stage micrometer, and traceable `T1–T3` specimens to execute and populate [phase_6_4d_measurement_record.md](file:///d:/Microscope%20Measurment%20Project/docs/validation/phase_6_4d_measurement_record.md). |
| **4. Formal Acceptance Readiness** | **NOT READY (PENDING EXECUTION & APPROVAL)** | Cannot be granted until: (a) formal acceptance limits are signed off in Section 2 above, (b) Phase 6.4C human visual checks are completed, and (c) Phase 6.4D physical measurements are executed and analyzed. |

---

## 4. Formal Approval & Sign-Off Block

- **Target Part Tolerance ($T_{\text{part}}$) & Application Class**: `[                                      ]`
- **Pre-Execution Acceptance Limits Approved By**: `[                      Date:           ]`
- **Post-Execution Validation Reviewed By**: `[                      Date:           ]`
- **Final Physical Validation Decision**: `[  ] ACCEPTED   [  ] ACCEPTED WITH LIMITATIONS   [  ] NOT ACCEPTED`
