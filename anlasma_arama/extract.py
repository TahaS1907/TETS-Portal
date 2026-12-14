"""PDF'ten sayfa sayfa metin çıkarma. Taranmış PDF'lerde (metin yoksa) OCR'a düşer.

Her şey yerelde çalışır; hiçbir dosya dışarı gönderilmez.
"""
from __future__ import annotations

import logging
import re
from collections import Counter

from .normalize import fold, words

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


_COMMON = {
    "ve", "ile", "bir", "bu", "veya", "icin", "olarak", "olan", "madde", "taraf", "taraflar", "sozlesme",
    "anlasma", "the", "and", "of", "to", "in", "for", "by", "or", "shall", "be", "is", "agreement", "party",
}


def text_quality(pages: list[str]) -> float:
    """0..1: metnin okunakliligi (yaygin kelime orani). Bos ya da bozuk metin -> 0'a yakin."""
    ws = words("\n".join(pages))
    if len(ws) < 20:
        return 0.0
    return sum(1 for w in ws if w in _COMMON) / len(ws)


# ---------------------------------------------------------------- Windows'un kendi OCR'i
# Tesseract kurulu degilse (BT onayi gerektirir) Windows 10/11'in yerlesik OCR'i kullanilir.
# Yonetici yetkisi gerekmez: pip ile winrt paketleri + pypdfium2 yeterli. Metin bilgisayardan cikmaz.

def win_ocr_available() -> bool:
    try:
        import pypdfium2  # noqa: F401
        from winrt.windows.media.ocr import OcrEngine

        return OcrEngine.try_create_from_user_profile_languages() is not None
    except Exception:  # noqa: BLE001
        return False


def _win_ocr_page(path: str, page_index: int, lang: str = "tr") -> str:
    import asyncio
    import os
    import tempfile

    import pypdfium2 as pdfium
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage import FileAccessMode, StorageFile

    pdf = pdfium.PdfDocument(path)
    try:
        img = pdf[page_index].render(scale=250 / 72).to_pil()
    finally:
        pdf.close()
    limit = OcrEngine.max_image_dimension
    if max(img.size) > limit:
        k = limit / max(img.size)
        img = img.resize((int(img.width * k), int(img.height * k)))
    fd, png = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        img.save(png)

        async def run() -> str:
            eng = None
            try:
                eng = OcrEngine.try_create_from_language(Language(lang))
            except Exception:  # noqa: BLE001
                eng = None
            eng = eng or OcrEngine.try_create_from_user_profile_languages()
            f = await StorageFile.get_file_from_path_async(png)
            stream = await f.open_async(FileAccessMode.READ)
            dec = await BitmapDecoder.create_async(stream)
            bmp = await dec.get_software_bitmap_async()
            res = await eng.recognize_async(bmp)
            return "\n".join(line.text for line in res.lines)

        return asyncio.run(run())
    finally:
        try:
            os.remove(png)
        except OSError:
            pass


def ocr_status() -> str:
    """Kullaniciya gosterilecek OCR durumu."""
    if ocr_available("tur"):
        return "OCR hazır: Tesseract (Türkçe)"
    try:
        import pypdfium2  # noqa: F401
        from winrt.windows.media.ocr import OcrEngine

        langs = [l.language_tag for l in OcrEngine.available_recognizer_languages]
        if not langs:
            return "OCR yok: Windows'ta OCR dili yüklü değil"
        tr = any(t.lower().startswith("tr") for t in langs)
        return ("OCR hazır: Windows OCR (" + ", ".join(langs) + ")"
                + ("" if tr else " - Türkçe OCR dili yok, İngilizce ile okunur; arama yine çalışır"))
    except ImportError:
        return "OCR yok: KURULUM.bat ile ek paketleri kurun (taranmış PDF'ler okunamaz)"
    except Exception as e:  # noqa: BLE001
        return f"OCR kullanılamıyor: {e}"


_OCR_READY = None


def ocr_ready() -> bool:
    """Tesseract ya da Windows OCR'dan biri kullanilabilir mi (bir kez kontrol edilir)."""
    global _OCR_READY
    if _OCR_READY is None:
        _OCR_READY = ocr_available("tur") or win_ocr_available()
    return _OCR_READY


