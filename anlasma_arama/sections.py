"""Anlaşma metnini maddelere / başlıklara böler; her parçanın sayfasını tutar."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import fold

MAX_SECTION_CHARS = 2500   # daha uzun maddeler paragraflardan bölünür
MIN_SECTION_CHARS = 15

# "MADDE 5 -", "Madde 5:", "MADDE 5.", "Madde 12 – Fesih"
# Ingilizce anlasmalar icin "ARTICLE 5", "Clause 5", "Section 5", "Art. 5" de madde basligidir
_MADDE = re.compile(r"^(madde|article|md\.|clause|section|art\.)\s*\d+[a-z]?\b", re.I)
# "5. FESİH", "5 - Fesih", "5) Fesih" (alt madde 5.1 değil)
_NUMBERED = re.compile(r"^\d{1,2}\s*[\.\-\)–]\s*(?!\d)[^\W\d_]")
# "5.1" gibi alt maddeler başlık sayılmaz (maddenin içinde kalır)


@dataclass
class Section:
    heading: str
    text: str
    page_start: int  # 1'den başlar
    page_end: int


def _is_caps_heading(line: str) -> bool:
    s = line.strip()
    letters = [c for c in s if c.isalpha()]
    if not (4 <= len(s) <= 70) or len(letters) < 4:
        return False
    if s.endswith((",", ";")):
        return False
    upper = sum(1 for c in letters if c.isupper())
    return upper / len(letters) > 0.9


def _heading_kind(line: str) -> str | None:
    s = line.strip()
    f = fold(s)
    if _MADDE.match(f):
        return "madde"
    if _NUMBERED.match(s) and len(s) < 120:
        return "numara"
    if _is_caps_heading(s):
        return "buyuk"
    return None


def guess_title(pages: list[str], fallback: str) -> str:
    """Belgenin ilk sayfasından başlığı tahmin eder."""
    keys = ("sozlesme", "anlasma", "protokol", "mutabakat", "agreement", "contract", "taahhutname", "sartname")
    first = pages[0] if pages else ""
    lines = [ln.strip() for ln in first.splitlines() if ln.strip()][:15]
    for ln in lines:
        if any(k in fold(ln) for k in keys) and len(ln) < 150:
            return ln.strip(" -–:")
    return fallback


def split_sections(pages: list[str]) -> list[Section]:
    lines: list[tuple[str, int]] = []
    for pno, txt in enumerate(pages, start=1):
        for ln in txt.splitlines():
            lines.append((ln, pno))

    kinds = [_heading_kind(ln) for ln, _ in lines]
    strong = sum(1 for k in kinds if k in ("madde", "numara"))
    # Madde/numara başlığı yeterince varsa büyük harfli satırları başlık sayma
    use_caps = strong < 3

    sections: list[Section] = []
    cur_head = "Giriş"
    cur_lines: list[str] = []
    cur_start = 1
    cur_end = 1

    def flush():
        body = "\n".join(cur_lines).strip()
        if cur_head == "Giriş" and len(body) < MIN_SECTION_CHARS:
            return  # başlık öncesi kısa kırıntı
        sections.append(Section(cur_head, body, cur_start, cur_end))

    for (ln, pno), kind in zip(lines, kinds):
        is_head = kind in ("madde", "numara") or (use_caps and kind == "buyuk")
        if is_head:
            flush()
            cur_head = ln.strip()
            cur_lines = []
            cur_start = cur_end = pno
            continue
        if not cur_lines:
            cur_start = pno
        cur_lines.append(ln)
        cur_end = pno
    flush()

    # Hiç başlık bulunamadıysa sayfa sayfa böl
    if len(sections) <= 1 and len(pages) > 1:
        sections = [Section(f"Sayfa {i}", t, i, i) for i, t in enumerate(pages, 1) if t.strip()]

    # Çok uzun parçaları paragraflardan böl
    out: list[Section] = []
    for s in sections:
        if len(s.text) <= MAX_SECTION_CHARS:
            out.append(s)
            continue
        out.extend(_chunk(s))
    return out


def _chunk(s: Section) -> list[Section]:
    # Sayfa bilgisini koruyamıyoruz (tek metin), bu yüzden aralığı paylaştırıyoruz
    paras = re.split(r"\n\s*\n|\n(?=\d+\.\d+)", s.text)
    chunks, buf = [], ""
    for p in paras:
        if buf and len(buf) + len(p) > MAX_SECTION_CHARS:
            chunks.append(buf)
            buf = ""
        buf = (buf + "\n\n" + p) if buf else p
    if buf:
        chunks.append(buf)
    n = len(chunks)
    span = s.page_end - s.page_start
    res = []
    for i, c in enumerate(chunks):
        ps = s.page_start + (span * i) // n
        pe = s.page_start + (span * (i + 1)) // n if i < n - 1 else s.page_end
        head = s.heading if i == 0 else f"{s.heading} (devam)"
        res.append(Section(head, c.strip(), ps, max(ps, pe)))
    return res
