"""Anlaşmaları anahtar kelime puanlamasıyla otomatik kategorileme + temel bilgi çıkarma.

Tamamen yerel ve şeffaftır: bir anlaşmanın neden o kategoriye girdiği
puanlardan görülebilir. Kategoriler kategoriler.json dosyasından düzenlenebilir.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .normalize import fold

DEFAULT_CATEGORIES_FILE = Path(__file__).with_name("kategoriler.json")
OTHER = "Diğer"


def load_categories(path: str | Path | None = None) -> dict[str, list[str]]:
    p = Path(path) if path else DEFAULT_CATEGORIES_FILE
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    return {k: v for k, v in data.items() if not k.startswith("_")}


def _count(pattern: re.Pattern, text: str, cap: int) -> int:
    return min(len(pattern.findall(text)), cap)


def categorize(title: str, pages: list[str], categories: dict[str, list[str]]) -> tuple[str, dict[str, float]]:
    """(kategori, {kategori: puan}) döndürür.

    Puan: başlıkta geçen ×10, ilk sayfada ×3, metnin geri kalanında ×1
    (aynı kelimenin etkisi sınırlandırılır, tek kelime belgeyi domine etmesin).
    """
    ft = fold(title)
    first = fold(pages[0]) if pages else ""
    body = fold("\n".join(pages[1:]))
    scores: dict[str, float] = {}
    for cat, kws in categories.items():
        s = 0.0
        for kw in kws:
            pat = re.compile(r"\b" + re.escape(fold(kw)) + r"\w*")
            s += 10 * _count(pat, ft, 1) + 3 * _count(pat, first, 5) + _count(pat, body, 10)
        if s:
            scores[cat] = s
    if not scores:
        return OTHER, {}
    best = max(scores, key=scores.get)
    if scores[best] < 4:  # zayıf sinyal
        return OTHER, scores
    return best, dict(sorted(scores.items(), key=lambda kv: -kv[1]))


# ---------------------------------------------------------------- bilgi çıkarma

_MONTHS = "ocak|subat|şubat|mart|nisan|mayis|mayıs|haziran|temmuz|agustos|ağustos|eylul|eylül|ekim|kasim|kasım|aralik|aralık"
_DATE_RE = re.compile(
    rf"\b(\d{{1,2}}[./-]\d{{1,2}}[./-](?:19|20)\d{{2}}|\d{{1,2}}\s+(?:{_MONTHS})\s+(?:19|20)\d{{2}})\b", re.I
)
_COMPANY_RE = re.compile(
    r"((?:[A-ZÇĞİÖŞÜ0-9][\wÇĞİÖŞÜçğıöşü&'.\-]*\s+(?:ve\s+|&\s+)?){1,8}?"
    r"(?:A\.\s?Ş\.|ANONİM ŞİRKETİ|Anonim Şirketi|LTD\.?\s?ŞTİ\.?|Ltd\.?\s?Şti\.?|LİMİTED ŞİRKETİ|"
    r"Limited Şirketi|Inc\.|GmbH|LLC|Ltd\.|S\.A\.|PLC))"
)
_LEADING_JUNK = re.compile(r"^(?:(?:İşbu|İŞBU|Bu|BU|İle|Taraflar|TARAFLAR|Kiraya|Kiracı|Satıcı|Alıcı)\s+)+")
_AMOUNT_RE = re.compile(
    r"(?:(?:₺|\$|€|USD|EUR|TL|TRY)\s?\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?|"
    r"\d{1,3}(?:[.,]\d{3})*(?:[.,]\d{1,2})?\s?(?:₺|TL|TRY|USD|EUR|Euro|Avro|ABD Doları|Dolar|\$|€))"
)


def _uniq(seq, n):
    seen, out = set(), []
    for x in seq:
        x = re.sub(r"\s+", " ", x).strip(" ,;:-")
        k = fold(x)
        if k not in seen:
            seen.add(k)
            out.append(x)
        if len(out) >= n:
            break
    return out


def extract_meta(pages: list[str]) -> dict:
    text = "\n".join(pages)
    head = "\n".join(pages[:2])
    parties = _uniq((m.group(1) for m in _COMPANY_RE.finditer(head)), 4)
    parties = [_LEADING_JUNK.sub("", p) for p in parties]
    return {
        "taraflar": parties,
        "tarihler": _uniq(_DATE_RE.findall(text), 6),
        "tutarlar": _uniq(_AMOUNT_RE.findall(text), 5),
    }
