"""config.yaml okuma. Dosyada olmayan her ayar icin buradaki varsayilan kullanilir."""
from __future__ import annotations

import copy
import os
import shutil
import sys
from pathlib import Path

import yaml

# Exe paketinden (PyInstaller) calisirken ROOT, exe'nin bulundugu klasordur (orn. ortak ag klasoru).
FROZEN = bool(getattr(sys, "frozen", False))
ROOT = Path(sys.executable).resolve().parent if FROZEN else Path(__file__).resolve().parent.parent
BUNDLE = Path(getattr(sys, "_MEIPASS", ROOT))   # paketin icindeki dosyalar
CONFIG_PATH = ROOT / "config.yaml"               # ortak ayarlar (herkes icin ayni)

# Kisiye ozel dosyalar her kullanicinin kendi bilgisayarinda tutulur: ortak klasorde karismaz.
USER_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TETS-Portal"
LEARNED_PATH = USER_DIR / "ogrenilen_ayarlar.yaml"      # uygulamanin buldugu Qlik sayfa kimlikleri
PREF_PATH = USER_DIR / "kullanici_tercihleri.yaml"      # arayuzden secilen tercihler


def _migrate_user_files():
    """Eski surumde uygulama klasorunde duran kisisel dosyalari kullanici klasorune tasir (bir kez)."""
    try:
        USER_DIR.mkdir(parents=True, exist_ok=True)
        for new in (LEARNED_PATH, PREF_PATH):
            old = ROOT / new.name
            if old.exists() and not new.exists():
                shutil.copy2(old, new)
    except OSError:
        pass


def default_output_dir() -> Path:
    """Raporlar: exe'den calisirken her kullanicinin Belgeler klasoru, gelistirme kopyasinda uygulama klasoru."""
    if FROZEN:
        docs = Path(os.environ.get("USERPROFILE") or Path.home()) / "Documents"
        return docs / "TETS-Portal Raporlar"
    return ROOT / "Raporlar"

