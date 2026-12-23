"""PN Arama: yukleme (ekle/guncelle), kalici saklama ve yazdikca arama (sahte veriyle)."""
import pandas as pd
import pytest
from openpyxl import Workbook

from tets.pn_arama import PnKatalog, best_sheet, guess_columns, is_pool, read_sheets, split_pns


@pytest.fixture()
def katalog_dosyasi(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Notlar"
    ws.append(["bu sayfada veri yok"])
    ws = wb.create_sheet("PN LIST")
    ws.append(["PN KATALOGU 2026"])                  # ustte baslik satiri
    ws.append([])
    ws.append(["PN", "PN Desc", "PN Category", "PN Sub Category", "CLP", "Pool", "Mühendislik",
               "Mühendislik Mail Adı", "Interchangeable PN's"])
    ws.append(["2615480-1", "MAIN WHEEL INNER HALF", "WHEEL", "MAIN", 8400.0, "POOL", "İniş Takımı",
               "inis@ornek.com", "2615480-2, 2615480-3"])
    ws.append(["325-035-002-0", "J6 HARNESS", "ELECTRICAL", "HARNESS", 1250.5, None, "Aviyonik", None, None])
    ws.append(["472620-2", "FIRE EXT.BOTTLE,ENG&CREW", "SAFETY", "FIRE", 3100, "POOL A", None, None,
               "472620-1 472620-3"])
    ws.append(["2615480-1", None, None, None, None, None, None, None, "2615480-4"])   # ayni PN ikinci satir
    ws.append([None, "PN'siz satir", None, None, None, None, None, None, None])
    p = tmp_path / "pn.xlsx"
    wb.save(p)
    return p


@pytest.fixture()
def kat(tmp_path, katalog_dosyasi):
    sheets = read_sheets(katalog_dosyasi)
    name = best_sheet(sheets)
    assert name == "PN LIST"
    df = sheets[name]
    cols = guess_columns(df.columns)
    assert cols == {"pn": "PN", "desc": "PN Desc", "category": "PN Category", "subcat": "PN Sub Category",
                    "clp": "CLP", "pool": "Pool", "muh": "Mühendislik", "muh_mail": "Mühendislik Mail Adı",
                    "inter": "Interchangeable PN's", "vendor": None, "notes": None}
    k = PnKatalog(tmp_path / "db" / "pn_arama.db")
    st = k.import_frame(df, cols, source=str(katalog_dosyasi))
    assert st == {"okunan": 3, "yeni": 3, "guncellenen": 0, "atlanan": 1}
    return k


def pns(res):
    return [p.pn for p in res[0]]


def test_yazdikca_pn(kat):
    assert pns(kat.search("2")) == ["2615480-1"]                  # tek harf: sadece bastan eslesme
    assert pns(kat.search("2615")) == ["2615480-1"]
    assert pns(kat.search("3250350020")) == ["325-035-002-0"]     # tiresiz yazilsa da
    assert pns(kat.search("035-002")) == ["325-035-002-0"]        # PN'in icinden
    p = kat.get("2615480-1")
    assert p.clp == "8400" and p.desc == "MAIN WHEEL INNER HALF"
    assert p.muh == "İniş Takımı" and p.muh_mail == "inis@ornek.com"
    assert p.inter == ["2615480-2", "2615480-3", "2615480-4"]     # iki satir birlesti


def test_aciklama_ve_kategori(kat):
    assert pns(kat.search("wheel inner")) == ["2615480-1"]
    assert pns(kat.search("harness")) == ["325-035-002-0"]
    assert pns(kat.search("fire bottle")) == ["472620-2"]
    assert pns(kat.search("whel")) == ["2615480-1"]               # icinde gecen
    res, note = kat.search("wheell")                              # yazim hatasi: benzer
    assert [p.pn for p in res] == ["2615480-1"] and note


def test_interchangeable_iki_yonlu(kat):
    assert pns(kat.search("472620-3")) == ["472620-2"]            # tek bosluklu liste ayrildi
    p = kat.get("472620-2")
    assert kat.interchangeables(p) == ["472620-1", "472620-3"]
    assert [x.pn for x in kat.used_by("2615480-4")] == ["2615480-1"]


def test_sadece_pool(kat):
    assert is_pool("POOL") and is_pool("YES") and is_pool("POOL A") and not is_pool("NO") and not is_pool(None)
    assert pns(kat.search("harness", only_pool=True)) == []
    assert sorted(pns(kat.search("2", only_pool=True)) + pns(kat.search("4", only_pool=True))) == ["2615480-1", "472620-2"]
    assert kat.n_pool == 2


def test_kalici_ve_guncelleme(kat, tmp_path):
    k2 = PnKatalog(kat.db_path)                                   # program yeniden acildi
    assert len(k2) == 3 and k2.meta.get("son_yukleme")
    # sadece Pool bilgisini iceren ikinci dosya: diger alanlar korunur
    df = pd.DataFrame({"Part Number": ["325-035-002-0", "999-NEW"], "Pool": ["YES", "NO"]})
    st = k2.import_frame(df, guess_columns(df.columns))
    assert st["yeni"] == 1 and st["guncellenen"] == 1
    p = k2.get("325-035-002-0")
    assert p.pool == "YES" and p.desc == "J6 HARNESS" and p.clp == "1250.5"
    k2.clear()
    assert len(PnKatalog(kat.db_path)) == 0


def test_bolme():
    assert split_pns("A-1; B-2 | C-3\nA-1") == ["A-1", "B-2", "C-3"]
    assert split_pns("MS 21042") == ["MS 21042"]                  # PN icindeki bosluk bolunmez
    assert split_pns(None) == []


def test_bos_sorgu_ve_bos_katalog(tmp_path):
    k = PnKatalog(tmp_path / "yok.db")
    assert len(k) == 0 and k.search("abc") == ([], "")
    assert k.search("") == ([], "")


def test_muhendislik_aranir_ve_excelde(kat):
    assert pns(kat.search("aviyonik")) == ["325-035-002-0"]
    df = kat.to_frame([kat.get("2615480-1")])
    assert df.loc[0, "Mühendislik Mail"] == "inis@ornek.com"


def test_eski_veritabani_yukseltilir(tmp_path):
    import sqlite3
    db = tmp_path / "eski.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE parts (pnk TEXT PRIMARY KEY, pn TEXT, desc TEXT, category TEXT, subcat TEXT, "
                "clp TEXT, pool TEXT, inter TEXT, updated TEXT)")
    con.execute("INSERT INTO parts VALUES ('A1','A-1','VALVE','','','','POOL','','')")
    con.commit()
    con.close()
    k = PnKatalog(db)
    assert k.get("A-1").pool == "POOL" and k.get("A-1").muh == ""
    k.import_frame(pd.DataFrame({"PN": ["A-1"], "Mühendislik": ["Motor"]}), {"pn": "PN", "muh": "Mühendislik"})
    assert k.get("A-1").muh == "Motor" and k.get("A-1").desc == "VALVE"


def test_vendor_ve_notes(tmp_path):
    df = pd.DataFrame({"PN": ["V-1"], "Description": ["SEAL"], "Vendor": ["ACME AERO"],
                       "Notes": ["Sadece TC-JHM'de kullanılır"]})
    cols = guess_columns(df.columns)
    assert cols["vendor"] == "Vendor" and cols["notes"] == "Notes"
    k = PnKatalog(tmp_path / "v.db")
    k.import_frame(df, cols)
    p = k.get("V-1")
    assert p.vendor == "ACME AERO" and p.notes.startswith("Sadece")
    assert [x.pn for x in k.search("acme")[0]] == ["V-1"]               # vendor ile de bulunur
    assert k.to_frame([p]).loc[0, "Vendor"] == "ACME AERO"
