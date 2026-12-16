"""Decide what an uploaded file is from its bytes, never from what the client says."""
import unicodedata

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_FILES = 20

_TYPES = (
    (b"%PDF-", "pdf", "application/pdf", (".pdf",)),
    (b"\x89PNG\r\n\x1a\n", "png", "image/png", (".png",)),
    (b"\xff\xd8\xff", "jpg", "image/jpeg", (".jpg", ".jpeg")),
)


class Rejected(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def clean_filename(name: str) -> str:
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if not unicodedata.category(ch).startswith("C")).strip()
    return base[-200:] or "document"


def sniff(filename: str, data: bytes) -> tuple[str, str]:
    if not data:
        raise Rejected("The file is empty.")
    if len(data) > MAX_FILE_BYTES:
        raise Rejected("The file is larger than 10 MB.")
    for signature, extension, content_type, suffixes in _TYPES:
        if data.startswith(signature):
            if not filename.lower().endswith(suffixes):
                raise Rejected("The file name does not match its contents.")
            return extension, content_type
    raise Rejected("Only PDF, PNG and JPEG files are accepted.")
