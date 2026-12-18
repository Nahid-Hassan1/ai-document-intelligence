"""OCR with image cleanup for poor-quality scans and photos.

Strategy (fast path first, heavy path only when needed):
1. Light cleanup: fix EXIF rotation, grayscale, upscale small images. OCR it.
2. If Tesseract's mean word confidence is low, run heavier cleanup
   (denoise, deskew, contrast boost, adaptive threshold) and OCR again.
3. Keep whichever result has the higher confidence.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

# Tesseract uses all CPU cores per call by default. We already run one OCR call per core
# in parallel, so letting each call also spawn threads makes them fight (measured: ~50x slower).
os.environ.setdefault("OMP_THREAD_LIMIT", "1")

import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageOps

from ..config import processing_settings as cfg

MIN_WIDTH_FOR_OCR = 1600  # px; smaller images are upscaled so characters are ~20-30 px tall


@dataclass
class OcrResult:
    text: str
    confidence: float  # mean word confidence 0-100
    variant: str  # which preprocessing produced the kept result


def _to_gray_array(img: Image.Image) -> np.ndarray:
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("L", "RGB"):
        img = img.convert("RGB")
    arr = np.array(img)
    if arr.ndim == 3:
        arr = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    return arr


def _upscale(gray: np.ndarray) -> np.ndarray:
    h, w = gray.shape[:2]
    if w < MIN_WIDTH_FOR_OCR:
        scale = min(4.0, MIN_WIDTH_FOR_OCR / max(w, 1))
        gray = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    return gray


def _deskew(binary: np.ndarray) -> np.ndarray:
    """Straighten slightly rotated scans using the angle of the text block."""
    inverted = cv2.bitwise_not(binary)
    coords = np.column_stack(np.where(inverted > 0))
    if len(coords) < 50:
        return binary
    angle = cv2.minAreaRect(coords.astype(np.float32))[-1]
    if angle > 45:
        angle -= 90
    if abs(angle) < 0.3 or abs(angle) > 15:  # nothing to fix, or not a skew (leave it to Tesseract)
        return binary
    h, w = binary.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    return cv2.warpAffine(binary, matrix, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def light_preprocess(img: Image.Image) -> np.ndarray:
    return _upscale(_to_gray_array(img))


def heavy_preprocess(img: Image.Image) -> np.ndarray:
    gray = light_preprocess(img)
    gray = cv2.fastNlMeansDenoising(gray, h=15)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    gray = clahe.apply(gray)
    binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    binary = cv2.medianBlur(binary, 3)
    return _deskew(binary)


# Page segmentation mode 4 ("single column of variable-size text") keeps each table row on one
# line and keeps isolated digits such as quantities; measured on the evaluation scans it found
# 96.6% of printed amounts vs 94.6% for the default mode 3.
DEFAULT_PSM = 4


def _run_tesseract(arr: np.ndarray, psm: int = DEFAULT_PSM) -> tuple[str, float]:
    config = f"--oem 1 --psm {psm}"
    data = pytesseract.image_to_data(arr, lang=cfg.ocr_lang, config=config, output_type=pytesseract.Output.DICT)
    # One Tesseract pass gives both words and confidences; rebuild lines from it.
    lines: dict[tuple[int, int, int], list[str]] = {}
    confs: list[float] = []
    for i, word in enumerate(data["text"]):
        if not word.strip():
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        lines.setdefault(key, []).append(word)
        if float(data["conf"][i]) >= 0:
            confs.append(float(data["conf"][i]))
    text = "\n".join(" ".join(words) for _, words in sorted(lines.items()))
    confidence = float(np.mean(confs)) if confs else 0.0
    return text, round(confidence, 1)


def page_jpeg(img: Image.Image, max_side: int = 1600, quality: int = 85) -> bytes:
    """Compact page image for vision-assisted extraction (keeps LLM payloads small)."""
    import io

    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    return buf.getvalue()


def ocr_image(img: Image.Image) -> OcrResult:
    text, conf = _run_tesseract(light_preprocess(img))
    best = OcrResult(text, conf, "light")
    if conf >= cfg.ocr_retry_confidence and len(text) > 20:
        return best
    heavy = heavy_preprocess(img)
    for variant, arr, psm in (("heavy", heavy, DEFAULT_PSM), ("heavy-block", heavy, 6)):
        t, c = _run_tesseract(arr, psm)
        if c > best.confidence or (not best.text and t):
            best = OcrResult(t, c, variant)
        if best.confidence >= cfg.ocr_retry_confidence:
            break
    return best
