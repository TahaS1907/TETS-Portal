"""EO Arama: EO (engineering order) altinda takilan / sokulen PN'ler; yazdikca arama.

- Veri kullanicinin Excel/CSV dosyasindan bir kez yuklenir, bilgisayarda SQLite'ta saklanir
  (%LOCALAPPDATA%\\TETS-Portal\\eo_arama.db; config.yaml'da eo_arama.veritabani ile ortak klasor verilebilir).
- Bir EO altinda birden fazla satir olabilir (her satir bir takilan / sokulen PN cifti); siralari korunur.
  Excel'de EO sadece ilk satirda yazip alttakileri bos birakmak da olur (EO asagi dogru doldurulur).
  Bir hucrede birden fazla PN varsa (virgul / alt alta) ayri satirlara bolunur.
- Ayni EO tekrar yuklenirse o EO'nun satirlari dosyadakilerle degistirilir; diger EO'lar korunur.
- Arama: EO (tire/bosluk farki yok) birebir > bastan > icinde; takilan / sokulen PN; EO aciklamasi kelimeleri.
"""
from __future__ import annotations

import os
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from itertools import zip_longest
from pathlib import Path

import pandas as pd

from .normalize import clean, key
from .pmp import hkey, read_csv
from .pn_arama import fmt, split_pns

FIELDS = ("eo", "eo_desc", "takilan", "sokulen", "notes")
LABELS = {"eo": "EO", "eo_desc": "EO Açıklama", "takilan": "Takılan PN", "sokulen": "Sökülen PN", "notes": "Notes"}
ALIASES = {
    "eo": (["EO", "EONO", "EONUMBER", "EONUM", "ENGINEERINGORDER", "EOREF", "EOREFERENCE", "MODNO"], []),
    "eo_desc": (["EODESC", "EODESCRIPTION", "EOTITLE", "EOACIKLAMA", "EOTANIM", "TITLE", "BASLIK", "DESCRIPTION",
                 "ACIKLAMA", "SUBJECT", "KONU"], ["TITLE", "DESC", "ACIKLAMA", "BASLIK"]),
    "takilan": (["TAKILANPN", "TAKILAN", "INSTALLEDPN", "INSTALLPN", "PNIN", "INPN", "NEWPN", "YENIPN", "POSTMODPN",
                 "PNON", "ONPN"], ["TAKILAN", "INSTALL", "YENI", "NEWPN", "POSTMOD"]),
    "sokulen": (["SOKULENPN", "SOKULEN", "REMOVEDPN", "REMOVEPN", "PNOUT", "OUTPN", "OLDPN", "ESKIPN", "PREMODPN",
                 "PNOFF", "OFFPN"], ["SOKULEN", "REMOV", "ESKI", "OLDPN", "PREMOD"]),
    "notes": (["NOTES", "NOTE", "NOT", "NOTLAR", "REMARK", "REMARKS", "COMMENT", "COMMENTS"], ["NOTE", "REMARK"]),
}
LIMIT = 300


def default_db_path(cfg: dict | None = None) -> Path:
    p = ((cfg or {}).get("eo_arama") or {}).get("veritabani")
    if p:
        return Path(p)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TETS-Portal" / "eo_arama.db"


def guess_columns(columns) -> dict:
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
    raw = raw.dropna(how="all").dropna(axis=1, how="all")
    if guess_columns(raw.columns)["eo"]:
        return raw.reset_index(drop=True)
    for i in range(min(15, len(raw))):
        row = [fmt(x) or f"Kolon{j + 1}" for j, x in enumerate(raw.iloc[i].tolist())]
        if guess_columns(row)["eo"]:
            new = raw.iloc[i + 1:].copy()
            new.columns = row
            return new.reset_index(drop=True)
    return raw.reset_index(drop=True)


def read_sheets(path: str | Path) -> dict[str, pd.DataFrame]:
    path = Path(path)
    if path.suffix.lower() in (".csv", ".txt"):
        return {"CSV": _with_header(read_csv(path))}
    sheets = pd.read_excel(path, sheet_name=None, dtype=object)
    return {str(n): _with_header(df) for n, df in sheets.items() if not df.dropna(how="all").empty}


