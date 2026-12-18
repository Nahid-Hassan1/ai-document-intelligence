"""Image processing (JPG, PNG, TIFF incl. multi-page TIFF) via OCR."""
from __future__ import annotations

import io

from PIL import Image, ImageFile, ImageSequence, UnidentifiedImageError

from .ocr import ocr_image, page_jpeg
from .types import DocumentProcessingError, PageContent, ProcessingErrorCode

Image.MAX_IMAGE_PIXELS = 200_000_000  # guard against decompression bombs, still allows 600-dpi A3 scans


def _open(data: bytes, filename: str) -> tuple[Image.Image, list[str]]:
    warnings: list[str] = []
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        return img, warnings
    except (UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise DocumentProcessingError(
            ProcessingErrorCode.CORRUPTED_FILE, f"'{filename}' is not a readable image: {exc}"
        ) from exc
    except OSError:
        # Truncated download / partially damaged image: salvage what is there.
        ImageFile.LOAD_TRUNCATED_IMAGES = True
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
            warnings.append("Image file is damaged or incomplete; read the part that could be recovered.")
            return img, warnings
        except Exception as exc:  # noqa: BLE001
            raise DocumentProcessingError(
                ProcessingErrorCode.CORRUPTED_FILE, f"'{filename}' is a damaged image and could not be read."
            ) from exc
        finally:
            ImageFile.LOAD_TRUNCATED_IMAGES = False


def process_image(data: bytes, filename: str) -> tuple[list[PageContent], list[str]]:
    img, warnings = _open(data, filename)
    pages: list[PageContent] = []
    # Multi-page TIFFs have several frames. The iterator re-uses one object, so copy each frame as we go.
    frames = [frame.copy() for frame in ImageSequence.Iterator(img)]
    for i, frame in enumerate(frames):
        result = ocr_image(frame)
        page_warnings = []
        if not result.text:
            page_warnings.append("OCR found no readable text.")
        label = f"page {i + 1}" if len(frames) > 1 else "image"
        pages.append(PageContent(
            index=i + 1, label=label, text=result.text, method="ocr",
            ocr_confidence=result.confidence, warnings=page_warnings, image_jpeg=page_jpeg(frame),
        ))
    return pages, warnings
