"""PN Arama: parca katalogunda (PN, aciklama, kategori, CLP, pool, interchangeable) yazdikca arama.

- Veriler kullanicinin verdigi Excel/CSV dosyalarindan bir kez yuklenir ve bilgisayarda SQLite'ta saklanir
  (%LOCALAPPDATA%\\TETS-Portal\\pn_arama.db). Program her acilista oradan okur; dosyaya tekrar gerek yoktur.
  config.yaml'da pn_arama.veritabani verilirse ortak klasordeki tek bir veritabani herkesce kullanilir.
- Yukleme "ekle/guncelle" mantigindadir: ayni PN tekrar gelirse dosyadaki dolu alanlar eskisinin yerine yazilir,
  dosyada olmayan alanlar korunur. Boylece PN/aciklama bir dosyadan, pool ya da interchangeable baska bir
  dosyadan yuklenebilir. Ayni PN dosyada birden fazla satirda ise (her satirda bir interchangeable gibi)
  satirlar birlestirilir.
- Arama Google mantigindadir: PN (tire/bosluk farki yok) tam > bastan > icinde > interchangeable PN'de,
  sonra aciklama/kategori kelimeleri. Hic sonuc yoksa en yakin (benzer) sonuclar gosterilir.
"""
from __future__ import annotations

import heapq
import os
import re
import sqlite3
from bisect import bisect_left
from dataclasses import dataclass, field
from datetime import datetime
from difflib import get_close_matches
from pathlib import Path

import numpy as np
import pandas as pd

from .normalize import clean, key
from .pmp import hkey, read_csv

FIELDS = ("pn", "desc", "category", "subcat", "clp", "pool", "vendor", "muh", "muh_mail", "notes", "inter")
LABELS = {"pn": "PN", "desc": "PN Description", "category": "PN Category", "subcat": "Sub Category",
          "clp": "CLP", "pool": "Pool", "vendor": "Vendor", "muh": "Mühendislik", "notes": "Notes", "muh_mail": "Mühendislik Mail",
          "inter": "Interchangeable PN's"}
DB_COLS = ("pnk",) + FIELDS              # veritabanindaki sira (inter: satir satir PN listesi)

# Baslik eslestirme: once birebir, sonra "icinde gecen" (sira onemli: SUBCATEGORY, CATEGORY'den once bakilir)
ALIASES = {
    "pn": (["PN", "PARTNO", "PARTNUMBER", "PARTNUM", "PIDPN", "FAPN", "PARCANO", "PARCANUMARASI", "MATERIAL",
            "MALZEME", "MALZEMENO", "ITEMNO", "MPN"], []),
    "subcat": (["SUBCATEGORY", "PNSUBCATEGORY", "SUBCAT", "ALTKATEGORI", "SUBGROUP"], ["SUBCAT", "ALTKATEGORI"]),
    "category": (["PNCATEGORY", "CATEGORY", "PARTCATEGORY", "PIDCATEGORY", "KATEGORI", "CAT", "PNGROUP"],
                 ["CATEGORY", "KATEGORI"]),
    "inter": (["INTERCHANGEABLEPNS", "INTERCHANGEABLEPN", "INTERCHANGEABLE", "INTERCHANGEABILITY", "IPN",
               "ALTERNATEPN", "ALTERNATEPNS", "ALTPN", "ALTERNATIVEPN", "MUADIL", "MUADILPN", "ESDEGERPN"],
              ["INTERCHANG", "ALTERNAT", "MUADIL"]),
    "pool": (["POOL", "POOLPART", "ISPOOL", "POOLED", "POOLSTATUS", "POOLPN", "HAVUZ"], ["POOL", "HAVUZ"]),
    "clp": (["CLP", "CLPPRICE", "CLPUSD", "CATALOGLISTPRICE", "CATALOGPRICE", "LISTPRICE"], ["CLP"]),
    "muh_mail": (["MUHENDISLIKMAIL", "MUHENDISLIKMAILADI", "MUHENDISLIKMAILADRESI", "MUHENDISLIKEMAIL",
                  "MUHENDISMAIL", "ENGINEERINGMAIL", "ENGINEERMAIL", "MAIL", "EMAIL", "MAILADI", "MAILADRESI"],
                 ["MAIL"]),
    "muh": (["MUHENDISLIK", "MUHENDIS", "MUHENDISLIKBIRIMI", "ENGINEERING", "ENGINEER", "ENGINEERINGGROUP"],
            ["MUHENDIS", "ENGINEER"]),
    "vendor": (["VENDOR", "VENDORNAME", "VENDORS", "SUPPLIER", "SUPPLIERNAME", "TEDARIKCI", "SATICI",
                "REPAIRVENDOR", "VENDORCODE"], ["VENDOR", "SUPPLIER", "TEDARIK"]),
    "notes": (["NOTES", "NOTE", "NOT", "NOTLAR", "REMARK", "REMARKS", "COMMENT", "COMMENTS", "YORUM"],
              ["NOTE", "REMARK", "COMMENT", "NOTLAR"]),
    "desc": (["PNDESC", "PNDESCRIPTION", "DESCRIPTION", "DESC", "PARTDESCRIPTION", "PARTDESC", "ACIKLAMA",
              "TANIM", "NOMENCLATURE", "KEYWORD"], ["DESC", "ACIKLAMA", "NOMENCLATURE"]),
}
NO_POOL = {"", "N", "NO", "NOT", "NONE", "FALSE", "0", "HAYIR", "YOK", "NON POOL", "NONPOOL", "NOT POOL", "X"}
_SPLIT = re.compile(r"[,;|\n\r\t]+|\s{2,}|\s+/\s+")
LIMIT = 300


