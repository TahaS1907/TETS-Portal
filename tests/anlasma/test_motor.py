"""pytest tests/  — sahte PDF'lerle uçtan uca test."""
import subprocess
import sys
from pathlib import Path

import pytest

from anlasma_arama import AnlasmaArama
from anlasma_arama.extract import ocr_available
from anlasma_arama.normalize import fold, parse_query, to_fts_query, variants

HERE = Path(__file__).parent


@pytest.fixture(scope="module")
def motor(tmp_path_factory):
    d = tmp_path_factory.mktemp("pdf")
    subprocess.run([sys.executable, str(HERE / "ornek_pdf_olustur.py"), str(d)], check=True)
    m = AnlasmaArama(tmp_path_factory.mktemp("db") / "t.db")
    st = m.index_folder(d)
    assert st["eklenen"] == 5 and not st["hatali"]
    m._folder = d
    return m


def titles(res):
    return {r["title"] for r in res}


def test_fold_uzunluk_korunur():
    for s in ["FESİH", "Işık", "ŞİRKET ÇALIŞANI", "Ğ"]:
        assert len(fold(s)) == len(s)
    assert fold("FESİH") == fold("fesıh") == "fesih"


def test_unlu_dusmesi():
    assert "fesh" in variants("fesih")
    assert "akd" in variants("akit")


def test_turkce_harf_farki(motor):
    assert titles(motor.search("KADIKÖY")) == titles(motor.search("kadikoy")) == {"KİRA SÖZLEŞMESİ"}


def test_fesih_tum_cekimler(motor):
    # feshedebilir / feshetme dahil; 5. belge taranmis PDF oldugundan ancak OCR kuruluysa okunur
    assert len(motor.search("fesih")) == (5 if ocr_available("tur") else 4)


def test_ifade_ve_haric(motor):
    assert titles(motor.search('"cezai şart"')) == {"HİZMET SÖZLEŞMESİ", "GİZLİLİK SÖZLEŞMESİ"}
    assert titles(motor.search('"cezai şart" -gizlilik')) == {"HİZMET SÖZLEŞMESİ"}


def test_kategori(motor):
    cats = {d["title"]: d["category"] for d in motor.documents()}
    assert cats["KİRA SÖZLEŞMESİ"] == "Kira"
    assert cats["GİZLİLİK SÖZLEŞMESİ"] == "Gizlilik (NDA)"
    assert motor.search("fesih", category="Kira")[0]["title"] == "KİRA SÖZLEŞMESİ"


def test_elle_kategori_korunur(motor):
    doc = next(d for d in motor.documents() if d["title"] == "KİRA SÖZLEŞMESİ")
    motor.set_category(doc["id"], "Protokol / Mutabakat")
    motor.recategorize()
    assert motor.document(doc["id"])["category"] == "Protokol / Mutabakat"
    motor.set_category(doc["id"], None)


def test_sayfa_ve_vurgu(motor):
    hit = motor.search("depozito")[0]["hits"][0]
    assert hit["page_start"] >= 1
    assert "<mark>depozito</mark>" in hit["snippet_html"]


def test_degismeyen_atlanir(motor):
    assert motor.index_folder(motor._folder)["degismeyen"] == 5


@pytest.mark.skipif(not ocr_available("tur"), reason="tesseract/tur yok")
def test_taranmis_pdf_ocr(motor):
    assert "BAKIM VE ONARIM SÖZLEŞMESİ" in titles(motor.search("arıza müdahale"))


def test_parca_no_bitisik_aranir():
    assert to_fts_query(parse_query("325-035-002-0")) == '"325 035 002 0"'
    assert to_fts_query(parse_query("kira-bedeli")) == '"kira"* AND "bedeli"*'


def test_es_anlamlilar(motor):
    # "termination" Turkce anlasmalarda gecmez; es anlamli acikken fesih maddeleri bulunur
    assert motor.search("termination", synonyms=False) == []
    assert len(motor.search("termination", synonyms=True)) >= 4


def test_degismeyen_dosya_okunmadan_atlanir(motor, monkeypatch):
    monkeypatch.setattr(type(motor), "_sha256", staticmethod(lambda p: (_ for _ in ()).throw(AssertionError("okundu"))))
    assert motor.index_folder(motor._folder)["degismeyen"] == 5


def test_ingilizce_madde_basliklari():
    from anlasma_arama.sections import split_sections
    secs = split_sections(["ARTICLE 1 DEFINITIONS\nx y z words here\nClause 2 Term\nfive years term text\n"
                           "Section 3 Termination\neither party may terminate"])
    assert [s.heading.split()[0].lower() for s in secs] == ["article", "clause", "section"]


def test_sekmenin_kullandigi_cagrilar(motor):
    """Sozlesme Arama sekmesinin kullandigi motor cagrilari (vurgu konumlari dahil)."""
    res = motor.search("depozito", synonyms=True, hits_per_doc=20, limit=100)
    hit = res[0]["hits"][0]
    s = motor.section(hit["section_id"], "depozito", synonyms=True)
    assert s["spans"] and all(s["text"][a:b].lower().startswith("depozito") for a, b in s["spans"])
    doc = motor.document(res[0]["doc_id"])
    assert doc["sections"] and doc["category"] in motor.all_categories()
    assert sum(n for _, n in motor.category_counts()) == 5