DEFAULTS: dict = {
    "fa": {
        "pencere_gun": 3,            # takilan/sokulen eslesmesi icin +/- gun
        "motor_pencere_gun": 10,     # motor degisimleri daha uzun surebilir
        "max_adim": 15,              # dongu derinlik limiti
        "motor_max_adim": 40,        # motorlarda uzun donguler (Senaryo 3)
        "min_skor": 45,              # bu skorun altindaki aday eslesme sayilmaz (0-100)
        "belirsizlik_farki": 6,      # ilk iki aday arasi fark bundan azsa uyar
        "aciklama_esik": 0.55,
        # Qlik'ten okunan tabloda bulunmasi gereken kolonlar. Biri eksikse (orn. ekranda gorunmeyen kolon)
        # o okuma kullanilmaz, Download as ile indirilir. Boylece eksik veriyle yanlis sonuc cikmaz.
        "zorunlu_kolonlar": ["date", "tx_type", "pn", "sn", "grb", "description", "pn_group", "aircraft",
                             "position", "nha_pn", "nha_sn", "wo"],
        "benzer_wo_pencere_gun": 30,  # benzer arama (ayni WO / task card) icin +/- gun
        "tekli_excel_rapor": False,  # tekli FA sorgusunda Excel rapor yazilsin mi (toplu sorguda hep yazilir)       # PN/grup tutmazsa aciklama benzerligi en az bu olmali
        "eo_kullan": True,   # EO Arama tablosu: task card = EO ise takilan PN'in karsisindaki sokulen PN aranir
        "motor_pn_onekleri": ["CFM", "LEAP", "V25", "PW", "GE90", "GENX", "TRENT", "CF6", "CF34", "PW1"],
        "motor_aciklama_regex": r"^(ENGINE|ENG|MOTOR|POWER ?PLANT)\b(?!.*\b(VALVE|SENSOR|PUMP|MOUNT|COWL|BRACKET|HOSE|DUCT|FILTER|SWITCH|HARNESS|SEAL|STARTER|GENERATOR|CONTROL|PROBE)\b)",
    },
    "kolonlar": {},  # ornek: {pn: "Part Number", grb: "GRB No"}
    "qlik": {
        "base_url": "https://sensedashboard.thy.com",
        "sanal_proxy": "",
        "giris": {
            "mod": "manuel",         # manuel: sifre tarayiciya girilir | form | windows
            "kullanici_selector": "input[name='username'], #username-input, input[type='email'], input[name='loginfmt']",
            "sifre_selector": "input[type='password']",
            "gonder_selector": "button[type='submit'], #loginbtn, input[type='submit']",
            "basarili_url_icerir": "/hub",
        },
        "tarayici": "msedge",        # msedge | chrome | chromium
        "tarayici_yolu": "",         # ozel tarayici exe yolu (opsiyonel)
        "gorunmez": False,
        "zaman_asimi_sn": 90,
        "bekleme_sn": 600,
        "export_yontemi": "otomatik",  # otomatik: sayfa baglantisi, olmazsa ekrandan kaydirarak oku (indirme yok)
        "ekran_max_satir": 5000,
        "ekran_genislik": 0,         # 0 = ekran oldugu gibi okunur; ornek 2560 verilirse sayfa alani genisletilir
        "ekran_yukseklik": 0,
        "ekran_bekleme_ms": 450,
        "ekran_yukleme_sn": 40,
        "ucak_secme_sn": 12,         # tablo bu kadar sn 'maksimum kayit' gosterirse once bir ucak secilir      # filtre sonrasi tablonun gelmesi icin en fazla bekleme     # her kaydirmadan sonra tablonun cizilmesi icin bekleme
        "motor_url": "",               # bos: wss://<base_url>/app/
        "max_satir": 200000,          # kullanicinin giris/sayfa secimi icin beklenen sure
        "export": {
            # Sahada calisan akis (degistirmeyin): sag tik > "Download as..." > (Excel/Data) > "Apply"
            "sag_tik_menu": ["Download as Excel", "Download as", "Download", "Excel olarak indir",
                             "Farklı indir", "İndir", "Indir", "Export", "Dışa aktar"],
            "veri_secenegi": ["Excel", "Data", "Veri", "Export data", "Verileri dışa aktar"],
            "onay_butonu": ["Apply", "Uygula", "Download", "İndir", "Export", "Dışa aktar", "OK", "Tamam"],
            "link_selector": "a.export-url, a[href*='TempContent'], a[download]",
        },
        "fa_hareket": {
            "ad": "ROT FA PN History",
            "app_id": "609d5232-db11-4195-90d1-483cffa420e1", "sheet_id": "", "object_id": "",
            "alanlar": {"pn": "PN", "sn": "SN", "grb": "GOODS_RCVD_BATCH", "aircraft": "AC",
                        "nha_pn": "NHA_PN", "nha_sn": "NHA_SN",
                        "pn_group": "PN_GROUP", "wo": "WO", "task_card": "TASK_CARD",
                        "description": "PN_DESCRIPTION"},
            # Benzer aramada uçak+WO seçiliyken PN / açıklama filtresi (liste kutusu) okunur, sadece
            # benzerleri seçilip tablo okunur. false: eskisi gibi seçimin tüm tablosu okunur.
            "filtreden_benzer": True,
        },
        "fa_listesi": {"ad": "FA listesi", "app_id": "", "sheet_id": "", "object_id": "", "alanlar": {"fa_no": "FA No"}},
        "envanter": {
            "ad": "Teknik Envanter Takip Portali - Null Veri Duzenleme",
            "app_id": "410f6aca-0d09-4832-9fda-af9287922832",
            "sheet_id": "a2c74119-654c-4fc2-b3ae-aba7766e5b8a", "object_id": "",
            # Qlik'te secilecek filtreler (alan: deger). NOTES icin "NULL" secilir; indirilen veride de
            # ayni filtreler ayrica uygulanir.
            "filtreler": {"FALSE_TRUE": "false", "NOTES": "NULL", "GL_COMPANY": "TKAO", "PID_CATEGORY": "ROT"},
            "notes_kolonu": "NOTES",
            # sag tik > Download as > Data > Export
            "export": {"sag_tik_menu": ["Download as", "Download", "İndir", "Indir"],
                       "veri_secenegi": ["Data", "Veri"],
                       "onay_butonu": ["Export", "Dışa aktar", "Disa aktar", "Apply", "Uygula"]},
        },
        # Envanter Arama sekmesi: Teknik Envanter Takip Portali > FIXED ASSET DETAIL tablosu
        "envanter_arama": {
            "ad": "Teknik Envanter Takip Portali - FIXED ASSET DETAIL",
            "app_id": "410f6aca-0d09-4832-9fda-af9287922832",
            "sheet_id": "", "object_id": "",   # ilk seferde sayfayi siz acarsiniz, sistem hatirlar
            # Ekrandaki kutu adi: Qlik'teki alan adi (bos kutular dikkate alinmaz)
            "alanlar": {"PN": "PID_PN", "Condition": "CONDITION", "PID Category": "PID_CATEGORY",
                        "FA No": "FA NO", "GL Company": "GL_COMPANY", "True / False": "FALSE_TRUE",
                        "PN Group": "PN_GROUP", "Location": "LOCATION", "Chapter": "CHAPTER"},
            "export": {"sag_tik_menu": ["Download as", "Download", "İndir", "Indir"],
                       "veri_secenegi": ["Data", "Veri"],
                       "onay_butonu": ["Export", "Dışa aktar", "Disa aktar", "Apply", "Uygula"]},
        },
    },
    "cikti_klasoru": "Raporlar",
    # Sozlesme Arama sekmesi (PDF anlasmalar tamamen yerelde indekslenir)
    "anlasma": {
        "klasor": "",        # anlasma PDF'lerinin klasoru (ekrandan secilir; ortak ag klasoru olabilir)
        "veritabani": "",    # bos: %LOCALAPPDATA%\\TETS-Portal\\anlasmalar.db (her kullanicida yerel)
        "es_anlamli": True,  # aramada es anlamlilari da kullan (anlasma_arama/es_anlamlilar.json)
        "ocr": "auto",       # taranmis PDF icin OCR: auto | never | always (Tesseract kuruluysa)
    },
    # PN Arama sekmesi: Excel'den yuklenen PN katalogu burada saklanir
    "eo_arama": {
        "veritabani": "",    # bos: %LOCALAPPDATA%\\TETS-Portal\\eo_arama.db; ortak klasor verilirse herkes ayni veriyi gorur
    },
    "pn_arama": {
        "veritabani": "",    # bos: %LOCALAPPDATA%\\TETS-Portal\\pn_arama.db; ortak klasor verilirse herkes ayni veriyi gorur
    },
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | Path | None = None) -> dict:
    _migrate_user_files()
    p = Path(path) if path else CONFIG_PATH
    if not p.exists() and not path:
        p = ROOT / "config.ornek.yaml"
    if not p.exists() and not path:
        p = BUNDLE / "config.ornek.yaml"
    user = {}
    if p.exists():
        with open(p, encoding="utf-8") as f:
            user = yaml.safe_load(f) or {}
    cfg = _merge(DEFAULTS, user)
    if LEARNED_PATH.exists():
        with open(LEARNED_PATH, encoding="utf-8") as f:
            _fill_empty(cfg, yaml.safe_load(f) or {})
    if PREF_PATH.exists():
        with open(PREF_PATH, encoding="utf-8") as f:
            pref = yaml.safe_load(f) or {}
        if pref.get("export_yontemi"):
            cfg["qlik"]["export_yontemi"] = pref["export_yontemi"]
        if pref.get("anlasma_klasor"):
            cfg.setdefault("anlasma", {})["klasor"] = pref["anlasma_klasor"]
        if pref.get("pmp_dosya"):
            cfg.setdefault("pmp", {})["dosya"] = pref["pmp_dosya"]
        if pref.get("pmp_kolonlar"):
            cfg.setdefault("pmp", {})["kolonlar"] = pref["pmp_kolonlar"]
    for sec in ("fa_hareket", "fa_listesi", "envanter", "envanter_arama"):
        cfg["qlik"][sec]["_bolum"] = sec
    out_dir = Path(cfg["cikti_klasoru"])
    if not out_dir.is_absolute():
        out_dir = default_output_dir() if str(out_dir) == "Raporlar" else ROOT / out_dir
    cfg["cikti_klasoru"] = str(out_dir)
    return cfg


