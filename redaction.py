"""PDF redaction with sterilisation.

1. Find sensitive text (your own terms plus PAN, Aadhaar, GSTIN, IFSC, e-mail, mobile, account-number patterns).
2. Apply true redactions, which delete the underlying text, not just draw a box.
3. Sterilise: render every page to an image and rebuild the PDF from images only, so no text layer,
   hidden layer or metadata from the original remains and the redacted area cannot be recovered.
"""
import re
import pymupdf as fitz  # PyMuPDF

PATTERNS = {
    "PAN": r"\b[A-Z]{5}[0-9]{4}[A-Z]\b",
    "Aadhaar": r"\b\d{4}\s?\d{4}\s?\d{4}\b",
    "GSTIN": r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b",
    "IFSC": r"\b[A-Z]{4}0[A-Z0-9]{6}\b",
    "Email": r"[\w.+-]+@[\w-]+\.[\w.-]+",
    "Mobile": r"(?<!\d)(?:\+91[\s-]?)?[6-9]\d{9}(?!\d)",
    "Account number": r"(?<!\d)\d{9,18}(?!\d)",
}


def redact_pdf(data: bytes, terms=(), patterns=(), dpi=150):
    """Returns (sterilised_pdf_bytes, matches_per_page). Raises ValueError for unreadable PDFs."""
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as e:
        raise ValueError(f"Could not open the PDF: {e}")
    terms = [t.strip() for t in terms if t and t.strip()]
    counts = []
    for page in doc:
        found = set()
        for t in terms:
            found.update(page.search_for(t))
        text = page.get_text()
        for name in patterns:
            for m in re.finditer(PATTERNS[name], text):
                found.update(page.search_for(m.group(0)))
        for r in found:
            page.add_redact_annot(r, fill=(0, 0, 0))
        if found:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS)
        counts.append(len(found))
    out = fitz.open()
    for page in doc:
        pix = page.get_pixmap(dpi=dpi)
        np_ = out.new_page(width=page.rect.width, height=page.rect.height)
        np_.insert_image(np_.rect, pixmap=pix)
    out.set_metadata({})
    return out.tobytes(garbage=4, deflate=True), counts
