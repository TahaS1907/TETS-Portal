"""Excel'deki senaryolarin her biri icin motor testleri (sentetik veri)."""
import pandas as pd
import pytest

from tets.config import load_config
from tets.fa.engine import FAEngine
from tets.fa.report import write_report
from tets.normalize import key, position_compare, tx_type
from tets.sources.excel_source import ExcelSource
from tests.sample_data import write


@pytest.fixture(scope="module")
def files(tmp_path_factory):
    return write(tmp_path_factory.mktemp("veri"))


@pytest.fixture(scope="module")
def engine(files):
    return FAEngine(ExcelSource(files[0], fa_list_path=files[1]), load_config())


def test_s1_dongu_ikinci_ucakta_biter(engine):
    r = engine.trace("3214-01", "A100")
    assert r.status == "FA_ATA"
    assert (r.final["pn"], r.final["sn"]) == ("3214-02", "C300")
    assert len(r.steps) == 2 and 1 in r.scenarios


def test_s2_sokulen_yok_fa_silinmeli(engine):
    r = engine.trace("EO-5566", "E1")
    assert r.status == "FA_SIL"


def test_s2_pn_grubu_ile_mod_eslesmesi(engine):
    r = engine.trace("EO-7788", "E2")
    assert r.status == "FA_ATA" and r.final["sn"] == "V9" and 2 in r.scenarios
    assert any("SEVK" in w for w in r.warnings)


def test_s3_motor_taraf_kesin(engine):
    r = engine.trace("CFM56-7B26/3", "890111")
    assert r.status == "FA_ATA"
    assert r.steps[0].removed["sn"] == "890444"      # soldaki 890222 secilmemeli
    assert r.final["sn"] == "890555"                 # #1 motor 890666 secilmemeli
    assert 3 in r.scenarios


@pytest.mark.parametrize("sn,expected", [("L1", "L9"), ("L2", "L8")])
def test_s4_pozisyon_eslestirme(engine, sn, expected):
    r = engine.trace("LAMP-100", sn)
    assert r.final["sn"] == expected and 4 in r.scenarios


def test_s5_nha(engine):
    r = engine.trace("BRG-55", "N1")
    assert r.status == "FA_ATA" and r.final["sn"] == "N7" and 5 in r.scenarios


def test_s5_nha_sokulen_depoda(engine):
    assert engine.trace("BRG-55", "N2").status == "DEPODA"


def test_s6_pnsn_chg_grb_ile(engine):
    r = engine.trace(grb="G600")
    assert r.status == "PNSN_CHG" and (r.final["pn"], r.final["sn"]) == ("4455-B", "X1A")


def test_s6_chg_satirinda_yeni_pn_yok(engine):
    r = engine.trace("6677-1", "Y1", "G700")
    assert r.status == "PNSN_CHG" and r.final["pn"] == "6677-2"


def test_s6_chg_sonrasi_dongu(engine):
    r = engine.trace("7001", "Z1", "G800")
    assert r.status == "FA_ATA" and r.final["sn"] == "Z5" and {1, 6} <= r.scenarios


def test_fa_dogru(engine):
    assert engine.trace("8800", "K1").status == "FA_DOGRU"


def test_fa_no_ile_sorgu(engine):
    r = engine.trace(fa_no="FA-1001")
    assert r.final["sn"] == "C300"


def test_bulunamadi(engine):
    assert engine.trace("YOK", "YOK").status == "BULUNAMADI"


def test_rapor(engine, tmp_path):
    rs = [engine.trace("3214-01", "A100"), engine.trace("EO-5566", "E1")]
    p = write_report(rs, tmp_path)
    xl = pd.read_excel(p, sheet_name=None)
    assert {"Ozet", "Dongu Zinciri", "Alternatifler", "Aciklama"} <= set(xl)
    assert list(xl["Ozet"]["Hedef SN"]) == ["C300", "E1"]


def test_toplu(files):
    from tets.fa.runner import open_source, run_batch
    cfg = load_config()
    src = open_source(cfg, "excel", [files[0]])
    cfg = {**cfg, "cikti_klasoru": str(files[0].parent)}
    results, path = run_batch(src, cfg, files[1])
    assert len(results) == 16 and path.exists()
    assert all(r.status != "HATA" for r in results)


