"""PMP PROD: parca fiyat listesi (Excel) icinde arama ve PN listesine fiyat yazma.

- PMP PROD Excel'i yuklenir; PN / fiyat / para birimi / aciklama kolonlari basliklardan otomatik bulunur
  (ekrandan degistirilebilir). Buyuk dosya tekrar tekrar okunmasin diye bilgisayarda onbellek tutulur.
- Arama: PN (tireli/tiresiz fark etmez, bastan eslesme) ya da aciklamadaki kelimeler.
- Fiyat yazma: PN listesi olan bir Excel verilir; her PN'in yanina PMP PROD'daki fiyat yazilir ve
  '<dosya>_PMP_fiyatli.xlsx' olarak kaydedilir. Orijinal dosyanin bicimi korunur, kolonlar sona eklenir.
"""
from __future__ import annotations

import os
import pickle
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from .normalize import clean, key

PN_NAMES = ["PN", "PARTNO", "PARTNUMBER", "PARTNUM", "PARCANO", "PARCANUMARASI", "PIDPN", "FAPN",
            "MATERIAL", "MALZEME", "MALZEMENO", "ITEM", "ITEMNO"]
PRICE_NAMES = ["FIYAT", "BIRIMFIYAT", "PRICE", "UNITPRICE", "LISTPRICE", "UNITCOST", "COST", "MALIYET",
               "TUTAR", "AMOUNT", "BEDEL"]
CUR_NAMES = ["PARABIRIMI", "CURRENCY", "CURR", "CUR", "DOVIZ", "DOVIZCINSI"]
DESC_NAMES = ["DESCRIPTION", "PNDESCRIPTION", "PARTDESCRIPTION", "ACIKLAMA", "TANIM", "DESC", "NOMENCLATURE"]


def hkey(h) -> str:
    return re.sub(r"[^A-Z0-9]", "", clean(h))


def guess_column(columns, names: list[str], contains: bool = False) -> str | None:
    keys = {hkey(c): c for c in columns}
    for n in names:                       # once birebir
        if n in keys:
            return keys[n]
    if contains:                          # sonra icinde gecen (orn. "UNIT_PRICE_USD")
        for n in names:
            for k, c in keys.items():
                if n in k:
                    return c
    return None


def _find_header(raw: pd.DataFrame) -> pd.DataFrame:
    """Ustte baslik/bos satirlar olabilir: PN kolonu bulunan ilk satiri baslik yapar."""
    if guess_column(raw.columns, PN_NAMES):
        return raw
    for i in range(min(15, len(raw))):
        row = [str(x) for x in raw.iloc[i].tolist()]
        if guess_column(row, PN_NAMES):
            new = raw.iloc[i + 1:].copy()
            new.columns = row
            return new.reset_index(drop=True)
    return raw


def read_csv(path) -> pd.DataFrame:
    """CSV ayracini sadece , ; sekme | arasindan secer ('P/N' gibi basliklar bolunmesin)."""
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        first = f.readline()
    sep = max([",", ";", "\t", "|"], key=first.count)
    return pd.read_csv(path, sep=sep, dtype=object, encoding="utf-8-sig", encoding_errors="replace")


def _cache_dir() -> Path:
    d = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TETS-Portal"
    d.mkdir(parents=True, exist_ok=True)
    return d


