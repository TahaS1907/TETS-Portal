"""PMP PROD sekmesi: fiyat listesinde arama ve PN listesine fiyat yazma."""
from __future__ import annotations

import queue
import threading
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from .config import save_preference

NONE = "(yok)"


class PmpTab(ttk.Frame):
    def __init__(self, master, cfg: dict, status_var: tk.StringVar, open_path):
        super().__init__(master, padding=8)
        self.cfg = cfg.setdefault("pmp", {})
        self.out_dir = cfg["cikti_klasoru"]
        self.status = status_var
        self.open_path = open_path
        self.cat = None
        self.q: queue.Queue = queue.Queue()
        self.last_out = None
        self._build()
        self.after(150, self._poll)
        if self.cfg.get("dosya") and Path(self.cfg["dosya"]).exists():
            self.after(300, lambda: self._load(self.cfg["dosya"]))

    # ------------------------------------------------------------------ arayuz
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="PMP PROD dosyası:").pack(side="left")
        self.file_var = tk.StringVar(value=self.cfg.get("dosya") or "(seçilmedi)")
        ttk.Label(top, textvariable=self.file_var, foreground="#555").pack(side="left", padx=6)
        ttk.Button(top, text="Dosya seç...", command=self._pick).pack(side="left", padx=2)
        ttk.Button(top, text="Yeniden yükle", command=lambda: self.cfg.get("dosya") and self._load(self.cfg["dosya"])
                   ).pack(side="left", padx=2)
        self.info = tk.StringVar(value="")
        ttk.Label(top, textvariable=self.info, foreground="#555").pack(side="right")

        cols = ttk.LabelFrame(self, text="Kolonlar (otomatik bulunur, gerekirse değiştirin)", padding=6)
        cols.pack(fill="x", pady=6)
        self.cb = {}
        for i, (k, label) in enumerate((("pn", "PN"), ("fiyat", "Fiyat"), ("para", "Para birimi"),
                                         ("aciklama", "Açıklama"))):
            ttk.Label(cols, text=label).grid(row=0, column=2 * i, padx=(0 if i == 0 else 14, 4))
            cb = ttk.Combobox(cols, state="readonly", width=22)
            cb.grid(row=0, column=2 * i + 1)
            cb.bind("<<ComboboxSelected>>", lambda _e: self._cols_changed())
            self.cb[k] = cb

        srch = ttk.Frame(self)
        srch.pack(fill="x")
        self.qvar = tk.StringVar()
        e = ttk.Entry(srch, textvariable=self.qvar, font=("Segoe UI", 12))
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda _e: self.search())
        ttk.Button(srch, text="Ara", command=self.search).pack(side="left", padx=4)
        ttk.Button(srch, text="PN listesine fiyat yaz (Excel)...", style="Accent.TButton",
                   command=self._fill).pack(side="left", padx=8)
        ttk.Button(srch, text="Son dosyayı aç", command=lambda: self.last_out and self.open_path(self.last_out)
                   ).pack(side="left")
        ttk.Label(self, foreground="#555", text=(
            "Arama: PN (tire/boşluk farkı önemsiz, baştan eşleşir) ya da açıklamadaki kelimeler. "
            "Fiyat yazma: PN kolonu olan Excel'inizi seçin; fiyatlar en sona eklenip yeni dosya olarak kaydedilir."
        )).pack(anchor="w", pady=(2, 4))

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(frame, columns=("pn", "aciklama", "fiyat", "para"), show="headings")
        for c, t, w in (("pn", "PN", 180), ("aciklama", "Açıklama", 420), ("fiyat", "Fiyat", 120), ("para", "Para birimi", 90)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="e" if c == "fiyat" else "w")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

    # ------------------------------------------------------------------ yukleme
    def _pick(self):
        p = filedialog.askopenfilename(title="PMP PROD Excel dosyası",
                                       filetypes=[("Excel/CSV", "*.xlsx *.xlsm *.xls *.csv"), ("Tüm", "*.*")])
        if p:
            self.cfg["dosya"] = p
            save_preference("pmp_dosya", p)
            self._load(p)

    def _load(self, path):
        self.file_var.set(path)
        self.info.set("Yükleniyor... (büyük dosyada biraz sürebilir)")

        def work():
            from .pmp import PmpCatalog
            try:
                cat = PmpCatalog(path, self.cfg.get("kolonlar"), log=lambda m: self.q.put(("info", m)))
                self.q.put(("loaded", cat))
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", f"PMP PROD okunamadı: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _cols_changed(self):
        if not self.cat:
            return
        v = {k: (None if cb.get() in ("", NONE) else cb.get()) for k, cb in self.cb.items()}
        self.cat.set_columns(pn=v["pn"], fiyat=v["fiyat"], para=v["para"], aciklama=v["aciklama"])
        self.cfg["kolonlar"] = v
        save_preference("pmp_kolonlar", v)
        self._show_info()
        self.search()

    def _show_info(self):
        c = self.cat
        self.info.set(f"{len(c.df):,} satır, {c.n_pn:,} farklı PN".replace(",", "."))
        if not c.pn_col or not c.price_col:
            self.status.set("PMP PROD: PN ve fiyat kolonunu seçin")

    # ------------------------------------------------------------------ arama / fiyat yazma
    def search(self):
        self.tree.delete(*self.tree.get_children())
        if not self.cat:
            return
        res = self.cat.search(self.qvar.get())
        c = self.cat
        for _, r in res.iterrows():
            get = lambda col: "" if not col or r.get(col) is None or str(r.get(col)) == "nan" else r.get(col)
            self.tree.insert("", "end", values=(get(c.pn_col), get(c.desc_col), get(c.price_col), get(c.cur_col)))
        if self.qvar.get().strip():
            self.status.set(f'PMP PROD "{self.qvar.get().strip()}": {len(res)} kayıt' + (" (ilk 500)" if len(res) >= 500 else ""))

    def _fill(self):
        if not self.cat:
            messagebox.showwarning("PMP PROD", "Önce PMP PROD dosyasını seçin.")
            return
        if not self.cat.pn_col or not self.cat.price_col:
            messagebox.showwarning("PMP PROD", "PMP PROD'da PN ve Fiyat kolonunu seçin.")
            return
        src = filedialog.askopenfilename(title="Fiyat yazılacak PN listesi (Excel/CSV)",
                                         filetypes=[("Excel/CSV", "*.xlsx *.xlsm *.xls *.csv"), ("Tüm", "*.*")])
        if not src:
            return
        self.status.set("Fiyatlar yazılıyor...")
        cat, out_dir = self.cat, self.out_dir

        def work():
            try:
                out, st = cat.fill_prices(src, out_dir)
                self.q.put(("filled", (out, st)))
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", f"Fiyat yazılamadı: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "info":
                    self.info.set(data)
                elif kind == "loaded":
                    self.cat = data
                    opts = [NONE] + self.cat.columns
                    for k, attr in (("pn", "pn_col"), ("fiyat", "price_col"), ("para", "cur_col"), ("aciklama", "desc_col")):
                        self.cb[k].configure(values=opts)
                        self.cb[k].set(getattr(self.cat, attr) or NONE)
                    self._show_info()
                    self.search()
                elif kind == "filled":
                    out, st = data
                    self.last_out = out
                    msg = f"{st['toplam']} PN'den {st['bulunan']} tanesine fiyat yazıldı, {st['bulunamayan']} tanesi PMP PROD'da yok."
                    self.status.set(msg + f"  Dosya: {Path(out).name}")
                    messagebox.showinfo("PMP PROD", msg + f"\n\nKaydedildi: {out}")
                    self.open_path(out)
                elif kind == "err":
                    self.info.set("")
                    messagebox.showerror("PMP PROD", data)
        except queue.Empty:
            pass
        self.after(150, self._poll)
