"""EO Arama: EO altinda takilan / sokulen PN'ler, yukleme ve yazdikca arama (sahte veriyle)."""
import pandas as pd
from openpyxl import Workbook

from tets.eo_arama import EoKatalog, best_sheet, guess_columns, read_sheets


def _dosya(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.append(["EO LISTESI"])
    ws.append(["EO", "EO Title", "Takılan PN", "Sökülen PN", "Notes"])
    ws.append(["EO-B737-25-0012", "GALLEY FAUCET MOD", "AFUT000200A0004", "AFUT000200A0002", "Galley 1"])
    ws.append([None, None, "AFUT000200A0005", "AFUT000200A0003", None])          # ayni EO, alt satir
    ws.append([None, None, "BRK-10, BRK-11", "BRK-01", None])                    # hucrede iki PN
    ws.append(["EO-A330-33-0007", "READING LIGHT LED", "LED-100", "LAMP-100", None])
    ws.append([None, None, None, None, None])
    p = tmp_path / "eo.xlsx"
    wb.save(p)
    return p


def _kat(tmp_path):
    sheets = read_sheets(_dosya(tmp_path))
    df = sheets[best_sheet(sheets)]
    cols = guess_columns(df.columns)
    assert cols == {"eo": "EO", "eo_desc": "EO Title", "takilan": "Takılan PN", "sokulen": "Sökülen PN",
                    "notes": "Notes"}
    k = EoKatalog(tmp_path / "db" / "eo.db")
    st = k.import_frame(df, cols)
    assert st["eo"] == 2 and st["satir"] == 5 and st["yeni"] == 2
    return k


def test_eo_altinda_siralama(tmp_path):
    k = _kat(tmp_path)
    e = k.get("eo b737 25 0012")
    assert [(r.takilan, r.sokulen) for r in e.rows] == [
        ("AFUT000200A0004", "AFUT000200A0002"), ("AFUT000200A0005", "AFUT000200A0003"),
        ("BRK-10", "BRK-01"), ("BRK-11", "")]
    assert e.desc == "GALLEY FAUCET MOD" and e.rows[0].notes == "Galley 1"


def test_yazdikca_arama(tmp_path):
    k = _kat(tmp_path)
    eos = lambda q: [e.eo for e, _ in k.search(q)]
    assert eos("EO-B7") == ["EO-B737-25-0012"]
    assert eos("330") == ["EO-A330-33-0007"]
    assert eos("lamp-100") == ["EO-A330-33-0007"]                    # sokulen PN ile
    res = k.search("AFUT000200A0003")
    assert res[0][0].eo == "EO-B737-25-0012" and res[0][1] == {1}    # eslesen satir isaretli
    assert eos("faucet") == ["EO-B737-25-0012"]                      # EO aciklamasi
    assert eos("") == [] and eos("yokboyle") == []


def test_kalici_ve_ayni_eo_yeniden(tmp_path):
    k = _kat(tmp_path)
    k2 = EoKatalog(k.db_path)
    assert len(k2) == 2 and k2.n_rows == 5
    df = pd.DataFrame({"EO": ["EO-A330-33-0007", "EO-A330-33-0007"], "Installed PN": ["LED-200", "LED-201"],
                       "Removed PN": ["LAMP-100", "LAMP-101"]})
    st = k2.import_frame(df, guess_columns(df.columns))
    assert st["guncellenen"] == 1
    e = k2.get("EO-A330-33-0007")
    assert [r.takilan for r in e.rows] == ["LED-200", "LED-201"] and e.desc == "READING LIGHT LED"
    assert len(k2.get("EO-B737-25-0012").rows) == 4                  # diger EO korundu
    assert k2.to_frame(k2.search("A330"))["Sökülen PN"].tolist() == ["LAMP-100", "LAMP-101"]