class PmpCatalog:
    def __init__(self, path: str | Path, cols: dict | None = None, log=None):
        self.path = Path(path)
        self.log = log or (lambda m: None)
        self.df = self._load()
        self.columns = [str(c) for c in self.df.columns]
        cols = cols or {}
        self.pn_col = cols.get("pn") if cols.get("pn") in self.columns else guess_column(self.columns, PN_NAMES)
        self.price_col = cols.get("fiyat") if cols.get("fiyat") in self.columns else \
            guess_column(self.columns, PRICE_NAMES, contains=True)
        self.cur_col = cols.get("para") if cols.get("para") in self.columns else \
            guess_column(self.columns, CUR_NAMES, contains=True)
        self.desc_col = cols.get("aciklama") if cols.get("aciklama") in self.columns else \
            guess_column(self.columns, DESC_NAMES, contains=True)
        self.reindex()

    # ------------------------------------------------------------------ yukleme
    def _load(self) -> pd.DataFrame:
        st = self.path.stat()
        cache = _cache_dir() / "pmp_onbellek.pkl"
        sig = (str(self.path.resolve()), st.st_size, st.st_mtime)
        if cache.exists():
            try:
                with open(cache, "rb") as f:
                    saved_sig, df = pickle.load(f)
                if saved_sig == sig:
                    self.log("PMP PROD onbellekten yuklendi")
                    return df
            except Exception:  # noqa: BLE001
                pass
        self.log(f"PMP PROD okunuyor: {self.path.name} (buyuk dosyada biraz surebilir)")
        if self.path.suffix.lower() in (".csv", ".txt"):
            raw = read_csv(self.path)
            df = _find_header(raw)
        else:
            sheets = pd.read_excel(self.path, sheet_name=None, dtype=object)
            found = [_find_header(d) for d in sheets.values()]
            with_pn = [d for d in found if guess_column(d.columns, PN_NAMES)]
            df = pd.concat(with_pn, ignore_index=True) if with_pn else next(iter(found))
        df.columns = [str(c).strip() for c in df.columns]
        df = df.dropna(how="all").reset_index(drop=True)
        try:
            with open(cache, "wb") as f:
                pickle.dump((sig, df), f)
        except Exception:  # noqa: BLE001
            pass
        return df

    def set_columns(self, pn=None, fiyat=None, para=None, aciklama=None):
        self.pn_col = pn or self.pn_col
        self.price_col = fiyat if fiyat is not None else self.price_col
        self.cur_col = para or None
        self.desc_col = aciklama or None
        self.reindex()

    def reindex(self):
        self.index: dict[str, list[int]] = {}
        if not self.pn_col:
            return
        for i, v in enumerate(self.df[self.pn_col].tolist()):
            k = key(v)
            if k:
                self.index.setdefault(k, []).append(i)

    @property
    def n_pn(self) -> int:
        return len(self.index)

    # ------------------------------------------------------------------ sorgu
    def lookup(self, pn) -> pd.DataFrame:
        return self.df.iloc[self.index.get(key(pn), [])]

    def view(self, df: pd.DataFrame) -> pd.DataFrame:
        cols = [c for c in (self.pn_col, self.desc_col, self.price_col, self.cur_col) if c]
        return df[cols]

    def search(self, text: str, limit: int = 500) -> pd.DataFrame:
        """PN'e gore (bastan eslesme, tire/bosluk farki yok) ya da aciklamadaki kelimelere gore arar."""
        text = (text or "").strip()
        if not text or not self.pn_col:
            return self.view(self.df.head(0))
        k = key(text)
        hits = [i for pk, ids in self.index.items() if pk.startswith(k) for i in ids] if k else []
        if len(hits) < limit and self.desc_col:
            words = [w for w in re.split(r"\s+", clean(text)) if w]
            if words:
                desc = self.df[self.desc_col].map(clean)
                mask = pd.Series(True, index=self.df.index)
                for w in words:
                    mask &= desc.str.contains(re.escape(w), regex=True)
                seen = set(hits)
                hits += [i for i in self.df.index[mask].tolist() if i not in seen]
        return self.view(self.df.iloc[hits[:limit]])

    # ------------------------------------------------------------------ fiyat yazma
    def fill_prices(self, input_path: str | Path, out_dir: str | Path, pn_col_name: str | None = None) -> tuple[Path, dict]:
        """PN listesi olan Excel'e fiyat yazar. Doner: (cikti dosyasi, {'toplam','bulunan','bulunamayan'})."""
        if not self.pn_col or not self.price_col:
            raise ValueError("PMP PROD'da PN ve fiyat kolonu secilmeli.")
        input_path = Path(input_path)
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"{input_path.stem}_PMP_fiyatli_{datetime.now():%Y%m%d_%H%M}.xlsx"
        if input_path.suffix.lower() in (".xlsx", ".xlsm"):
            return out, self._fill_openpyxl(input_path, out, pn_col_name)
        raw = read_csv(input_path) if input_path.suffix.lower() in (".csv", ".txt") \
            else pd.read_excel(input_path, dtype=object)
        raw = _find_header(raw)
        col = pn_col_name or guess_column(raw.columns, PN_NAMES)
        if not col:
            raise ValueError(f"PN kolonu bulunamadi. Kolonlar: {list(raw.columns)}")
        rows = [self._price_row(v) for v in raw[col].tolist()]
        for j, name in enumerate(self._out_headers()):
            raw[name] = [r[j] for r in rows]
        raw.to_excel(out, index=False)
        return out, self._stats(rows)

    def _out_headers(self) -> list[str]:
        h = ["PMP Fiyat"]
        if self.cur_col:
            h.append("PMP Para Birimi")
        if self.desc_col:
            h.append("PMP Aciklama")
        return h + ["PMP Durum"]

    def _price_row(self, pn) -> list:
        if not key(pn):
            return [None] * (len(self._out_headers()) - 1) + [""]
        m = self.lookup(pn)
        if m.empty:
            return [None] * (len(self._out_headers()) - 1) + ["Bulunamadi"]
        r = m.iloc[0]
        vals = [r[self.price_col]]
        if self.cur_col:
            vals.append(r[self.cur_col])
        if self.desc_col:
            vals.append(r[self.desc_col])
        vals = [None if (isinstance(v, float) and pd.isna(v)) else v for v in vals]
        return vals + ["Bulundu" if len(m) == 1 else f"{len(m)} kayit var, ilki yazildi"]

    @staticmethod
    def _stats(rows: list[list]) -> dict:
        durum = [r[-1] for r in rows if r[-1]]
        found = sum(1 for d in durum if d != "Bulunamadi")
        return {"toplam": len(durum), "bulunan": found, "bulunamayan": len(durum) - found}

    def _fill_openpyxl(self, src: Path, out: Path, pn_col_name: str | None) -> dict:
        from openpyxl import load_workbook
        from openpyxl.styles import Font

        wb = load_workbook(src)
        ws = wb.active
        header_row, pn_idx = None, None
        for r in range(1, min(ws.max_row, 15) + 1):
            vals = [c.value for c in ws[r]]
            names = [str(v) if v is not None else "" for v in vals]
            col = pn_col_name if pn_col_name in names else guess_column(names, PN_NAMES)
            if col:
                header_row, pn_idx = r, names.index(col) + 1
                break
        if header_row is None:
            raise ValueError("PN kolonu bulunamadi (ilk 15 satirda PN / Part Number basligi yok).")
        first_new = ws.max_column + 1
        for j, h in enumerate(self._out_headers()):
            cell = ws.cell(row=header_row, column=first_new + j, value=h)
            cell.font = Font(bold=True)
        rows = []
        for r in range(header_row + 1, ws.max_row + 1):
            vals = self._price_row(ws.cell(row=r, column=pn_idx).value)
            rows.append(vals)
            for j, v in enumerate(vals):
                if v not in (None, ""):
                    ws.cell(row=r, column=first_new + j, value=v)
        wb.save(out)
        return self._stats(rows)