def ensure_user_config() -> Path:
    """config.yaml yoksa ornekten olusturur ve yolunu dondurur."""
    if not CONFIG_PATH.exists():
        src = ROOT / "config.ornek.yaml"
        shutil.copy(src if src.exists() else BUNDLE / "config.ornek.yaml", CONFIG_PATH)
    return CONFIG_PATH


def _fill_empty(cfg: dict, learned: dict):
    for k, v in learned.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            _fill_empty(cfg[k], v)
        elif cfg.get(k) in ("", None):
            cfg[k] = v


def _write_yaml(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


def save_learned(section: str, values: dict):
    """Kullanicinin tarayicida actigi Qlik sayfasini bir sonraki sefer icin saklar."""
    data = {}
    if LEARNED_PATH.exists():
        with open(LEARNED_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    data.setdefault("qlik", {}).setdefault(section, {}).update(values)
    _write_yaml(LEARNED_PATH, data)


def forget_learned():
    for p in (LEARNED_PATH, ROOT / LEARNED_PATH.name):   # eski surumden kalan kopya da silinsin
        try:
            if p.exists():
                p.unlink()
        except OSError:
            pass


def save_preference(name: str, value):
    data = {}
    if PREF_PATH.exists():
        with open(PREF_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    data[name] = value
    _write_yaml(PREF_PATH, data)