def default_db_path(cfg: dict | None = None) -> Path:
    p = ((cfg or {}).get("pn_arama") or {}).get("veritabani")
    if p:
        return Path(p)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TETS-Portal" / "pn_arama.db"


def is_pool(value) -> bool:
    return clean(value) not in NO_POOL


def split_pns(value) -> list[str]:
    """'A-1, B-2 / C-3' gibi hucreleri tek tek PN'lere ayirir (tekrarlar atilir, sira korunur)."""
    out, seen = [], set()
    pieces = []
    for part in _SPLIT.split(fmt(value)):
        toks = part.split()
        # "123-4 567-8" gibi tek bosluklu listeler: her parca PN'e benziyorsa ayri ayri alinir
        if len(toks) > 1 and all(len(t) >= 4 and any(ch.isdigit() for ch in t) for t in toks):
            pieces += toks
        else:
            pieces.append(part)
    for part in pieces:
        p = part.strip()
        k = key(p)
        if k and clean(p) and k not in seen:
            seen.add(k)
            out.append(p)
    return out


def fmt(value) -> str:
    """Hucre degerini ekranda gosterilecek metne cevirir (1250.0 -> 1250, NaN -> '')."""
    if value is None or (isinstance(value, float) and value != value):
        return ""
    if isinstance(value, float):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    s = str(value).strip()
    return "" if s.upper() in {"NAN", "NONE", "NULL", "NAT"} else s


# --------------------------------------------------------------------------- dosya okuma / kolon bulma
def guess_columns(columns) -> dict:
    """Her alan icin dosyadaki kolonu tahmin eder; ayni kolon iki alana verilmez."""
    keys = [(hkey(c), str(c)) for c in columns]
    used, res = set(), {}
    for f, (exact, contains) in ALIASES.items():
        hit = next((c for n in exact for k, c in keys if k == n and c not in used), None)
        if not hit:
            hit = next((c for n in contains for k, c in keys if n in k and c not in used), None)
        res[f] = hit
        if hit:
            used.add(hit)
    return {f: res.get(f) for f in FIELDS}


def _with_header(raw: pd.DataFrame) -> pd.DataFrame:
    """Ustte bos/baslik satirlari varsa PN kolonu gorulen ilk satiri baslik yapar."""
    raw = raw.dropna(how="all").dropna(axis=1, how="all")
    if guess_columns(raw.columns)["pn"]:
        return raw.reset_index(drop=True)
    for i in range(min(15, len(raw))):
        row = [fmt(x) or f"Kolon{j + 1}" for j, x in enumerate(raw.iloc[i].tolist())]
        if guess_columns(row)["pn"]:
            new = raw.iloc[i + 1:].copy()
            new.columns = row
            return new.reset_index(drop=True)
    return raw.reset_index(drop=True)


