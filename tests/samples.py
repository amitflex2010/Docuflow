"""Small invoice files generated on the fly. No real data."""
import io

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

LINES = [
    "TAX INVOICE",
    "Supplier: Sharma Electricals",
    "Invoice Number: INV-2041",
    "Invoice Date: 2026-03-05",
    "Copper wire 10 x 250.00 = 2500.00",
    "Total: 2950.00",
]


def pdf(pages: int = 1, lines=LINES, password: str | None = None, size=(595, 842)) -> bytes:
    out = io.BytesIO()
    encrypt = StandardEncryption(password) if password else None
    doc = canvas.Canvas(out, pagesize=size, encrypt=encrypt)
    for _ in range(pages):
        for number, line in enumerate(lines):
            doc.drawString(50, size[1] - 60 - 20 * number, line)
        doc.showPage()
    doc.save()
    return out.getvalue()


def image(fmt: str = "PNG", lines=LINES) -> bytes:
    picture = Image.new("RGB", (900, 500), "white")
    draw = ImageDraw.Draw(picture)
    font = ImageFont.load_default(size=32)
    for number, line in enumerate(lines):
        draw.text((30, 30 + 60 * number), line, fill="black", font=font)
    out = io.BytesIO()
    picture.save(out, fmt)
    return out.getvalue()


def scanned_pdf() -> bytes:
    """A PDF whose page is only a picture, with no text layer."""
    out = io.BytesIO()
    Image.open(io.BytesIO(image())).save(out, "PDF", resolution=100)
    return out.getvalue()


FOOTER = "Scanned with a mobile scanner app - www.example.com"


def scanned_pdf_with_footer() -> bytes:
    """A scan that also carries a line of real text, as scanner apps add."""
    out = io.BytesIO()
    doc = canvas.Canvas(out, pagesize=(595, 842))
    doc.drawImage(ImageReader(io.BytesIO(image())), 0, 120, width=595, height=700)
    doc.drawString(50, 40, FOOTER)
    doc.save()
    return out.getvalue()


def letterhead_pdf() -> bytes:
    """A generated invoice: real text over a full-page background picture."""
    background = io.BytesIO()
    Image.new("RGB", (600, 850), (250, 250, 240)).save(background, "PNG")
    out = io.BytesIO()
    doc = canvas.Canvas(out, pagesize=(595, 842))
    doc.drawImage(ImageReader(io.BytesIO(background.getvalue())), 0, 0, width=595, height=842)
    for number, line in enumerate(LINES):
        doc.drawString(50, 780 - 20 * number, line)
    doc.save()
    return out.getvalue()
