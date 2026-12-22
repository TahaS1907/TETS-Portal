"""Sozlesme Arama sekmesi (portalin 3. sekmesi).

PDF anlasmalari tamamen yerelde indeksleyen anlasma_arama motorunu kullanir:
- Anlasma klasoru secilir ve taranir (sadece yeni/degisen PDF'ler okunur).
- Yazdikca arama: Turkce karakter/buyuk-kucuk harf farki yok, ekli haller, "birebir ifade", -haric,
  parca no (325-035-002-0) bitisik aranir, istege bagli es anlamlilar (fesih ~ termination).
- Sonuclar anlasma > madde (sayfa) olarak listelenir; secilen madde vurgulu gosterilir, PDF ilgili
  sayfadan acilir. Anlasmalari bu bilgisayardan disari gondermez.
"""
from __future__ import annotations

import os
import queue
import threading
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk
from tkinter.scrolledtext import ScrolledText

from anlasma_arama.engine import TUR_TARANMIS_YOK, TURLER

from .config import save_preference

ALL = "Tümü"


def _has_module(name: str) -> bool:
    import importlib.util
    return importlib.util.find_spec(name) is not None


def default_db_path() -> str:
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "TETS-Portal"
    return str(base / "anlasmalar.db")


class AnlasmaTab(ttk.Frame):
    def __init__(self, master, cfg: dict, status_var: tk.StringVar):
        super().__init__(master, padding=8)
        self.cfg = cfg.setdefault("anlasma", {})
        self.status = status_var
        self.motor = None
        self.q: queue.Queue = queue.Queue()
        self.items: dict[str, dict] = {}      # treeview satiri -> {doc_id, section_id, page}
        self._timer = None
        self._scanning = False
        self._build()
        self.after(150, self._poll)
        self.after(50, self._open_engine)

    # ------------------------------------------------------------------ arayuz
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Anlaşma klasörü:").pack(side="left")
        self.folder = tk.StringVar(value=self.cfg.get("klasor", "") or "(seçilmedi)")
        ttk.Label(top, textvariable=self.folder, foreground="#555").pack(side="left", padx=6)
        ttk.Button(top, text="Klasör seç...", command=self._pick_folder).pack(side="left", padx=2)
        self.btn_scan = ttk.Button(top, text="Klasörü tara", command=self._scan)
        self.btn_scan.pack(side="left", padx=2)
        ttk.Button(top, text="Dizini sıfırla", command=self._reset).pack(side="left", padx=2)
        self.info = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.info, foreground="#555").pack(side="right")
        self.ocr_info = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.ocr_info, foreground="#555").pack(anchor="w", pady=(4, 0))

        srch = ttk.Frame(self)
        srch.pack(fill="x", pady=(8, 2))
        self.qvar = tk.StringVar()
        e = ttk.Entry(srch, textvariable=self.qvar, font=("Segoe UI", 12))
        e.pack(side="left", fill="x", expand=True)
        e.bind("<KeyRelease>", lambda _e: self._debounce())
        e.bind("<Return>", lambda _e: self.search())
        ttk.Label(srch, text="Kategori").pack(side="left", padx=(10, 4))
        self.cat = ttk.Combobox(srch, state="readonly", width=24, values=[ALL])
        self.cat.set(ALL)
        self.cat.pack(side="left")
        self.cat.bind("<<ComboboxSelected>>", lambda _e: self.search())
        ttk.Label(srch, text="Tür").pack(side="left", padx=(10, 4))
        self.typ = ttk.Combobox(srch, state="readonly", width=22, values=[ALL] + TURLER)
        self.typ.set(ALL)
        self.typ.pack(side="left")
        self.typ.bind("<<ComboboxSelected>>", lambda _e: self.search())
        self.syn = tk.BooleanVar(value=bool(self.cfg.get("es_anlamli", True)))
        ttk.Checkbutton(srch, text="Eş anlamlıları da ara", variable=self.syn,
                        command=self.search).pack(side="left", padx=8)
        ttk.Label(self, foreground="#555", text=(
            'İpucu: birebir ifade için "cezai şart", hariç tutmak için -kira. Parça numarası (325-035-002-0) '
            "olduğu gibi aranır. Büyük/küçük harf ve Türkçe karakter fark etmez.")).pack(anchor="w")

        pan = ttk.PanedWindow(self, orient="horizontal")
        pan.pack(fill="both", expand=True, pady=(6, 0))
        left = ttk.Frame(pan)
        self.tree = ttk.Treeview(left, columns=("tur", "sayfa", "kategori"), show="tree headings",
                                 selectmode="browse")
        self.tree.heading("#0", text="Anlaşma / madde")
        self.tree.heading("tur", text="Dosya türü")
        self.tree.heading("sayfa", text="Sayfa")
        self.tree.heading("kategori", text="Kategori")
        self.tree.column("#0", width=380)
        self.tree.column("tur", width=160)
        self.tree.column("sayfa", width=55, anchor="center")
        self.tree.column("kategori", width=140)
        self.tree.tag_configure("okunamadi", foreground="#C8102E")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_selected())
        self.tree.bind("<Double-1>", lambda _e: self._open_pdf())
        pan.add(left, weight=3)

        right = ttk.Frame(pan)
        self.text = ScrolledText(right, wrap="word", font=("Segoe UI", 10), height=20)
        self.text.tag_config("h", font=("Segoe UI", 11, "bold"))
        self.text.tag_config("meta", foreground="#555")
        self.text.tag_config("mark", background="#ffe58a")
        self.text.tag_config("warn", foreground="#C8102E", font=("Segoe UI", 10, "bold"))
        self.text.configure(state="disabled")
        self.text.pack(fill="both", expand=True)
        btns = ttk.Frame(right)
        btns.pack(fill="x", pady=4)
        ttk.Button(btns, text="Dosyayı aç (PDF: ilgili sayfa)", command=self._open_pdf).pack(side="left")
        ttk.Label(btns, text="  Kategori:").pack(side="left")
        self.doc_cat = ttk.Combobox(btns, state="readonly", width=24)
        self.doc_cat.pack(side="left")
        ttk.Button(btns, text="Kaydet", command=self._save_category).pack(side="left", padx=4)
        pan.add(right, weight=4)

    # ------------------------------------------------------------------ motor
    def _open_engine(self):
        try:
            from anlasma_arama import AnlasmaArama
            db = self.cfg.get("veritabani") or default_db_path()
            self.motor = AnlasmaArama(db, synonyms=self.syn.get())
        except Exception as e:  # noqa: BLE001
            self.info.set(f"Arama motoru açılamadı: {e}")
            return
        self._refresh_categories()
        self.search()

    def _refresh_categories(self):
        if not self.motor:
            return
        from anlasma_arama.extract import ocr_status
        self.ocr_info.set(ocr_status())
        counts = self.motor.category_counts()
        total = sum(n for _, n in counts)
        self.info.set(f"{total} anlaşma indekslendi")
        self.cat.configure(values=[ALL] + [c for c, _ in counts])
        self.doc_cat.configure(values=self.motor.all_categories())

    def _pick_folder(self):
        d = filedialog.askdirectory(title="Anlaşmaların (PDF / Word) bulunduğu klasör")
        if d:
            self.cfg["klasor"] = d
            self.folder.set(d)
            save_preference("anlasma_klasor", d)
            eski = self.motor.outside(d) if self.motor and not self._scanning else []
            if eski and messagebox.askyesno(
                    "Eski anlaşmalar",
                    f"Dizinde bu klasörün dışından eklenmiş {len(eski)} anlaşma var "
                    f"(örn. {eski[0]['file_name']}).\n\nBunlar dizinden çıkarılsın mı? "
                    "(Dosyalarınız silinmez, sadece aramadan kalkar.)"):
                self.motor.remove_outside(d)
                self._refresh_categories()
                self.search()
            if messagebox.askyesno("Klasör", "Klasör şimdi taransın mı?"):
                self._scan()

    def _reset(self):
        """Arama dizinini tamamen bosaltir; PDF/Word dosyalarina dokunulmaz."""
        if not self.motor or self._scanning:
            return
        n = len(self.motor.documents())
        if not n:
            messagebox.showinfo("Dizini sıfırla", "Dizin zaten boş.")
            return
        ortak = "\n\nDİKKAT: Dizin ortak klasörde, herkes için sıfırlanır." if self.cfg.get("veritabani") else ""
        if not messagebox.askyesno(
                "Dizini sıfırla",
                f"Aramadaki {n} anlaşmanın tamamı dizinden silinecek (elle verilen kategoriler dahil).\n"
                f"Klasördeki PDF/Word dosyalarınız SİLİNMEZ, sadece aramadan kalkar.{ortak}\n\nDevam edilsin mi?"):
            return
        silinen = self.motor.clear()
        self._refresh_categories()
        self.search()
        self.status.set(f"Dizin sıfırlandı: {silinen} anlaşma aramadan kaldırıldı")
        if messagebox.askyesno("Dizini sıfırla", "Dizin boşaltıldı.\n\nYeni klasörü seçmek ister misiniz? "
                                                 "(Hayır: mevcut klasör şimdi taranır)"):
            self._pick_folder()
        elif self.cfg.get("klasor") and Path(self.cfg["klasor"]).exists():
            self._scan()

    def _scan(self):
        folder = self.cfg.get("klasor")
        if not folder or not Path(folder).exists():
            messagebox.showwarning("Klasör", "Önce anlaşma klasörünü seçin.")
            return
        if self._scanning or not self.motor:
            return
        missing = [m for m in ("pypdf", "pdfplumber") if not _has_module(m)]
        if len(missing) == 2:
            messagebox.showwarning("Eksik paket", "PDF okuma paketleri (pypdf, pdfplumber) kurulu degil.\n\n"
                                   "Uygulamayi kapatip KURULUM.bat'i calistirin.")
            return
        self._scanning = True
        self.btn_scan.state(["disabled"])
        ocr = self.cfg.get("ocr", "auto")

        def work():
            try:
                res = self.motor.index_folder(folder, ocr=ocr,
                                              progress=lambda i, n, p: self.q.put(("prog", (i, n, Path(p).name))))
                self.q.put(("done", res))
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "prog":
                    i, n, name = data
                    self.info.set(f"Taranıyor {i}/{n}: {name}")
                elif kind == "done":
                    self._scanning = False
                    self.btn_scan.state(["!disabled"])
                    r = data
                    msg = (f"Tarama bitti: {r['eklenen']} yeni, {r['guncellenen']} güncellenen, "
                           f"{r['degismeyen']} değişmeyen, {r['silinen']} silinen")
                    if r["hatali"]:
                        msg += f", {len(r['hatali'])} okunamayan"
                    self.status.set(msg)
                    bos = self.motor.textless_documents()
                    if bos:
                        messagebox.showwarning(
                            "Metin okunamayan PDF'ler",
                            f"{len(bos)} anlasmadan metin okunamadi (buyuk ihtimalle taranmis PDF):\n\n"
                            + "\n".join(f"• {d['file_name']}" for d in bos[:15])
                            + "\n\nBunlarin icinde arama yapmak icin OCR gerekir.")
                    self._refresh_categories()
                    self.search()
                elif kind == "err":
                    self._scanning = False
                    self.btn_scan.state(["!disabled"])
                    messagebox.showerror("Tarama hatası", data)
        except queue.Empty:
            pass
        self.after(150, self._poll)

    # ------------------------------------------------------------------ arama
    def _debounce(self):
        if self._timer:
            self.after_cancel(self._timer)
        self._timer = self.after(250, self.search)

    def search(self):
        if not self.motor:
            return
        q = self.qvar.get().strip()
        cat = None if self.cat.get() in ("", ALL) else self.cat.get()
        self.tree.delete(*self.tree.get_children())
        self.items.clear()
        typ = None if self.typ.get() in ("", ALL) else self.typ.get()
        if not q:
            docs = [d for d in self.motor.documents(cat) if not typ or d["tur"] == typ]
            for d in docs:
                iid = self.tree.insert("", "end", text=d["title"], values=(d["tur"], d.get("n_pages") or "", d["category"]),
                                       tags=("okunamadi",) if d["tur"] == TUR_TARANMIS_YOK else ())
                self.items[iid] = {"doc_id": d["id"], "section_id": None, "page": 1}
            sayim = {}
            for d in docs:
                sayim[d["tur"]] = sayim.get(d["tur"], 0) + 1
            self.status.set(f"{len(docs)} anlaşma: " + ", ".join(f"{n} {t}" for t, n in sayim.items()))
            return
        res = self.motor.search(q, category=cat, limit=100, hits_per_doc=20, synonyms=self.syn.get())
        types = {d["doc_id"]: self.motor.doc_type(d["doc_id"]) for d in res}
        res = [d for d in res if not typ or types[d["doc_id"]] == typ]
        n_sec = 0
        for d in res:
            iid = self.tree.insert("", "end", text=f"{d['title']}  ({d['match_count']} eşleşme)",
                                   values=(types[d["doc_id"]], "", d["category"]), open=len(res) <= 5)
            first = d["hits"][0] if d["hits"] else None
            self.items[iid] = {"doc_id": d["doc_id"], "section_id": first and first["section_id"],
                               "page": first["page_start"] if first else 1}
            for h in d["hits"]:
                pg = h["page_start"] if h["page_start"] == h["page_end"] else f"{h['page_start']}-{h['page_end']}"
                cid = self.tree.insert(iid, "end", text=h["heading"], values=("", pg, ""))
                self.items[cid] = {"doc_id": d["doc_id"], "section_id": h["section_id"], "page": h["page_start"]}
                n_sec += 1
        self.status.set(f'"{q}": {len(res)} anlaşmada {n_sec} ilgili madde' if res else f'"{q}" için sonuç yok')

    # ------------------------------------------------------------------ ayrinti
    def _selected(self) -> dict | None:
        sel = self.tree.selection()
        return self.items.get(sel[0]) if sel else None

    def _write(self, parts: list[tuple[str, tuple]]):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        for s, tags in parts:
            self.text.insert("end", s, tags)
        self.text.configure(state="disabled")

    def _show_selected(self):
        it = self._selected()
        if not it or not self.motor:
            return
        doc = self.motor.document(it["doc_id"])
        if not doc:
            return
        self.doc_cat.set(doc["category"])
        m = doc.get("meta") or {}
        meta = [f"Dosya: {doc['file_name']} ({doc.get('n_pages') or '?'} sayfa)   Tür: {self.motor.doc_type(it['doc_id'])}"
                f"   Kategori: {doc['category']}"]
        if m.get("taraflar"):
            meta.append("Taraflar: " + " · ".join(m["taraflar"]))
        if m.get("tarihler"):
            meta.append("Tarihler: " + ", ".join(m["tarihler"]))
        if m.get("tutarlar"):
            meta.append("Tutarlar: " + ", ".join(m["tutarlar"]))
        st = self.motor.text_stats(it["doc_id"])
        meta.append(f"Okunan metin: {st['karakter']:,} karakter, {st['madde']} madde, {st['sayfa']} sayfa"
                    + (f" ({st['ocr_sayfa']} sayfa OCR ile)" if st["ocr_sayfa"] else ""))
        parts = [(doc["title"] + "\n", ("h",)), ("\n".join(meta) + "\n\n", ("meta",))]
        if st["metinsiz"]:
            parts.append(("UYARI: Bu PDF'ten metin okunamadi. Buyuk ihtimalle taranmis (resim) PDF; icinde arama "
                          "yapabilmek icin OCR (resimden yazi tanima) gerekir.\n\n", ("warn",)))
        q = self.qvar.get().strip()
        if it["section_id"]:
            s = self.motor.section(it["section_id"], q or None, synonyms=self.syn.get())
            pg = s["page_start"] if s["page_start"] == s["page_end"] else f"{s['page_start']}-{s['page_end']}"
            parts.append((f"{s['heading']}   (sayfa {pg})\n", ("h",)))
            text, pos = s["text"], 0
            for a, b in sorted(s.get("spans") or []):
                if a < pos:
                    continue
                parts += [(text[pos:a], ()), (text[a:b], ("mark",))]
                pos = b
            parts.append((text[pos:], ()))
        else:
            parts.append(("Maddeler:\n", ("h",)))
            parts += [(f"  • {x['heading']}  (s. {x['page_start']})\n", ()) for x in doc.get("sections", [])]
            if st["ornek"]:
                parts.append(("\nOkunan metinden ornek (bozuk karakter varsa PDF metni duzgun okunamiyor):\n", ("h",)))
                parts.append((st["ornek"] + " ...\n", ("meta",)))
        self._write(parts)

    def _open_pdf(self):
        it = self._selected()
        if not it or not self.motor:
            return
        doc = self.motor.document(it["doc_id"])
        if not doc or not Path(doc["path"]).exists():
            messagebox.showwarning("Dosya", "Dosya bulunamadı (taşınmış ya da silinmiş olabilir). Klasörü yeniden tarayın.")
            return
        p = Path(doc["path"])
        if p.suffix.lower() == ".pdf":
            # Tarayici PDF goruntuleyicisi #page ile ilgili sayfadan acar
            webbrowser.open(p.as_uri() + f"#page={it['page'] or 1}")
        elif hasattr(os, "startfile"):
            os.startfile(str(p))  # Word dosyasi Word ile acilir (sayfaya atlanamaz)
        else:
            webbrowser.open(p.as_uri())

    def _save_category(self):
        it = self._selected()
        if not it or not self.motor or not self.doc_cat.get():
            return
        self.motor.set_category(it["doc_id"], self.doc_cat.get())
        self._refresh_categories()
        self.search()
