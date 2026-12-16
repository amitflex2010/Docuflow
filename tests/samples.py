"""Small invoice files generated on the fly. No real data."""
import io

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pdfencrypt import StandardEncryption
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
