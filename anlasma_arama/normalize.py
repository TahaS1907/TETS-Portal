"""Türkçe metin normalizasyonu.

fold() her karakteri TEK bir karaktere çevirir; böylece normalleştirilmiş
metindeki bir konum, orijinal metindeki aynı konuma denk gelir. Bu sayede
aramayı normalleştirilmiş metinde yapıp vurguyu orijinal metinde gösterebiliriz.

"FESİH", "fesih", "Fesıh", "fesih" -> hepsi "fesih"
"Şirket", "sirket" -> "sirket"
"""
from __future__ import annotations

import re

_TR_MAP = str.maketrans({
    "İ": "i", "I": "i", "ı": "i", "Î": "i", "î": "i",
    "Ş": "s", "ş": "s",
    "Ğ": "g", "ğ": "g",
    "Ü": "u", "ü": "u", "Û": "u", "û": "u",
    "Ö": "o", "ö": "o",
    "Ç": "c", "ç": "c",
    "Â": "a", "â": "a",
    "’": "'", "‘": "'", "“": '"', "”": '"',
    " ": " ",
})


def fold(text: str) -> str:
    """Büyük/küçük harf ve Türkçe karakter farkını ortadan kaldırır (uzunluk korunur)."""
    t = text.translate(_TR_MAP)
    low = t.lower()
    if len(low) == len(t):
        return low
    # Nadir durum: lower() bir karakteri iki karaktere çevirdi; tek tek işle.
    return "".join(c.lower() if len(c.lower()) == 1 else c for c in t)


_WORD_RE = re.compile(r"\w+", re.UNICODE)


def words(text: str) -> list[str]:
    return _WORD_RE.findall(fold(text))


_SOFTEN = {"p": "b", "t": "d", "k": "g"}
_VOWELS = set("aeiou")


def variants(term: str) -> list[str]:
    """Türkçe ses olaylarına karşı kelimenin ek almış köklerini üretir.

    fesih -> fesh (feshedilir, feshi)      ünlü düşmesi
    akit  -> akd  (akdi, akdedilmiş)        ünlü düşmesi + yumuşama
    talep -> taleb (talebi)                 ünsüz yumuşaması
    """
    out = [term]
    if len(term) < 4 or not term.isalpha():
        return out
    last = term[-1]
    if last not in _VOWELS:
        # ünlü düşmesi: ...C(ı/i/u/ü)C  -> ...CC
        if term[-2] in "iu" and term[-3] not in _VOWELS:
            # akit -> akd (akt değil), fesih -> fesh
            out.append(term[:-2] + _SOFTEN.get(last, last))
        if last in _SOFTEN:
            out.append(term[:-1] + _SOFTEN[last])
    return list(dict.fromkeys(out))


def load_synonyms(path=None) -> dict[str, list[str]]:
    """es_anlamlilar.json: {"fesih": ["sona erdirme", "termination"], ...} (anahtarlar normalize edilir)."""
    import json
    from pathlib import Path

    p = Path(path) if path else Path(__file__).with_name("es_anlamlilar.json")
    if not p.exists():
        return {}
    with open(p, encoding="utf-8") as f:
        data = json.load(f)
    out: dict[str, list[str]] = {}
    for k, alts in data.items():
        if k.startswith("_"):
            continue
        key = " ".join(words(k))
        out.setdefault(key, []).extend(alts)
        for a in alts:  # iki yonlu: "termination" aranirsa "fesih" de bulunur
            out.setdefault(" ".join(words(a)), []).append(k)
    return out


def _group(ws: list[str], synonyms: dict | None) -> list[tuple]:
    """Bir arama parcasi: ('p', kelime) onek araması | ('f', [kelimeler]) bitisik ifade.
    Es anlamlilar ayni gruba VEYA olarak eklenir."""
    atoms: list[tuple] = [("p", ws[0])] if len(ws) == 1 else [("f", ws)]
    for alt in (synonyms or {}).get(" ".join(ws), []):
        aw = words(alt)
        if aw:
            atoms.append(("p", aw[0]) if len(aw) == 1 else ("f", aw))
    return atoms


def parse_query(query: str, synonyms: dict | None = None) -> dict:
    """Arama cumlesini parcalar.

    - normal kelimeler: onek olarak aranir (fesih -> fesihten, fesihle ...)
    - "tirnak ici": birebir ifade olarak aranir
    - -kelime: o kelimeyi icerenleri haric tutar
    - parca no / kod (rakam + tire/egik cizgi/nokta): 325-035-002-0 bitisik ifade olarak aranir
      (parcalara bolunup alakasiz belgelerle eslesmez)
    - synonyms verilirse es anlamlilar da aranir (fesih -> sona erdirme, termination ...)
    """
    groups: list[list[tuple]] = []
    excluded: list[str] = []

    for m in re.finditer(r'"([^"]+)"|(\S+)', query):
        if m.group(1):
            ws = words(m.group(1))
            if ws:
                groups.append(_group(ws, synonyms))
            continue
        tok = m.group(2)
        neg = tok.startswith("-") and len(tok) > 1
        body = tok[1:] if neg else tok
        ws = words(body)
        if not ws:
            continue
        if neg:
            excluded.extend(ws)
        elif len(ws) > 1 and re.search(r"\d", body):
            groups.append(_group(ws, synonyms))   # parca no / kod
        else:
            groups.extend(_group([w], synonyms) for w in ws)
    terms = [g[0][1] for g in groups if g[0][0] == "p"]
    phrases = [g[0][1] for g in groups if g[0][0] == "f"]
    return {"groups": groups, "terms": terms, "phrases": phrases, "excluded": excluded}


def _atom_fts(a: tuple) -> list[str]:
    kind, v = a
    if kind == "p":
        return [f'"{x}"*' for x in variants(v)]
    return ['"' + " ".join(v) + '"']


def to_fts_query(parsed: dict) -> str | None:
    """parse_query ciktisini SQLite FTS5 sorgusuna cevirir."""
    pos = []
    for g in parsed["groups"]:
        alts = [x for a in g for x in _atom_fts(a)]
        pos.append(alts[0] if len(alts) == 1 else "(" + " OR ".join(alts) + ")")
    if not pos:
        return None
    q = " AND ".join(pos)
    for e in parsed["excluded"]:
        q += f' NOT "{e}"*'
    return q


def match_regex(parsed: dict) -> re.Pattern | None:
    """Vurgulama icin normallestirilmis metinde eslesmeleri bulan regex."""
    parts = []
    for g in parsed["groups"]:
        for kind, v in g:
            if kind == "p":
                parts += [rf"\b{re.escape(x)}\w*" for x in variants(v)]
            else:
                parts.append(r"\b" + r"\W+".join(re.escape(w) for w in v) + r"\b")
    if not parts:
        return None
    # Uzun ifadeler once denensin
    parts.sort(key=len, reverse=True)
    return re.compile("|".join(parts), re.UNICODE)
