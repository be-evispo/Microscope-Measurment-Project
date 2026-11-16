# MicroMeasure v1.0.0

**Universal Digital Microscope Measurement & Image Analysis Software**

MicroMeasure is a professional Windows desktop application for USB digital microscopes and microscope cameras, inspired by industrial instrumentation platforms such as INSIZE ISM-PRO. It is architected with a strict separation between its PySide6 GUI, floating-point image-space geometry engine, physical calibration engine, OpenCV computer vision pipeline, image comparison/registration suite, SQLite + SQLAlchemy 2.x persistence layer, and OpenPyXL / ReportLab reporting exporters.

---

## 1. Key Capabilities

1. **USB Microscope Camera Integration (`core/camera/`, `features/camera/`)**:
   - Multi-backend discovery (`DirectShow`, `Media Foundation`, `Auto`), connection, disconnection, reconnection, and camera switching.
   - Threaded `CameraCaptureThread` live video streaming with rolling FPS telemetry and automatic hardware disconnection detection.
   - Hardware capability probing and interactive `CameraSettingsDialog` (Brightness, Contrast, Exposure, Gain, Focus, White Balance, Saturation, Sharpness) plus full-resolution snapshot capture.
2. **Non-Destructive Image Management (`core/imaging/`, `features/image_viewer/`)**:
   - Three-buffer architecture (`original_image`, `transformed_image`, `processed_image`) preserving the immutable source image at all times.
   - Unicode-safe file I/O for `.png`, `.jpg`, `.jpeg`, `.bmp`, `.tif`, and `.tiff` with recent files menu.
   - Interactive `CropDialog`, 90° CW/CCW/180° rotation, horizontal/vertical flip, and non-cumulative Brightness, Contrast, Sharpening, and Grayscale adjustments with one-click `Reset Image to Original`.
3. **16-Tool Geometric Measurement Engine (`core/measurement/`, `features/measurement/`)**:
   - **Basic Linear & Angular**: `Point (X,Y)`, `Distance`, `Polyline`, `Horizontal Distance`, `Vertical Distance`, `Parallel Line Distance`, `Three-Point Angle`.
   - **2D Geometric & Area**: `Rectangle`, `Circle (Center-Radius)`, `Three-Point Circle`, `Radius`, `Diameter`, `Ellipse`, `Polygon Area` (Shoelace), `Circular Arc`, `Freehand Area`.
   - All measurements are stored in floating-point original image coordinates (`Point2D`) and remain invariant under viewport zoom and pan.
   - Interactive vertex handle dragging, whole-measurement translation, label/notes editing, custom colors, visibility toggles, and multi-level Undo/Redo.
4. **Hybrid Physical Calibration, Magnifier & Digital Reticle (`core/calibration/`, `features/calibration/`)**:
   - Exact isotropic & anisotropic X/Y scale calculation ($\text{Scale} = \frac{\text{Reference Physical Distance}}{\text{Measured Pixel Distance}}$) across `px`, `µm`, `mm`, `cm`, `in`, and `mil`, plus `2×3` affine / `3×3` projective spatial calibration.
   - Real-time cursor-following `CalibrationMagnifierPanel` (`2×`–`15×` ROI zoom with non-destructive Sobel edge boost, sharpening, brightness, and contrast).
   - `MultiReferenceDetector` (stage micrometer ticks & 2D dot grids with Median/MAD + RANSAC outlier rejection), `WorkingDistanceCalibrationCurve` (monotone PCHIP interpolation), `OpticalConfigurationManager` fingerprinting, and non-destructive `DigitalReticleRenderer` (`Crosshair`, `Horizontal/Vertical Ruler`, `Cartesian Grid`, `Full Reticle`).
   - Immutable `CalibrationSnapshot` provenance on every `MeasurementRecord` and append-only SQLite calibration history.
5. **Automatic Shape & Edge Detection (`core/detection/`, `features/auto_detection/`)**:
   - 7 edge/segmentation modes (`Canny`, `Sobel`, `Laplacian`, `Binary Threshold`, `Otsu`, `Adaptive Mean`, `Adaptive Gaussian`).
   - `HoughCircles` circle detector, Probabilistic & Standard `HoughLines` detector, `ContourDetector`, and `ObjectCounter` (`Connected Components` and `Contour Based`).
   - Non-destructive candidate preview overlays and `DetectionCandidateReviewDialog` to confirm selected detections into calibrated `MeasurementRecord` items.
