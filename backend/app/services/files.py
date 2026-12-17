"""Decide what an uploaded file is from its bytes, never from what the client says."""
import io
import logging
import unicodedata
import zipfile

log = logging.getLogger("docuflow.files")
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 20

_TYPES = (
    (b"%PDF-", "pdf", "application/pdf", (".pdf",)),
    (b"\x89PNG\r\n\x1a\n", "png", "image/png", (".png",)),
    (b"\xff\xd8\xff", "jpg", "image/jpeg", (".jpg", ".jpeg")),
)


XLSX_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# What each caller accepts. Spreadsheets are stored for people to open, never processed.
DOCUMENT_TYPES = ("pdf", "png", "jpg")
ATTACHMENT_TYPES = ("pdf", "png", "jpg", "xlsx")


class Rejected(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def clean_filename(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if not unicodedata.category(ch).startswith("C")).strip()
    return base[-200:] or "document"


def _check_workbook(filename: str, data: bytes) -> None:
    """A plain .xlsx only: a zip with a workbook, and no macro code however it is named."""
    if not filename.lower().endswith(".xlsx"):
        raise Rejected("The file name does not match its contents.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            names = set(archive.namelist())
            if "xl/workbook.xml" not in names:
                raise Rejected("This is not a valid Excel workbook.")
            if "xl/vbaProject.bin" in names:
                raise Rejected("Workbooks with macros are not accepted.")
            info = archive.getinfo("[Content_Types].xml") if "[Content_Types].xml" in names else None
            if info is not None and info.file_size < 1024 * 1024 and b"macroEnabled" in archive.read(info):
                raise Rejected("Workbooks with macros are not accepted.")
    except zipfile.BadZipFile:
        raise Rejected("This is not a valid Excel workbook.")


def sniff(filename: str, data: bytes, allow: tuple[str, ...] = DOCUMENT_TYPES) -> tuple[str, str]:
    if not data:
        raise Rejected("The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise Rejected("The file is larger than 10 MB.")
    for signature, extension, content_type, suffixes in _TYPES:
        if data.startswith(signature) and extension in allow:
            if not filename.lower().endswith(suffixes):
                raise Rejected("The file name does not match its contents.")
            return extension, content_type
    if data.startswith(b"PK\x03\x04") and "xlsx" in allow:
        _check_workbook(filename, data)
        return "xlsx", XLSX_TYPE
    raise Rejected("Only PDF, PNG and JPEG files are accepted." if "xlsx" not in allow else "Only PDF, PNG, JPEG and Excel (.xlsx) files are accepted.")


def discard(storage, tenant_id, keys) -> None:
    """Remove objects stored for a write that then failed. Never raises: the original error matters more.

    Neither the key nor the file name is logged."""
    for key in keys:
        try:
            storage.delete(tenant_id, key)
        except Exception:
            log.warning("a stored file could not be removed after a failed write")

