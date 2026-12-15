"""Envanter Arama: Teknik Envanter Takip Portali > FIXED ASSET DETAIL tablosunda,
portaldaki arama kutularina gore filtre uygulanir, Excel indirilir (sag tik > Download as > Data >
Export) ve sartlari saglayan kayit sayisi dondurulur. Bos kutular dikkate alinmaz; bir kutuya
virgulle birden fazla deger yazilabilir. Tarayicida ayri bir sekmede calisir.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

from .columns import header_key
from .envanter import apply_filters


def criteria_to_filters(cfg: dict, criteria: dict[str, str]) -> dict[str, list[str]]:
    """{'PN': '123, 456', 'Condition': ''} -> {'FA_PN': ['123', '456']} (bos kutular atlanir)."""
    fields = cfg["qlik"]["envanter_arama"]["alanlar"]
    out: dict[str, list[str]] = {}
    for label, text in criteria.items():
        vals = [v.strip() for v in str(text or "").split(",") if v.strip()]
        if vals and fields.get(label):
            out[fields[label]] = vals
    return out


def summarize(df: pd.DataFrame) -> dict:
    """Sayim: toplam kayit ve (varsa) farkli FA / parca sayisi."""
    out = {"adet": len(df)}
    for name, key in (("FA NO", "fa"), ("PID_SN", "parca_sn")):
        col = next((c for c in df.columns if header_key(c) == header_key(name)), None)
        if col is not None:
            out[key] = int(df[col].dropna().astype(str).str.strip().replace("", pd.NA).dropna().nunique())
    return out


def run_envanter_arama(cfg: dict, session, criteria: dict[str, str], log=None) -> tuple[Path, dict]:
    filters = criteria_to_filters(cfg, criteria)
    if not filters:
        raise ValueError("En az bir arama kutusunu doldurun.")
    app = cfg["qlik"]["envanter_arama"]
    with session.tab("envanter_arama"):
        df = session.export(app, filters, ["FA NO"], methods=["menu"])
    before = len(df)
    df = apply_filters(df, filters)   # Qlik secimi atlanmis olsa bile sayim dogru olsun
    out = Path(cfg["cikti_klasoru"])
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"EnvanterArama_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
    df.to_excel(path, index=False)
    info = summarize(df)
    if log:
        log(f"» Envanter arama: {info['adet']} kayit"
            + (f" ({before - len(df)} satir filtreyle ayiklandi)" if before != len(df) else "")
            + f" - {path.name}")
    return path, info