6. **Image Comparison & Registration (`core/comparison/`, `features/comparison/`)**:
   - Synchronized dual-pane **Side-by-Side View**, **Alpha Overlay Blend Mode** ($0\%–100\%$), and **Pixel Difference Heatmap** (`Threshold Highlight`, `Jet Heatmap`, `Absolute Grayscale`).
   - Reproducible manual 2D similarity registration ($\Delta X, \Delta Y, \Delta \theta, \text{Scale}$) and automated **ORB + RANSAC** feature-based registration.
7. **SQLite Project Database (`database/`, `features/project_manager/`)**:
   - SQLAlchemy 2.x ORM models (`ProjectModel`, `ImageRecordModel`, `MeasurementRecordModel`, `CalibrationProfileModel`, `ApplicationSettingModel`) and CRUD repositories.
   - `NewProjectDialog` and `ProjectManagerDialog` for saving and restoring complete inspection sessions.
8. **Metrology Reporting & Export (`exports/`, `features/reporting/`)**:
   - **Annotated Image Exporter**: Full-resolution overlay and scale-bar rendering (`.png`, `.jpg`, `.bmp`, `.tiff`).
   - **Excel Workbook Exporter (`.xlsx`)**: 2-sheet OpenPyXL workbook (`Measurement Results` and `Calibration & Metadata`) preserving floating-point numeric precision.
   - **PDF Inspection Report Generator (`.pdf`)**: Printable A4 ReportLab report with optical calibration summary, embedded annotated image, measurement table, and inspector remarks.

---

## 2. Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python 3.12+ (Verified on Python 3.14.3) |
| Desktop GUI | PySide6 (Qt6) |
| Image Processing | OpenCV (`opencv-python`) |
| Numerical Computation | NumPy |
| Data Visualization | Matplotlib |
| Database & ORM | SQLite + SQLAlchemy 2.x |
| Excel Export | OpenPyXL |
| PDF Generation | ReportLab |
| Configuration | JSON (`data/config.json`) |
| Testing | Pytest (132 automated tests) |
| Packaging | PyInstaller (`MicroMeasure.spec`) |

---

## 3. Setup, Execution, Testing, & Packaging

### 3.1 Launch From Source (`.venv`)

```powershell
# Install dependencies into the project virtual environment
.\.venv\Scripts\pip.exe install -r requirements.txt

# Launch MicroMeasure Desktop Application
.\.venv\Scripts\python.exe main.py
```

### 3.2 Run Automated Tests & Smoke Verification

```powershell
# Run the complete 132-test Pytest suite
.\.venv\Scripts\pytest.exe

# Run automated non-blocking GUI launch & shutdown smoke test
.\.venv\Scripts\python.exe main.py --smoke-test
```

### 3.3 Build Standalone Windows Executable (`PyInstaller`)

```powershell
.\.venv\Scripts\pyinstaller.exe MicroMeasure.spec --noconfirm
```

The packaged Windows application is output to `dist\MicroMeasure\MicroMeasure.exe`.

---

## 4. Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+N` | New Inspection Project (SQLite) |
| `Ctrl+Shift+O` | Open / Manage Inspection Projects (SQLite) |
| `Ctrl+Alt+S` | Save Workspace to Active Project |
| `Ctrl+O` | Open Image File |
| `Ctrl+S` | Save Active Image |
| `Ctrl+Shift+S` | Save Processed Image As... |
| `Ctrl+R` | Load Synthetic Stage Micrometer Reticle |
| `Ctrl+Z` / `Ctrl+Y` | Undo / Redo Measurement Action |
| `Ctrl++` / `Ctrl+-` | Zoom In / Zoom Out |
| `Ctrl+0` | Fit Image to Viewport |
| `Ctrl+1` | Actual Pixel Size (`1:1` / `100%`) |
| `F5` | Detect USB Microscope Cameras |
| `F6` / `F7` | Start / Stop Live Video Stream |
| `F8` | Capture Snapshot Frame |
| `Delete` / `Backspace` | Delete Selected Measurement |
| `Enter` / Right-Click | Finish Multi-Point Polyline / Polygon Draft |
| `Esc` | Cancel Active Measurement Draft |

---

## 5. Metrology & Measurement Accuracy Disclaimer

MicroMeasure distinguishes strictly between:
1. **Uncalibrated Pixel Measurements (`px`)**
2. **Calibrated Physical Measurements (`µm`, `mm`, `cm`, `in`, `mil`)**
3. **Automated Image-Derived Detections**

Physical measurements are estimates derived from user-supplied reference calibration and are subject to optical distortion, camera sensor resolution, lens aberration, perspective error, and edge quantization. They are not automatically equivalent to accredited traceable metrology results without independent validation.