def best_sheet(sheets: dict[str, pd.DataFrame]) -> str | None:
    if not sheets:
        return None
    g = {n: guess_columns(df.columns) for n, df in sheets.items()}
    return max(sheets, key=lambda n: (bool(g[n]["eo"]), sum(1 for v in g[n].values() if v), len(sheets[n])))


@dataclass
class EoRow:
    takilan: str = ""
    sokulen: str = ""
    notes: str = ""


@dataclass
class Eo:
    eo: str
    desc: str = ""
    rows: list[EoRow] = field(default_factory=list)
    eok: str = ""
    text: str = ""

    def pn_keys(self) -> set[str]:
        return {key(x) for r in self.rows for x in (r.takilan, r.sokulen) if key(x)}


SCHEMA = """
CREATE TABLE IF NOT EXISTS eo_rows (eok TEXT, eo TEXT, eo_desc TEXT, takilan TEXT, sokulen TEXT, notes TEXT,
                                    sira INTEGER, updated TEXT);
CREATE INDEX IF NOT EXISTS ix_eo_rows ON eo_rows(eok);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


class EoKatalog:
    def __init__(self, db_path: str | Path):
        self.db_path = Path(db_path)
        self.meta: dict = {}
        self.eos: list[Eo] = []
        self.reload()

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(self.db_path, timeout=30)
        con.executescript(SCHEMA)
        return con

    def reload(self):
        eos: dict[str, Eo] = {}
        meta = {}
        if self.db_path.exists():
            con = self._conn()
            try:
                rows = con.execute("SELECT eok, eo, eo_desc, takilan, sokulen, notes FROM eo_rows "
                                   "ORDER BY eok, sira").fetchall()
                meta = dict(con.execute("SELECT k, v FROM meta").fetchall())
            finally:
                con.close()
            for eok, eo, desc, tak, sok, notes in rows:
                e = eos.setdefault(eok, Eo(eo=eo or "", desc=desc or "", eok=eok))
                if desc and not e.desc:
                    e.desc = desc
                e.rows.append(EoRow(tak or "", sok or "", notes or ""))
        for e in eos.values():
            e.text = " ".join(clean(x) for x in [e.desc] + [r.notes for r in e.rows] if x)
        self.meta = meta
        self.eos = sorted(eos.values(), key=lambda e: e.eok)
        self.by_key = {e.eok: e for e in self.eos}

    def __len__(self):
        return len(self.eos)

    @property
    def n_rows(self) -> int:
        return sum(len(e.rows) for e in self.eos)

    def get(self, eo) -> Eo | None:
        return self.by_key.get(key(eo))

    def import_frame(self, df: pd.DataFrame, cols: dict, source: str = "", reload: bool = True) -> dict:
        """Doner: {'eo', 'satir', 'yeni', 'guncellenen', 'atlanan'}."""
        if not cols.get("eo") or cols["eo"] not in df.columns:
            raise ValueError("EO kolonu seçilmeli.")
        if not any(cols.get(f) in df.columns for f in ("takilan", "sokulen")):
            raise ValueError("Takılan PN ya da Sökülen PN kolonundan en az biri seçilmeli.")
        get = lambda rec, f: fmt(rec.get(cols[f])) if cols.get(f) in df.columns else ""
        data: dict[str, dict] = {}
        cur_eo = cur_desc = ""
        skipped = 0
        for rec in df.to_dict("records"):
            eo, desc = get(rec, "eo"), get(rec, "eo_desc")
            tak, sok, notes = split_pns(get(rec, "takilan")), split_pns(get(rec, "sokulen")), get(rec, "notes")
            if eo and key(eo):
                if key(eo) != key(cur_eo):
                    cur_desc = ""
                cur_eo = eo
                cur_desc = desc or cur_desc
            elif not (tak or sok):
                skipped += 1
                continue
            if not cur_eo:                         # EO'su hic yazilmamis ilk satirlar
                skipped += 1
                continue
            d = data.setdefault(key(cur_eo), {"eo": cur_eo, "desc": "", "rows": []})
            d["desc"] = d["desc"] or cur_desc
            for i, (t, s) in enumerate(zip_longest(tak, sok, fillvalue="")):
                row = (t, s, notes if i == 0 else "")
                if (t or s) and row not in d["rows"]:
                    d["rows"].append(row)
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        con = self._conn()
        try:
            with con:
                old = {r[0] for r in con.execute("SELECT DISTINCT eok FROM eo_rows")}
                for eok, d in data.items():
                    if not d["desc"]:                  # dosyada aciklama yoksa eskisi korunur
                        r = con.execute("SELECT eo_desc FROM eo_rows WHERE eok = ? AND eo_desc <> '' LIMIT 1",
                                        (eok,)).fetchone()
                        d["desc"] = r[0] if r else ""
                    con.execute("DELETE FROM eo_rows WHERE eok = ?", (eok,))
                    con.executemany("INSERT INTO eo_rows VALUES (?,?,?,?,?,?,?,?)",
                                    [(eok, d["eo"], d["desc"], t, s, n, i, now) for i, (t, s, n) in enumerate(d["rows"])]
                                    or [(eok, d["eo"], d["desc"], "", "", "", 0, now)])
                con.execute("INSERT OR REPLACE INTO meta VALUES ('son_yukleme', ?)", (now,))
                if source:
                    con.execute("INSERT OR REPLACE INTO meta VALUES ('son_dosya', ?)", (source,))
        finally:
            con.close()
        if reload:
            self.reload()
        upd = sum(1 for k in data if k in old)
        return {"eo": len(data), "satir": sum(len(d["rows"]) for d in data.values()),
                "yeni": len(data) - upd, "guncellenen": upd, "atlanan": skipped}

    def clear(self):
        con = self._conn()
        try:
            with con:
                con.execute("DELETE FROM eo_rows")
                con.execute("DELETE FROM meta")
        finally:
            con.close()
        self.reload()

    def search(self, text: str, limit: int = LIMIT) -> list[tuple[Eo, set[int]]]:
        """Doner: [(EO, eslesen satir siralari)]. EO'nun kendisi eslestiyse satir kumesi bostur."""
        q = (text or "").strip()
        if not q:
            return []
        qk = key(q)
        words = [w for w in clean(q).split(" ") if w] if len(clean(q)) >= 2 else []
        hits: dict[str, tuple[int, set[int]]] = {}
        for e in self.eos:
            rank, rows = None, set()
            if qk:
                if e.eok == qk:
                    rank = 0
                elif e.eok.startswith(qk):
                    rank = 1
                elif len(qk) >= 2 and qk in e.eok:
                    rank = 2
                if len(qk) >= 2:
                    for i, r in enumerate(e.rows):
                        ks = [key(r.takilan), key(r.sokulen)]
                        if qk in ks:
                            rows.add(i)
                            rank = 3 if rank is None else min(rank, 3)
                        elif any(k.startswith(qk) for k in ks if k):
                            rows.add(i)
                            rank = 4 if rank is None else min(rank, 4)
                        elif any(qk in k for k in ks if k):
                            rows.add(i)
                            rank = 5 if rank is None else min(rank, 5)
            if rank is None and words and e.text and all(w in e.text for w in words):
                rank = 6
            if rank is not None:
                hits[e.eok] = (rank, rows)
        order = sorted(hits, key=lambda k: (hits[k][0], len(k), k))[:limit]
        return [(self.by_key[k], hits[k][1]) for k in order]

    def to_frame(self, results) -> pd.DataFrame:
        out = []
        for e, _rows in results:
            for r in e.rows or [EoRow()]:
                out.append({"EO": e.eo, "EO Açıklama": e.desc, "Takılan PN": r.takilan, "Sökülen PN": r.sokulen,
                            "Notes": r.notes})
        return pd.DataFrame(out)