def test_normalizasyon():
    assert tx_type("A/C INSTALL") == "AC INSTALL"
    assert tx_type("REMOVE FROM NHA") == "NHA REMOVE"
    assert tx_type("Sökül") == "AC REMOVE"
    sim, side, num = position_compare("ENG #2 RH", "#2 RIGHT")
    assert sim > 0.9 and not side and not num
    assert position_compare("LH MLG", "RH MLG")[1]


def test_envanter_null_filtre():
    from tets.envanter import filter_null_notes
    df = pd.DataFrame({"PN": [1, 2, 3], "NOTES": [None, "x", "-"]})
    assert list(filter_null_notes(df, "Notes").PN) == [1, 3]


def test_qlik_url():
    from tets.sources.qlik_source import QlikSession
    cfg = load_config()
    cfg["qlik"]["base_url"] = "https://qlik.local"
    s = QlikSession(cfg)
    url = s.sheet_url({"app_id": "A1", "sheet_id": "S1"}, {"PN": "CFM56-7B26/3", "SN": ""})
    assert url == ("https://qlik.local/sense/app/A1/sheet/S1/state/analysis/options/clearselections"
                   "/select/PN/%5BCFM56-7B26%2F3%5D")


def test_rot_fa_pn_history_kolonlari():
    """Qlik'teki ROT FA PN History tablosunun gercek basliklari taninmali."""
    from tets.columns import map_columns
    cols = ["PN", "SN", "PN_DESCRIPTION", "NHA_PN", "NHA_SN", "NLA_POSITION", "PN_GROUP", "GOODS_RCVD_BATCH",
            "BATCH", "TRANSACTION_TYPE", "AC", "AC_POSITION", "LOCATION", "CREATED_DATE", "CREATED_BY", "WO",
            "TASK_CARD", "ORDER_TYPE", "ORDER_NO", "ORDER_LINE", "UNIT_COST", "Count(AC)"]
    m = map_columns(pd.DataFrame(columns=cols))
    assert m == {"date": "CREATED_DATE", "tx_type": "TRANSACTION_TYPE", "pn": "PN", "sn": "SN",
                 "grb": "GOODS_RCVD_BATCH", "description": "PN_DESCRIPTION", "pn_group": "PN_GROUP",
                 "aircraft": "AC", "position": "AC_POSITION", "nla_position": "NLA_POSITION",
                 "nha_pn": "NHA_PN", "nha_sn": "NHA_SN", "wo": "WO", "task_card": "TASK_CARD",
                 "location": "LOCATION"}


def test_nha_pozisyonu_nla_kolonundan(engine):
    r = engine.trace("BRG-55", "N1")
    assert r.steps[0].removed["position"] == "INBD"


def test_s6_son_hareket_pnsn_chg_grb_ile_devam(engine):
    """Sadece PN+SN girildi; son hareket PN SN CHG. Yeni PN/SN GRB'den bulunup dongu devam etmeli."""
    r = engine.trace("5500-1", "P1")
    assert r.status == "FA_ATA" and r.final["sn"] == "P7"
    assert r.changes and r.changes[0]["new"] == "5500-2 / P1X" and 6 in r.scenarios


def test_ayni_grb_paralel_parca_degisim_sayilmaz():
    """GRB'si ayni ama eski parca da hareket etmeye devam ediyorsa PN/SN degisimi sayilmamali."""
    import pandas as pd
    from tests.sample_data import COLS, R
    from tets.columns import normalize_frame
    from tets.sources.base import FrameSource
    rows = [R("01.01.2025", "STORE RECEIPT", "A-1", "S1", "GX", "X"),
            R("02.01.2025", "STORE RECEIPT", "A-1", "S2", "GX", "X"),
            R("05.01.2025", "AC REMOVE", "A-1", "S1", "GX", "X", ac="TC-X", wo="W")]
    eng = FAEngine(FrameSource(normalize_frame(pd.DataFrame(rows, columns=COLS))), load_config())
    r = eng.trace("A-1", "S1")
    assert not r.changes and r.status == "FA_DOGRU"


