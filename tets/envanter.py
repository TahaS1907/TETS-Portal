"""TETS Envanter Takip otomasyonu.

Teknik Envanter Takip Portali > Null Veri Duzenleme sayfasinda filtreler secilir
(FALSE_TRUE=false, NOTES=NULL, GL_COMPANY=TKAO, PID_CATEGORY=ROT; config.yaml > qlik > envanter),
tabloya sag tik > Download as > Data > Export ile Excel indirilir.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from .columns import header_key
from .normalize import clean


def filter_null_notes(df: pd.DataFrame, notes_col: str) -> pd.DataFrame:
    col = next((c for c in df.columns if header_key(c) == header_key(notes_col)), None)
    if col is None:
        raise ValueError(f"'{notes_col}' kolonu bulunamadi. Kolonlar: {list(df.columns)}")
    return df[df[col].map(clean) == ""]


def apply_filters(df: pd.DataFrame, filters: dict) -> pd.DataFrame:
    """Indirilen veride filtreleri yeniden uygular (Qlik secimi atlanmis olsa da sonuc dogru olur).
    Deger 'NULL' ise bos/'-'/'NULL' hucreler tutulur; digerlerinde buyuk-kucuk harf farki onemsizdir."""
    for field, value in filters.items():
        col = next((c for c in df.columns if header_key(c) == header_key(field)), None)
        if col is None:
            continue
        wants = {clean(v) for v in (value if isinstance(value, (list, tuple, set)) else [value])}
        wants = {"" if w == "NULL" else w for w in wants}
        cells = df[col].map(clean)
        df = df[cells.isin(wants)]
    return df


def run_envanter(cfg: dict, session, only_null_notes: bool, log=None) -> Path:
    """Teknik Envanter Takip Portali > Null Veri Duzenleme: filtreler secilir, sag tik > Download as >
    Data > Export ile Excel indirilir. Tarayicida ayri bir sekmede calisir (FA sekmesine dokunmaz)."""
    from .sources.qlik_source import QlikError

    e = cfg["qlik"]["envanter"]
    filters = dict(e.get("filtreler") or {})
    notes = e.get("notes_kolonu", "NOTES")
    if not only_null_notes:
        filters = {k: v for k, v in filters.items() if header_key(k) != header_key(notes)}
    must = [notes] if only_null_notes else None
    with session.tab("envanter"):
        try:
            df = session.export(e, filters, must, methods=["menu"])
        except QlikError as err:
            if "kabul etmedi" not in str(err) or notes not in filters:
                raise
            # NOTES 'NULL' secilemediyse (gercek bos deger): NOTES secimi olmadan indir, indirilen veride ayikla
            if log:
                log("  NOTES=NULL Qlik'te secilemedi; NOTES filtresi indirilen veride uygulanacak")
            rest = {k: v for k, v in filters.items() if k != notes}
            df = session.export(e, rest, must, methods=["menu"])
    before = len(df)
    df = apply_filters(df, filters)
    out = Path(cfg["cikti_klasoru"])
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"Envanter_{'NullNotes' if only_null_notes else 'Tamami'}_{datetime.now():%Y%m%d_%H%M}.xlsx"
    df.to_excel(path, index=False)
    if log:
        log(f"» {len(df)} satir kaydedildi: {path.name}" + (f" ({before - len(df)} satir filtreyle ayiklandi)"
                                                            if before != len(df) else ""))
    return path
