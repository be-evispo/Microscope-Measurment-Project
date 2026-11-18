# MicroMeasure Phase 6.4D — Physical Microscope Measurement Record (Rev 6.4D.2)

> **DATA INTEGRITY RULE**: This record contains blank data-entry fields for physical microscope execution. Do not populate with synthetic or fabricated numbers. Preserve all raw measurements, including excluded trials. Summary statistics in `phase_6_4d_analysis_template.md` must be computed strictly from the 10 valid `U` and 10 valid `A` raw rows recorded below.

---

## 1. Optical & Workstation Configuration Record (Task 1 & Task 8)

| Field | Requirement | Recorded Value (Fill During Session) |
|---|---|---|
| **Session ID / Date & Start Time** | **Mandatory** | `[                                      ]` |
| **Operator Identification** | **Mandatory** | `[                                      ]` |
| **Microscope Manufacturer / Model** | **Mandatory** | `[                                      ]` |
| **Camera Manufacturer / Model** | **Mandatory** | `[                                      ]` |
| **Sensor Native Resolution (`W × H px`)** | **Mandatory** | `[                ×                     ]` |
| **Lens Manufacturer / Model** | **Mandatory** | `[                                      ]` |
| **Lens Magnification / Detent** | **Mandatory** | `[                                      ]` |
| **Working Distance ($WD$, $\text{mm}$)** | **Mandatory** | `[                                 mm   ]` |
| **Camera Capture Resolution (`W × H px`)** | **Mandatory** | `[                ×                     ]` |
| **Image Crop State (`None` / `W × H`)** | **Mandatory** | `[                                      ]` |
| **Camera Driver Digital Zoom (`1.0x` Locked)** | **Mandatory** | `[                                      ]` |
| **Illumination Configuration** | **Mandatory** | `[                                      ]` |
| **Calibration Date & Timestamp** | **Mandatory** | `[                                      ]` |
| **Active `CalibrationProfile` ID** | **Mandatory** | `[                                      ]` |
| **Stage Micrometer ID & Certificate #** | **Mandatory** | `[                                      ]` |
| **Stage Micrometer Cert Uncertainty ($U_{\text{cert}}, k_{\text{cert}}$)** | **Mandatory** | `[          µm , k =                    ]` |
| **Calibration Result (`scale_x`, `scale_y` $\mu\text{m}/\text{px}$)** | **Mandatory** | `[          ,                    µm/px  ]` |
| **Ambient Temperature ($^\circ\text{C}$)** | *Optional* | `[                                 °C   ]` |
| **Camera Exposure (`ms`) / Gain (`dB`)** | *Optional* | `[              ms /                dB  ]` |

---

## 2. Stage-Micrometer Calibration Verification & Repeatability (Task 2)

### 2.1 Multi-Interval Linearity Verification
- **Reference Image Filename**: `[                                      ]`

| Interval Class | Certified Reference $R$ ($\mu\text{m}$) | Measured Pixel Span ($\text{px}$) | Measured Physical $M$ ($\mu\text{m}$) | Signed Error $e = M - R$ ($\mu\text{m}$) | Absolute Error $E = \|M - R\|$ ($\mu\text{m}$) | Percentage Error $E\%$ (%) |
|---|---|---|---|---|---|---|
| **Short ($R_S$, ~15% FOV)** | `[            ]` | `[            ]` | `[            ]` | `[            ]` | `[            ]` | `[            ]` |
| **Medium ($R_M$, ~50% FOV)** | `[            ]` | `[            ]` | `[            ]` | `[            ]` | `[            ]` | `[            ]` |
| **Long ($R_L$, ~80% FOV)** | `[            ]` | `[            ]` | `[            ]` | `[            ]` | `[            ]` | `[            ]` |

### 2.2 Calibration Repeatability ($n = 5$ Independent Runs)

| Run # | Reference Span $R_{\text{cal}}$ ($\mu\text{m}$) | Measured Pixel Distance ($\text{px}$) | Resulting Scale Factor ($\mu\text{m}/\text{px}$) | Notes (Re-seated / Refocused) |
|---|---|---|---|---|
| **1** | `[            ]` | `[            ]` | `[            ]` | `[                           ]` |
| **2** | `[            ]` | `[            ]` | `[            ]` | `[                           ]` |
| **3** | `[            ]` | `[            ]` | `[            ]` | `[                           ]` |
| **4** | `[            ]` | `[            ]` | `[            ]` | `[                           ]` |
| **5** | `[            ]` | `[            ]` | `[            ]` | `[                           ]` |
| **Mean ($\overline{\text{scale}}$)** | — | `[            ]` | `[            ]` | — |
| **Sample Std Dev ($s_{\text{cal}}$)** | — | `[            ]` | `[            ]` | — |