def test_s6_degisim_sonrasi_depoda_fa_pnsn_degismeli(engine):
    r = engine.trace("7B26E-X", "Q9")
    assert r.status == "PNSN_CHG" and r.final["pn"] == "7B27E-X"
    assert "değiştirilmeli" in r.text() and "depoya girmiş" in r.text()


def test_xo_dongu_sonu_exchange_issued(engine):
    r = engine.trace("6200-1", "H1")
    assert r.status == "XO_GITTI" and r.final["sn"] == "H2"
    assert "XO ile gitmiş" in r.text() and "yerine gelen" in r.text()


def test_xo_sorgulanan_parca_exchange_issued(engine):
    r = engine.trace("6300-1", "J1")
    assert r.status == "XO_GITTI" and r.final["sn"] == "J1"


def test_portaldaki_hareket_tipleri():
    """ROT FA PN History > TRANSACTION_TYPE filtresindeki gercek yazimlar."""
    beklenen = {
        "A/C INSTALL": "AC INSTALL", "A/C REMOVE": "AC REMOVE",
        "EXCHANGE/ISSUED": "EXCHANGE ISSUED",          # XO ile gitti, yerine gelen bekleniyor
        "EX/RECEIVING": "STORE IN", "LO/RECEIVING": "STORE IN",
        "ISSUED": "STORE OUT",
    }
    for raw, std in beklenen.items():
        assert tx_type(raw) == std, raw


def test_envanter_filtreleri_indirilen_veride():
    from tets.envanter import apply_filters
    df = pd.DataFrame({"FALSE_TRUE": ["false", "FALSE", "true"], "NOTES": ["NULL", "-", "NULL"],
                       "GL_COMPANY": ["TKAO", "TKAO", "TKAO"], "PID_CATEGORY": ["ROT", "ROT", "ROT"]})
    out = apply_filters(df, {"FALSE_TRUE": "false", "NOTES": "NULL", "GL_COMPANY": "TKAO", "PID_CATEGORY": "ROT"})
    assert len(out) == 2


def test_envanter_arama_kutular_ve_sayim():
    from tets.envanter_arama import criteria_to_filters, summarize
    from tets.envanter import apply_filters
    cfg = load_config()
    f = criteria_to_filters(cfg, {"PN": " 2615480-1 ", "Condition": "", "PID Category": "ROT, EXP", "Chapter": "  "})
    assert f == {"PID_PN": ["2615480-1"], "PID_CATEGORY": ["ROT", "EXP"]}
    df = pd.DataFrame({"FA NO": ["1", "2", "3", "3"], "PID_PN": ["2615480-1"] * 4,
                       "PID_CATEGORY": ["ROT", "exp", "CON", "ROT"], "PID_SN": ["A", "B", "C", "D"]})
    out = apply_filters(df, f)
    assert len(out) == 3
    assert summarize(out) == {"adet": 3, "fa": 3, "parca_sn": 3}


def test_atanabilir_once_ayni_wo_ve_task_card(engine):
    r = engine.trace("7100-2", "U1")
    assert r.status == "ATANABILIR" and r.final["sn"] == "U9"      # ayni task card'daki (U8 degil)
    t = r.text()
    assert "SON YORUM" in t and "aynı iş emri ve aynı task card" in t


def test_sadece_ucak_aramasi_ikinci_butonla(engine):
    r = engine.trace("7200-2", "V1")
    assert r.status == "FA_SIL" and "uçakta benzer ara" in r.text()   # varsayilan: baska WO'ya bakmaz
    r2 = engine.trace("7200-2", "V1", genis_benzer=True)
    assert r2.status == "ATANABILIR" and r2.final["sn"] == "V9" and "tamamında" in r2.text()


def test_yakin_parca_yoksa_yine_fa_silinmeli(engine):
    r = engine.trace("EO-5566", "E1")
    assert r.status == "FA_SIL" and "bulunamadı" in r.text()