def ocr_available(lang: str = "tur") -> bool:
    try:
        import pypdfium2  # noqa: F401
        import pytesseract

        return lang in pytesseract.get_languages(config="")
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- Word
SUPPORTED = (".pdf", ".docx", ".doc")

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _docx_pages(path: str) -> list[str]:
    """Word (.docx) metnini sayfa sayfa dondurur. Sayfa sonlari, Word'un dosyaya kaydettigi
    'sayfa sonu' isaretlerinden (elle sayfa sonu + son hesaplanan sayfa sonu) yaklasik bulunur.
    Tablolar satir satir ' | ' ile birlestirilir."""
    import docx  # python-docx

    doc = docx.Document(path)
    pages: list[list[str]] = [[]]

    def breaks(el) -> int:
        n = 0
        for br in el.iter(_W + "br"):
            if br.get(_W + "type") == "page":
                n += 1
        n += sum(1 for _ in el.iter(_W + "lastRenderedPageBreak"))
        return n

    def par_text(p_el) -> str:
        return "".join(t.text or "" for t in p_el.iter(_W + "t"))

    for el in doc.element.body.iterchildren():
        tag = el.tag
        if tag == _W + "p":
            for _ in range(breaks(el)):
                pages.append([])
            txt = par_text(el).strip()
            if txt:
                pages[-1].append(txt)
        elif tag == _W + "tbl":
            for _ in range(breaks(el)):
                pages.append([])
            for tr in el.iter(_W + "tr"):
                cells = [" ".join(par_text(p) for p in tc.iter(_W + "p")).strip() for tc in tr.iter(_W + "tc")]
                line = " | ".join(c for c in cells if c)
                if line:
                    pages[-1].append(line)
    out = ["\n".join(p) for p in pages]
    while len(out) > 1 and not out[-1].strip():   # sondaki bos sayfa
        out.pop()
    return out


def _doc_pages(path: str) -> list[str]:
    """Eski Word (.doc): bilgisayardaki Microsoft Word ile okunur (pywin32 gerekir)."""
    try:
        import pythoncom
        import win32com.client
    except ImportError as e:
        raise ValueError("Eski .doc bicimi icin Microsoft Word + pywin32 gerekli (ya da dosyayi .docx kaydedin)") from e
    pythoncom.CoInitialize()
    word = win32com.client.DispatchEx("Word.Application")
    word.Visible = False
    try:
        d = word.Documents.Open(path, ReadOnly=True, AddToRecentFiles=False, ConfirmConversions=False)
        try:
            text = d.Content.Text
        finally:
            d.Close(False)
    finally:
        word.Quit()
        pythoncom.CoUninitialize()
    # Word metninde \r paragraf, \x0c elle sayfa sonudur
    return [p.replace("\r", "\n").replace("\x07", " ") for p in text.split("\x0c")]


def extract_pages(path: str, ocr: str = "auto", ocr_lang: str = "tur") -> tuple[list[str], int]:
    """PDF'in her sayfasının metnini döndürür.

    ocr: "auto"  -> sadece metni olmayan sayfalara OCR uygula
         "never" -> hiç OCR yapma
         "always"-> her sayfayı OCR ile oku
    Dönüş: (sayfa_metinleri, ocr_uygulanan_sayfa_sayısı)
    """
    ext = path.lower().rsplit(".", 1)[-1]
    if ext == "docx":
        return clean_pages(_docx_pages(path)), 0
    if ext == "doc":
        return clean_pages(_doc_pages(path)), 0
    try:
        pages = _pypdf_pages(path)
    except Exception as e:  # noqa: BLE001
        log.warning("pypdf okuyamadı (%s), pdfplumber deneniyor: %s", path, e)
        pages = _pdfplumber_pages(path)
    else:
        # Bazi PDF'lerde (ozel/gomulu yazi tipi) pypdf metni bozuk ya da bos verir: pdfplumber'i da dene,
        # daha okunakli olani kullan.
        if text_quality(pages) < 0.15:
            try:
                alt = _pdfplumber_pages(path)
                if text_quality(alt) > text_quality(pages):
                    log.info("pdfplumber metni daha okunakli: %s", path)
                    pages = alt
            except Exception as e:  # noqa: BLE001
                log.warning("pdfplumber okuyamadı (%s): %s", path, e)

    ocr_count = 0
    if ocr != "never":
        can_ocr = None
        for i, txt in enumerate(pages):
            if ocr == "always" or len(txt.strip()) < MIN_CHARS_PER_PAGE:
                if can_ocr is None:
                    can_ocr = "tesseract" if ocr_available(ocr_lang) else ("windows" if win_ocr_available() else "")
                    if not can_ocr:
                        log.warning("OCR yok (Tesseract ya da Windows OCR); taranmış sayfalar okunamayacak")
                if not can_ocr:
                    break
                try:
                    pages[i] = _ocr_page(path, i, ocr_lang) if can_ocr == "tesseract" else _win_ocr_page(path, i)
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
