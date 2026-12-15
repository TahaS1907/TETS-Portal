"""PMP PROD: fiyat listesinde arama ve PN listesine fiyat yazma (sahte veriyle)."""
import pandas as pd
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import PatternFill

from tets.pmp import PmpCatalog


@pytest.fixture()
def pmp_file(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "appdata"))   # onbellek test klasorunde
    wb = Workbook()
    ws = wb.active
    ws.append(["PMP PROD FIYAT LISTESI 2026"])        # ustte baslik satiri
    ws.append([])
    ws.append(["Part Number", "Description", "Unit Price", "Currency"])
    ws.append(["325-035-002-0", "J6 HARNESS", 1250.5, "USD"])
    ws.append(["2615480-1", "MAIN WHEEL INNER HALF", 8400, "USD"])
    ws.append(["2615480-1", "MAIN WHEEL INNER HALF", 8600, "USD"])   # ayni PN iki kez
    ws.append(["472620-2", "FIRE EXT.BOTTLE,ENG&CREW", 3100, "EUR"])
    p = tmp_path / "PMP_PROD.xlsx"
    wb.save(p)
    return p


def test_kolonlar_ve_arama(pmp_file):
    c = PmpCatalog(pmp_file)
    assert (c.pn_col, c.price_col, c.cur_col, c.desc_col) == ("Part Number", "Unit Price", "Currency", "Description")
    assert c.n_pn == 3
    assert c.lookup("3250350020").iloc[0]["Unit Price"] == 1250.5        # tiresiz yazilsa da bulunur
    assert len(c.search("2615480")) == 2                                 # bastan eslesme
    assert list(c.search("wheel inner")["Part Number"]) == ["2615480-1", "2615480-1"]   # aciklamadan
    assert c.search("yokboyle").empty


def test_fiyat_yazma_bicim_korunur(pmp_file, tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["Sira", "PN", "Adet"])
    ws["A1"].fill = PatternFill("solid", fgColor="FFFF00")
    for i, pn in enumerate(["325-035-002-0", "2615480-1", "999-YOK", None, "472620-2"], 1):
        ws.append([i, pn, 1])
    src = tmp_path / "liste.xlsx"
    wb.save(src)
    out, st = PmpCatalog(pmp_file).fill_prices(src, tmp_path / "out")
    assert st == {"toplam": 4, "bulunan": 3, "bulunamayan": 1}
    w = load_workbook(out).active
    head = [c.value for c in w[1]]
    assert head == ["Sira", "PN", "Adet", "PMP Fiyat", "PMP Para Birimi", "PMP Aciklama", "PMP Durum"]
    assert w["A1"].fill.fgColor.rgb.endswith("FFFF00")                  # orijinal bicim korundu
    assert [w.cell(r, 4).value for r in range(2, 7)] == [1250.5, 8400, None, None, 3100]
    assert w.cell(3, 7).value.startswith("2 kayit") and w.cell(4, 7).value == "Bulunamadi"


def test_onbellek(pmp_file):
    PmpCatalog(pmp_file)
    logs = []
    PmpCatalog(pmp_file, log=logs.append)
    assert any("onbellek" in m for m in logs)


def test_csv_girdi(pmp_file, tmp_path):
    src = tmp_path / "liste.csv"
    pd.DataFrame({"P/N": ["472620-2", "x"]}).to_csv(src, index=False)
    out, st = PmpCatalog(pmp_file).fill_prices(src, tmp_path)
    assert st["bulunan"] == 1 and list(pd.read_excel(out)["PMP Fiyat"])[0] == 3100