class _KayitliKaynak:
    """Ucak sorgularini kaydeden, Qlik'teki gibi daraltma seviyeleri kullanan sahte kaynak."""
    def __init__(self, inner):
        self.inner, self.ucak_sorgulari = inner, []

    def __getattr__(self, n):
        return getattr(self.inner, n)

    def query_levels(self, inst, genis=False):
        from tets.sources.qlik_source import QlikSource
        return QlikSource.query_levels(None, inst, genis)

    def aircraft_events(self, ac, start, end, **hint):
        self.ucak_sorgulari.append({k: v for k, v in hint.items() if v})
        return self.inner.aircraft_events(ac, start, end, **hint)


def test_fa_bul_duz_ucak_sorgusu_yapmaz(files):
    src = _KayitliKaynak(ExcelSource(files[0]))
    eng = FAEngine(src, load_config())
    for pn, sn in [("7200-2", "V1"), ("7100-2", "U1"), ("3214-01", "A100"), ("EO-5566", "E1")]:
        eng.trace(pn, sn)
    assert src.ucak_sorgulari and all(src.ucak_sorgulari), src.ucak_sorgulari   # hepsinde ek filtre var
    src.ucak_sorgulari.clear()
    eng.trace("7200-2", "V1", genis_benzer=True)
    assert {} in src.ucak_sorgulari                                               # sadece ikinci buton


def test_benzer_aramada_en_yeni_modified_date_secilir(tmp_path):
    from tests.sample_data import COLS, R
    rows = [R("01.06.2026", "AC REMOVE", "8100-1", "M1", "", "PUMP HYD", "", "TC-JHM", "LH", wo="W50"),
            R("05.06.2026", "AC REMOVE", "8100-1", "M2", "", "PUMP HYD", "", "TC-JHM", "RH", wo="W50"),
            R("09.06.2026", "AC INSTALL", "8100-2", "M9", "", "PUMP HYD", "", "TC-JHM", "CTR", wo="W50")]
    df = pd.DataFrame(rows, columns=COLS)
    df["MODIFIED_DATE"] = ["20.06.2026", "10.06.2026", "09.06.2026"]   # M1 en son guncellenen
    p = tmp_path / "h.xlsx"
    df.to_excel(p, index=False)
    r = FAEngine(ExcelSource(p), load_config()).trace("8100-2", "M9")
    assert r.status == "ATANABILIR" and r.final["sn"] == "M1"           # M2 daha yakin tarihli ama daha eski
    assert "yeniden eskiye" in r.text()


def test_toplu_sorguda_bir_parca_tek_fa_ye_onerilir(tmp_path):
    """Ayni PN'den 3 FA, 3 benzer sokulen parca: her FA'e farkli parca; once pozisyonu benzeyen."""
    from tests.sample_data import COLS, R
    from tets.fa.runner import run_batch
    rows = [
        R("01.07.2026", "AC REMOVE", "AFUT000200A0002", "X1", "", "FAUCET MODULE ASSY", "", "TC-LLZ", "4F-1L", wo="W60"),
        R("02.07.2026", "AC REMOVE", "AFUT000200A0002", "X2", "", "FAUCET MODULE ASSY", "", "TC-LLZ", "8B-3R", wo="W60"),
        R("01.07.2026", "AC REMOVE", "AFUT000200A0002", "X3", "", "FAUCET MODULE ASSY", "", "TC-LLZ", "8C-4R", wo="W60"),
        R("12.07.2026", "AC INSTALL", "AFUT000200A0004", "D1", "", "FAUCET MODULE ASSY", "", "TC-LLZ", "4F-1L", wo="W60"),
        R("12.07.2026", "AC INSTALL", "AFUT000200A0004", "D2", "", "FAUCET MODULE ASSY", "", "TC-LLZ", "4F-2L", wo="W60"),
        R("12.07.2026", "AC INSTALL", "AFUT000200A0004", "D3", "", "FAUCET MODULE ASSY", "", "TC-LLZ", "5A-1R", wo="W60"),
    ]
    h = tmp_path / "h.xlsx"
    pd.DataFrame(rows, columns=COLS).to_excel(h, index=False)
    lst = tmp_path / "l.xlsx"
    pd.DataFrame({"FA No": ["F1", "F2", "F3"], "PN": ["AFUT000200A0004"] * 3, "SN": ["D1", "D2", "D3"]}).to_excel(lst, index=False)
    cfg = {**load_config(), "cikti_klasoru": str(tmp_path)}
    results, _ = run_batch(ExcelSource(h), cfg, lst)
    assert [r.status for r in results] == ["ATANABILIR"] * 3
    sns = [r.final["sn"] for r in results]
    assert sns[0] == "X1" and len(set(sns)) == 3                       # once pozisyonu benzeyen, sonra digerleri
    t2 = results[1].text()
    assert "pozisyondan bağımsız" in t2 and "başka bir FA'e önerildi (FA F1)" in t2
    assert "pozisyonu da benzer" in results[0].text()
    # tekli sorguda rezervasyon yok: ayni parca tekrar onerilebilir
    assert FAEngine(ExcelSource(h), load_config()).trace("AFUT000200A0004", "D2").final["sn"] == "X1"


