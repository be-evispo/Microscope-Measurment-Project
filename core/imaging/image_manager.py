"""ImageManager maintaining strict separation between original, transformed, and processed images."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
import numpy.typing as npt

from app.constants import SUPPORTED_IMAGE_EXTENSIONS
from core.imaging.image_metadata import ImageMetadata
from core.imaging.image_processor import ImageProcessingParameters, ImageProcessor
from core.imaging.image_transform import ImageTransform, RotationAngle

logger = logging.getLogger(__name__)

ImageArray = npt.NDArray[np.uint8]


class ImageIOError(RuntimeError):
    """Raised when reading or writing an image file fails."""


class ImageManager:
    """Preserves original source image while managing non-destructive transforms and filters.

    Maintains three distinct representations:
    1. `original_image`: Immutable original source buffer (from file or camera snapshot).
    2. `transformed_image`: Geometrically transformed buffer (crop / rotate / flip).
    3. `processed_image` (`active_image`): Result of applying brightness, contrast,
       grayscale, and sharpening filters to `transformed_image`.
    """

    def __init__(self) -> None:
        self._original_image: ImageArray | None = None
        self._transformed_image: ImageArray | None = None
        self._processed_image: ImageArray | None = None
        self._metadata: ImageMetadata | None = None
        self._processing_params = ImageProcessingParameters()
        self._is_geometrically_modified: bool = False

    @property
    def has_image(self) -> bool:
        """Return True if a source image is loaded."""
        return self._original_image is not None

    @property
    def is_modified(self) -> bool:
        """Return True if geometric transforms or enhancement filters are active."""
        return self._is_geometrically_modified or not self._processing_params.is_identity

    @property
    def is_geometrically_modified(self) -> bool:
        """Return True if crop, rotate, or flip has been applied since load/reset."""
        return self._is_geometrically_modified

    @property
    def processing_params(self) -> ImageProcessingParameters:
        """Current non-destructive filter parameters."""
        return self._processing_params

    @property
    def original_image(self) -> ImageArray | None:
        """Read-only view of the unmodified original source image."""
        if self._original_image is None:
            return None
        view = self._original_image.view()
        view.flags.writeable = False
        return view

    @property
    def processed_image(self) -> ImageArray | None:
        """Return the current processed image buffer."""
        return self._processed_image

    @property
    def active_image(self) -> ImageArray | None:
        """Return the currently displayed (processed) image, or original if unmodified."""
        if self._processed_image is not None:
            return self._processed_image
        return self._original_image

    @property
    def current_dimensions(self) -> tuple[int, int]:
        """Return (width, height) of the active displayed image."""
        img = self.active_image
        if img is None:
            return (0, 0)
        h, w = img.shape[:2]
        return (int(w), int(h))

    @property
    def metadata(self) -> ImageMetadata | None:
        """Metadata of the currently loaded image."""
        return self._metadata

    # ------------------------------------------------------------------
    # Source Loading & File I/O
    # ------------------------------------------------------------------

    def set_source_image(self, image: ImageArray, metadata: ImageMetadata) -> None:
        """Load a new source image and reset transformed/processed buffers."""
        if image is None or image.size == 0:
            raise ValueError("Source image cannot be empty.")

        if image.ndim == 2:
            normalized = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
        elif image.ndim == 3 and image.shape[2] == 4:
            normalized = cv2.cvtColor(image, cv2.COLOR_BGRA2BGR)
        else:
            normalized = image.copy()

        self._original_image = normalized
        self._transformed_image = normalized.copy()
        self._processed_image = normalized.copy()
        self._processing_params.reset()
        self._is_geometrically_modified = False
        self._metadata = metadata

    def open_image(self, file_path: str | Path) -> tuple[ImageArray, ImageMetadata]:
        """Load an image from disk (JPG, JPEG, PNG, BMP, TIFF) with Unicode path support."""
        path = Path(file_path).resolve()
        if not path.exists() or not path.is_file():
            raise ImageIOError(f"Image file does not exist: {path}")

        ext = path.suffix.lower()
        if ext not in SUPPORTED_IMAGE_EXTENSIONS:
            supported_str = ", ".join(SUPPORTED_IMAGE_EXTENSIONS)
            raise ImageIOError(
                f"Unsupported image format '{ext}'. Supported formats: {supported_str}"
            )

        try:
            raw_bytes = np.fromfile(str(path), dtype=np.uint8)
            decoded = cv2.imdecode(raw_bytes, cv2.IMREAD_UNCHANGED)
        except Exception as exc:
            raise ImageIOError(f"Failed to read image file '{path.name}': {exc}") from exc

        if decoded is None or decoded.size == 0:
            raise ImageIOError(f"File '{path.name}' could not be decoded as a valid image.")

        # Normalize 16-bit TIFF/PNG to 8-bit for display & processing while recording bit depth
        orig_dtype = str(decoded.dtype)
        if decoded.dtype == np.uint16:
            decoded_u8 = (decoded / 256).astype(np.uint8)
        elif decoded.dtype != np.uint8:
            decoded_u8 = cv2.normalize(decoded, None, 0, 255, cv2.NORM_MINMAX).astype(np.uint8)
        else:
            decoded_u8 = decoded

        h, w = decoded_u8.shape[:2]
        channels = 1 if decoded_u8.ndim == 2 else int(decoded_u8.shape[2])
        stat = path.stat()
        mtime = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)

        meta = ImageMetadata(
            filename=path.name,
            width=int(w),
            height=int(h),
            channels=channels,
            file_path=path,
            camera_identifier="Static File",
            capture_timestamp=mtime,
            extra_attributes={"source_dtype": orig_dtype, "file_size_bytes": stat.st_size},
        )
        self.set_source_image(decoded_u8, meta)
        logger.info("Opened image '%s' (%dx%d)", path, w, h)
        assert self._processed_image is not None
        return self._processed_image, meta

    def save_image(
        self,
        destination: str | Path,
        save_processed: bool = True,
        update_metadata_path: bool = False,
    ) -> Path:
        """Save either the processed/displayed image or the unmodified original image to disk."""
        if not self.has_image:
            raise ImageIOError("No image is loaded to save.")

        target_buffer = self.active_image if save_processed else self._original_image
        if target_buffer is None:
            raise ImageIOError("Image buffer is unavailable.")

        out_path = Path(destination).resolve()
        ext = out_path.suffix.lower()
        if not ext:
            out_path = out_path.with_suffix(".png")
            ext = ".png"

        if ext not in SUPPORTED_IMAGE_EXTENSIONS:
            supported_str = ", ".join(SUPPORTED_IMAGE_EXTENSIONS)
            raise ImageIOError(
                f"Cannot save to unsupported extension '{ext}'. Supported: {supported_str}"
            )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            ok, encoded = cv2.imencode(ext, target_buffer)
            if not ok or encoded is None:
                raise ImageIOError(f"OpenCV encoder failed for format '{ext}'.")
            encoded.tofile(str(out_path))
        except ImageIOError:
            raise
        except Exception as exc:
            raise ImageIOError(f"Failed to write image to '{out_path}': {exc}") from exc

        if update_metadata_path and self._metadata is not None:
            self._metadata.file_path = out_path
            self._metadata.filename = out_path.name

        logger.info(
            "Saved %s image to '%s'",
            "processed" if save_processed else "original",
            out_path,
        )
        return out_path

    # ------------------------------------------------------------------
    # Non-Destructive Geometric Transformations
    # ------------------------------------------------------------------

    def crop(self, x: int, y: int, width: int, height: int) -> ImageArray:
        """Crop the working image to (x, y, width, height) while preserving original_image."""
        if self._transformed_image is None:
            raise RuntimeError("No image loaded to crop.")
        self._transformed_image = ImageTransform.crop(
            self._transformed_image, x=x, y=y, width=width, height=height
        )
        self._is_geometrically_modified = True
        return self._recompute_processed()

    def rotate(self, angle: RotationAngle | int) -> ImageArray:
        """Rotate the working image by 90° CW, 180°, or 90° CCW while preserving original_image."""
        if self._transformed_image is None:
            raise RuntimeError("No image loaded to rotate.")
        self._transformed_image = ImageTransform.rotate(self._transformed_image, angle)
        self._is_geometrically_modified = True
        return self._recompute_processed()

    def flip_horizontal(self) -> ImageArray:
        """Flip the working image horizontally while preserving original_image."""
        if self._transformed_image is None:
            raise RuntimeError("No image loaded to flip.")
        self._transformed_image = ImageTransform.flip_horizontal(self._transformed_image)
        self._is_geometrically_modified = True
        return self._recompute_processed()

    def flip_vertical(self) -> ImageArray:
        """Flip the working image vertically while preserving original_image."""
        if self._transformed_image is None:
            raise RuntimeError("No image loaded to flip.")
        self._transformed_image = ImageTransform.flip_vertical(self._transformed_image)
        self._is_geometrically_modified = True
        return self._recompute_processed()

    # ------------------------------------------------------------------
    # Non-Destructive Filter Adjustments
    # ------------------------------------------------------------------

    def update_processing(
        self,
        *,
        brightness: float | None = None,
        contrast: float | None = None,
        grayscale: bool | None = None,
        sharpen_strength: float | None = None,
    ) -> ImageArray:
        """Update enhancement parameters and recompute processed image from transformed base."""
        if self._transformed_image is None:
            raise RuntimeError("No image loaded to process.")

        if brightness is not None:
            self._processing_params.brightness = float(brightness)
        if contrast is not None:
            if contrast <= 0:
                raise ValueError("Contrast factor must be strictly positive.")
            self._processing_params.contrast = float(contrast)
        if grayscale is not None:
            self._processing_params.grayscale = bool(grayscale)
        if sharpen_strength is not None:
            if sharpen_strength < 0:
                raise ValueError("Sharpening strength must be non-negative.")
            self._processing_params.sharpen_strength = float(sharpen_strength)

        return self._recompute_processed()

    def reset_to_original(self) -> ImageArray | None:
        """Discard all geometric transforms and enhancement filters, restoring original_image."""
        if self._original_image is None:
            return None
        self._transformed_image = self._original_image.copy()
        self._processed_image = self._original_image.copy()
        self._processing_params.reset()
        self._is_geometrically_modified = False
        logger.info("Reset image buffer to unmodified original source.")
        return self._processed_image

    def _recompute_processed(self) -> ImageArray:
        assert self._transformed_image is not None
        self._processed_image = ImageProcessor.apply_pipeline(
            self._transformed_image,
            self._processing_params,
        )
        return self._processed_image
