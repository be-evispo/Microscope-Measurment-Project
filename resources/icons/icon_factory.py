"""Technical SVG icon generator and QIcon provider for MicroMeasure.

Generates crisp, uniform 20x20 technical vector SVG icons on disk and loads
them as QIcons so the interface has consistent industrial iconography.
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from app.constants import ICONS_DIR

SVG_TEMPLATES: dict[str, str] = {
    "open": '<path d="M3 6h6l2 2h10v10H3V6z" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>',
    "save": '<path d="M4 4h13l3 3v13H4V4zm3 0v5h9V4M7 13h10v7H7v-7z" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>',
    "camera": '<rect x="3" y="6" width="18" height="13" rx="2" fill="none" stroke="{color}" stroke-width="1.8"/><circle cx="12" cy="12.5" r="3.5" fill="none" stroke="{color}" stroke-width="1.8"/><path d="M8 6l1.5-2h5L16 6" fill="none" stroke="{color}" stroke-width="1.8"/>',
    "stream_start": '<polygon points="7,5 19,12 7,19" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>',
    "stream_stop": '<rect x="6" y="6" width="12" height="12" fill="none" stroke="{color}" stroke-width="1.8"/>',
    "snapshot": '<circle cx="12" cy="12" r="8" fill="none" stroke="{color}" stroke-width="1.8"/><circle cx="12" cy="12" r="3" fill="{color}"/>',
    "zoom_in": '<circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="{color}" stroke-width="1.8"/><line x1="15.5" y1="15.5" x2="20" y2="20" stroke="{color}" stroke-width="1.8"/><line x1="10.5" y1="7.5" x2="10.5" y2="13.5" stroke="{color}" stroke-width="1.8"/><line x1="7.5" y1="10.5" x2="13.5" y2="10.5" stroke="{color}" stroke-width="1.8"/>',
    "zoom_out": '<circle cx="10.5" cy="10.5" r="6.5" fill="none" stroke="{color}" stroke-width="1.8"/><line x1="15.5" y1="15.5" x2="20" y2="20" stroke="{color}" stroke-width="1.8"/><line x1="7.5" y1="10.5" x2="13.5" y2="10.5" stroke="{color}" stroke-width="1.8"/>',
    "zoom_fit": '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" fill="none" stroke="{color}" stroke-width="1.8"/>',
    "zoom_100": '<rect x="3" y="5" width="18" height="14" rx="2" fill="none" stroke="{color}" stroke-width="1.8"/><text x="6" y="15" font-family="Segoe UI, sans-serif" font-size="8" font-weight="bold" fill="{color}">1:1</text>',
    "select": '<polygon points="6,4 6,18 10,14 13,20 15,19 12,13 17,13" fill="none" stroke="{color}" stroke-width="1.6" stroke-linejoin="round"/>',
    "pan": '<path d="M12 3v18M3 12h18M12 3l-2.5 2.5M12 3l2.5 2.5M12 21l-2.5-2.5M12 21l2.5-2.5" fill="none" stroke="{color}" stroke-width="1.7"/>',
    "crosshair": '<circle cx="12" cy="12" r="6" fill="none" stroke="{color}" stroke-width="1.6"/><line x1="12" y1="2" x2="12" y2="22" stroke="{color}" stroke-width="1.6"/><line x1="2" y1="12" x2="22" y2="12" stroke="{color}" stroke-width="1.6"/>',
    "grid": '<rect x="3" y="3" width="18" height="18" fill="none" stroke="{color}" stroke-width="1.6"/><line x1="9" y1="3" x2="9" y2="21" stroke="{color}" stroke-width="1.2"/><line x1="15" y1="3" x2="15" y2="21" stroke="{color}" stroke-width="1.2"/><line x1="3" y1="9" x2="21" y2="9" stroke="{color}" stroke-width="1.2"/><line x1="3" y1="15" x2="21" y2="15" stroke="{color}" stroke-width="1.2"/>',
    "point": '<circle cx="12" cy="12" r="2.5" fill="{color}"/><line x1="12" y1="5" x2="12" y2="8" stroke="{color}" stroke-width="1.6"/><line x1="12" y1="16" x2="12" y2="19" stroke="{color}" stroke-width="1.6"/><line x1="5" y1="12" x2="8" y2="12" stroke="{color}" stroke-width="1.6"/><line x1="16" y1="12" x2="19" y2="12" stroke="{color}" stroke-width="1.6"/>',
    "distance": '<line x1="5" y1="19" x2="19" y2="5" stroke="{color}" stroke-width="1.8"/><circle cx="5" cy="19" r="2.2" fill="{color}"/><circle cx="19" cy="5" r="2.2" fill="{color}"/>',
    "polyline": '<polyline points="4,18 9,8 15,14 20,5" fill="none" stroke="{color}" stroke-width="1.8"/><circle cx="4" cy="18" r="2" fill="{color}"/><circle cx="9" cy="8" r="2" fill="{color}"/><circle cx="15" cy="14" r="2" fill="{color}"/><circle cx="20" cy="5" r="2" fill="{color}"/>',
    "horizontal_distance": '<line x1="4" y1="12" x2="20" y2="12" stroke="{color}" stroke-width="1.8"/><line x1="4" y1="7" x2="4" y2="17" stroke="{color}" stroke-width="1.8"/><line x1="20" y1="7" x2="20" y2="17" stroke="{color}" stroke-width="1.8"/>',
    "vertical_distance": '<line x1="12" y1="4" x2="12" y2="20" stroke="{color}" stroke-width="1.8"/><line x1="7" y1="4" x2="17" y2="4" stroke="{color}" stroke-width="1.8"/><line x1="7" y1="20" x2="17" y2="20" stroke="{color}" stroke-width="1.8"/>',
    "parallel_line": '<line x1="4" y1="8" x2="20" y2="8" stroke="{color}" stroke-width="1.8"/><line x1="4" y1="16" x2="20" y2="16" stroke="{color}" stroke-width="1.8"/><line x1="12" y1="8" x2="12" y2="16" stroke="{color}" stroke-width="1.4" stroke-dasharray="2,2"/>',
    "angle": '<polyline points="19,6 6,18 20,18" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/><path d="M13 18 A7 7 0 0 0 11 13.2" fill="none" stroke="{color}" stroke-width="1.5"/>',
    "rectangle": '<rect x="4" y="6" width="16" height="12" fill="none" stroke="{color}" stroke-width="1.8"/>',
    "circle_center": '<circle cx="12" cy="12" r="7.5" fill="none" stroke="{color}" stroke-width="1.8"/><circle cx="12" cy="12" r="1.8" fill="{color}"/>',
    "circle_three_point": '<circle cx="12" cy="12" r="7.5" fill="none" stroke="{color}" stroke-width="1.6"/><circle cx="12" cy="4.5" r="2.2" fill="{color}"/><circle cx="5.5" cy="15.8" r="2.2" fill="{color}"/><circle cx="18.5" cy="15.8" r="2.2" fill="{color}"/>',
    "radius": '<circle cx="12" cy="12" r="7.5" fill="none" stroke="{color}" stroke-width="1.6"/><line x1="12" y1="12" x2="18.5" y2="8.2" stroke="{color}" stroke-width="1.8"/><circle cx="12" cy="12" r="1.8" fill="{color}"/>',
    "diameter": '<circle cx="12" cy="12" r="7.5" fill="none" stroke="{color}" stroke-width="1.6"/><line x1="5.5" y1="15.8" x2="18.5" y2="8.2" stroke="{color}" stroke-width="1.8"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="8.5" ry="5" fill="none" stroke="{color}" stroke-width="1.8"/>',
    "polygon": '<polygon points="12,4 20,9 17,19 7,19 4,9" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round"/>',
    "arc": '<path d="M5 17 A8 8 0 0 1 19 17" fill="none" stroke="{color}" stroke-width="1.8"/><circle cx="5" cy="17" r="2" fill="{color}"/><circle cx="12" cy="9" r="2" fill="{color}"/><circle cx="19" cy="17" r="2" fill="{color}"/>',
    "freehand_area": '<path d="M6 15 C4 10, 9 5, 14 7 C19 9, 20 15, 15 18 C11 20, 7 18, 6 15 Z" fill="none" stroke="{color}" stroke-width="1.8"/>',
    "calibrate": '<rect x="3" y="8" width="18" height="8" rx="1" fill="none" stroke="{color}" stroke-width="1.8"/><line x1="7" y1="8" x2="7" y2="12" stroke="{color}" stroke-width="1.5"/><line x1="12" y1="8" x2="12" y2="13.5" stroke="{color}" stroke-width="1.5"/><line x1="17" y1="8" x2="17" y2="12" stroke="{color}" stroke-width="1.5"/>',
    "detect": '<circle cx="12" cy="12" r="7" fill="none" stroke="{color}" stroke-width="1.6" stroke-dasharray="3,2"/><circle cx="12" cy="12" r="2.5" fill="{color}"/>',
    "compare": '<rect x="3" y="5" width="10" height="14" fill="none" stroke="{color}" stroke-width="1.6"/><rect x="11" y="5" width="10" height="14" fill="none" stroke="{color}" stroke-width="1.6"/>',
    "crop": '<path d="M7 3v14h14M3 7h14v14" fill="none" stroke="{color}" stroke-width="1.8"/>',
    "rotate": '<path d="M18 8A7 7 0 1 0 19 13" fill="none" stroke="{color}" stroke-width="1.8"/><polyline points="18,4 18,8 14,8" fill="none" stroke="{color}" stroke-width="1.8"/>',
    "flip_h": '<polygon points="4,6 10,12 4,18" fill="none" stroke="{color}" stroke-width="1.6"/><polygon points="20,6 14,12 20,18" fill="none" stroke="{color}" stroke-width="1.6"/><line x1="12" y1="4" x2="12" y2="20" stroke="{color}" stroke-width="1.4" stroke-dasharray="2,2"/>',
    "flip_v": '<polygon points="6,4 12,10 18,4" fill="none" stroke="{color}" stroke-width="1.6"/><polygon points="6,20 12,14 18,20" fill="none" stroke="{color}" stroke-width="1.6"/><line x1="4" y1="12" x2="20" y2="12" stroke="{color}" stroke-width="1.4" stroke-dasharray="2,2"/>',
    "clear": '<line x1="6" y1="6" x2="18" y2="18" stroke="{color}" stroke-width="1.8"/><line x1="18" y1="6" x2="6" y2="18" stroke="{color}" stroke-width="1.8"/>',
    "export_excel": '<rect x="4" y="3" width="16" height="18" rx="1.5" fill="none" stroke="{color}" stroke-width="1.7"/><path d="M9 9l6 6M15 9l-6 6" stroke="{color}" stroke-width="1.7"/>',
    "export_pdf": '<rect x="4" y="3" width="16" height="18" rx="1.5" fill="none" stroke="{color}" stroke-width="1.7"/><line x1="8" y1="9" x2="16" y2="9" stroke="{color}" stroke-width="1.6"/><line x1="8" y1="13" x2="16" y2="13" stroke="{color}" stroke-width="1.6"/><line x1="8" y1="17" x2="13" y2="17" stroke="{color}" stroke-width="1.6"/>',
}


def build_svg_document(name: str, color: str = "#2A323D") -> str:
    """Return a complete 24x24 SVG string for the named icon."""
    body = SVG_TEMPLATES.get(name, SVG_TEMPLATES["point"]).format(color=color)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        'width="24" height="24">'
        f"{body}</svg>"
    )


def ensure_svg_assets_on_disk(target_dir: Path | None = None) -> None:
    """Write all vector icon SVG files to resources/icons/ if missing."""
    out_dir = target_dir or ICONS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    for icon_name in SVG_TEMPLATES:
        svg_path = out_dir / f"{icon_name}.svg"
        if not svg_path.exists():
            svg_path.write_text(build_svg_document(icon_name), encoding="utf-8")


def get_icon(name: str, color: str = "#252C37", size: int = 20) -> QIcon:
    """Render an SVG template to a high-DPI QIcon."""
    svg_text = build_svg_document(name, color=color)
    renderer = QSvgRenderer(QByteArray(svg_text.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill( QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)
