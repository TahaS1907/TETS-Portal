"""PDF'ten sayfa sayfa metin çıkarma. Taranmış PDF'lerde (metin yoksa) OCR'a düşer.

Her şey yerelde çalışır; hiçbir dosya dışarı gönderilmez.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

from .normalize import fold

log = logging.getLogger(__name__)

# Sayfa başına bu kadar karakterden az metin varsa sayfa "taranmış" kabul edilir
MIN_CHARS_PER_PAGE = 40


def _pypdf_pages(path: str) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(path)
    if reader.is_encrypted:
        try:
            reader.decrypt("")
        except Exception:  # noqa: BLE001
            raise ValueError("PDF şifreli, açılamadı")
    return [(p.extract_text() or "") for p in reader.pages]


def _pdfplumber_pages(path: str) -> list[str]:
    import pdfplumber

    with pdfplumber.open(path) as pdf:
        return [(p.extract_text() or "") for p in pdf.pages]


def _ocr_page(path: str, page_index: int, lang: str) -> str:
    """Tek bir sayfayı görüntüye çevirip Tesseract ile okur."""
    import pypdfium2 as pdfium
    import pytesseract

    pdf = pdfium.PdfDocument(path)
    try:
        page = pdf[page_index]
        img = page.render(scale=300 / 72).to_pil()
        return pytesseract.image_to_string(img, lang=lang)
    finally:
        pdf.close()


def ocr_available(lang: str = "tur") -> bool:
    try:
        import pypdfium2  # noqa: F401
        import pytesseract

        return lang in pytesseract.get_languages(config="")
    except Exception:  # noqa: BLE001
        return False


def extract_pages(path: str, ocr: str = "auto", ocr_lang: str = "tur") -> tuple[list[str], int]:
    """PDF'in her sayfasının metnini döndürür.

    ocr: "auto"  -> sadece metni olmayan sayfalara OCR uygula
         "never" -> hiç OCR yapma
         "always"-> her sayfayı OCR ile oku
    Dönüş: (sayfa_metinleri, ocr_uygulanan_sayfa_sayısı)
    """
    try:
        pages = _pypdf_pages(path)
    except Exception as e:  # noqa: BLE001
        log.warning("pypdf okuyamadı (%s), pdfplumber deneniyor: %s", path, e)
        pages = _pdfplumber_pages(path)

    ocr_count = 0
    if ocr != "never":
        can_ocr = None
        for i, txt in enumerate(pages):
            if ocr == "always" or len(txt.strip()) < MIN_CHARS_PER_PAGE:
                if can_ocr is None:
                    can_ocr = ocr_available(ocr_lang)
                    if not can_ocr:
                        log.warning("OCR kurulu değil (tesseract + '%s' dili); taranmış sayfalar okunamayacak", ocr_lang)
                if not can_ocr:
                    break
                try:
                    pages[i] = _ocr_page(path, i, ocr_lang)
                    ocr_count += 1
                except Exception as e:  # noqa: BLE001
                    log.warning("OCR hatası %s s.%d: %s", path, i + 1, e)

    return clean_pages(pages), ocr_count


_PAGE_NO_RE = re.compile(r"^\s*(sayfa|page)?\s*\d+\s*(/|of|-)?\s*\d*\s*$", re.I)


def clean_pages(pages: list[str]) -> list[str]:
    """Satır sonu tirelerini birleştirir, sayfa numaralarını ve her sayfada
    tekrar eden üst/alt bilgileri (antet, logo yazısı vb.) temizler."""
    split = [[ln.rstrip() for ln in p.splitlines()] for p in pages]

    # Sayfaların yarısından fazlasında tekrar eden kısa satırlar = antet/altbilgi
    repeated: set[str] = set()
    if len(split) >= 2:
        cnt = Counter()
        for lines in split:
            edge = [ln for ln in lines if ln.strip()]
            edge = edge[:3] + edge[-3:]
            for ln in {fold(re.sub(r"\d+", "#", ln.strip())) for ln in edge}:
                cnt[ln] += 1
        need = len(split) if len(split) == 2 else len(split) / 2 + 0.5
        repeated = {ln for ln, c in cnt.items() if c >= need and len(ln) < 120}

    out = []
    for lines in split:
        kept = []
        for ln in lines:
            s = ln.strip()
            if not s:
                kept.append("")
                continue
            if _PAGE_NO_RE.match(s):
                continue
            if fold(re.sub(r"\d+", "#", s)) in repeated:
                continue
            kept.append(s)
        text = "\n".join(kept)
        # "söz-\nleşme" -> "sözleşme"
        text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)
        text = re.sub(r"[ \t]+", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        out.append(text.strip())
    return out
