"""Komut satırı.

  python -m anlasma_arama --db anlasmalar.db indeksle "C:\\Anlasmalar"
  python -m anlasma_arama --db anlasmalar.db ara "fesih bildirimi"
  python -m anlasma_arama --db anlasmalar.db ara "\"cezai şart\"" --kategori Kira
  python -m anlasma_arama --db anlasmalar.db liste
  python -m anlasma_arama --db anlasmalar.db kategoriler
  python -m anlasma_arama --db anlasmalar.db yeniden-kategorile
  python -m anlasma_arama --db anlasmalar.db web --pdf-klasoru "C:\\Anlasmalar"
"""
from __future__ import annotations

import argparse
import logging
import re
import sys

from .engine import AnlasmaArama


def main(argv=None):
    ap = argparse.ArgumentParser(prog="anlasma_arama", description="Anlaşma arama motoru")
    ap.add_argument("--db", default="anlasmalar.db", help="SQLite veritabanı dosyası")
    ap.add_argument("--kategori-dosyasi", default=None, help="Özel kategoriler.json")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("indeksle", help="Klasördeki PDF'leri indeksle/güncelle")
    p.add_argument("klasor")
    p.add_argument("--ocr", choices=["auto", "never", "always"], default="auto")
    p.add_argument("--alt-klasorsuz", action="store_true", help="Alt klasörlere bakma")

    p = sub.add_parser("ara", help="Arama yap")
    p.add_argument("sorgu")
    p.add_argument("--kategori")
    p.add_argument("--limit", type=int, default=10)

    sub.add_parser("liste", help="İndekslenen anlaşmaları listele")
    sub.add_parser("kategoriler", help="Kategori dağılımı")
    sub.add_parser("yeniden-kategorile", help="kategoriler.json değişince çalıştırın")

    p = sub.add_parser("web", help="Arama sayfasını tek başına çalıştır (deneme için)")
    p.add_argument("--pdf-klasoru", default=None, help="Verilirse 'Yeniden tara' düğmesi bu klasörü tarar")
    p.add_argument("--port", type=int, default=5050)

    a = ap.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    motor = AnlasmaArama(a.db, a.kategori_dosyasi)

    if a.cmd == "indeksle":
        def prog(i, n, path):
            print(f"\r[{i}/{n}] {path[-70:]:<70}", end="", file=sys.stderr, flush=True)
        st = motor.index_folder(a.klasor, recursive=not a.alt_klasorsuz, ocr=a.ocr, progress=prog)
        print(file=sys.stderr)
        print(f"Eklenen: {st['eklenen']}  Güncellenen: {st['guncellenen']}  "
              f"Değişmeyen: {st['degismeyen']}  Silinen: {st['silinen']}  Hatalı: {len(st['hatali'])}")
        for h in st["hatali"]:
            print(f"  ! {h['dosya']}: {h['hata']}")

    elif a.cmd == "ara":
        res = motor.search(a.sorgu, category=a.kategori, limit=a.limit)
        if not res:
            print("Sonuç yok.")
        for d in res:
            print(f"\n■ {d['title']}  [{d['category']}]  — {d['file_name']}  ({d['match_count']} eşleşme)")
            for h in d["hits"]:
                pg = f"s.{h['page_start']}" + (f"-{h['page_end']}" if h["page_end"] != h["page_start"] else "")
                snip = re.sub(r"\s+", " ", h["snippet"])
                print(f"   • {h['heading'][:70]}  ({pg})")
                print(f"     {snip}")

    elif a.cmd == "liste":
        for d in motor.documents():
            print(f"{d['id']:>4}  {d['category']:<26} {d['n_pages']:>3} s.  {d['title']}  — {d['file_name']}")

    elif a.cmd == "kategoriler":
        for cat, n in motor.category_counts():
            print(f"{n:>5}  {cat}")

    elif a.cmd == "yeniden-kategorile":
        print(f"{motor.recategorize()} anlaşma yeniden kategorilendi.")

    elif a.cmd == "web":
        from flask import Flask

        from .web import create_blueprint

        app = Flask(__name__)
        app.register_blueprint(create_blueprint(motor, pdf_folder=a.pdf_klasoru), url_prefix="/anlasmalar")
        print(f"Açın: http://127.0.0.1:{a.port}/anlasmalar/")
        app.run(host="127.0.0.1", port=a.port, debug=False)


if __name__ == "__main__":
    main()
