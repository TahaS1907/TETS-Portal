"""Test için SAHTE anlaşma PDF'leri üretir (gerçek veri içermez).

  python tests/ornek_pdf_olustur.py ornek_pdfler
"""
import sys
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "/Library/Fonts/Arial.ttf",
]
for f in FONT_CANDIDATES:
    if Path(f).exists():
        pdfmetrics.registerFont(TTFont("TR", f))
        break

ANLASMALAR = {
    "Kira_Sozlesmesi_Kadikoy_Ofis.pdf": ("KİRA SÖZLEŞMESİ", [
        "MADDE 1 - TARAFLAR",
        "İşbu kira sözleşmesi bir tarafta Moda Gayrimenkul Yatırım A.Ş. (Kiraya Veren) ile diğer tarafta",
        "Deniz Lojistik Ltd. Şti. (Kiracı) arasında 01.03.2025 tarihinde imzalanmıştır.",
        "MADDE 2 - KİRALANAN",
        "Kiralanan, Kadıköy ilçesi Caferağa Mahallesinde bulunan 3. kattaki ofis bölümüdür.",
        "MADDE 3 - KİRA BEDELİ",
        "Aylık kira bedeli 85.000 TL olup her ayın 5. gününe kadar Kiraya Verenin banka hesabına ödenir.",
        "Kira bedeli her yıl TÜFE oranında artırılır.",
        "MADDE 4 - DEPOZİTO",
        "Kiracı, sözleşme imzasında 170.000 TL depozito öder. Depozito tahliyede iade edilir.",
        "MADDE 5 - SÜRE VE FESİH",
        "Sözleşmenin süresi 3 (üç) yıldır. Taraflardan her biri 90 gün önceden yazılı bildirimde",
        "bulunmak kaydıyla sözleşmeyi feshedebilir. Kiracının iki ay üst üste kira bedelini ödememesi",
        "halinde Kiraya Veren sözleşmeyi haklı nedenle derhal feshetme hakkına sahiptir.",
        "MADDE 6 - UYUŞMAZLIKLARIN ÇÖZÜMÜ",
        "İşbu sözleşmeden doğacak uyuşmazlıklarda İstanbul Anadolu Mahkemeleri ve İcra Daireleri yetkilidir.",
    ]),
    "NDA_ABC_Teknoloji.pdf": ("GİZLİLİK SÖZLEŞMESİ", [
        "MADDE 1 - TARAFLAR",
        "ABC Teknoloji Anonim Şirketi ile Yıldız Danışmanlık Ltd. Şti. arasında 15.06.2024 tarihinde",
        "aşağıdaki şartlarla akdedilmiştir.",
        "MADDE 2 - GİZLİ BİLGİ TANIMI",
        "Gizli bilgi; ticari sırlar, müşteri listeleri, fiyatlandırma, yazılım kaynak kodları ve",
        "taraflarca gizli olarak işaretlenen her türlü bilgidir.",
        "MADDE 3 - YÜKÜMLÜLÜKLER",
        "Taraflar gizli bilgileri üçüncü kişilere ifşa etmeyeceklerini kabul eder.",
        "MADDE 4 - CEZAİ ŞART",
        "Gizlilik yükümlülüğünün ihlali halinde ihlal eden taraf 50.000 USD cezai şart öder.",
        "Cezai şartın ödenmesi, aşan zararın talep edilmesine engel değildir.",
        "MADDE 5 - SÜRE VE FESİH",
        "Bu sözleşme 5 yıl süreyle geçerlidir; fesih halinde dahi gizlilik yükümlülüğü 3 yıl devam eder.",
    ]),
    "Hizmet_Sozlesmesi_Temizlik.pdf": ("HİZMET SÖZLEŞMESİ", [
        "1. TARAFLAR",
        "Bu hizmet sözleşmesi Atlas Holding A.Ş. (Hizmet Alan) ile Parlak Tesis Hizmetleri Ltd. Şti.",
        "(Hizmet Veren) arasında 10 Ocak 2025 tarihinde düzenlenmiştir.",
        "2. KONU",
        "Hizmet Veren, Hizmet Alanın genel müdürlük binasında günlük temizlik hizmeti verecektir.",
        "3. HİZMET BEDELİ VE ÖDEME",
        "Aylık hizmet bedeli 240.000 TL + KDV olup fatura tarihinden itibaren 30 gün içinde ödenir.",
        "Geç ödemelerde aylık %3 gecikme faizi uygulanır.",
        "4. PERSONEL",
        "Hizmet Veren tarafından çalıştırılan personelin işvereni Hizmet Verendir.",
        "5. CEZAİ ŞART",
        "Hizmetin üç gün üst üste aksatılması halinde aylık bedelin %10'u oranında cezai şart uygulanır.",
        "6. FESİH",
        "Hizmet Alan, hizmetin ayıplı ifası halinde yazılı ihtarı takiben 15 gün içinde düzeltilmeyen",
        "aykırılık nedeniyle sözleşmeyi tek taraflı feshedebilir.",
        "7. YÜRÜRLÜK",
        "Sözleşme 01.02.2025 tarihinde yürürlüğe girer ve 1 yıl süreyle geçerlidir.",
    ] * 1),
    "Yazilim_Lisans_Anlasmasi.pdf": ("YAZILIM LİSANS ANLAŞMASI", [
        "MADDE 1 - KONU",
        "İşbu anlaşma ile Bulut Yazılım A.Ş., Ege Gıda Sanayi A.Ş.'ye ERP yazılımı için münhasır olmayan,",
        "devredilemez bir kullanım lisansı verir.",
        "MADDE 2 - LİSANS BEDELİ",
        "Yıllık lisans bedeli 120.000 EUR'dur. Bakım ve teknik destek ücreti lisans bedeline dahildir.",
        "MADDE 3 - FİKRİ MÜLKİYET",
        "Yazılımın tüm fikri mülkiyet hakları Lisans Verene aittir. Kaynak kod teslim edilmez.",
        "MADDE 4 - SORUMLULUĞUN SINIRLANDIRILMASI",
        "Lisans Verenin toplam sorumluluğu son 12 ayda ödenen lisans bedeli ile sınırlıdır.",
        "MADDE 5 - FESİH",
        "Lisans Alanın lisans bedelini ödememesi halinde Lisans Veren 30 gün süre vererek feshedebilir.",
    ]),
}


