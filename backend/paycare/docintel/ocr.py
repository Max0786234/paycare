"""Tesseract OCR — the independent second read for scanned pages (docs §4).

Optional at runtime: if the Tesseract binary is missing, scanned fields fall back to
VISION_ONLY (unverified → human review). It is installed in the Docker image.
"""

from __future__ import annotations

import io
import shutil
from functools import lru_cache

from PIL import Image, ImageOps

from paycare.docintel.analyze import Word

_WHITELIST = {
    "amount": "0123456789.,-₹",
    "date": "0123456789-/.ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz ",
}


@lru_cache
def tesseract_available() -> bool:
    if shutil.which("tesseract") is None:
        return False
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


OCR_DPI = 300


def render_for_ocr(pdf: bytes, dpi: int = OCR_DPI) -> list[bytes]:
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        return [p.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY).tobytes("png") for p in doc]


def ocr_page(png: bytes, page_no: int, min_conf: float = 10.0, psms: tuple[int, ...] = (6, 11)) -> list[Word]:
    """Union of several page-segmentation passes: tables with ruled grids are read far more
    reliably in sparse mode (11), running text in block mode (6). Coordinates are normalised."""
    import pytesseract

    img = ImageOps.autocontrast(ImageOps.grayscale(Image.open(io.BytesIO(png))))
    w, h = img.size
    words = []
    for psm in psms:
        d = pytesseract.image_to_data(img, config=f"--psm {psm}", output_type=pytesseract.Output.DICT)
        for i, text in enumerate(d["text"]):
            t = (text or "").strip()
            try:
                conf = float(d["conf"][i])
            except (TypeError, ValueError):
                conf = -1
            if not t or conf < min_conf:
                continue
            x, y, bw, bh = d["left"][i], d["top"][i], d["width"][i], d["height"][i]
            words.append(Word(t, page_no, x / w * 1000, y / h * 1000, (x + bw) / w * 1000, (y + bh) / h * 1000,
                              (psm, d["block_num"][i], d["par_num"][i], d["line_num"][i])))
    return words


def read_crop(png: bytes, bbox: list[float], kind: str) -> str | None:
    import pytesseract

    from paycare.docintel.evidence import crop

    img = ImageOps.grayscale(Image.open(io.BytesIO(crop(png, bbox, pad=6))))
    img = img.resize((img.width * 2, img.height * 2))
    cfg = "--psm 7"
    if kind in _WHITELIST:
        cfg += f" -c tessedit_char_whitelist={_WHITELIST[kind].replace(' ', '')}"
    text = pytesseract.image_to_string(img, config=cfg).strip()
    return text or None
