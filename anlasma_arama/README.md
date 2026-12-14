# Anlaşma Arama

PDF anlaşmaları **tamamen yerelde** okuyan, maddelere bölen, otomatik kategorileyen
ve Türkçe uyumlu arama yapan modül. Hiçbir dosya ya da metin dışarı gönderilmez,
internet bağlantısı gerekmez.

## Ne yapar

- **Okuma:** Metni seçilebilen PDF'ler ve Word (.docx) dosyaları doğrudan okunur (eski .doc için bilgisayarda Word gerekir). Taranmış PDF'ler (OCR kuruluysa) Tesseract ile okunur.
- **Temizlik:** Her sayfada tekrar eden antet/altbilgiler ve sayfa numaraları atılır.
- **Maddelere bölme:** `MADDE 5 - FESİH`, `5. FESİH`, `Article 5` ve büyük harfli başlıklar tanınır. Her maddenin sayfa numarası tutulur.
- **Kategori:** `kategoriler.json` içindeki anahtar kelimelerle puanlanır. Ekrandan elle değiştirilebilir, elle verilen kategori korunur.
- **Bilgi çıkarma:** Taraflar (A.Ş., Ltd. Şti. …), tarihler ve tutarlar bulunur.
- **Arama:**
  - Büyük/küçük harf ve Türkçe karakter farkı önemsenmez (`kadikoy` = `KADIKÖY`).
  - Kelimenin çekimli halleri de bulunur (`fesih` → feshedebilir, feshi, fesihten).
  - `"cezai şart"` birebir ifade arar, `-kira` hariç tutar.
  - Sonuçlar anlaşma bazında gruplanır. İlgili maddeler vurgulu gösterilir ve PDF ilgili sayfadan açılır.
- **Güncelleme:** Yeniden taramada sadece yeni ya da değişen PDF'ler okunur, silinenler indeksten çıkar.

## Kurulum

```bash
pip install -r requirements.txt
```

Taranmış PDF'ler için ayrıca şunlar gerekir (isteğe bağlı):

- `pip install pytesseract pypdfium2`
- Tesseract programı ve **Türkçe dil paketi** (`tur`). Windows'ta şirket bilgisayarına program kurmak için BT onayı gerekebilir.

OCR yoksa sistem yine çalışır, yalnızca taranmış sayfalar boş kalır.

## Komut satırı

```bash
python -m anlasma_arama --db anlasmalar.db indeksle "C:\Anlasmalar"
python -m anlasma_arama --db anlasmalar.db ara "fesih bildirimi"
python -m anlasma_arama --db anlasmalar.db ara "\"cezai şart\"" --kategori Kira
python -m anlasma_arama --db anlasmalar.db liste
python -m anlasma_arama --db anlasmalar.db kategoriler
python -m anlasma_arama --db anlasmalar.db yeniden-kategorile   # kategoriler.json değişince
python -m anlasma_arama --db anlasmalar.db web --pdf-klasoru "C:\Anlasmalar"   # deneme sayfası
```

`web` komutundan sonra tarayıcıda `http://127.0.0.1:5050/anlasmalar/` adresini açın.

## Projeye sekme olarak ekleme

**Flask kullanıyorsanız:**

```python
from anlasma_arama import AnlasmaArama
from anlasma_arama.web import create_blueprint

motor = AnlasmaArama("anlasmalar.db")
app.register_blueprint(create_blueprint(motor, pdf_folder=r"C:\Anlasmalar"),
                       url_prefix="/anlasmalar")
```

**Başka bir yapı kullanıyorsanız** (Streamlit, Django, FastAPI, masaüstü arayüz vb.) motoru doğrudan çağırın:

```python
motor.search("fesih", category=None)   # anlaşma bazında sonuç listesi
motor.documents()                       # tüm anlaşmalar
motor.category_counts()                 # kategori sayıları
motor.section(section_id, "fesih")      # maddenin vurgulu tam metni
motor.set_category(doc_id, "Kira")      # elle kategori
motor.index_folder(r"C:\Anlasmalar")    # tarama
```

## Gizlilik

- `anlasmalar.db` anlaşmaların **metnini** içerir. PDF'ler kadar gizli tutun ve aynı korumalı klasörde saklayın.
- Veritabanını ve PDF'leri git'e eklemeyin (`.gitignore` hazır).
- Web sayfası varsayılan olarak yalnızca bu bilgisayardan (`127.0.0.1`) açılır. Ağa açılacaksa önce bir giriş/yetki kontrolü eklenmeli.

## Kategorileri düzenleme

`anlasma_arama/kategoriler.json` dosyasına `"Kategori adı": ["anahtar", "kelimeler"]` biçiminde ekleme yapın.
Ardından `yeniden-kategorile` komutunu çalıştırın; PDF'ler tekrar okunmaz.

## Test

```bash
pytest tests/          # sahte PDF'ler üretip uçtan uca test eder
```

## Bilinen sınırlar

- Kategorileme kural tabanlıdır. Kendi anlaşma türlerinize göre kelime listesini ayarlamak sonucu çok iyileştirir.
- OCR kalitesi tarama kalitesine bağlıdır. Kötü taramalarda bazı kelimeler yanlış okunabilir.
- Madde bölme başlık kalıplarına dayanır. Hiç başlığı olmayan belgeler sayfa sayfa bölünür.
- Arama kelime/ifade eşleşmesidir. Anlamca yakın sonuç bulma ("anlaşmayı bitirme" → fesih) sonraki adım olarak eklenebilir.
