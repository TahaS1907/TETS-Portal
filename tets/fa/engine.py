"""FA dongu takip motoru.

Mantik (Fa portal Senaryolari.xlsx):
  S1  FA'deki parca takildiysa, yerine sokulen parca bulunur. Sokulen parca
      sonradan tekrar takildiysa onun yerine sokulen bulunur... Takilmayan ilk
      sokulen parcada dongu biter -> FA o parcaya atanir.
  S2  Takilan parcanin yerine sokulen yoksa "FA silinmeli". Eslesme sadece ayni
      PN ile degil PN grubu ve aciklama benzerligi ile de aranir (mod/EO).
  S3  Motorlarda uzun donguler; PN sonu farkli olabilir, aciklama ve pozisyon
      (ozellikle sag/sol, #1/#2) kesin uymali.
  S4  Ayni PN'den birden fazla takma/sokme: pozisyon benzerligi ile birebir
      (global) eslestirme yapilir.
  S5  NHA INSTALL/REMOVE: parca ust assy'e takildiysa ayni ust assy'den
      sokulen ayni PN/grup parcaya bakilir. Sokulen depoda ise FA gerekmez.
  S6  PN SN CHG: parca GRB ile de takip edilir; degisimden sonra hareket yoksa
      FA'e yeni PN/SN gelmeli.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

import pandas as pd

from ..config import load_config
from ..normalize import (AC_INSTALL, AC_REMOVE, EXCHANGE, INSTALLS, NHA_INSTALL, NHA_REMOVE, PNSN_CHG, REMOVES,
                         SCRAP, SHIPPED, STORE_IN, STORE_OUT, key, pn_base, pn_prefix_ratio,
                         position_compare, text_similarity)
from ..sources.base import DataSource

STATUS_TEXT = {
    "FA_ATA": "FA bu parçaya atanmalı",
    "FA_SIL": "FA silinmeli (yerine sökülen parça yok)",
    "PNSN_CHG": "PN/SN değişimi - FA'e yeni PN/SN gelmeli",
    "DEPODA": "Döngünün sonundaki parça depoda - FA kapatılabilir",
    "FA_DOGRU": "FA doğru parçada",
    "XO_GITTI": "XO ile gitmiş, yerine gelen bekleniyor",
    "ATANABILIR": "Kesin karşılık yok; PN/açıklaması yakın parça atanabilir (kontrol edin)",
    "BULUNAMADI": "Parçaya ait hareket bulunamadı",
    "LIMIT": "Döngü limiti aşıldı - manuel kontrol gerekli",
    "HATA": "Hata",
}

SCENARIO_TEXT = {
    1: "S1 Döngü takibi",
    2: "S2 PN grubu / açıklama (mod) eşleşmesi",
    3: "S3 Motor (taraf / pozisyon kesin)",
    4: "S4 Aynı PN'den çoklu - pozisyon eşleştirme",
    5: "S5 NHA (üst assy) hareketi",
    6: "S6 PN/SN değişimi (GRB takibi)",
}

_EV_FIELDS = ["date", "tx_type", "tx_raw", "pn", "sn", "grb", "description", "pn_group", "aircraft",
              "position", "nha_pn", "nha_sn", "wo", "task_card", "location", "new_pn", "new_sn",
              "modified_date"]


def ev(row) -> dict:
    d = {f: row[f] for f in _EV_FIELDS if f in row}
    for k in ("pn", "sn", "grb", "aircraft", "nha_pn", "nha_sn", "wo"):
        d[k + "_k"] = key(d.get(k, ""))
    return d


def uid(e: dict) -> tuple:
    return (e["date"], e.get("tx_raw", ""), e["pn_k"], e["sn_k"], e["aircraft_k"], e["nha_sn_k"],
            e.get("position", ""), e["wo_k"])


def part_label(e: dict | None) -> str:
    if not e:
        return "-"
    s = f"PN {e.get('pn', '')} / SN {e.get('sn', '')}"
    if e.get("grb"):
        s += f" / GRB {e['grb']}"
    return s


def where(e: dict) -> str:
    if e["tx_type"] in (NHA_INSTALL, NHA_REMOVE):
        loc = f"NHA {e.get('nha_pn', '')} SN {e.get('nha_sn', '')}"
    else:
        loc = e.get("aircraft", "") or "?"
    if e.get("position"):
        loc += f" [{e['position']}]"
    return loc


@dataclass
class Candidate:
    event: dict
    score: float
    reasons: list[str]
    flags: set[int] = field(default_factory=set)
    pos_ok: bool = False


@dataclass
class Step:
    no: int
    installed: dict
    removed: dict | None
    score: float = 0.0
    reasons: list[str] = field(default_factory=list)
    scenarios: set[int] = field(default_factory=set)
    alternatives: list[Candidate] = field(default_factory=list)
    note: str = ""
    next_install: dict | None = None   # sokulen parca sonra nereye takildi (dongu devam)
    end_state: str = ""                # dongu bu adimda bittiyse sokulen parcanin son durumu
    end_event: dict | None = None
    changes: list[dict] = field(default_factory=list)


@dataclass
class FAResult:
    query: dict
    status: str = "HATA"
    message: str = ""
    final: dict | None = None
    steps: list[Step] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    scenarios: set[int] = field(default_factory=set)
    confidence: float = 0.0
    changes: list[dict] = field(default_factory=list)
    suggestion: Candidate | None = None  # kesin karsilik yoksa: PN/aciklamasi yakin, atanabilir parca
    last_move: dict | None = None      # zincir yoksa: parcanin son takma/sokme hareketi
    end_state: str = ""
    end_event: dict | None = None
    loose_notes: list[str] = field(default_factory=list)   # benzer aramada neye bakildi (detayli rapor)
    pending_loose: tuple | None = None                     # toplu sorgu: benzer arama ikinci turda yapilacak

    @property
    def status_text(self) -> str:
        return STATUS_TEXT.get(self.status, self.status)

    def text(self) -> str:
        return explain(self)


class FAEngine:
    def __init__(self, source: DataSource, cfg: dict | None = None, log=None):
        self.src = source
        self.cfg_all = cfg or load_config()
        self.c = self.cfg_all["fa"]
        self.log = log or (lambda m: None)
        self._engine_re = re.compile(self.c["motor_aciklama_regex"])
        self.eo = None            # EO Arama tablosu (EoKatalog); ilk kullanimda yuklenir
        self._eo_tried = False

    # ------------------------------------------------------------------ EO tablosu
    def _eo_kat(self):
        if self.eo is None and not self._eo_tried:
            self._eo_tried = True
            if self.c.get("eo_kullan", True):
                try:
                    from ..eo_arama import EoKatalog, default_db_path
                    path = default_db_path(self.cfg_all)
                    if path.exists():
                        self.eo = EoKatalog(path)
                        if len(self.eo):
                            self.log(f"EO tablosu kullaniliyor ({len(self.eo)} EO)")
                except Exception as e:  # noqa: BLE001
                    self.log(f"EO tablosu okunamadi: {e}")
        return self.eo if self.eo is not None and len(self.eo) else None

    def eo_info(self, i: dict) -> dict | None:
        """Takilan parcanin task card'i bir EO ise ve PN'i o EO'da 'takilan' olarak geciyorsa,
        AYNI SATIRDAKI sokulen PN'ler. Doner: {'eo', 'expected': [PN], 'keys': set, 'added': bool} | None"""
        kat = self._eo_kat()
        if kat is None or not key(i.get("task_card", "")):
            return None
        e = kat.get(i["task_card"])
        if e is None:
            return None
        rows = [r for r in e.rows if key(r.takilan) == i["pn_k"]]
        if not rows:
            return None
        exp = list(dict.fromkeys(r.sokulen for r in rows if key(r.sokulen)))
        return {"eo": e.eo, "expected": exp, "keys": {key(x) for x in exp}, "added": not exp}

    # ------------------------------------------------------------------ yardimcilar
    def is_engine(self, e: dict) -> bool:
        pn = e.get("pn_k", "")
        if any(pn.startswith(key(p)) for p in self.c["motor_pn_onekleri"]):
            return True
        return bool(self._engine_re.search(e.get("description", "") or "")
                    or self._engine_re.search(e.get("pn_group", "") or ""))

    def _history(self, pn, sn, grb) -> pd.DataFrame:
        h = self.src.part_history(pn, sn, grb)
        return h.copy() if h is not None else pd.DataFrame()

    @staticmethod
    def _merge(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
        if a.empty:
            return b
        df = pd.concat([a, b], ignore_index=True)
        df = df.drop_duplicates(subset=["date", "tx_raw", "pn_k", "sn_k", "aircraft_k", "position", "wo_k"])
        return df.sort_values(["date", "seq"], kind="stable").reset_index(drop=True)

    # ------------------------------------------------------------------ Senaryo 6
    def resolve_identity(self, pn, sn, grb, hist: pd.DataFrame):
        """PN/SN degisimlerini (acik CHG hareketi veya GRB uzerinden) takip eder.

        Doner: (birlesik_gecmis, degisimler, kimlik_anahtarlari, guncel_kimlik_dict)
        """
        hist = hist.sort_values(["date", "seq"], kind="stable").reset_index(drop=True)
        grb_given = bool(key(grb))
        if key(pn) and key(sn):
            ident = (key(pn), key(sn))
            disp = (pn, sn)
        else:
            first = hist.iloc[0]
            ident, disp = (first.pn_k, first.sn_k), (first.pn, first.sn)
        if not key(grb):
            g = hist[(hist.pn_k == ident[0]) & (hist.sn_k == ident[1]) & (hist.grb_k != "")]
            grb = g.grb.iloc[-1] if not g.empty else ""
        # Gecmiste PN SN CHG varsa yeni PN/SN sadece GRB aramasinda gorunur:
        # GRB ile de ara ve gecmise ekle (Senaryo 6). Diger parcalarda ek sorgu yapilmaz.
        if key(grb) and not grb_given and len(hist):
            if (hist.tx_type == PNSN_CHG).any():
                self.log(f"GRB {grb} ile de araniyor (PN/SN degisimi kontrolu)")
                hist = self._merge(hist, self._history("", "", grb))
        same_grb = (lambda x: x.grb_k == key(grb)) if key(grb) else (lambda x: True)
        seen, changes, since = {ident}, [], pd.Timestamp.min
        for _ in range(6):
            mine = hist[(hist.pn_k == ident[0]) & (hist.sn_k == ident[1]) & (hist.date >= since)]
            chg = mine[mine.tx_type == PNSN_CHG]
            new = None
            if not chg.empty:
                r = chg.iloc[0]
                if r.new_pn_k or r.new_sn_k:
                    new = (r.new_pn_k or ident[0], r.new_sn_k or ident[1])
                    ndisp, d, how = (r.new_pn or r.pn, r.new_sn or r.sn), r.date, "PN SN CHG hareketi"
                else:
                    later = hist[(hist.date >= r.date)
                                 & hist.apply(lambda x: (x.pn_k, x.sn_k) not in seen and same_grb(x), axis=1)]
                    if not later.empty:
                        x = later.iloc[0]
                        new, ndisp, d, how = (x.pn_k, x.sn_k), (x.pn, x.sn), r.date, "PN SN CHG + GRB"
            elif key(grb):
                later = hist[(hist.grb_k == key(grb)) & (hist.date >= since)
                             & ~hist.apply(lambda x: (x.pn_k, x.sn_k) in seen, axis=1)]
                if not later.empty:
                    x = later.iloc[0]
                    # sadece ardisiklik varsa degisim say: eski kimligin bundan sonra hareketi olmamali
                    old_after = hist[(hist.pn_k == ident[0]) & (hist.sn_k == ident[1]) & (hist.date > x.date)]
                    if old_after.empty:
                        new, ndisp, d, how = (x.pn_k, x.sn_k), (x.pn, x.sn), x.date, "ayni GRB farkli PN/SN"
            if new is None or new in seen:
                break
            changes.append({"date": d, "old": f"{disp[0]} / {disp[1]}", "new": f"{ndisp[0]} / {ndisp[1]}",
                            "new_pn": ndisp[0], "new_sn": ndisp[1], "how": how})
            seen.add(new)
            ident, disp, since = new, ndisp, d
            hist = self._merge(hist, self._history(ndisp[0], ndisp[1], grb))
        own = hist[hist.apply(lambda x: (x.pn_k, x.sn_k) in seen or (key(grb) and x.grb_k == key(grb)), axis=1)]
        current = {"pn": disp[0], "sn": disp[1], "grb": grb}
        return own.reset_index(drop=True), changes, seen, current

    # ------------------------------------------------------------------ eslesme skoru
    def score(self, i: dict, r: dict, engine: bool, win_days: int) -> Candidate | None:
        reasons, flags = [], set()
        eo = self.eo_info(i)
        # 1) kimlik: EO tablosu / PN / motor PN koku / PN grubu / dash farki / aciklama
        if eo and r["pn_k"] in eo["keys"]:
            id_pts = 40
            reasons.append(f"{eo['eo']} tablosuna göre {i['pn']} takılınca {r['pn']} sökülür")
            flags.add(2)
        elif i["pn_k"] == r["pn_k"]:
            id_pts = 35
            reasons.append("aynı PN")
        elif engine and (pn_base(i["pn"]) == pn_base(r["pn"]) or pn_prefix_ratio(i["pn"], r["pn"]) >= 0.6):
            id_pts = 28
            reasons.append("motor PN kökü aynı")
            flags.add(3)
        elif i.get("pn_group") and key(i["pn_group"]) == key(r.get("pn_group", "")):
            id_pts = 28
            reasons.append(f"aynı PN grubu ({i['pn_group']})")
            flags.add(2)
        elif pn_base(i["pn"]) == pn_base(r["pn"]):
            id_pts = 24
            reasons.append("PN kökü aynı (dash farkı)")
        else:
            id_pts = 0
        desc = text_similarity(i.get("description", ""), r.get("description", ""))
        if id_pts == 0:
            if desc < self.c["aciklama_esik"]:
                return None
            flags.add(2)
            reasons.append(f"PN farklı ama açıklama %{desc * 100:.0f} benzer (mod olabilir)")
        desc_pts = 20 * desc if (i.get("description") and r.get("description")) else 10
        if id_pts and desc >= 0.5 and "açıklama" not in " ".join(reasons):
            reasons.append(f"açıklama %{desc * 100:.0f} benzer")
        # 2) zaman / is emri
        t_pts = 0.0
        if i["wo_k"] and i["wo_k"] == r["wo_k"]:
            t_pts += 20
            reasons.append("aynı iş emri")
        days = abs((r["date"] - i["date"]).total_seconds()) / 86400
        t_pts += 12 if days < 1 else max(0.0, 12 * (1 - days / (win_days + 1)))
        if days >= 1:
            reasons.append(f"{days:.0f} gün fark")
        if r["date"] > i["date"] + pd.Timedelta(days=1):
            t_pts -= 3  # sokum takimdan sonra kaydedilmis
        # 3) pozisyon
        sim, side_conf, num_conf = position_compare(i.get("position", ""), r.get("position", ""))
        if engine and (side_conf or num_conf):
            return None  # S3: saga takilan motorun yerine soldan sokulen olamaz
        pos_pts = 25 * sim
        if i.get("position") and r.get("position"):
            if side_conf:
                pos_pts -= 25
                reasons.append("taraf uyuşmuyor!")
            elif num_conf:
                pos_pts -= 10
                reasons.append("pozisyon no farklı")
            elif sim >= 0.7:
                reasons.append(f"pozisyon uyumlu ({r['position']})")
        total = id_pts + desc_pts + t_pts + pos_pts
        return Candidate(r, max(0.0, min(100.0, 100 * total / 112)), reasons, flags)

    # ------------------------------------------------------------------ yerine sokuleni bul
    def find_removal(self, inst: dict, used: set):
        """Doner: (secilen Candidate|None, inst icin tum adaylar, senaryo bayraklari, not)."""
        engine = self.is_engine(inst)
        win_days = self.c["motor_pencere_gun"] if engine else self.c["pencere_gun"]
        win = pd.Timedelta(days=win_days)
        d = inst["date"]
        flags = {3} if engine else set()
        if inst["tx_type"] == NHA_INSTALL:
            flags.add(5)
            if not inst["nha_pn_k"]:
                return None, [], flags, "NHA INSTALL hareketinde ust assy PN bilgisi yok"
            evs = self.src.nha_events(inst["nha_pn"], inst["nha_sn"], d - win, d + win)
            rem_t, ins_t = NHA_REMOVE, NHA_INSTALL
        else:
            if not inst["aircraft_k"]:
                return None, [], flags, "Takma hareketinde ucak bilgisi yok"
            rem_t, ins_t = AC_REMOVE, AC_INSTALL
            # Insan gibi: once "ucak + ayni PN", bulamazsa "ucak + PN grubu", en son sadece ucak filtrelenir.
            res = None
            levels = self.src.query_levels(inst, genis=getattr(self, "genis_benzer", False))
            eo = self.eo_info(inst)
            if eo and eo["expected"]:            # once EO tablosundaki karsilik PN'ler secilir
                levels = [{"pn": eo["expected"]}] + list(levels)
            for hint in levels:
                evs = self.src.aircraft_events(inst["aircraft"], d - win, d + win, **hint)
                res = self._match(inst, used, evs, rem_t, ins_t, engine, win_days, set(flags))
                if res[0] is not None:
                    return res
            return res
        return self._match(inst, used, evs, rem_t, ins_t, engine, win_days, flags)

    def _match(self, inst, used, evs, rem_t, ins_t, engine, win_days, flags):
        evs = [ev(r) for _, r in evs.iterrows()] if evs is not None and len(evs) else []
        same_part = lambda e: e["pn_k"] == inst["pn_k"] and e["sn_k"] == inst["sn_k"]
        rems = [e for e in evs if e["tx_type"] == rem_t and uid(e) not in used and not same_part(e)]
        ins = {uid(e): e for e in evs if e["tx_type"] == ins_t}
        ins[uid(inst)] = inst
        me = uid(inst)

        # tum takilan x sokulen skor matrisi
        matrix: dict[tuple, Candidate] = {}
        for iu, ie in ins.items():
            ie_engine = engine if iu == me else self.is_engine(ie)
            for r in rems:
                c = self.score(ie, r, ie_engine, win_days)
                if c:
                    matrix[(iu, uid(r))] = c
        mine = sorted((c for (iu, _), c in matrix.items() if iu == me), key=lambda c: -c.score)
        # S4: ayni removal icin yarisan baska takilanlar var mi?
        my_rem = {uid(c.event) for c in mine}
        rivals = {iu for (iu, ru) in matrix if iu != me and ru in my_rem}
        if rivals:
            flags.add(4)
        # global greedy birebir atama
        taken_i, taken_r, assign = set(), set(), {}
        for (iu, ru), c in sorted(matrix.items(), key=lambda kv: -kv[1].score):
            if c.score < self.c["min_skor"]:
                break
            if iu in taken_i or ru in taken_r:
                continue
            taken_i.add(iu)
            taken_r.add(ru)
            assign[iu] = c
        best = assign.get(me)
        note = ""
        if best is None and mine and mine[0].score >= self.c["min_skor"]:
            note = "Uygun sokulen parcalar ayni is/gun icindeki diger takilan parcalarla eslesti"
        if best is not None and rivals:
            best.reasons.append(f"aynı işte {len(rivals) + 1} parça takılmış, pozisyona göre eşleştirildi")
        return best, mine, flags, note

    def finish_loose(self, res: FAResult) -> FAResult:
        """Toplu sorgunun ikinci turu: ilk turda bekletilen benzer aramayi yapar."""
        if not res.pending_loose:
            return res
        inst, used = res.pending_loose
        res.pending_loose = None
        self.genis_benzer = bool(res.query.get("genis_benzer"))
        try:
            self._apply_loose(res, inst, used)
        except Exception as e:  # noqa: BLE001  tek kaydin hatasi toplu isi durdurmasin
            res.warnings.append(f"Benzer arama yapılamadı: {type(e).__name__}: {e}")
            res.loose_notes.append(f"HATA: {e}")
        return res

    def _apply_loose(self, res: FAResult, inst: dict, used: set):
        self._notes = res.loose_notes
        try:
            sug = self.loose_candidate(inst, used, genis=getattr(self, "genis_benzer", False))
        finally:
            self._notes = None
        if sug is None:
            res.loose_notes.append("Sonuç: benzer parça bulunamadı.")
            return
        if getattr(self, "reserved", None) is not None:   # toplu sorgu: bu parca artik bu FA'in
            self.reserved[(sug.event["pn_k"], sug.event["sn_k"])] = \
                f"FA {res.query.get('fa_no')}" if res.query.get("fa_no") else part_label(res.query)
        res.suggestion = sug
        res.status = "ATANABILIR"
        res.final = sug.event
        res.scenarios.add(2)
        res.confidence = min(res.confidence, sug.score)
        res.message = (f"Kesin karsilik bulunamadi; pozisyona bakilmadan yapilan aramada "
                       f"{part_label(sug.event)} ({', '.join(sug.reasons)}) bulundu: atanabilir.")
        res.warnings.append("Bu oneri kesin eslesme degildir; atamadan once kontrol edin.")
        res.loose_notes.append(f"Sonuç: {part_label(sug.event)} önerildi ({', '.join(sug.reasons)}).")

    def _note(self, text: str):
        self.log("  benzer arama: " + text)
        if getattr(self, "_notes", None) is not None:
            self._notes.append(text)

    def loose_candidate(self, inst: dict, used: set, genis: bool = False) -> Candidate | None:
        """Kesin eslesme yoksa POZISYONA BAKMADAN, PN'i (ayni / koku ayni / ayni grup / benzer) ya da
        aciklamasi yakin sokulen parcayi sirayla arar:
          1) ayni ucak + ayni is emri (WO) + ayni task card
          2) ayni ucak + ayni is emri (WO)
          3) sadece ayni ucak  -> yalnizca genis=True ise ('FA'i Bul + ucakta benzer ara' butonu)
        NHA (ust assy) takmalarinda ayni ust assy icinde ayni sira uygulanir."""
        nha = inst["tx_type"] == NHA_INSTALL
        if (nha and not inst["nha_pn_k"]) or (not nha and not inst["aircraft_k"]):
            return None
        where_txt = "aynı üst assy" if nha else "aynı uçak"
        levels = []
        if inst.get("wo_k") and key(inst.get("task_card", "")):
            levels.append(("wo_tc", f"{where_txt}, aynı iş emri ve aynı task card"))
        if inst.get("wo_k"):
            levels.append(("wo", f"{where_txt} ve aynı iş emri"))
        if genis:
            levels.append(("ucak", f"{where_txt}nın tamamında (iş emrinden bağımsız)" if not nha
                           else "aynı üst assy'nin tamamında (iş emrinden bağımsız)"))
        for lvl, label in levels:
            best = self._loose_level(inst, used, lvl)
            if best is not None:
                best.reasons.insert(0, label)
                return best
        return None

    def _loose_level(self, inst: dict, used: set, lvl: str) -> Candidate | None:
        normal = self.c["motor_pencere_gun"] if self.is_engine(inst) else self.c["pencere_gun"]
        win_days = 2 * normal if lvl == "ucak" else max(2 * normal, int(self.c.get("benzer_wo_pencere_gun", 30)))
        win = pd.Timedelta(days=win_days)
        d = inst["date"]
        hint = {}
        if lvl in ("wo", "wo_tc"):
            hint["wo"] = inst["wo"]
        if lvl == "wo_tc":
            hint["task_card"] = inst["task_card"]
        lvl_txt = {"wo_tc": "uçak + WO + task card", "wo": "uçak + WO", "ucak": "sadece uçak"}[lvl]
        if inst["tx_type"] == NHA_INSTALL:
            evs = self.src.nha_events(inst["nha_pn"], inst["nha_sn"], d - win, d + win)
            return self._pick(inst, used, lvl, evs, NHA_REMOVE, win_days)

        def fetch(**extra):
            return self.src.aircraft_events(inst["aircraft"], d - win, d + win, **hint, **extra)

        eo = self.eo_info(inst)
        if eo and eo["expected"]:          # EO tablosundaki karsilik PN'ler dogrudan secilir
            best = self._pick(inst, used, lvl, fetch(pn=eo["expected"]), AC_REMOVE, win_days)
            self._note(f"{lvl_txt}: {eo['eo']} tablosuna göre beklenen sökülen PN: {', '.join(eo['expected'])} -> "
                       + ("aday var" if best else "sökümü yok"))
            if best is not None:
                return best

        # Canli portalda: once filtre (liste kutusu) okunur, sadece benzer PN / aciklamalar secilip tablo okunur
        base = {"aircraft": inst["aircraft"], **hint}
        pns = self.src.field_values(base, "pn")
        if pns is None:                     # filtre okunamadi / yerel veri: secimin tum tablosu okunur
            self._note(f"{lvl_txt}: tablonun tamamı okundu")
            return self._pick(inst, used, lvl, fetch(), AC_REMOVE, win_days)
        sim = [p for p in pns if key(p) == inst["pn_k"] or pn_base(p) == pn_base(inst["pn"])
               or pn_prefix_ratio(p, inst["pn"]) >= 0.6]
        self._note(f"{lvl_txt}: PN filtresinden {len(pns)} PN okundu; benzer PN: "
                   + (", ".join(sim[:15]) + (f" (+{len(sim) - 15})" if len(sim) > 15 else "") if sim else "yok"))
        if sim:
            best = self._pick(inst, used, lvl, fetch(pn=sim), AC_REMOVE, win_days)
            if best is not None:
                return best
            self._note(f"{lvl_txt}: benzer PN'lerin sökümlerinde uygun aday çıkmadı")
        if inst.get("pn_group"):
            best = self._pick(inst, used, lvl, fetch(pn_group=inst["pn_group"]), AC_REMOVE, win_days)
            self._note(f"{lvl_txt}: PN grubu {inst['pn_group']} ile bakıldı: " + ("aday var" if best else "aday yok"))
            if best is not None:
                return best
        desc = inst.get("description", "")
        if not str(desc).strip():
            self._note(f"{lvl_txt}: parçanın açıklaması yok, açıklama benzerliğine bakılamadı")
            return None
        descs = self.src.field_values(base, "description")
        if descs is None:
            self._note(f"{lvl_txt}: açıklama filtresi okunamadı; tablonun tamamına bakıldı")
            return self._pick(inst, used, lvl, fetch(), AC_REMOVE, win_days)
        sim_d = sorted((x for x in descs if text_similarity(desc, x) >= 0.5),
                       key=lambda x: -text_similarity(desc, x))
        self._note(f"{lvl_txt}: açıklama filtresinden {len(descs)} açıklama okundu; '{desc}' ile benzer: "
                   + (" | ".join(sim_d[:10]) if sim_d else "yok"))
        if not sim_d:
            return None
        return self._pick(inst, used, lvl, fetch(description=sim_d), AC_REMOVE, win_days)

    def _pick(self, inst: dict, used: set, lvl: str, evs, rem_t: str, win_days: int) -> Candidate | None:
        d = inst["date"]
        evs = [ev(r) for _, r in evs.iterrows()] if evs is not None and len(evs) else []
        cands: list[Candidate] = []
        for r in evs:
            if r["tx_type"] != rem_t or uid(r) in used or (r["pn_k"] == inst["pn_k"] and r["sn_k"] == inst["sn_k"]):
                continue
            if lvl in ("wo", "wo_tc") and r["wo_k"] != inst["wo_k"]:
                continue
            if lvl == "wo_tc" and key(r.get("task_card", "")) != key(inst.get("task_card", "")):
                continue
            reasons, ident = [], 0.0
            eo = self.eo_info(inst)
            if eo and r["pn_k"] in eo["keys"]:
                ident = 1.0
                reasons.append(f"{eo['eo']} tablosundaki karşılığı")
            elif r["pn_k"] == inst["pn_k"]:
                ident = 1.0
                reasons.append("aynı PN")
            elif pn_base(r["pn"]) == pn_base(inst["pn"]):
                ident = 0.8
                reasons.append("PN kökü aynı")
            elif inst.get("pn_group") and key(inst["pn_group"]) == key(r.get("pn_group", "")):
                ident = 0.8
                reasons.append(f"aynı PN grubu ({inst['pn_group']})")
            elif pn_prefix_ratio(r["pn"], inst["pn"]) >= 0.6:
                ident = 0.6
                reasons.append("PN'i benzer")
            desc = text_similarity(inst.get("description", ""), r.get("description", ""))
            if desc >= 0.5:
                reasons.append(f"açıklama %{desc * 100:.0f} benzer")
            if ident == 0 and desc < 0.5:
                continue
            days = abs((r["date"] - d).total_seconds()) / 86400
            score = 100 * (0.55 * ident + 0.35 * desc + 0.10 * max(0.0, 1 - days / (win_days + 1)))
            pos_sim, side_c, num_c = position_compare(inst.get("position", ""), r.get("position", ""))
            pos_ok = bool(inst.get("position") and r.get("position")) and pos_sim >= 0.7 and not (side_c or num_c)
            reasons.append(f"{days:.0f} gün fark")
            c = Candidate(r, min(score, 79.0), reasons, {2})   # en fazla %79: kesin eslesme degil
            c.pos_ok = pos_ok
            cands.append(c)
        # Siralama: 1) pozisyonu da benzeyen  2) en yeni (modified date, yoksa hareket tarihi)  3) skor.
        # Toplu sorguda bir parca tek FA'e onerilir: baska FA'e onerilmis parca atlanir, siradaki gelir.
        ok = [c for c in cands if c.score >= 40]
        if not ok:
            return None

        def rank(c):
            m = c.event.get("modified_date")
            m = c.event["date"] if m is None or pd.isna(m) else m
            return (c.pos_ok, m, c.score)
        ok.sort(key=rank, reverse=True)
        reserved = getattr(self, "reserved", None) or {}
        free = [c for c in ok if (c.event["pn_k"], c.event["sn_k"]) not in reserved]
        if not free:
            return None
        best = free[0]
        taken_pos = [c for c in ok if c.pos_ok and c is not best and (c.event["pn_k"], c.event["sn_k"]) in reserved]
        if best.pos_ok:
            best.reasons.append(f"pozisyonu da benzer ({best.event.get('position')})")
        else:
            best.reasons.append("pozisyondan bağımsız" + (f" ({best.event.get('position')})" if best.event.get("position") else ""))
            if taken_pos:
                t = taken_pos[0].event
                owner = reserved.get((t["pn_k"], t["sn_k"]), "")
                best.reasons.append(f"pozisyonu benzeyen aday {part_label(t)} başka bir FA'e önerildi"
                                    + (f" ({owner})" if owner else ""))
        m = best.event.get("modified_date")
        if m is not None and not pd.isna(m):
            best.reasons.append(f"yeniden eskiye bakıldı (modified {m:%d.%m.%Y})")
        return best

    # ------------------------------------------------------------------ durum
    @staticmethod
    def state_after(hist: pd.DataFrame, after: dict) -> tuple[str, dict | None]:
        """Bir hareketten sonra parcanin son durumu: TAKILI / DEPODA / SEVK / HURDA / ACIKTA."""
        rows = [ev(r) for _, r in hist[hist.date >= after["date"]].iterrows()]
        idx = next((k for k, e in enumerate(rows) if uid(e) == uid(after)), None)
        if idx is None:
            idx = next((k for k, e in enumerate(rows)
                        if e["tx_type"] == after["tx_type"] and e["date"] == after["date"]), None)
        rest = rows[idx + 1:] if idx is not None else [e for e in rows if e["date"] > after["date"]]
        state, last = "ACIKTA", None
        for e in rest:
            t = e["tx_type"]
            if t in INSTALLS:
                return "TAKILI", e
            if t == STORE_IN:
                state, last = "DEPODA", e
            elif t == STORE_OUT:
                state, last = "DEPODAN_CIKTI", e
            elif t == SHIPPED:
                state, last = "SEVK", e
            elif t == SCRAP:
                state, last = "HURDA", e
            elif t == EXCHANGE:
                state, last = "XO", e
            elif t in REMOVES:
                state, last = "ACIKTA", e
        return state, last

    # ------------------------------------------------------------------ ana akis
    def trace(self, pn: str = "", sn: str = "", grb: str = "", fa_no: str = "", fa_date=None,
              genis_benzer: bool = False) -> FAResult:
        """genis_benzer=True: kesin karsilik yoksa benzer parca ucagin tamaminda da aranir (ikinci buton)."""
        self.genis_benzer = genis_benzer
        q = {"pn": pn, "sn": sn, "grb": grb, "fa_no": fa_no, "fa_date": fa_date, "genis_benzer": genis_benzer}
        res = FAResult(q)
        try:
            return self._trace(res)
        except Exception as e:  # GUI/toplu modda tek kayit hatasi tum isi durdurmasin
            res.status, res.message = "HATA", f"{type(e).__name__}: {e}"
            return res

    def _trace(self, res: FAResult) -> FAResult:
        q = res.query
        if q["fa_no"] and not (key(q["pn"]) or key(q["grb"])):
            hit = self.src.fa_lookup(q["fa_no"])
            if hit:
                q.update({k: v for k, v in hit.items() if v is not None and v == v and k in q and not q.get(k)})
                q["fa_date"] = q.get("fa_date") or hit.get("fa_date")
        if not (key(q["pn"]) and key(q["sn"])) and not key(q["grb"]):
            res.status, res.message = "HATA", "PN+SN veya GRB girilmeli"
            return res
        self.log(f"Parca gecmisi aliniyor: {q['pn']} {q['sn']} {q['grb']}")
        hist = self._history(q["pn"], q["sn"], q["grb"])
        if hist.empty:
            res.status = "BULUNAMADI"
            return res
        hist, changes, ids, current = self.resolve_identity(q["pn"], q["sn"], q["grb"], hist)
        res.changes = changes
        moves = hist[hist.tx_type.isin(INSTALLS | REMOVES)]
        if changes:
            res.scenarios.add(6)
            last_chg = changes[-1]["date"]
            if moves[moves.date > last_chg].empty:
                res.status = "PNSN_CHG"
                res.final = {"pn": current["pn"], "sn": current["sn"], "grb": current["grb"],
                             "description": hist.description.iloc[-1], "date": last_chg}
                res.message = (f"Parca yerde PN/SN degisimi gecirmis ({changes[-1]['how']}). Sonrasinda "
                               f"takma/sokme yok -> FA {changes[-1]['new']} olarak guncellenmeli.")
                res.confidence = 90 if changes[-1]["how"].startswith("PN SN CHG") else 75
                return res

        start = self._start_install(moves, q.get("fa_date"))
        if start is None:
            if moves.empty:
                state, last = self.state_after(hist, ev(hist.iloc[0])) if len(hist) > 1 else ("ACIKTA", None)
            else:
                state, last = self.state_after(hist, ev(moves.iloc[-1]))
            base = ev(moves.iloc[-1]) if not moves.empty else ev(hist.iloc[-1])
            res.final = base
            res.last_move = ev(moves.iloc[-1]) if not moves.empty else None
            res.end_state, res.end_event = state, last
            if state == "XO":
                # son hareket EXCHANGE ISSUED: parca XO ile gitmis, yerine gelecek parca bekleniyor
                res.status = "XO_GITTI"
                res.final = {**base, "pn": current["pn"], "sn": current["sn"], "grb": current["grb"]}
                res.message = "Son hareket EXCHANGE ISSUED: parca XO ile gitmis, yerine gelen bekleniyor."
            elif changes:
                # Parca PN/SN degisimi gecirmis ve takili degil: FA'deki PN/SN yenisiyle degismeli
                res.status = "PNSN_CHG"
                res.final = {**base, "pn": current["pn"], "sn": current["sn"], "grb": current["grb"]}
                res.message = (f"PN/SN degisimi gecirilmis; FA'deki PN/SN {changes[-1]['new']} olarak "
                               f"degismeli. Parcanin son durumu: {state}.")
            elif state == "DEPODA":
                res.status, res.message = "DEPODA", "FA'deki parcanin kendisi depoya girmis."
            else:
                res.status = "FA_DOGRU"
                res.message = ("Parcanin son takma/sokme hareketi sokum; sonrasinda takilmamis. "
                               f"Son durum: {state}.")
            res.confidence = 80
            return res
        return self._chain(res, start)

    def _start_install(self, moves: pd.DataFrame, fa_date) -> dict | None:
        if moves.empty:
            return None
        if fa_date is not None and not pd.isna(fa_date):
            fd = pd.Timestamp(fa_date) - pd.Timedelta(days=self.c["pencere_gun"])
            cand = moves[(moves.date >= fd) & moves.tx_type.isin(INSTALLS)]
            if not cand.empty:
                return ev(cand.iloc[0])
        last = moves.iloc[-1]
        return ev(last) if last.tx_type in INSTALLS else None

    def _chain(self, res: FAResult, inst: dict) -> FAResult:
        used, visited = set(), set()
        limit = self.c["motor_max_adim"] if self.is_engine(inst) else self.c["max_adim"]
        scores: list[float] = []
        for n in range(1, limit + 1):
            if uid(inst) in visited:
                res.status, res.message = "LIMIT", "Dongu kendi kendine kapandi (ayni takma tekrarlandi)."
                return res
            visited.add(uid(inst))
            self.log(f"Adim {n}: {part_label(inst)} {inst['date']:%d.%m.%Y} {where(inst)}")
            best, cands, flags, note = self.find_removal(inst, used)
            step = Step(n, inst, None, scenarios={1} | flags)
            res.steps.append(step)
            res.scenarios |= step.scenarios
            eo = self.eo_info(inst) if best is None else None
            if eo and eo["added"]:
                step.scenarios.add(2)
                res.scenarios.add(2)
                res.status, res.final = "FA_SIL", inst
                step.note = f"{eo['eo']} ile eklenen parça: EO tablosunda karşılığında sökülen PN yok"
                res.message = (f"{part_label(inst)} {inst['date']:%d.%m.%Y} tarihinde {where(inst)} {eo['eo']} "
                               "kapsamında EKLENMİŞ (EO tablosunda karşılığında sökülen PN yok): yerine sökülen "
                               "parça beklenmez, FA silinmeli.")
                res.confidence = min([85.0] + scores)
                return res
            if best is None:
                step.alternatives = cands[:5]
                step.scenarios.add(2)
                res.scenarios.add(2)
                res.status, res.final = "FA_SIL", inst
                step.note = note or "Yerine sokulen parca bulunamadi"
                res.message = (f"{part_label(inst)} {inst['date']:%d.%m.%Y} tarihinde {where(inst)} "
                               "takilmis, ancak yerine sokulen bir parca (PN/PN grubu/aciklama bazinda) yok.")
                if inst["pn"].startswith("EO"):
                    res.message += " EO'lu kalem: mod kapsaminda ekleme olabilir."
                if cands:
                    res.warnings.append("Esik altinda olasi eslesmeler var, alternatifleri kontrol edin.")
                res.confidence = 70 if not cands else 55
                if scores:
                    res.confidence = min(res.confidence, min(scores))
                # Ikinci tarama: pozisyona bakmadan, PN'i / aciklamasi yakin sokulen parca var mi?
                if getattr(self, "defer_loose", False):      # toplu sorgu: once tum parcalar, sonra benzer arama
                    res.pending_loose = (inst, set(used))
                else:
                    self._apply_loose(res, inst, used)
                return res
            r = best.event
            used.add(uid(r))
            step.removed, step.score, step.reasons = r, best.score, best.reasons
            step.scenarios |= best.flags
            res.scenarios |= step.scenarios
            step.alternatives = [c for c in cands if uid(c.event) != uid(r)][:3]
            conf = best.score
            if step.alternatives and best.score - step.alternatives[0].score < self.c["belirsizlik_farki"]:
                conf -= 15
                res.warnings.append(f"Adim {n}: sokulen parca secimi belirsiz "
                                    f"({part_label(r)} vs {part_label(step.alternatives[0].event)}).")
            scores.append(conf)

            # sokulen parcanin sonrasi
            r_hist = self._history(r["pn"], r["sn"], r["grb"])
            if not r_hist.empty:
                r_hist, r_chg, _, r_cur = self.resolve_identity(r["pn"], r["sn"], r["grb"], r_hist)
                after = [c for c in r_chg if c["date"] >= r["date"]]
                if after:
                    step.scenarios.add(6)
                    res.scenarios.add(6)
                    res.changes += after
                state, nxt = self.state_after(r_hist, r)
            else:
                state, nxt, after = "ACIKTA", None, []
            step.changes = after
            if state == "TAKILI" and nxt is not None:
                step.next_install = nxt
                step.note = f"Sokulen parca {nxt['date']:%d.%m.%Y} tarihinde {where(nxt)} tekrar takilmis -> dongu devam"
                inst = nxt
                continue
            final = dict(r)
            if after:
                final.update({"pn": after[-1]["new_pn"], "sn": after[-1]["new_sn"]})
                step.note = f"Sokulen parca sonradan PN/SN degistirmis: {after[-1]['old']} -> {after[-1]['new']}"
            res.final = final
            step.end_state, step.end_event = state, nxt
            res.confidence = min(scores)
            if state == "XO":
                res.status = "XO_GITTI"
                res.message = (f"Dongu {n} adimda bitti. Son sokulen {part_label(final)} EXCHANGE ISSUED ile "
                               "XO'ya gitmis, yerine gelen bekleniyor.")
            elif state == "DEPODA":
                res.status = "DEPODA"
                res.message = (f"Dongu {n} adimda bitti. Son sokulen {part_label(final)} depoya girmis, "
                               "FA gerekmeyebilir.")
            else:
                res.status = "FA_ATA"
                res.message = f"Dongu {n} adimda bitti. Son sokulen parca bir daha takilmamis."
                if state in ("SEVK", "HURDA"):
                    res.warnings.append(f"Son parca durumu: {state} - FA atamadan once kontrol edin.")
            if n > 1:
                step.note = (step.note + " | " if step.note else "") + "Dongu sonu"
            return res
        res.status, res.message = "LIMIT", f"{limit} adimda dongu bitmedi."
        res.confidence = min(scores) if scores else 0
        return res


# ---------------------------------------------------------------------- anlatim
_STATE_TR = {
    "ACIKTA": "sökümden sonra hiçbir yere takılmamış, depoya da girmemiş",
    "DEPODA": "depoya girmiş",
    "DEPODAN_CIKTI": "depodan çıkış yapılmış ama hiçbir yere takılmamış",
    "SEVK": "tamire / sevke gönderilmiş",
    "HURDA": "hurdaya ayrılmış",
    "XO": "EXCHANGE ISSUED ile XO'ya gönderilmiş",
}


def _d(x) -> str:
    try:
        return f"{x:%d.%m.%Y}"
    except Exception:
        return "?"


def _p(e: dict | None) -> str:
    if not e:
        return "-"
    return f"PN {e.get('pn', '')} / SN {e.get('sn', '')}"


def _place(e: dict, install: bool) -> str:
    if e.get("tx_type") in (NHA_INSTALL, NHA_REMOVE):
        s = f"üst assy {e.get('nha_pn', '')} / SN {e.get('nha_sn', '')} " + ("içine" if install else "içinden")
    else:
        s = f"{e.get('aircraft') or '?'} uçağın" + ("a" if install else "dan")
    if e.get("position"):
        s += f" ({e['position']} pozisyonu)"
    return s


def headline(r: "FAResult") -> str:
    f = r.final or {}
    return {
        "FA_ATA": f"FA, {_p(f)} parçasına atanmalı.",
        "FA_SIL": "FA silinmeli.",
        "ATANABILIR": f"Kesin karşılık yok; PN/açıklaması yakın {_p(f)} atanabilir (kontrol edin).",
        "PNSN_CHG": f"PN/SN değişimi geçirilmiş. FA'deki PN/SN, {_p(f)} olarak değiştirilmeli.",
        "DEPODA": f"{_p(f)} depoda. FA kapatılabilir, atanacak parça yok.",
        "FA_DOGRU": "FA doğru parçada, değişiklik gerekmez.",
        "XO_GITTI": f"{_p(f)} XO ile gitmiş (EXCHANGE ISSUED), yerine gelen bekleniyor.",
        "BULUNAMADI": "Bu parçaya ait hareket bulunamadı.",
        "LIMIT": "Döngü çok uzun sürdü, manuel kontrol gerekli.",
    }.get(r.status, "Veri alınamadı (bu bir FA sonucu değildir).")


def explain(r: "FAResult") -> str:
    """Sonucu ana ekranda okunacak sekilde adim adim Turkce anlatir."""
    q, f = r.query, r.final or {}
    who = " / ".join(x for x in (f"PN {q['pn']}" if q.get("pn") else "", f"SN {q['sn']}" if q.get("sn") else "",
                                 f"GRB {q['grb']}" if q.get("grb") else "") if x) or "-"
    bar = "═" * 72
    L = [bar, f"FA {q.get('fa_no') or '-'}   |   Sorgulanan: {who}", bar, "", f"SONUÇ: {headline(r)}"]
    if f and r.status in ("FA_ATA", "PNSN_CHG", "DEPODA", "XO_GITTI", "ATANABILIR"):
        extra = " / ".join(x for x in (f"GRB {f['grb']}" if f.get("grb") else "", f.get("description", "")) if x)
        if extra:
            L.append(f"       {extra}")
    if r.status not in ("HATA", "BULUNAMADI"):
        L.append(f"       Güven: %{r.confidence:.0f}")
    L += ["", "NASIL BULUNDU:"]
    n = 0

    def add(text, *subs):
        nonlocal n
        n += 1
        L.append(f" {n}) {text}")
        L.extend(f"    {x}" for x in subs if x)

    if r.status == "HATA":
        add(f"Hata: {r.message}",
            "Bu bir veri alma hatasıdır. Alttaki kayıt kutusunun ekran görüntüsünü iletin.",
            "Bu arada tabloyu Qlik'ten Excel'e indirip 'Excel export dosyaları' moduyla deneyebilirsiniz.")
        return "\n".join(L)
    if r.status == "BULUNAMADI":
        add(f"Qlik tablosunda {who} ile hiç hareket bulunamadı.",
            "PN / SN yazımını kontrol edin (boşluk, tire, baştaki sıfırlar).")
        return "\n".join(L)

    add(f"{who} için parçanın hareket geçmişine bakıldı.")
    pre = [c for c in r.changes if not any(c in s.changes for s in r.steps)]
    for c in pre:
        add(f"{_d(c['date'])} tarihinde PN/SN değişimi yapılmış: {c['old']}  →  {c['new']}",
            "(GRB aynı kaldığı için bu değişim GRB üzerinden yakalandı.)" if "GRB" in c.get("how", "") else "")

    if r.status == "PNSN_CHG" and r.last_move is None:
        add("Değişimden sonra parçanın hiçbir takma / sökme hareketi yok.",
            "→ Parça yerde sadece PN/SN değiştirmiş; sistem FA'i eski PN/SN'de bırakmış.",
            f"→ FA'deki PN/SN değiştirilmeli: {_p(f)}.")
    elif r.status == "PNSN_CHG":
        lm = r.last_move
        verb = "takılmış" if lm["tx_type"] in INSTALLS else "sökülmüş"
        add(f"Parçanın son takma/sökme hareketi: {_d(lm['date'])} tarihinde {_place(lm, verb == 'takılmış')} {verb}.")
        state = _STATE_TR.get(r.end_state, r.end_state.lower()).replace("sökümden sonra ", "")
        when = f" ({_d(r.end_event['date'])})" if r.end_event and r.end_state != "ACIKTA" else ""
        add(f"Sonrasında parça {state}{when}.",
            "→ Parça PN/SN değişimi geçirmiş; FA eski PN/SN'de kalmış.",
            f"→ FA'deki PN/SN değiştirilmeli: {_p(f)}.")
    elif not r.steps:
        lm = r.last_move
        if lm:
            verb = "takılmış" if lm["tx_type"] in INSTALLS else "sökülmüş"
            add(f"Parçanın son takma/sökme hareketi: {_d(lm['date'])} tarihinde {_place(lm, verb == 'takılmış')} {verb}.")
        state = _STATE_TR.get(r.end_state, r.end_state.lower())
        if r.status == "XO_GITTI":
            add(f"Sonrasında parça {state}" + (f" ({_d(r.end_event['date'])})." if r.end_event else "."),
                "→ Parça XO ile gitmiş; yerine gelen parça bekleniyor.")
        elif r.status == "DEPODA":
            add(f"Sonrasında parça {state}" + (f" ({_d(r.end_event['date'])})." if r.end_event else "."),
                "→ Parça depoda olduğu için FA'de olmamalı; FA kapatılabilir.")
        else:
            add(f"Bu sökümden sonra parça {state.replace('sökümden sonra ', '')}.",
                "→ Parça gerçekten açıkta; FA zaten doğru parçada.")

    for s in r.steps:
        i, m = s.installed, s.removed
        wo = f" İş emri: {i['wo']}." if i.get("wo") else ""
        if s.no == 1:
            add(f"{_p(i)}, {_d(i['date'])} tarihinde {_place(i, True)} takılmış.{wo}")
        if m is None:
            L.append(f"    → Yakın tarihlerde aynı yerden sökülen bir parça bulunamadı")
            L.append(f"      (aynı PN, PN grubu ve açıklama benzerliği ile arandı).")
            if i.get("pn", "").startswith("EO"):
                L.append("      EO'lu kalem: mod kapsamında ek parça olarak takılmış olabilir.")
            if r.suggestion is not None:
                g = r.suggestion.event
                L.append("    → Pozisyona bakmadan, PN'i / açıklaması yakın sökülen parçalar da arandı:")
                L.append(f"      {_p(g)} - {g.get('description', '')}, {_d(g['date'])} tarihinde "
                         f"{_place(g, False)} sökülmüş.")
                L.append(f"      Neden: {', '.join(r.suggestion.reasons)}")
                L.append(f"    → SON YORUM: {_p(g)} atanabilir. " + (
                    "Pozisyonu da benzer; yine de atamadan önce kontrol edin." if r.suggestion.pos_ok
                    else "Pozisyondan bağımsız bir öneri; atamadan önce kontrol edin."))
            else:
                genis = bool(r.query.get("genis_benzer"))
                L.append("    → Benzer parça (PN/açıklama, pozisyondan bağımsız) " +
                         ("aynı iş emri / task card'da ve uçağın tamamında arandı, bulunamadı."
                          if genis else "aynı iş emri ve task card'da arandı, bulunamadı."))
                L.append("    → Takılan parçanın karşılığı yok, bu yüzden FA silinmeli.")
                if not genis:
                    L.append("      (Uçağın tamamında da aramak için 'FA'i Bul + uçakta benzer ara' butonunu kullanın.)")
            if s.alternatives:
                L.append("      Eşiğin altında kalan olası adaylar (kontrol için):")
                L.extend(f"        • {_p(a.event)} - {_place(a.event, False)}, {_d(a.event['date'])} "
                         f"(skor {a.score:.0f})" for a in s.alternatives[:3])
            continue
        L.append(f"    → Yerine {_p(m)} sökülmüş: {_d(m['date'])}, {_place(m, False)}.")
        L.append(f"      Neden bu parça: {', '.join(s.reasons)}  (skor {s.score:.0f}/100)")
        if s.alternatives:
            L.append("      Diğer adaylar: " + "; ".join(f"{_p(a.event)} (skor {a.score:.0f})" for a in s.alternatives[:2]))
        for c in s.changes:
            L.append(f"    → Bu parça {_d(c['date'])} tarihinde PN/SN değiştirmiş: {c['old']}  →  {c['new']}")
        L.append(f"    → {_p(m)} parçasına geçildi.")
        if s.next_install:
            nx = s.next_install
            add(f"{_p(m)}, {_d(nx['date'])} tarihinde {_place(nx, True)} tekrar takılmış. Döngü devam ediyor."
                + (f" İş emri: {nx['wo']}." if nx.get("wo") else ""))
        else:
            state = _STATE_TR.get(s.end_state, s.end_state.lower())
            last = f" ({_d(s.end_event['date'])})" if s.end_event and s.end_state != "ACIKTA" else ""
            if r.status == "XO_GITTI":
                add(f"{_p(r.final)} sökümden sonra {state}{last}.",
                    "→ Döngü burada bitti. Parça XO ile gitmiş; yerine gelen parça bekleniyor.")
            elif r.status == "DEPODA":
                add(f"{_p(r.final)} sökümden sonra {state}{last}.",
                    "→ Döngü burada bitti. Son parça depoda olduğu için FA'e gerek yok, kapatılabilir.")
            else:
                add(f"{_p(r.final)} {state}{last}.",
                    f"→ Döngü burada bitti. FA bu parçaya atanmalı: {_p(r.final)}.")
    if r.status == "LIMIT":
        add(r.message, "→ Zinciri Excel raporundaki 'Döngü Zinciri' sayfasından kontrol edin.")

    if r.scenarios:
        L += ["", "Uygulanan senaryolar: " + ", ".join(SCENARIO_TEXT[x] for x in sorted(r.scenarios))]
    if r.warnings:
        L += ["", "DİKKAT:"] + [f" ! {w}" for w in r.warnings]
    return "\n".join(L)
