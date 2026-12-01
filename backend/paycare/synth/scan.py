"""Turn a clean PDF into a realistic *image-only* scanned PDF (no text layer).

Deterministic for a given seed: rotation, blur, grain, specks, contrast loss and JPEG
artefacts scale with the quality level. An optional coffee-stain blob simulates damage.
"""

from __future__ import annotations

import io
import random

import pymupdf
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

PROFILES = {
    #          dpi  angle  blur  grain  specks  contrast  jpeg
    "good":   (200, 0.35, 0.3, 0.04, 0.0005, 0.95, 80),
    "medium": (170, 1.10, 0.6, 0.07, 0.0015, 0.88, 55),
    "poor":   (140, 2.10, 1.0, 0.11, 0.0040, 0.78, 32),
}


def degrade(pdf_bytes: bytes, quality: str, seed: str, stain: bool = False) -> bytes:
    dpi, angle, blur, grain, specks, contrast, jpeg_q = PROFILES[quality]
    rng = random.Random(seed)
    src = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    out = pymupdf.open()
    for page in src:
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
        img = Image.frombytes("L", (pix.width, pix.height), pix.samples)

        if stain:
            overlay = Image.new("L", img.size, 255)
            d = ImageDraw.Draw(overlay)
            w, h = img.size
            # over the totals area (where the total would normally be read)
            cx, cy = int(w * rng.uniform(0.74, 0.80)), int(h * rng.uniform(0.36, 0.40))
            r = int(w * 0.11)
            d.ellipse([cx - r, cy - int(r * 0.8), cx + r, cy + int(r * 0.8)], fill=165)
            d.ellipse([cx - r + 18, cy - int(r * 0.8) + 14, cx + r - 18, cy + int(r * 0.8) - 14], fill=190)
            overlay = overlay.filter(ImageFilter.GaussianBlur(9))
            img = ImageChops.multiply(img, overlay)

        img = img.rotate(rng.uniform(-angle, angle), resample=Image.BICUBIC, expand=False, fillcolor=255)
        img = img.filter(ImageFilter.GaussianBlur(blur))

        n = img.width * img.height
        noise = Image.frombytes("L", img.size, rng.randbytes(n))
        img = Image.blend(img, noise, grain)
        speck_mask = noise.point(lambda v: 0 if v < int(256 * specks) else 255)
        img = ImageChops.darker(img, speck_mask)
        img = ImageEnhance.Contrast(img).enhance(contrast)
        img = ImageEnhance.Brightness(img).enhance(1.0 + rng.uniform(-0.03, 0.04))

        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=jpeg_q)
        new_page = out.new_page(width=page.rect.width, height=page.rect.height)
        new_page.insert_image(new_page.rect, stream=buf.getvalue())
    out.set_metadata({"producer": "Scanner", "creator": "MFP Scan to PDF"})
    data = out.tobytes(garbage=3, deflate=True)
    src.close()
    out.close()
    return data
