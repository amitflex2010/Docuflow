"""Turn a stored file into page text: the PDF's own text first, OCR otherwise."""
import io
import math
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
import pytesseract
from PIL import Image, ImageOps

from app.processing.errors import PermanentError

MAX_PAGES = 20
MAX_TEXT_CHARS = 60_000
MIN_EMBEDDED_CHARS = 30
MAX_IMAGE_PIXELS = 40_000_000
MAX_RENDER_PIXELS = 20_000_000
OCR_SECONDS = 120
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

DAMAGED_PDF = "The PDF is damaged or password-protected."


@dataclass(frozen=True)
class Page:
    number: int
    source: str
    text: str


def clean_text(text: str) -> str:
    """Drop NUL and unpaired surrogates, which PostgreSQL cannot store."""
    return text.replace("\x00", "").encode("utf-8", "ignore").decode("utf-8").strip()


def render_scale(width: float, height: float) -> float:
    """200 dpi, lowered for pages so large the bitmap would exhaust memory."""
    return min(200 / 72, math.sqrt(MAX_RENDER_PIXELS / max(width * height, 1)))


def _ocr(picture: Image.Image) -> str:
    try:
        return clean_text(pytesseract.image_to_string(picture, lang="eng", timeout=OCR_SECONDS))
    except RuntimeError as error:
        raise PermanentError("Reading this page took too long.") from error


def _mostly_picture(page) -> bool:
    """True if one image covers at least half of the page."""
    width, height = page.get_size()
    for item in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]):
        left, bottom, right, top = item.get_bounds()
        if (right - left) * (top - bottom) >= width * height / 2:
            return True
    return False


def _pdf_pages(data: bytes) -> list[Page]:
    try:
        document = pdfium.PdfDocument(data)
        count = len(document)
    except pdfium.PdfiumError as error:
        raise PermanentError(DAMAGED_PDF) from error
    try:
        if count > MAX_PAGES:
            raise PermanentError(f"The document has more than {MAX_PAGES} pages.")
        pages = []
        for index in range(count):
            try:
                page = document[index]
                text = clean_text(page.get_textpage().get_text_bounded())
                source = "embedded"
                sparse = len(text) < MIN_EMBEDDED_CHARS
                if sparse or _mostly_picture(page):
                    picture = page.render(scale=render_scale(*page.get_size())).to_pil()
                    scanned = _ocr(picture)
                    # Embedded text is exact, so a text page over a background keeps it unless
                    # OCR finds far more: then the page is a scan with a small text stamp.
                    if len(scanned) > len(text) * (1 if sparse else 1.5):
                        text, source = scanned, "ocr"
            except pdfium.PdfiumError as error:
                raise PermanentError(DAMAGED_PDF) from error
            pages.append(Page(index + 1, source, text))
        return pages
    finally:
        document.close()


def _image_pages(data: bytes) -> list[Page]:
    try:
        picture = Image.open(io.BytesIO(data))
        if picture.width * picture.height > MAX_IMAGE_PIXELS:
            raise PermanentError("The image is too large.")
        # Phone photos record rotation separately from the pixels.
        picture = ImageOps.exif_transpose(picture).convert("RGB")
    except Image.DecompressionBombError as error:
        raise PermanentError("The image is too large.") from error
    except (OSError, SyntaxError, ValueError) as error:
        raise PermanentError("The image is damaged.") from error
    return [Page(1, "ocr", _ocr(picture))]


def read_pages(data: bytes, extension: str) -> list[Page]:
    pages = _pdf_pages(data) if extension == "pdf" else _image_pages(data)
    total = sum(len(p.text) for p in pages)
    if total == 0:
        raise PermanentError("No readable text was found.")
    if total > MAX_TEXT_CHARS:
        raise PermanentError("The document has too much text to process.")
    return pages
