"""Image Viewer & Management Controller binding ImageManager, Viewport, and UI controls."""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QFileDialog, QMessageBox, QWidget

from app.configuration import ConfigurationManager
from app.constants import IMAGE_FILE_FILTER
from core.camera.camera_manager import CameraManager
from core.imaging.image_manager import ImageIOError, ImageManager
from core.imaging.image_metadata import ImageMetadata
from core.imaging.image_transform import RotationAngle
from core.measurement.measurement_engine import MeasurementEngine
from ui.dialogs.crop_dialog import CropDialog
from ui.left_toolbar import LeftToolbarPanel
from ui.menu_bar import MicroscopeMenuBar
from ui.results_panel import MeasurementResultsPanel
from ui.status_bar import MicroscopeStatusBar
from ui.viewport import MicroscopeViewport, generate_reference_reticle_image

logger = logging.getLogger(__name__)


class ImageController(QObject):
    """Coordinates non-destructive image file I/O, geometric transforms, and filter adjustments."""

    image_changed = Signal(object)

    def __init__(
        self,
        image_manager: ImageManager,
        measurement_engine: MeasurementEngine,
        camera_manager: CameraManager,
        config_manager: ConfigurationManager,
        viewport: MicroscopeViewport,
        left_toolbar: LeftToolbarPanel,
        menu_bar: MicroscopeMenuBar,
        results_panel: MeasurementResultsPanel,
        status_bar: MicroscopeStatusBar,
        parent_window: QWidget | None = None,
    ) -> None:
        super().__init__(parent_window)
        self.image_manager = image_manager
        self.measurement_engine = measurement_engine
        self.camera_manager = camera_manager
        self.config_manager = config_manager
        self.viewport = viewport
        self.left_toolbar = left_toolbar
        self.menu_bar = menu_bar
        self.results_panel = results_panel
        self.status_bar = status_bar
        self.parent_window = parent_window

        # Seed ImageManager with the initial synthetic reticle loaded in the viewport
        self._load_reticle_into_manager(fit=False)
        self.menu_bar.update_recent_images(self.config_manager.config.recent_images)
        self._connect_signals()

    def _connect_signals(self) -> None:
        # File I/O
        self.left_toolbar.open_image_requested.connect(self.open_image_dialog)
        self.menu_bar.open_image_requested.connect(self.open_image_dialog)
        self.menu_bar.open_recent_image_requested.connect(self.open_image_from_path)

        self.left_toolbar.save_image_requested.connect(self.save_image)
        self.menu_bar.save_image_requested.connect(self.save_image)

        self.left_toolbar.save_image_as_requested.connect(lambda: self.save_image_as_dialog(save_processed=True))
        self.menu_bar.save_image_as_requested.connect(lambda: self.save_image_as_dialog(save_processed=True))
        self.menu_bar.save_original_image_as_requested.connect(
            lambda: self.save_image_as_dialog(save_processed=False)
        )

        # Synthetic Reticle & Clear
        self.left_toolbar.load_reticle_requested.connect(self.load_reference_reticle)
        self.menu_bar.load_reticle_requested.connect(self.load_reference_reticle)
        self.left_toolbar.clear_viewport_requested.connect(self.clear_image)
        self.menu_bar.clear_viewport_requested.connect(self.clear_image)

        # Geometric Transformations
        self.left_toolbar.crop_requested.connect(self.open_crop_dialog)
        self.menu_bar.crop_requested.connect(self.open_crop_dialog)

        self.left_toolbar.rotate_cw_requested.connect(lambda: self.rotate_image(RotationAngle.ROTATE_90_CW))
        self.menu_bar.rotate_cw_requested.connect(lambda: self.rotate_image(RotationAngle.ROTATE_90_CW))

        self.left_toolbar.rotate_ccw_requested.connect(lambda: self.rotate_image(RotationAngle.ROTATE_90_CCW))
        self.menu_bar.rotate_ccw_requested.connect(lambda: self.rotate_image(RotationAngle.ROTATE_90_CCW))

        self.left_toolbar.rotate_180_requested.connect(lambda: self.rotate_image(RotationAngle.ROTATE_180))
        self.menu_bar.rotate_180_requested.connect(lambda: self.rotate_image(RotationAngle.ROTATE_180))

        self.left_toolbar.flip_h_requested.connect(self.flip_horizontal)
        self.menu_bar.flip_h_requested.connect(self.flip_horizontal)

        self.left_toolbar.flip_v_requested.connect(self.flip_vertical)
        self.menu_bar.flip_v_requested.connect(self.flip_vertical)

        # Non-Destructive Enhancements & Reset
        self.left_toolbar.brightness_changed.connect(self.set_brightness)
        self.left_toolbar.contrast_changed.connect(self.set_contrast)
        self.left_toolbar.sharpen_changed.connect(self.set_sharpen)
        self.left_toolbar.grayscale_toggled.connect(self.set_grayscale)

        self.left_toolbar.reset_image_requested.connect(self.reset_to_original)
        self.menu_bar.reset_image_requested.connect(self.reset_to_original)

    # ------------------------------------------------------------------
    # File Operations
    # ------------------------------------------------------------------

    def open_image_dialog(self) -> None:
        """Prompt user to select an image file and open it."""
        path_str, _ = QFileDialog.getOpenFileName(
            self.parent_window,
            "Open Microscope Image",
            "",
            IMAGE_FILE_FILTER,
        )
        if path_str:
            self.open_image_from_path(path_str)

    def open_image_from_path(self, file_path: str | Path) -> bool:
        """Open an image from a disk path into ImageManager and display it in Viewport."""
        if not self._confirm_geometry_change_if_measurements_exist("opening a new image"):
            return False

        if self.camera_manager.is_streaming:
            self.camera_manager.stop_streaming()

        try:
            img, meta = self.image_manager.open_image(file_path)
        except ImageIOError as exc:
            self._show_error("Open Image Failed", str(exc))
            return False

        self.measurement_engine.clear_all()
        self.results_panel.populate_records([])
        self.viewport.set_measurements([])

        self.left_toolbar.sync_processing_controls(self.image_manager.processing_params)
        self.viewport.set_image(img, fit=True)
        self.status_bar.update_resolution(meta.width, meta.height)

        self.config_manager.config.add_recent_image(file_path)
        self.config_manager.save()
        self.menu_bar.update_recent_images(self.config_manager.config.recent_images)

        self.status_bar.showMessage(
            f"Loaded image '{meta.filename}' ({meta.width} × {meta.height} px)."
        )
        self.image_changed.emit(meta)
        return True

    def save_image(self) -> bool:
        """Save the active image, prompting Save As if modified so original files are never silently overwritten."""
        if not self.image_manager.has_image:
            self._show_error("Save Image", "No image is currently loaded in the workspace.")
            return False

        meta = self.image_manager.metadata
        # If there is no existing file path, or if non-destructive modifications are active,
        # route through Save As to protect the original source image on disk.
        if meta is None or meta.file_path is None or self.image_manager.is_modified:
            return self.save_image_as_dialog(save_processed=True)

        try:
            saved_path = self.image_manager.save_image(meta.file_path, save_processed=True)
            self.status_bar.showMessage(f"Saved image to '{saved_path.name}'.")
            return True
        except ImageIOError as exc:
            self._show_error("Save Image Failed", str(exc))
            return False

    def save_image_as_dialog(self, save_processed: bool = True) -> bool:
        """Prompt user for a destination path and save either the processed or original image."""
        if not self.image_manager.has_image:
            self._show_error("Save Image As", "No image is currently loaded to save.")
            return False

        meta = self.image_manager.metadata
        default_name = "microscope_image.png"
        if meta is not None and meta.file_path is not None:
            stem = meta.file_path.stem
            suffix = meta.file_path.suffix or ".png"
            tag = "_processed" if (save_processed and self.image_manager.is_modified) else ""
            default_name = str(meta.file_path.with_name(f"{stem}{tag}{suffix}"))
        elif meta is not None and meta.filename:
            default_name = meta.filename

        title = (
            "Save Processed Microscope Image As"
            if save_processed
            else "Save Unmodified Original Image As"
        )
        dest_str, _ = QFileDialog.getSaveFileName(
            self.parent_window,
            title,
            default_name,
            IMAGE_FILE_FILTER,
        )
        if not dest_str:
            return False

        return self.save_image_to_path(dest_str, save_processed=save_processed)

    def save_image_to_path(self, destination: str | Path, save_processed: bool = True) -> bool:
        """Save image directly to the specified path."""
        try:
            saved_path = self.image_manager.save_image(
                destination,
                save_processed=save_processed,
                update_metadata_path=False,
            )
            self.config_manager.config.add_recent_image(saved_path)
            self.config_manager.save()
            self.menu_bar.update_recent_images(self.config_manager.config.recent_images)
            kind = "processed" if save_processed else "unmodified original"
            self.status_bar.showMessage(f"Saved {kind} image to '{saved_path.name}'.")
            return True
        except ImageIOError as exc:
            self._show_error("Save Image Failed", str(exc))
            return False

    def load_reference_reticle(self) -> None:
        """Load the synthetic calibration reticle into both ImageManager and Viewport."""
        if not self._confirm_geometry_change_if_measurements_exist("loading the reference reticle"):
            return
        if self.camera_manager.is_streaming:
            self.camera_manager.stop_streaming()
        self.measurement_engine.clear_all()
        self.results_panel.populate_records([])
        self.viewport.set_measurements([])
        self._load_reticle_into_manager(fit=True)
        self.status_bar.showMessage("Loaded synthetic stage micrometer calibration reticle (1280 × 800 px).")

    def clear_image(self) -> None:
        """Unload the viewport image."""
        if self.camera_manager.is_streaming:
            self.camera_manager.stop_streaming()
        self.viewport.clear_image()
        self.status_bar.update_resolution(0, 0)
        self.status_bar.showMessage("Viewport image unloaded.")
        self.image_changed.emit(None)

    def _load_reticle_into_manager(self, fit: bool = True) -> None:
        reticle = generate_reference_reticle_image(1280, 800)
        meta = ImageMetadata(
            filename="synthetic_reticle_1280x800.png",
            width=1280,
            height=800,
            channels=3,
            camera_identifier="Synthetic Reference Generator",
        )
        self.image_manager.set_source_image(reticle, meta)
        self.left_toolbar.sync_processing_controls(self.image_manager.processing_params)
        self.viewport.set_image(reticle, fit=fit)
        self.status_bar.update_resolution(1280, 800)
        self.image_changed.emit(meta)

    # ------------------------------------------------------------------
    # Geometric Transformations (Non-Destructive)
    # ------------------------------------------------------------------

    def open_crop_dialog(self) -> None:
        """Open the Crop dialog and apply the requested crop region."""
        if not self.image_manager.has_image:
            self._show_error("Crop Image", "No image is loaded to crop.")
            return

        w, h = self.image_manager.current_dimensions
        dlg = CropDialog(w, h, parent=self.parent_window)
        if dlg.exec() == CropDialog.DialogCode.Accepted:
            x, y, cw, ch = dlg.crop_parameters()
            self.crop_image(x, y, cw, ch)

    def crop_image(self, x: int, y: int, width: int, height: int) -> bool:
        """Crop the active image to (x, y, width, height) in image coordinates."""
        if not self.image_manager.has_image:
            return False
        if not self._confirm_geometry_change_if_measurements_exist("cropping the image"):
            return False

        try:
            result = self.image_manager.crop(x, y, width, height)
        except ValueError as exc:
            self._show_error("Invalid Crop Region", str(exc))
            return False

        self._clear_measurements_after_geometry_change()
        self.viewport.set_image(result, fit=True)
        w, h = self.image_manager.current_dimensions
        self.status_bar.update_resolution(w, h)
        self.status_bar.showMessage(f"Cropped image to {w} × {h} px (original preserved).")
        return True

    def rotate_image(self, angle: RotationAngle | int) -> bool:
        """Rotate the active image by 90° CW, 180°, or 90° CCW."""
        if not self.image_manager.has_image:
            return False
        if not self._confirm_geometry_change_if_measurements_exist("rotating the image"):
            return False

        result = self.image_manager.rotate(angle)
        self._clear_measurements_after_geometry_change()
        self.viewport.set_image(result, fit=True)
        w, h = self.image_manager.current_dimensions
        self.status_bar.update_resolution(w, h)
        self.status_bar.showMessage(f"Rotated image ({int(angle)}° CW); active size {w} × {h} px.")
        return True

    def flip_horizontal(self) -> bool:
        """Flip the active image horizontally."""
        if not self.image_manager.has_image:
            return False
        if not self._confirm_geometry_change_if_measurements_exist("flipping the image horizontally"):
            return False

        result = self.image_manager.flip_horizontal()
        self._clear_measurements_after_geometry_change()
        self.viewport.set_image(result, fit=False)
        self.status_bar.showMessage("Flipped image horizontally (original preserved).")
        return True

    def flip_vertical(self) -> bool:
        """Flip the active image vertically."""
        if not self.image_manager.has_image:
            return False
        if not self._confirm_geometry_change_if_measurements_exist("flipping the image vertically"):
            return False

        result = self.image_manager.flip_vertical()
        self._clear_measurements_after_geometry_change()
        self.viewport.set_image(result, fit=False)
        self.status_bar.showMessage("Flipped image vertically (original preserved).")
        return True

    # ------------------------------------------------------------------
    # Non-Destructive Enhancement Filters & Reset
    # ------------------------------------------------------------------

    def set_brightness(self, brightness: float) -> None:
        """Adjust image brightness [-100, +100] non-destructively."""
        if not self.image_manager.has_image:
            return
        result = self.image_manager.update_processing(brightness=brightness)
        self.viewport.set_image(result, fit=False)

    def set_contrast(self, contrast: float) -> None:
        """Adjust image contrast [0.20, 3.00] non-destructively."""
        if not self.image_manager.has_image:
            return
        result = self.image_manager.update_processing(contrast=contrast)
        self.viewport.set_image(result, fit=False)

    def set_sharpen(self, strength: float) -> None:
        """Adjust unsharp mask sharpening [0.00, 2.00] non-destructively."""
        if not self.image_manager.has_image:
            return
        result = self.image_manager.update_processing(sharpen_strength=strength)
        self.viewport.set_image(result, fit=False)

    def set_grayscale(self, enabled: bool) -> None:
        """Toggle non-destructive grayscale conversion."""
        if not self.image_manager.has_image:
            return
        result = self.image_manager.update_processing(grayscale=enabled)
        self.viewport.set_image(result, fit=False)

    def reset_to_original(self) -> bool:
        """Restore the unmodified original image and reset all enhancement sliders."""
        if not self.image_manager.has_image:
            return False
        had_geom_change = self.image_manager.is_geometrically_modified
        if had_geom_change and not self._confirm_geometry_change_if_measurements_exist(
            "resetting image geometry to original"
        ):
            return False

        restored = self.image_manager.reset_to_original()
        if restored is None:
            return False

        if had_geom_change:
            self._clear_measurements_after_geometry_change()

        self.left_toolbar.sync_processing_controls(self.image_manager.processing_params)
        self.viewport.set_image(restored, fit=had_geom_change)
        w, h = self.image_manager.current_dimensions
        self.status_bar.update_resolution(w, h)
        self.status_bar.showMessage(f"Restored original unmodified image ({w} × {h} px).")
        return True

    # ------------------------------------------------------------------
    # Internal Helpers
    # ------------------------------------------------------------------

    def _confirm_geometry_change_if_measurements_exist(self, action_desc: str) -> bool:
        """Warn user if active measurements exist before altering image geometry."""
        if not self.measurement_engine.records:
            return True
        if self.parent_window is None or not self.parent_window.isVisible():
            return True

        reply = QMessageBox.question(
            self.parent_window,
            "Active Measurements Present",
            f"Active measurements exist on the current image. Proceeding with {action_desc} "
            "will clear existing measurement overlays so coordinates are not misaligned.\n\n"
            "Do you want to continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return reply == QMessageBox.StandardButton.Yes

    def _clear_measurements_after_geometry_change(self) -> None:
        if self.measurement_engine.records:
            self.measurement_engine.clear_all()
            self.results_panel.populate_records([])
            self.viewport.set_measurements([])

    def _show_error(self, title: str, message: str) -> None:
        self.status_bar.showMessage(f"{title}: {message}")
        if self.parent_window is not None and self.parent_window.isVisible():
            QMessageBox.warning(self.parent_window, title, message)