def test_metin_istatistigi_ve_taranmis_tespiti(motor):
    from anlasma_arama.extract import ocr_available as _ocr
    docs = {d["title"]: d["id"] for d in motor.documents()}
    st = motor.text_stats(docs["KİRA SÖZLEŞMESİ"])
    assert st["karakter"] > 200 and not st["metinsiz"] and "kira" in st["ornek"].lower()
    bos = {d["file_name"] for d in motor.textless_documents()}
    assert ("Bakim_Sozlesmesi_Taranmis.pdf" in bos) == (not _ocr("tur"))


def test_metin_kalitesi():
    from anlasma_arama.extract import text_quality
    assert text_quality(["İşbu sözleşme taraflar arasında ve bu madde ile " * 5]) > 0.15
    assert text_quality(["ùLUNHW ùD\\ÕN ÕQ ùHN ÕO ù\\D " * 10]) < 0.15


def test_metinsiz_belge_ocr_gelince_yeniden_okunur(motor, monkeypatch):
    import anlasma_arama.engine as eng
    monkeypatch.setattr(eng, "ocr_ready", lambda: True)
    st = motor.index_folder(motor._folder)
    metinsiz = len(motor.textless_documents()) if not ocr_available("tur") else 0
    assert st["guncellenen"] >= metinsiz and st["degismeyen"] == 5 - st["guncellenen"]


def _ornek_docx(path):
    import docx
    from docx.enum.text import WD_BREAK
    d = docx.Document()
    d.add_paragraph("HAT BAKIM ANLAŞMASI")
    d.add_paragraph("MADDE 1 - TARAFLAR")
    d.add_paragraph("İşbu anlaşma Gökyüzü Havacılık A.Ş. ile Teknik Servis Ltd. Şti. arasında yapılmıştır.")
    d.add_paragraph("MADDE 2 - KAPSAM")
    d.add_paragraph("Hat bakım hizmeti ve yedek parça 325-035-002-0 bu anlaşma kapsamındadır.")
    d.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    d.add_paragraph("MADDE 3 - FESİH")
    d.add_paragraph("Taraflar 60 gün önceden bildirimle anlaşmayı feshedebilir.")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "Hizmet", "Ücret"
    t.cell(1, 0).text, t.cell(1, 1).text = "A-check", "12.500 USD"
    d.save(path)


def test_word_docx(tmp_path):
    from anlasma_arama.extract import _docx_pages
    folder = tmp_path / "word"
    folder.mkdir()
    _ornek_docx(folder / "Hat_Bakim.docx")
    (folder / "~$Hat_Bakim.docx").write_bytes(b"gecici")      # Word'un gecici dosyasi atlanmali
    pages = _docx_pages(str(folder / "Hat_Bakim.docx"))
    assert len(pages) == 2 and "A-check | 12.500 USD" in pages[1]
    m = AnlasmaArama(tmp_path / "w.db")
    st = m.index_folder(folder)
    assert st["eklenen"] == 1 and not st["hatali"]
    r = m.search("fesih")
    assert r and r[0]["title"] == "HAT BAKIM ANLAŞMASI" and r[0]["hits"][0]["page_start"] == 2
    assert m.search("325-035-002-0")[0]["hits"][0]["heading"].startswith("MADDE 2")
    assert m.search("a-check")


def test_eski_doc_word_yoksa_anlasilir_hata(tmp_path):
    folder = tmp_path / "doc"
    folder.mkdir()
    (folder / "Eski.doc").write_bytes(b"\xd0\xcf\x11\xe0 sahte")
    st = AnlasmaArama(tmp_path / "d.db").index_folder(folder)
    assert st["hatali"] and ".doc" in st["hatali"][0]["hata"]


def test_dosya_turu(motor, tmp_path):
    from anlasma_arama.engine import TUR_PDF, TUR_TARANMIS_OCR, TUR_TARANMIS_YOK, TUR_WORD, file_type
    assert file_type("a.docx", 1, 0, 10) == TUR_WORD
    assert file_type("a.pdf", 10, 0, 100) == TUR_TARANMIS_YOK
    assert file_type("a.pdf", 10, 10, 9000) == TUR_TARANMIS_OCR
    assert file_type("a.pdf", 10, 0, 9000) == TUR_PDF
    turler = {d["file_name"]: d["tur"] for d in motor.documents()}
    assert turler["Kira_Sozlesmesi_Kadikoy_Ofis.pdf"] == TUR_PDF
    beklenen = TUR_TARANMIS_OCR if ocr_available("tur") else TUR_TARANMIS_YOK
    assert turler["Bakim_Sozlesmesi_Taranmis.pdf"] == beklenen
    assert motor.doc_type(next(d["id"] for d in motor.documents() if d["file_name"].startswith("Kira"))) == TUR_PDF
    from anlasma_arama.extract import ocr_status
    assert ocr_status().startswith(("OCR hazır", "OCR yok", "OCR kullanılamıyor"))


def test_sifirlama_ve_klasor_disi(tmp_path_factory, motor):
    m = AnlasmaArama(tmp_path_factory.mktemp("db2") / "s.db")
    m.index_folder(motor._folder)
    assert len(m.documents()) == 5
    baska = tmp_path_factory.mktemp("baska")
    assert len(m.outside(baska)) == 5 and m.outside(motor._folder) == []
    assert m.remove_outside(motor._folder) == 0 and len(m.documents()) == 5
    assert m.remove_outside(baska) == 5 and m.documents() == []
    m.index_folder(motor._folder)
    assert m.clear() == 5 and m.documents() == [] and m.search("fesih") == []
    assert m.index_folder(motor._folder)["eklenen"] == 5       # yeniden taranabilir