def read_sheets(path: str | Path) -> dict[str, pd.DataFrame]:
    """Dosyadaki tum sayfalari (CSV icin tek sayfa) baslik satiri bulunmus olarak dondurur."""
    path = Path(path)
    if path.suffix.lower() in (".csv", ".txt"):
        return {"CSV": _with_header(read_csv(path))}
    sheets = pd.read_excel(path, sheet_name=None, dtype=object)
    return {str(n): _with_header(df) for n, df in sheets.items() if not df.dropna(how="all").empty}


def best_sheet(sheets: dict[str, pd.DataFrame]) -> str | None:
    """PN kolonu bulunan ve en cok alani taniyan sayfa."""
    if not sheets:
        return None
    score = lambda n: (bool(guess_columns(sheets[n].columns)["pn"]),
                       sum(1 for v in guess_columns(sheets[n].columns).values() if v), len(sheets[n]))
    return max(sheets, key=score)


# --------------------------------------------------------------------------- katalog
@dataclass
class Part:
    pn: str
    desc: str = ""
    category: str = ""
    subcat: str = ""
    clp: str = ""
    pool: str = ""
    vendor: str = ""
    muh: str = ""
    muh_mail: str = ""
    notes: str = ""
    inter: list[str] = field(default_factory=list)
    pnk: str = ""
    text: str = ""            # aciklama + kategori + alt kategori + muhendislik (arama icin, Turkce harfsiz buyuk harf)
    inter_keys: tuple = ()

    @property
    def in_pool(self) -> bool:
        return is_pool(self.pool)