def write_pdf(path: Path, title: str, lines: list[str], header: str | None = None, per_page: int = 9):
    c = canvas.Canvas(str(path), pagesize=A4)
    w, h = A4
    pages = [lines[i:i + per_page] for i in range(0, len(lines), per_page)]
    for pno, chunk in enumerate(pages, 1):
        if header:
            c.setFont("TR", 8)
            c.drawString(40, h - 30, header)
        y = h - 70
        if pno == 1:
            c.setFont("TR", 15)
            c.drawCentredString(w / 2, y, title)
            y -= 40
        for ln in chunk:
            c.setFont("TR", 12 if (ln.startswith("MADDE") or ln[:2].rstrip(".").isdigit()) else 10)
            c.drawString(50, y, ln)
            y -= 22 if ln.isupper() else 18
        c.setFont("TR", 8)
        c.drawCentredString(w / 2, 30, f"Sayfa {pno} / {len(pages)}")
        c.showPage()
    c.save()


def write_scanned_pdf(path: Path):
    """Taranmış belgeyi taklit eder: metin görüntü olarak gömülür (seçilemez)."""
    from PIL import Image, ImageDraw, ImageFont

    lines = [
        "BAKIM VE ONARIM SÖZLEŞMESİ",
        "",
        "MADDE 1 - TARAFLAR",
        "Kuzey Enerji A.Ş. ile Teknik Servis Ltd. Şti. arasında",
        "20.09.2023 tarihinde imzalanmıştır.",
        "MADDE 2 - KONU",
        "Jeneratörlerin periyodik bakım ve onarım hizmetleri.",
        "MADDE 3 - ARIZA MÜDAHALE SÜRESİ",
        "Arıza bildiriminden itibaren 4 saat içinde müdahale edilir.",
        "MADDE 4 - FESİH",
        "Müdahale süresine üç kez uyulmaması fesih sebebidir.",
    ]
    font_path = next((f for f in FONT_CANDIDATES if Path(f).exists()), None)
    font = ImageFont.truetype(font_path, 34)
    img = Image.new("L", (2480, 3508), 255)
    d = ImageDraw.Draw(img)
    y = 250
    for ln in lines:
        d.text((200, y), ln, fill=0, font=font)
        y += 70
    img.save(path, "PDF", resolution=300)


if __name__ == "__main__":
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "ornek_pdfler")
    out.mkdir(parents=True, exist_ok=True)
    for name, (title, lines) in ANLASMALAR.items():
        header = "GİZLİDİR - Atlas Holding İç Kullanım" if "Hizmet" in name else None
        write_pdf(out / name, title, lines, header=header)
    (out / "taranmis").mkdir(exist_ok=True)
    write_scanned_pdf(out / "taranmis" / "Bakim_Sozlesmesi_Taranmis.pdf")
    print(f"{len(ANLASMALAR) + 1} örnek PDF -> {out}")