class _FiltreliKaynak:
    """Qlik'teki gibi: ucak + WO secilince filtre listesinden degerler okunur, sonra secilenlerle tablo gelir."""
    def __init__(self, inner):
        self.inner, self.okunan, self.secimler = inner, [], []

    def __getattr__(self, n):
        return getattr(self.inner, n)

    def _sec(self, sel):
        df = self.inner.df
        m = df.aircraft_k == key(sel["aircraft"])
        if sel.get("wo"):
            m &= df.wo_k == key(sel["wo"])
        return df[m]

    def field_values(self, sel, field):
        self.okunan.append(field)
        return sorted(set(self._sec(sel)[field].astype(str)))

    def aircraft_events(self, ac, start, end, **hint):
        self.secimler.append({k: v for k, v in hint.items() if k in ("pn", "pn_group", "description")})
        df = self.inner.aircraft_events(ac, start, end)
        if isinstance(hint.get("pn"), list):
            df = df[df.pn.isin(hint["pn"])]
        if isinstance(hint.get("description"), list):
            df = df[df.description.isin(hint["description"])]
        return df


def _filtre_verisi(tmp_path):
    from tests.sample_data import COLS, R
    rows = [R("01.06.2026", "AC REMOVE", "8100-1", "M1", "", "PUMP HYD", "", "TC-JHM", "LH", wo="W50"),
            R("01.06.2026", "AC REMOVE", "QQ-777", "K1", "", "HYDRAULIC PUMP ASSY", "", "TC-JHM", "AFT", wo="W51"),
            R("01.06.2026", "AC REMOVE", "LMP-1", "Z1", "", "READING LIGHT", "", "TC-JHM", "ROW 3", wo="W51"),
            R("02.06.2026", "AC INSTALL", "8100-2", "M9", "", "PUMP HYD", "", "TC-JHM", "CTR", wo="W50"),
            R("02.06.2026", "AC INSTALL", "AB-12", "N9", "", "PUMP ASSY, HYDRAULIC", "", "TC-JHM", "FWD CARGO", wo="W51")]
    p = tmp_path / "h.xlsx"
    pd.DataFrame(rows, columns=COLS).to_excel(p, index=False)
    return p


def test_benzer_arama_once_pn_filtresi(tmp_path):
    src = _FiltreliKaynak(ExcelSource(_filtre_verisi(tmp_path)))
    r = FAEngine(src, load_config()).trace("8100-2", "M9")
    assert r.status == "ATANABILIR" and r.final["sn"] == "M1"
    assert src.okunan == ["pn"]                                    # aciklamaya gerek kalmadi
    assert {"pn": ["8100-1", "8100-2"]} in src.secimler           # sadece benzer PN'ler secildi
    assert any("PN filtresinden 2 PN okundu" in n for n in r.loose_notes)


def test_benzer_arama_pn_yoksa_aciklama_filtresi(tmp_path):
    src = _FiltreliKaynak(ExcelSource(_filtre_verisi(tmp_path)))
    r = FAEngine(src, load_config()).trace("AB-12", "N9")
    assert r.status == "ATANABILIR" and r.final["sn"] == "K1", r.loose_notes
    assert src.okunan == ["pn", "description"]
    assert {"pn": ["AB-12"]} in src.secimler                        # kendi PN'i: baska SN'i sokulmemis
    assert sorted(src.secimler[-1]["description"]) == ["HYDRAULIC PUMP ASSY", "PUMP ASSY, HYDRAULIC"]
    assert any("uygun aday çıkmadı" in n for n in r.loose_notes)


