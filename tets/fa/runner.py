"""Arayuz ve komut satiri icin ortak calistirma katmani (tekli ve toplu FA sorgusu)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..sources.base import DataSource
from ..sources.excel_source import ExcelSource, load_fa_list
from .engine import FAEngine, FAResult
from .report import write_report


def open_source(cfg: dict, mode: str, excel_paths=None, fa_list_path=None,
                username: str = "", password: str = "", log=None) -> DataSource:
    """mode: 'excel' (indirilmis export dosyalari) veya 'qlik' (canli portal)."""
    if mode == "excel":
        if not excel_paths:
            raise ValueError("Excel modu icin hareket dosyasi secin.")
        src = ExcelSource(excel_paths, cfg.get("kolonlar"), fa_list_path)
        if log:
            log(f"{len(src.df)} hareket satiri yuklendi.")
            for s in src.skipped:
                log(f"Atlanan sayfa: {s.splitlines()[0]}")
        return src
    from ..sources.qlik_source import QlikSession, QlikSource
    session = QlikSession(cfg, username, password, log)
    session.start()
    return QlikSource(session, cfg)


def run_batch(source: DataSource, cfg: dict, fa_list_path, log=None, progress=None,
              on_preliminary=None) -> tuple[list[FAResult], Path]:
    """Iki turlu toplu sorgu:
      1) tum FA'ler normal (kesin) aramayla incelenir -> '<liste>_On_Inceleme.xlsx' (on_preliminary ile bildirilir)
      2) karsiligi bulunamayanlar icin benzer arama (uçak + WO filtresinden PN, sonra aciklama) yapilir
         -> '<liste>_Detayli.xlsx' (neye bakildigi 'Benzer Arama' sayfasinda)."""
    items = load_fa_list(fa_list_path)
    engine = FAEngine(source, cfg, log)
    engine.reserved = {}   # toplu sorgu: bir parca tek FA'e "atanabilir" olarak onerilir
    engine.defer_loose = True
    stem, out = Path(fa_list_path).stem, cfg["cikti_klasoru"]
    results = []
    for n, r in enumerate(items.itertuples(), 1):
        if progress:
            progress(n, len(items), r.fa_no or r.pn)
        res = engine.trace(r.pn, r.sn, r.grb, r.fa_no, None if pd.isna(r.date) else r.date)
        results.append(res)
        if log:
            log(f"[{n}/{len(items)}] {r.fa_no or r.pn}: {res.status_text}"
                + (" (benzer arama ikinci turda)" if res.pending_loose else ""))
    pending = [r for r in results if r.pending_loose]
    pre = write_report(results, out, f"FA_Toplu_{stem}_On_Inceleme.xlsx")
    if not pending:
        return results, pre
    if on_preliminary:
        on_preliminary(pre, len(pending))
    if log:
        log(f"Ön inceleme hazır: {pre.name}. Karşılığı bulunamayan {len(pending)} FA için benzer arama başlıyor.")
    engine.defer_loose = False
    for n, res in enumerate(pending, 1):
        label = res.query.get("fa_no") or res.query.get("pn")
        if progress:
            progress(n, len(pending), f"benzer arama: {label}")
        engine.finish_loose(res)
        if log:
            log(f"[benzer {n}/{len(pending)}] {label}: {res.status_text}")
    return results, write_report(results, out, f"FA_Toplu_{stem}_Detayli.xlsx")
