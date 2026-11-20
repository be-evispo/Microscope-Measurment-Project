"""Application-wide constants, enumerations, and default specifications."""

from __future__ import annotations

from enum import Enum, StrEnum
from pathlib import Path
import sys

APP_NAME: str = "MicroMeasure"
APP_SUBTITLE: str = "Universal Digital Microscope Measurement & Image Analysis Platform"
APP_VERSION: str = "1.0.0"
ORGANIZATION_NAME: str = "MicroMeasure Metrology Systems"
ORGANIZATION_DOMAIN: str = "micromeasure.local"

if getattr(sys, "frozen", False):
    _BUNDLE_DIR: Path = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    ROOT_DIR: Path = Path(sys.executable).resolve().parent
else:
    _BUNDLE_DIR = Path(__file__).resolve().parent.parent
    ROOT_DIR = _BUNDLE_DIR

RESOURCES_DIR: Path = _BUNDLE_DIR / "resources"
ICONS_DIR: Path = RESOURCES_DIR / "icons"
STYLES_DIR: Path = RESOURCES_DIR / "styles"
IMAGES_DIR: Path = RESOURCES_DIR / "images"
DEFAULT_DATA_DIR: Path = ROOT_DIR / "data"
DEFAULT_DB_PATH: Path = DEFAULT_DATA_DIR / "micromeasure.db"
DEFAULT_CONFIG_PATH: Path = DEFAULT_DATA_DIR / "config.json"
DEFAULT_LOG_DIR: Path = DEFAULT_DATA_DIR / "logs"

SUPPORTED_IMAGE_EXTENSIONS: tuple[str, ...] = (
    ".jpg",
    ".jpeg",
    ".png",
    ".bmp",
    ".tif",
    ".tiff",
)

IMAGE_FILE_FILTER: str = (
    "Microscope Images (*.png *.jpg *.jpeg *.bmp *.tif *.tiff);;"
    "PNG Images (*.png);;"
    "JPEG Images (*.jpg *.jpeg);;"
    "Bitmap Images (*.bmp);;"
    "TIFF Images (*.tif *.tiff);;"
    "All Files (*.*)"
)


class MeasurementUnit(StrEnum):
    """Supported measurement units for pixel and calibrated physical measurements."""

    PIXEL = "px"
    MICROMETER = "µm"
    MILLIMETER = "mm"
    CENTIMETER = "cm"
    INCH = "in"
    MIL = "mil"


UNIT_TO_MM_FACTOR: dict[MeasurementUnit, float] = {
    MeasurementUnit.MICROMETER: 0.001,
    MeasurementUnit.MILLIMETER: 1.0,
    MeasurementUnit.CENTIMETER: 10.0,
    MeasurementUnit.INCH: 25.4,
    MeasurementUnit.MIL: 0.0254,
}


class MeasurementToolType(StrEnum):
    """Enumeration of interactive viewport and measurement tools."""

    SELECT = "select"
    PAN = "pan"
    CALIBRATE = "calibrate"
    POINT = "point"
    DISTANCE = "distance"
    POLYLINE = "polyline"
    HORIZONTAL_DISTANCE = "horizontal_distance"
    VERTICAL_DISTANCE = "vertical_distance"
    PARALLEL_LINE = "parallel_line"
    ANGLE = "angle"
    RECTANGLE = "rectangle"
    CIRCLE_CENTER = "circle_center"
    CIRCLE_THREE_POINT = "circle_three_point"
    RADIUS = "radius"
    DIAMETER = "diameter"
    ELLIPSE = "ellipse"
    POLYGON = "polygon"
    ARC = "arc"
    FREEHAND_AREA = "freehand_area"


SNAP_ENABLED_MEASUREMENT_TOOLS: frozenset[MeasurementToolType] = frozenset(
    {
        MeasurementToolType.POINT,
        MeasurementToolType.DISTANCE,
        MeasurementToolType.HORIZONTAL_DISTANCE,
        MeasurementToolType.VERTICAL_DISTANCE,
        MeasurementToolType.RECTANGLE,
        MeasurementToolType.ELLIPSE,
        MeasurementToolType.CIRCLE_CENTER,
        MeasurementToolType.RADIUS,
        MeasurementToolType.DIAMETER,
        MeasurementToolType.ANGLE,
        MeasurementToolType.PARALLEL_LINE,
        MeasurementToolType.CIRCLE_THREE_POINT,
        MeasurementToolType.ARC,
        MeasurementToolType.POLYLINE,
        MeasurementToolType.POLYGON,
        MeasurementToolType.CALIBRATE,
    }
)


class DetectionMethod(StrEnum):
    """Automated computer vision detection methods."""

    CANNY_EDGE = "canny_edge"
    SOBEL_EDGE = "sobel_edge"
    LAPLACIAN_EDGE = "laplacian_edge"
    THRESHOLD_SEGMENT = "threshold_segment"
    HOUGH_CIRCLE = "hough_circle"
    HOUGH_LINE = "hough_line"
    CONTOUR_DETECT = "contour_detect"
    OBJECT_COUNT = "object_count"


class ComparisonMode(StrEnum):
    """Image comparison operating modes."""

    NONE = "none"
    SIDE_BY_SIDE = "side_by_side"
    OVERLAY = "overlay"
    DIFFERENCE = "difference"


class CameraState(Enum):
    """Lifecycle states of a USB microscope camera connection."""

    DISCONNECTED = "Disconnected"
    CONNECTING = "Connecting"
    CONNECTED = "Connected"
    STREAMING = "Streaming"
    ERROR = "Error"


class Palette:
    """Industrial engineering UI color specification (ISM-PRO inspired)."""

    MAIN_BG = "#E6E8EB"
    PANEL_BG = "#F3F4F6"
    TOOLBAR_BG = "#F8F9FA"
    BORDER = "#C4C9D0"
    BORDER_DARK = "#9AA1AC"
    TEXT_PRIMARY = "#1E232A"
    TEXT_SECONDARY = "#4F5865"
    TEXT_MUTED = "#76808F"

    VIEWPORT_BG = "#1E2024"
    VIEWPORT_GRID = "#2A2D32"
    VIEWPORT_RULER_BG = "#25282E"
    VIEWPORT_RULER_TEXT = "#A8B0BC"
    VIEWPORT_CROSSHAIR = "#00B4D8"

    ACCENT_PRIMARY = "#0066CC"
    ACCENT_HOVER = "#0052A3"
    ACCENT_ACTIVE = "#003D7A"
    ACCENT_SOFT = "#D6E6F7"

    OVERLAY_DEFAULT = "#00E5FF"
    OVERLAY_SELECTED = "#FFD166"
    OVERLAY_PREVIEW = "#FF9F1C"
    OVERLAY_CALIBRATION = "#06D6A0"

    STATUS_OK = "#198754"
    STATUS_WARNING = "#D97706"
    STATUS_ERROR = "#DC2626"