def test_toplu_once_on_inceleme_sonra_detayli(tmp_path):
    from openpyxl import load_workbook
    from tets.fa.runner import run_batch
    h = _filtre_verisi(tmp_path)
    lst = tmp_path / "l.xlsx"
    pd.DataFrame({"FA No": ["F1", "F2"], "PN": ["8100-2", "AB-12"], "SN": ["M9", "N9"]}).to_excel(lst, index=False)
    cfg = {**load_config(), "cikti_klasoru": str(tmp_path / "out")}
    on = []
    results, final = run_batch(_FiltreliKaynak(ExcelSource(h)), cfg, lst,
                               on_preliminary=lambda p, n: on.append((p, n, pd.read_excel(p)["Kod"].tolist())))
    assert on and on[0][1] == 2 and on[0][2] == ["FA_SIL", "FA_SIL"]        # ilk turda benzer arama yok
    assert on[0][0].name == "FA_Toplu_l_On_Inceleme.xlsx" and final.name == "FA_Toplu_l_Detayli.xlsx"
    assert [r.status for r in results] == ["ATANABILIR", "ATANABILIR"]
    assert "Benzer Arama" in load_workbook(final).sheetnames


def _eo_verisi(tmp_path):
    """EO ile PN'i tamamen degisen parca, EO ile eklenen parca ve EO'da satiri olmayan parca."""
    from tests.sample_data import COLS, R
    from tets.eo_arama import EoKatalog
    rows = [R("01.08.2026", "AC REMOVE", "OLD-11", "O1", "", "CONTROL UNIT", "", "TC-JEO", "E/E BAY", wo="W70",
              tc="EO-B737-36-0001"),
            R("01.08.2026", "AC REMOVE", "XYZ-9", "Q1", "", "BRACKET", "", "TC-JEO", "E/E BAY", wo="W70",
              tc="EO-B737-36-0001"),
            R("01.08.2026", "AC INSTALL", "NEW-77", "N1", "", "MODULE ASSY", "", "TC-JEO", "E/E BAY", wo="W70",
              tc="EO-B737-36-0001"),
            R("01.08.2026", "AC INSTALL", "ADD-5", "A1", "", "SENSOR KIT", "", "TC-JEO", "FWD", wo="W70",
              tc="EO-B737-36-0001")]
    p = tmp_path / "h.xlsx"
    pd.DataFrame(rows, columns=COLS).to_excel(p, index=False)
    kat = EoKatalog(tmp_path / "eo.db")
    kat.import_frame(pd.DataFrame({"EO": ["EO-B737-36-0001", None, None],
                                   "Takılan PN": ["NEW-77", "ADD-5", "OTHER-1"],
                                   "Sökülen PN": ["OLD-11", None, "XYZ-9"]}),
                     {"eo": "EO", "takilan": "Takılan PN", "sokulen": "Sökülen PN"})
    return p, kat


def test_eo_tablosu_karsilik_pn(tmp_path):
    p, kat = _eo_verisi(tmp_path)
    eng = FAEngine(ExcelSource(p), load_config())
    eng.eo = None
    eng._eo_tried = True                                         # EO tablosu yok: PN/aciklama benzemiyor
    assert eng.trace("NEW-77", "N1").status in ("FA_SIL", "ATANABILIR")
    eng = FAEngine(ExcelSource(p), load_config())
    eng.eo = kat
    r = eng.trace("NEW-77", "N1")
    assert r.status == "FA_ATA" and r.final["sn"] == "O1"         # sadece karsisindaki PN (XYZ-9 degil)
    assert "EO-B737-36-0001 tablosuna göre NEW-77 takılınca OLD-11 sökülür" in r.text()


def test_eo_ile_eklenen_parca(tmp_path):
    p, kat = _eo_verisi(tmp_path)
    eng = FAEngine(ExcelSource(p), load_config())
    eng.eo = kat
    r = eng.trace("ADD-5", "A1")
    assert r.status == "FA_SIL" and "EKLENMİŞ" in r.message and r.suggestion is None
