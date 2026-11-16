"""Unit and integration tests for Phase 3 — Image Management."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.constants import MeasurementToolType
from core.imaging.image_manager import ImageIOError, ImageManager
from core.imaging.image_metadata import ImageMetadata
from core.imaging.image_processor import ImageProcessingParameters, ImageProcessor
from core.imaging.image_transform import ImageTransform, RotationAngle
from core.measurement.coordinate_transform import Point2D
from core.measurement.measurement_models import MeasurementRecord


def create_patterned_image(width: int = 200, height: int = 120) -> np.ndarray:
    """Create a deterministic asymmetric color test image."""
    img = np.zeros((height, width, 3), dtype=np.uint8)
    # Top-left quadrant: Blue (200, 20, 20)
    img[: height // 2, : width // 2] = (200, 20, 20)
    # Top-right quadrant: Green (20, 200, 20)
    img[: height // 2, width // 2 :] = (20, 200, 20)
    # Bottom-left quadrant: Red (20, 20, 200)
    img[height // 2 :, : width // 2] = (20, 20, 200)
    # Bottom-right quadrant: White (240, 240, 240)
    img[height // 2 :, width // 2 :] = (240, 240, 240)
    return img


@pytest.mark.parametrize("ext", [".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"])
def test_open_and_save_all_supported_formats(tmp_path: Path, ext: str) -> None:
    mgr = ImageManager()
    sample = create_patterned_image(160, 100)
    meta = ImageMetadata(filename=f"test{ext}", width=160, height=100)
    mgr.set_source_image(sample, meta)

    out_file = tmp_path / f"microscope_sample_{ext[1:]}{ext}"
    saved_path = mgr.save_image(out_file, save_processed=True)
    assert saved_path.exists()

    mgr2 = ImageManager()
    loaded_img, loaded_meta = mgr2.open_image(saved_path)
    assert loaded_img.shape == (100, 160, 3)
    assert (loaded_meta.width, loaded_meta.height) == (160, 100)


def test_open_invalid_or_missing_file_raises(tmp_path: Path) -> None:
    mgr = ImageManager()
    with pytest.raises(ImageIOError, match="does not exist"):
        mgr.open_image(tmp_path / "missing.png")

    bad_ext = tmp_path / "document.txt"
    bad_ext.write_text("not an image", encoding="utf-8")
    with pytest.raises(ImageIOError, match="Unsupported image format"):
        mgr.open_image(bad_ext)

    corrupt_png = tmp_path / "corrupt.png"
    corrupt_png.write_bytes(b"corrupt binary payload")
    with pytest.raises(ImageIOError, match="could not be decoded"):
        mgr.open_image(corrupt_png)


def test_geometric_transforms_preserve_original_and_reset_cleanly(tmp_path: Path) -> None:
    mgr = ImageManager()
    source = create_patterned_image(200, 120)
    mgr.set_source_image(source, ImageMetadata(filename="orig.png", width=200, height=120))

    # 1. Crop to top-left 100x60
    cropped = mgr.crop(0, 0, 100, 60)
    assert cropped.shape == (60, 100, 3)
    assert tuple(int(c) for c in cropped[10, 10]) == (200, 20, 20)
    assert mgr.is_geometrically_modified
    assert mgr.original_image is not None
    assert mgr.original_image.shape == (120, 200, 3)

    # 2. Rotate 90 CW -> 60 width x 100 height
    rotated = mgr.rotate(RotationAngle.ROTATE_90_CW)
    assert rotated.shape == (100, 60, 3)
    assert mgr.current_dimensions == (60, 100)

    # 3. Save processed vs save original
    proc_path = tmp_path / "processed.png"
    orig_path = tmp_path / "original.png"
    mgr.save_image(proc_path, save_processed=True)
    mgr.save_image(orig_path, save_processed=False)

    check_mgr = ImageManager()
    proc_loaded, _ = check_mgr.open_image(proc_path)
    assert proc_loaded.shape == (100, 60, 3)
    orig_loaded, _ = check_mgr.open_image(orig_path)
    assert orig_loaded.shape == (120, 200, 3)

    # 4. Reset to original
    restored = mgr.reset_to_original()
    assert restored is not None
    assert restored.shape == (120, 200, 3)
    assert not mgr.is_modified
    assert np.array_equal(restored, source)


def test_flip_horizontal_and_vertical() -> None:
    source = create_patterned_image(200, 120)
    fh = ImageTransform.flip_horizontal(source)
    # Top-left of horizontally flipped image should now be Green (20, 200, 20)
    assert tuple(int(c) for c in fh[10, 10]) == (20, 200, 20)

    fv = ImageTransform.flip_vertical(source)
    # Top-left of vertically flipped image should now be Red (20, 20, 200)
    assert tuple(int(c) for c in fv[10, 10]) == (20, 20, 200)


def test_enhancement_filters_non_cumulative_and_reversible() -> None:
    mgr = ImageManager()
    source = np.full((80, 100, 3), 100, dtype=np.uint8)
    source[:, :50] = (40, 100, 180)
    mgr.set_source_image(source, ImageMetadata(filename="filter.png", width=100, height=80))

    # Brightness +30
    bright = mgr.update_processing(brightness=30.0)
    assert int(bright[10, 75, 0]) == 130

    # Setting brightness back to 0 restores exact values (non-cumulative)
    neutral = mgr.update_processing(brightness=0.0)
    assert np.array_equal(neutral, source)

    # Grayscale makes R == G == B
    gray = mgr.update_processing(grayscale=True)
    assert int(gray[10, 10, 0]) == int(gray[10, 10, 1]) == int(gray[10, 10, 2])

    # Contrast & Sharpening
    enhanced = mgr.update_processing(contrast=1.5, sharpen_strength=0.8)
    assert enhanced.shape == (80, 100, 3)
    assert mgr.is_modified

    # Original image remains untouched
    assert np.array_equal(mgr.original_image, source)  # type: ignore[arg-type]


def test_image_processor_validation_guards() -> None:
    sample = np.zeros((20, 20, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="Contrast"):
        ImageProcessor.adjust_brightness_contrast(sample, contrast=0.0)
    with pytest.raises(ValueError, match="Sharpening"):
        ImageProcessor.sharpen(sample, strength=-0.5)
    with pytest.raises(ValueError, match="Crop width"):
        ImageTransform.crop(sample, 0, 0, 0, 10)
    with pytest.raises(ValueError, match="Unsupported orthogonal"):
        ImageTransform.rotate(sample, 45)

    params = ImageProcessingParameters()
    assert params.is_identity


def test_image_controller_and_crop_dialog_integration(tmp_path: Path) -> None:
    from app.application import MicroMeasureApplication
    from ui.dialogs.crop_dialog import CropDialog

    app = MicroMeasureApplication(["micromeasure"])
    win = app.main_window

    # Save current synthetic reticle to disk and reopen via ImageController
    sample_path = tmp_path / "saved_reticle.png"
    assert win.image_controller.save_image_to_path(sample_path, save_processed=True)
    assert win.image_controller.open_image_from_path(sample_path)
    assert win.viewport.image_dimensions == (1280, 800)

    # Add a measurement record and verify geometric transformation clears it so it is not corrupted
    win.measurement_engine.add_measurement(
        MeasurementRecord(
            measurement_type=MeasurementToolType.DISTANCE,
            points=[Point2D(10, 10), Point2D(110, 10)],
            pixel_value=100.0,
        )
    )
    assert len(win.measurement_engine.records) == 1

    # Rotate 90 CW via ImageController
    assert win.image_controller.rotate_image(RotationAngle.ROTATE_90_CW)
    assert win.viewport.image_dimensions == (800, 1280)
    assert len(win.measurement_engine.records) == 0

    # Crop via ImageController
    dlg = CropDialog(800, 1280, initial_rect=(50, 50, 400, 300), parent=win)
    assert dlg.crop_parameters() == (50, 50, 400, 300)
    assert win.image_controller.crop_image(50, 50, 400, 300)
    assert win.viewport.image_dimensions == (400, 300)

    # Apply brightness/contrast/grayscale/sharpen via ImageController
    win.image_controller.set_brightness(15.0)
    win.image_controller.set_contrast(1.2)
    win.image_controller.set_sharpen(0.5)
    win.image_controller.set_grayscale(True)
    assert win.image_manager.is_modified

    # Reset restores 1280x800 original image and resets UI sliders
    assert win.image_controller.reset_to_original()
    assert win.viewport.image_dimensions == (1280, 800)
    assert not win.image_manager.is_modified
    assert win.left_toolbar.sld_brightness.value() == 0
    assert win.left_toolbar.sld_contrast.value() == 100
    assert not win.left_toolbar.chk_grayscale.isChecked()
