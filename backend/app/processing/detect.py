"""Identify a file's real type from its bytes, not only its name.

Trusting the extension alone is unsafe (a renamed .exe, a .xls that is really .xlsx, etc.),
so the content signature decides and a mismatch is reported as a warning.
"""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from .types import DocumentProcessingError, FileType, ProcessingErrorCode

EXTENSION_MAP: dict[str, FileType] = {
    ".pdf": FileType.PDF,
    ".jpg": FileType.JPG,
    ".jpeg": FileType.JPG,
    ".png": FileType.PNG,
    ".tif": FileType.TIFF,
    ".tiff": FileType.TIFF,
    ".xlsx": FileType.XLSX,
    ".xls": FileType.XLS,
    ".csv": FileType.CSV,
}

SUPPORTED_EXTENSIONS = sorted(EXTENSION_MAP)


def _sniff(data: bytes) -> FileType | None:
    head = data[:2048]
    if b"%PDF-" in head[:1024]:
        return FileType.PDF
    if head.startswith(b"\xff\xd8\xff"):
        return FileType.JPG
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return FileType.PNG
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return FileType.TIFF
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):  # OLE2 container = legacy .xls
        return FileType.XLS
    if head.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                if any(n.startswith("xl/") for n in zf.namelist()):
                    return FileType.XLSX
        except zipfile.BadZipFile:
            return FileType.XLSX  # looks like xlsx but damaged; the parser will report corruption
        return None
    if _looks_like_text(head):
        return FileType.CSV
    return None


def _looks_like_text(head: bytes) -> bool:
    if not head or b"\x00" in head:
        return False
    for enc in ("utf-8", "cp1252"):
        try:
            head.decode(enc)
            return True
        except UnicodeDecodeError:
            continue
    return False


def detect_file_type(filename: str, data: bytes) -> tuple[FileType, list[str]]:
    """Return (type, warnings). Raises DocumentProcessingError for empty/unsupported files."""
    if not data:
        raise DocumentProcessingError(ProcessingErrorCode.EMPTY_FILE, f"'{filename}' is empty (0 bytes).")

    ext = Path(filename).suffix.lower()
    by_name = EXTENSION_MAP.get(ext)
    by_content = _sniff(data)
    warnings: list[str] = []

    if by_content is None:
        if by_name is None:
            raise DocumentProcessingError(
                ProcessingErrorCode.UNSUPPORTED_TYPE,
                f"'{filename}' is not a supported type. Supported: {', '.join(SUPPORTED_EXTENSIONS)}.",
            )
        # Known extension but unrecognisable bytes: the file is damaged.
        raise DocumentProcessingError(
            ProcessingErrorCode.CORRUPTED_FILE,
            f"'{filename}' has a {ext} name but its contents are not a valid {by_name.value.upper()} file.",
        )

    if by_name is None:
        if by_content == FileType.CSV:
            # Plain text with an unknown extension is not something we should guess at.
            raise DocumentProcessingError(
                ProcessingErrorCode.UNSUPPORTED_TYPE,
                f"'{filename}' is not a supported type. Supported: {', '.join(SUPPORTED_EXTENSIONS)}.",
            )
        warnings.append(f"File has no recognised extension; detected {by_content.value.upper()} from its contents.")
    elif by_name != by_content:
        if by_name == FileType.CSV and by_content != FileType.CSV:
            warnings.append(f"Named .csv but contents are {by_content.value.upper()}; processed as {by_content.value.upper()}.")
        elif by_content == FileType.CSV:
            raise DocumentProcessingError(
                ProcessingErrorCode.CORRUPTED_FILE,
                f"'{filename}' has a {ext} name but contains plain text, not a {by_name.value.upper()} file.",
            )
        else:
            warnings.append(
                f"Extension says {by_name.value.upper()} but contents are {by_content.value.upper()}; "
                f"processed as {by_content.value.upper()}."
            )
    return by_content, warnings