SCHEMA = """
CREATE TABLE IF NOT EXISTS parts (pnk TEXT PRIMARY KEY, pn TEXT, desc TEXT, category TEXT, subcat TEXT,
                                  clp TEXT, pool TEXT, inter TEXT, updated TEXT, muh TEXT, muh_mail TEXT,
                                  vendor TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


class PnKatalog:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.parts: list[Part] = []
        self.by_key: dict[str, Part] = {}
        self.reload()

    # ------------------------------------------------------------------ veritabani
    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.db_path, timeout=30)
        con.executescript(SCHEMA)
        have = {r[1] for r in con.execute("PRAGMA table_info(parts)")}
        for c in DB_COLS:                       # eski surumle olusmus veritabanina yeni alanlar eklenir
            if c not in have:
                con.execute(f"ALTER TABLE parts ADD COLUMN {c} TEXT")
        return con

    def reload(self):
        """Veritabanindaki tum parcalari bellege alir (arama bellekten yapilir, cok hizlidir)."""
        parts = []
        if self.db_path.exists():
            con = self._conn()
            try:
                rows = con.execute(f"SELECT {', '.join(DB_COLS)} FROM parts").fetchall()
                self.meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
            finally:
                con.close()
            for r in rows:
                parts.append(self._part(dict(zip(DB_COLS, r))))
        else:
            self.meta = {}
        parts.sort(key=lambda p: p.pnk)
        self.parts = parts
        self.by_key = {p.pnk: p for p in parts}
        self._keys = [p.pnk for p in parts]
        self.users: dict[str, list[Part]] = {}           # interchangeable PN -> onu listeleyen parcalar
        for p in parts:
            for k in p.inter_keys:
                self.users.setdefault(k, []).append(p)
        self._idx = {p.pnk: i for i, p in enumerate(parts)}
        self._build_index()
        self._vocab = None

    @staticmethod
    def _part(row: dict) -> Part:
        inter = [x for x in (row.get("inter") or "").split("\n") if x]
        vals = {f: row.get(f) or "" for f in FIELDS if f != "inter"}
        return Part(**vals, inter=inter, pnk=row.get("pnk") or key(vals["pn"]),
                    text=" ".join(clean(vals[f]) for f in ("desc", "category", "subcat", "muh", "vendor", "notes")
                                  if vals[f]),
                    inter_keys=tuple(key(x) for x in inter))

    def __len__(self):
        return len(self.parts)

    @property
    def n_pool(self) -> int:
        return sum(1 for p in self.parts if p.in_pool)

    def import_frame(self, df: pd.DataFrame, cols: dict, source: str = "", reload: bool = True) -> dict:
        """Kolon eslesmesi verilen tabloyu ekler/gunceller. Doner: {'okunan','yeni','guncellenen','atlanan'}."""
        if not cols.get("pn") or cols["pn"] not in df.columns:
            raise ValueError("PN kolonu seçilmeli.")
        present = [f for f in FIELDS if f != "pn" and cols.get(f) and cols[f] in df.columns]
        merged: dict[str, dict] = {}
        skipped = 0
        for rec in df.to_dict("records"):
            pn = fmt(rec.get(cols["pn"]))
            k = key(pn)
            if not k or not clean(pn):
                skipped += 1
                continue
            m = merged.setdefault(k, {"pn": pn, "inter": []})
            for f in present:
                if f == "inter":
                    m["inter"] += split_pns(rec.get(cols[f]))
                else:
                    v = fmt(rec.get(cols[f]))
                    if v and not m.get(f):
                        m[f] = v
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        con = self._conn()
        new = upd = 0
        try:
            with con:
                old = {r[0]: r for r in con.execute(f"SELECT {', '.join(DB_COLS)} FROM parts")}
                rows = []
                for k, m in merged.items():
                    inter = [x for x in split_pns("\n".join(m["inter"])) if key(x) != k]
                    o = old.get(k)
                    if o:
                        upd += 1
                        cur = {c: v or "" for c, v in zip(DB_COLS, o)}
                    else:
                        new += 1
                        cur = {c: "" for c in DB_COLS} | {"pnk": k, "pn": m["pn"]}
                    for f in present:
                        if f == "inter":
                            cur["inter"] = "\n".join(inter)          # dosyadaki liste eskisinin yerine gecer
                        elif m.get(f):
                            cur[f] = m[f]
                    rows.append(tuple(cur[c] for c in DB_COLS) + (now,))
                con.executemany(f"INSERT OR REPLACE INTO parts ({', '.join(DB_COLS)}, updated) "
                                f"VALUES ({', '.join('?' * (len(DB_COLS) + 1))})", rows)
                con.execute("INSERT OR REPLACE INTO meta VALUES ('son_yukleme', ?)", (now,))
                if source:
                    con.execute("INSERT OR REPLACE INTO meta VALUES ('son_dosya', ?)", (source,))
        finally:
            con.close()
        if reload:
            self.reload()
        return {"okunan": len(merged), "yeni": new, "guncellenen": upd, "atlanan": skipped}

    def clear(self):
        con = self._conn()
        try:
            with con:
                con.execute("DELETE FROM parts")
                con.execute("DELETE FROM meta")
        finally:
            con.close()
        self.reload()

    # ------------------------------------------------------------------ arama
    def get(self, pn) -> Part | None:
        return self.by_key.get(key(pn))

    def used_by(self, pn) -> list[Part]:
        """Bu PN'i kendi interchangeable listesinde yazan parcalar."""
        return list(self.users.get(key(pn), []))

    def interchangeables(self, part: Part) -> list[str]:
        """Parcanin kendi listesi + onu listeleyen parcalar (iki yonlu)."""
        out, seen = [], {part.pnk}
        for x in part.inter + [p.pn for p in self.used_by(part.pn)]:
            if key(x) not in seen:
                seen.add(key(x))
                out.append(x)
        return out

    def _build_index(self):
        """Arama yazdikca anlik olsun diye her alan tek bir metinde birlestirilir; eslesmeler C hizinda bulunur."""
        def blob(lines):
            starts, pos = [], 0
            for line in lines:
                starts.append(pos)
                pos += len(line) + 1
            return "\n".join(lines), np.array(starts, dtype=np.int64)
        self._pn_blob, self._pn_st = blob(self._keys)
        self._in_blob, self._in_st = blob([" ".join(p.inter_keys) for p in self.parts])
        self._tx_blob, self._tx_st = blob([p.text for p in self.parts])

    @staticmethod
    def _lines(blob: str, starts, pattern: str) -> set[int]:
        pos = [m.start() for m in re.finditer(pattern, blob)]
        if not pos:
            return set()
        return set((np.searchsorted(starts, np.array(pos, dtype=np.int64), side="right") - 1).tolist())

    def search(self, text: str, only_pool: bool = False, limit: int = LIMIT) -> tuple[list[Part], str]:
        """Doner: (sonuclar, not). Not bos degilse tam eslesme bulunamamis, benzerler gosteriliyordur.

        Siralama: PN birebir > PN ile baslayan > PN icinde gecen > interchangeable PN birebir >
        interchangeable PN icinde > aciklamada kelime basi > aciklamada icinde gecen. Esitlikte kisa PN once."""
        q = (text or "").strip()
        if not q or not self.parts:
            return [], ""
        qk = key(q)
        words = [w for w in clean(q).split(" ") if w] if len(clean(q)) >= 2 else []
        rank: dict[int, int] = {}

        def add(ids, r):
            for i in ids:
                if i not in rank:
                    rank[i] = r

        if qk:
            i = bisect_left(self._keys, qk)                   # bastan eslesenler (sirali listede ardisik)
            j = i
            while j < len(self._keys) and self._keys[j].startswith(qk):
                j += 1
            add([x for x in range(i, j) if self._keys[x] == qk], 0)
            add(range(i, j), 1)
            if len(qk) >= 2:
                add(self._lines(self._pn_blob, self._pn_st, re.escape(qk)), 2)
                add([self._idx[p.pnk] for p in self.users.get(qk, [])], 3)
                add(self._lines(self._in_blob, self._in_st, re.escape(qk)), 4)
        if words:
            anyw = set.intersection(*[self._lines(self._tx_blob, self._tx_st, re.escape(w)) for w in words])
            if anyw:
                st = set.intersection(*[self._lines(self._tx_blob, self._tx_st, r"(?<![A-Z0-9])" + re.escape(w))
                                        for w in words])
                add(anyw & st, 5)
                add(anyw, 6)
        items = [(r, len(self._keys[i]), self._keys[i], i) for i, r in rank.items()
                 if not only_pool or self.parts[i].in_pool]
        if items:
            return [self.parts[t[3]] for t in heapq.nsmallest(limit, items)], ""
        pool_ok = (lambda p: p.in_pool) if only_pool else (lambda p: True)
        return self._similar(qk, words, pool_ok, limit)

    def _similar(self, qk: str, words: list[str], pool_ok, limit: int) -> tuple[list[Part], str]:
        """Hic eslesme yoksa: aciklamada yazim hatasina dayanikli arama ve PN'in sonu kisaltilarak bastan eslesme.
        Rakam iceren sorguda once PN'e, harf sorgusunda once aciklamaya bakilir."""
        def by_desc():
            if not words:
                return None
            vocab = self._vocabulary()
            alts = [get_close_matches(w, vocab, n=3, cutoff=0.75) or [w] for w in words]
            ids = set.intersection(*[self._lines(self._tx_blob, self._tx_st, "|".join(re.escape(a) for a in alt))
                                     for alt in alts])
            hits = [self.parts[i] for i in sorted(ids) if pool_ok(self.parts[i])]
            if hits:
                used = ", ".join("/".join(a) for a in alts)
                return hits[:limit], f"Birebir eşleşme yok; benzer yazımlar gösteriliyor ({used})."
            return None

        def by_pn():
            for n in range(len(qk) - 1, 2, -1):
                pre = qk[:n]
                i = bisect_left(self._keys, pre)
                hits = []
                while i < len(self._keys) and self._keys[i].startswith(pre) and len(hits) < limit:
                    if pool_ok(self.parts[i]):
                        hits.append(self.parts[i])
                    i += 1
                if hits:
                    return hits, f'"{qk}" ile birebir PN yok; "{pre}" ile başlayan benzer PN\'ler gösteriliyor.'
            return None

        order = (by_pn, by_desc) if any(ch.isdigit() for ch in qk) else (by_desc, by_pn)
        for fn in order:
            r = fn()
            if r:
                return r
        return [], ""

    def _vocabulary(self) -> list[str]:
        if self._vocab is None:
            self._vocab = sorted({w for p in self.parts for w in re.split(r"[^A-Z0-9]+", p.text) if len(w) >= 3})
        return self._vocab

    def to_frame(self, parts: list[Part]) -> pd.DataFrame:
        return pd.DataFrame([{LABELS[f]: (", ".join(self.interchangeables(p)) if f == "inter" else getattr(p, f))
                              for f in FIELDS} for p in parts])