---

## 3. Specimen Physical Reference Traceability & Baseline Datum Record (Task 6)

*Distinguishes specimen-level certified references and shared baseline datum geometry from stage-micrometer calibration.*

| Traceability Field | Scenario `T1` (Datum-to-Datum) | Scenario `T2` (Ortho Projection) | Scenario `T3` (OST Virtual Corner) |
|---|---|---|---|
| **Specimen ID / Part Serial #** | `[                      ]` | `[                      ]` | `[                      ]` |
| **Image Filename & `image_id`** | `[                      ]` | `[                      ]` | `[                      ]` |
| **Measurement Location on Part** | `[                      ]` | `[                      ]` | `[                      ]` |
| **Exact Geometric Definition** | Center-to-center distance between Bore 1 and Bore 2 | Perpendicular distance from Corner $P_0$ on Edge A to Edge B | Distance from orthogonal virtual corner $(x_V, y_H)$ to Fiducial $F$ |
| **Certified Reference Dimension $R$ ($\mu\text{m}$)** | `[                  µm ]` | `[                  µm ]` | `[                  µm ]` |
| **Reference Source (CMM / Cert / Gauge)** | `[                      ]` | `[                      ]` | `[                      ]` |
| **Certificate / Verification Record ID** | `[                      ]` | `[                      ]` | `[                      ]` |
| **Ref Expanded Uncertainty $U_{\text{ref}}$ ($\mu\text{m}$)** | `[                  µm ]` | `[                  µm ]` | `[                  µm ]` |
| **Ref Coverage Factor $k_{\text{ref}}$ & Dist.** | `[ k =    , Normal/Rect ]` | `[ k =    , Normal/Rect ]` | `[ k =    , Normal/Rect ]` |
| **Ref Standard Uncertainty $u_{\text{ref}} = U_{\text{ref}}/k_{\text{ref}}$** | `[                  µm ]` | `[                  µm ]` | `[                  µm ]` |
| **Locked Baseline Geometry IDs** | `C1: [      ] C2: [      ]` | `LA: [      ] LB: [      ]` | `LV: [    ] LH: [    ] F: [    ]` |
| **Baseline Datum Value $D_{\text{datum, px}}$ ($\text{px}$)** | `[                  px ]` | `[                  px ]` | `[                  px ]` |
| **Baseline Datum Value $D_{\text{datum, phys}}$ ($\mu\text{m}$)** | `[                  µm ]` | `[                  µm ]` | `[                  µm ]` |
| **Baseline Datum Error $e_{\text{datum}} = D_{\text{datum, phys}} - R$** | `[                  µm ]` | `[                  µm ]` | `[                  µm ]` |
| **T3 Datum Edge Angles ($\theta_V, \theta_H$ deg)** | N/A | N/A | `θ_V: [     °] θ_H: [     °]` |
| **T3 True Datum Intersection $P_{\text{datum}}^*$ (`px`)** | N/A | N/A | `(       ,        )` |
| **T3 Image-Axis Intersection $P_{\text{OST}} = (x_V, y_H)$ (`px`)** | N/A | N/A | `(       ,        )` |
| **T3 Stage-Rotation Discrepancy $\varepsilon_{\text{rot}} = \|P_{\text{OST}} - P_{\text{datum}}^*\|_2$** | N/A | N/A | `[                  px ]` |

---

## 4. Scenario `T1` — Counterbalanced 20-Trial Raw Record (`ABBA` Sequence)
- **Target**: `10` valid `U` (`OSNAP: OFF`) + `10` valid `A` (`OSNAP: ON [Center]`) trials on locked baseline circles `C1`, `C2`.

| Seq # | Assigned Mode (`U`/`A`) | Valid Trial # (`U1..10` / `A1..10`) | Start `(x0, y0)` (`px`) | End `(x1, y1)` (`px`) | Measured $M_{\text{px}, i}$ (`px`) | Center Acq Residual $\|M_{\text{px},i} - D_{\text{datum,px}}\|$ (`px`) | Measured Physical $M_i$ ($\mu\text{m}$) | Time $t_i$ (`s`) | Audit `committed_geometry_id` & `winning_constraint` | Validity (`VALID` / `EXCL`) | Excl. Code (`EX-1..4`) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **1** | `U` | `U1` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **2** | `A` | `A1` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **3** | `A` | `A2` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **4** | `U` | `U2` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **5** | `A` | `A3` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **6** | `U` | `U3` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **7** | `U` | `U4` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **8** | `A` | `A4` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **9** | `U` | `U5` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **10** | `A` | `A5` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **11** | `A` | `A6` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **12** | `U` | `U6` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **13** | `U` | `U7` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **14** | `A` | `A7` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **15** | `A` | `A8` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **16** | `U` | `U8` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **17** | `A` | `A9` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **18** | `U` | `U9` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **19** | `U` | `U10` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **20** | `A` | `A10` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **R1** | `[ ]` | `[   ]` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **R2** | `[ ]` | `[   ]` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |

---

## 5. Scenario `T2` — Counterbalanced 20-Trial Raw Record (`ABBA` Sequence)
- **Target**: `10` valid `U` (`OSNAP: OFF, ORTHO: OFF`) + `10` valid `A` (`OSNAP: Endpoint + ORTHO: ON`) trials on locked baseline lines `Line A`, `Line B`.

| Seq # | Assigned Mode (`U`/`A`) | Valid Trial # (`U1..10` / `A1..10`) | Start `(x0, y0)` (`px`) | End `(x1, y1)` (`px`) | Axial Residual $r_H$ or $r_V$ (`px`) | Measured $M_{\text{px}, i}$ (`px`) | Measured Physical $M_i$ ($\mu\text{m}$) | Time $t_i$ (`s`) | Audit `committed_geometry_id` & `winning_constraint` | Validity (`VALID` / `EXCL`) | Excl. Code (`EX-1..4`) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **1** | `U` | `U1` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **2** | `A` | `A1` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **3** | `A` | `A2` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **4** | `U` | `U2` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **5** | `A` | `A3` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **6** | `U` | `U3` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **7** | `U` | `U4` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **8** | `A` | `A4` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **9** | `U` | `U5` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **10** | `A` | `A5` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **11** | `A` | `A6` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **12** | `U` | `U6` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **13** | `U` | `U7` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **14** | `A` | `A7` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **15** | `A` | `A8` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **16** | `U` | `U8` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **17** | `A` | `A9` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **18** | `U` | `U9` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **19** | `U` | `U10` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **20** | `A` | `A10` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **R1** | `[ ]` | `[   ]` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **R2** | `[ ]` | `[   ]` | `[          ]` | `[          ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |

---

## 6. Scenario `T3` — Counterbalanced 20-Trial Raw Record (`ABBA` Sequence)
- **Target**: `10` valid `U` (`OSNAP: OFF, OST: OFF`) + `10` valid `A` (`OST: INT` from locked `Line V` & `Line H`) trials measured to locked fiducial `Point F`.

| Seq # | Assigned Mode (`U`/`A`) | Valid Trial # (`U1..10` / `A1..10`) | Placed Corner `(x_i, y_i)` (`px`) | Corner Residual $\varepsilon_{\text{corner},i}$ vs $(x_V, y_H)$ (`px`) | Measured $M_{\text{px}, i}$ (`px`) | Measured Physical $M_i$ ($\mu\text{m}$) | Time $t_i$ (`s`) | Audit `committed_geometry_id` & `winning_constraint` | Validity (`VALID` / `EXCL`) | Excl. Code (`EX-1..4`) |
|---|---|---|---|---|---|---|---|---|---|---|
| **1** | `U` | `U1` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **2** | `A` | `A1` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **3** | `A` | `A2` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **4** | `U` | `U2` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **5** | `A` | `A3` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **6** | `U` | `U3` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **7** | `U` | `U4` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **8** | `A` | `A4` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **9** | `U` | `U5` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **10** | `A` | `A5` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **11** | `A` | `A6` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **12** | `U` | `U6` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **13** | `U` | `U7` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **14** | `A` | `A7` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **15** | `A` | `A8` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **16** | `U` | `U8` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **17** | `A` | `A9` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **18** | `U` | `U9` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **19** | `U` | `U10` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **20** | `A` | `A10` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **R1** | `[ ]` | `[   ]` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |
| **R2** | `[ ]` | `[   ]` | `[            ]` | `[        ]` | `[        ]` | `[        ]` | `[     ]` | `[                ]` | `[      ]` | `[    ]` |

---

## 7. Excluded Trials Audit Log (Task 4 & Task 8)
*Every trial marked `EXCL` in Sections 4–6 must be logged below with its exclusion code (`EX-1..4`), detailed justification, and replacement sequence number.*

| Scenario (`T1`/`T2`/`T3`) | Original Seq # | Mode (`U`/`A`) | Raw Measured Value (`px` / $\mu\text{m}$) | Exclusion Code (`EX-1..4`) | Detailed Procedural Justification | Replacement Seq # |
|---|---|---|---|---|---|---|
| `[                      ]` | `[          ]` | `[          ]` | `[                            ]` | `[              ]` | `[                              ]` | `[              ]` |
