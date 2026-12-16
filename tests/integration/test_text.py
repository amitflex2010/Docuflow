import pytest

import samples
from app.processing.errors import PermanentError
from app.processing.text import MAX_RENDER_PIXELS, clean_text, read_pages, render_scale


def test_text_pdf_uses_embedded_text():
    [page] = read_pages(samples.pdf(), "pdf")
    assert (page.number, page.source) == (1, "embedded")
    assert "INV-2041" in page.text


@pytest.mark.parametrize(
    "data,extension",
    [(samples.scanned_pdf(), "pdf"), (samples.image("PNG"), "png"), (samples.image("JPEG"), "jpg")],
)
def test_pictures_are_read_by_ocr(data, extension):
    [page] = read_pages(data, extension)
    assert page.source == "ocr"
    assert "INV-2041" in page.text


def test_every_page_is_read():
    assert [p.number for p in read_pages(samples.pdf(pages=3), "pdf")] == [1, 2, 3]


@pytest.mark.parametrize(
    "data,extension,message",
    [
        (samples.pdf(password="secret"), "pdf", "damaged or password-protected"),
        (b"%PDF-1.7 garbage", "pdf", "damaged or password-protected"),
        (b"\x89PNG\r\n\x1a\ngarbage", "png", "damaged"),
        (samples.pdf(pages=21, lines=["x" * 40]), "pdf", "more than 20 pages"),
        (samples.pdf(lines=[]), "pdf", "No readable text"),
        (samples.pdf(lines=["y" * 90] * 40, pages=20), "pdf", "too much text"),
    ],
    ids=["encrypted", "corrupt-pdf", "corrupt-png", "too-long", "blank", "too-much-text"],
)
def test_unreadable_files_fail_permanently(data, extension, message):
    with pytest.raises(PermanentError, match=message):
        read_pages(data, extension)


def test_render_is_capped_for_huge_pages():
    for width, height in ((595, 842), (14400, 14400), (200000, 10)):
        scale = render_scale(width, height)
        assert width * scale * height * scale <= MAX_RENDER_PIXELS * 1.01


def test_giant_blank_page_does_not_crash():
    with pytest.raises(PermanentError):
        read_pages(samples.pdf(lines=[], size=(14400, 14400)), "pdf")


def test_clean_text_removes_characters_the_database_refuses():
    assert clean_text("a\x00b\ud800c\nd") == "abc\nd"


def test_a_text_footer_does_not_hide_a_scanned_invoice():
    [page] = read_pages(samples.scanned_pdf_with_footer(), "pdf")
    assert page.source == "ocr"
    assert "INV-2041" in page.text


def test_a_background_picture_keeps_the_exact_embedded_text():
    [page] = read_pages(samples.letterhead_pdf(), "pdf")
    assert page.source == "embedded"
    assert "INV-2041" in page.text
