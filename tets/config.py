"""config.yaml okuma. Dosyada olmayan her ayar icin buradaki varsayilan kullanilir."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"
LEARNED_PATH = ROOT / "ogrenilen_ayarlar.yaml"
PREF_PATH = ROOT / "kullanici_tercihleri.yaml"   # arayuzden secilen tercihler (orn. okuma yontemi)  # uygulamanin kendi buldugu Qlik sayfa kimlikleri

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
        "tekli_excel_rapor": False,  # tekli FA sorgusunda Excel rapor yazilsin mi (toplu sorguda hep yazilir)       # PN/grup tutmazsa aciklama benzerligi en az bu olmali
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
                        "pn_group": "PN_GROUP"},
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
    p = Path(path) if path else CONFIG_PATH
    if not p.exists() and not path:
        p = ROOT / "config.ornek.yaml"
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
    cfg["cikti_klasoru"] = str(out_dir if out_dir.is_absolute() else ROOT / out_dir)
    return cfg


def ensure_user_config() -> Path:
    """config.yaml yoksa ornekten olusturur ve yolunu dondurur."""
    if not CONFIG_PATH.exists():
        import shutil
        shutil.copy(ROOT / "config.ornek.yaml", CONFIG_PATH)
    return CONFIG_PATH


def _fill_empty(cfg: dict, learned: dict):
    for k, v in learned.items():
        if isinstance(v, dict) and isinstance(cfg.get(k), dict):
            _fill_empty(cfg[k], v)
        elif cfg.get(k) in ("", None):
            cfg[k] = v


def save_learned(section: str, values: dict):
    """Kullanicinin tarayicida actigi Qlik sayfasini bir sonraki sefer icin saklar."""
    data = {}
    if LEARNED_PATH.exists():
        with open(LEARNED_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    data.setdefault("qlik", {}).setdefault(section, {}).update(values)
    with open(LEARNED_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False)


def forget_learned():
    if LEARNED_PATH.exists():
        LEARNED_PATH.unlink()


def save_preference(name: str, value):
    data = {}
    if PREF_PATH.exists():
        with open(PREF_PATH, encoding="utf-8") as f:
            data = yaml.safe_load(f) or {}
    data[name] = value
    with open(PREF_PATH, "w", encoding="utf-8") as f:
        yaml.safe_dump(data, f, allow_unicode=True)
