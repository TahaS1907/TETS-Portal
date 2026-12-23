"""PN Arama sekmesi: tek arama kutusu, yazdikca sonuc (PN + PN Desc), 'sadece pool' secenegi.

Veriler kullanicinin Excel'inden bir kez yuklenir ve bilgisayarda saklanir (bkz. pn_arama.py)."""
from __future__ import annotations

import queue
import re
import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from .pn_arama import FIELDS, LABELS, LIMIT, default_db_path

NONE = "(yok)"
COLS = (("pn", "PN", 130), ("desc", "PN Desc", 220), ("category", "PN Category", 100),
        ("subcat", "Sub Category", 100), ("clp", "CLP", 65), ("pool", "Pool", 50), ("vendor", "Vendor", 120),
        ("muh", "Mühendislik", 100), ("muh_mail", "Mühendislik Mail", 150), ("notes", "Notes", 160),
        ("inter", "Interchangeable PN's", 160))


class PnAramaTab(ttk.Frame):
    def __init__(self, master, cfg: dict, status_var: tk.StringVar, open_path):
        super().__init__(master, padding=8)
        self.cfg = cfg
        self.out_dir = cfg["cikti_klasoru"]
        self.status = status_var
        self.open_path = open_path
        self.db_path = default_db_path(cfg)
        self.kat = None
        self.shown = []
        self.q: queue.Queue = queue.Queue()
        self._after = None
        self._build()
        self.after(150, self._poll)
        self._open_db()

    # ------------------------------------------------------------------ arayuz
    def _build(self):
        top = ttk.Frame(self)
        top.pack(fill="x")
        self.qvar = tk.StringVar()
        self.entry = ttk.Entry(top, textvariable=self.qvar, font=("Segoe UI", 14))
        self.entry.pack(side="left", fill="x", expand=True, ipady=3)
        self.qvar.trace_add("write", lambda *_: self._schedule())
        self.entry.bind("<Return>", lambda _e: self.search())
        self.entry.bind("<Down>", lambda _e: self._focus_results())
        self.entry.bind("<Escape>", lambda _e: self.qvar.set(""))
        self.pool_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Sadece pool", variable=self.pool_var, command=self.search).pack(side="left", padx=10)
        ttk.Button(top, text="Temizle", command=lambda: (self.qvar.set(""), self.entry.focus_set())).pack(side="left")

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(6, 2))
        ttk.Button(bar, text="Veri yükle / güncelle (Excel)...", command=self._pick).pack(side="left")
        ttk.Button(bar, text="Sonuçları Excel'e aktar", command=self._export).pack(side="left", padx=4)
        ttk.Button(bar, text="Tüm veriyi sil", command=self._clear).pack(side="left", padx=4)
        self.info = tk.StringVar(value="Veri okunuyor...")
        ttk.Label(bar, textvariable=self.info, foreground="#555").pack(side="right")
        self.note = tk.StringVar(value="")
        ttk.Label(self, textvariable=self.note, foreground="#b35c00").pack(anchor="w")

        pane = ttk.PanedWindow(self, orient="vertical")
        pane.pack(fill="both", expand=True)
        frame = ttk.Frame(pane)
        self.tree = ttk.Treeview(frame, columns=[c[0] for c in COLS], show="headings", selectmode="browse")
        for c, t, w in COLS:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="e" if c == "clp" else "w", stretch=c in ("desc", "inter"))
        self.tree.tag_configure("pool", foreground="#1a6b1a")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        hb = ttk.Scrollbar(frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=sb.set, xscrollcommand=hb.set)
        hb.pack(side="bottom", fill="x")
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", lambda _e: self._show_detail())
        self.tree.bind("<Control-c>", lambda _e: self._copy())
        pane.add(frame, weight=4)

        det = ttk.LabelFrame(pane, text="Seçili parça", padding=6)
        self.detail = tk.StringVar(value="")
        self.detail2 = tk.StringVar(value="")
        for var, wrap in ((self.detail, 420), (self.detail2, 380)):   # bilgiler iki sutunda
            ttk.Label(det, textvariable=var, justify="left", font=("Segoe UI", 10), wraplength=wrap).pack(
                side="left", anchor="n", padx=(0, 16))
        right = ttk.Frame(det)
        right.pack(side="right", fill="y")
        ttk.Label(right, text="Interchangeable PN's (çift tıkla → ara)").pack(anchor="w")
        self.inter_list = tk.Listbox(right, height=6, width=34, font=("Consolas", 10))
        self.inter_list.pack(fill="y", expand=True)
        self.inter_list.bind("<Double-Button-1>", lambda _e: self._search_inter())
        self.inter_list.bind("<Return>", lambda _e: self._search_inter())
        mail = ttk.Frame(det)
        mail.pack(side="right", fill="y", padx=10)
        ttk.Label(mail, text="Mühendislik").pack(anchor="w")
        self.mail_btn = ttk.Button(mail, text="Mail yaz (Outlook)", command=self._mail, state="disabled")
        self.mail_btn.pack(fill="x", pady=2)
        self.copy_mail_btn = ttk.Button(mail, text="Maili kopyala", command=self._copy_mail, state="disabled")
        self.copy_mail_btn.pack(fill="x")
        pane.add(det, weight=1)

        ttk.Label(self, foreground="#555", text=(
            "Yazdıkça arar: PN (tire/boşluk farkı önemsiz; baştan, içinden ya da interchangeable PN'den) ve "
            "PN Desc / kategori kelimeleri.\nCtrl+C seçili PN'i kopyalar. Veri bir kez yüklenir, bilgisayarda saklanır; "
            "yeni Excel yüklenirse ekler/günceller."
        ), justify="left").pack(anchor="w", pady=(4, 0))

    # ------------------------------------------------------------------ veri
    def _open_db(self):
        self.info.set("Veri okunuyor...")

        def work():
            from .pn_arama import PnKatalog
            try:
                self.q.put(("loaded", PnKatalog(self.db_path)))
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", f"PN verisi okunamadı ({self.db_path}): {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _show_info(self):
        k = self.kat
        if k is None or not len(k):
            self.info.set("Henüz veri yok → 'Veri yükle / güncelle (Excel)...' ile PN listenizi yükleyin")
            return
        n = f"{len(k):,}".replace(",", ".")
        npool = f"{k.n_pool:,}".replace(",", ".")
        self.info.set(f"{n} PN ({npool} pool) · son yükleme {k.meta.get('son_yukleme', '?')}")

    def _pick(self):
        p = filedialog.askopenfilename(title="PN verisi (Excel/CSV)",
                                       filetypes=[("Excel/CSV", "*.xlsx *.xlsm *.xls *.csv"), ("Tüm", "*.*")])
        if not p:
            return
        self.info.set("Dosya okunuyor...")

        def work():
            from .pn_arama import read_sheets
            try:
                self.q.put(("sheets", (p, read_sheets(p))))
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", f"Dosya okunamadı: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _ask_columns(self, path: str, sheets: dict):
        """Sayfa ve kolon eslesmesini gosterir (otomatik tahminli); onaylanirsa yukler."""
        from .pn_arama import best_sheet, guess_columns
        if not sheets:
            messagebox.showwarning("PN Arama", "Dosyada veri bulunamadı.")
            self._show_info()
            return
        win = tk.Toplevel(self)
        win.title("PN verisi - kolonlar")
        win.transient(self.winfo_toplevel())
        win.grab_set()
        ttk.Label(win, padding=8, text=(
            f"{Path(path).name}\nKolonlar otomatik bulundu; yanlış olan varsa düzeltin. Dosyada olmayan alan için "
            f"'{NONE}' bırakın — o alanın eski bilgisi korunur."), justify="left").grid(row=0, column=0, columnspan=2,
                                                                                         sticky="w")
        ttk.Label(win, text="Sayfa").grid(row=1, column=0, sticky="e", padx=8, pady=2)
        sheet_cb = ttk.Combobox(win, state="readonly", values=list(sheets), width=34)
        sheet_cb.grid(row=1, column=1, sticky="w", padx=8)
        cbs = {}
        for r, f in enumerate(FIELDS, start=2):
            ttk.Label(win, text=LABELS[f] + (" *" if f == "pn" else "")).grid(row=r, column=0, sticky="e", padx=8, pady=2)
            cbs[f] = ttk.Combobox(win, state="readonly", width=34)
            cbs[f].grid(row=r, column=1, sticky="w", padx=8)
        cnt = tk.StringVar()
        ttk.Label(win, textvariable=cnt, foreground="#555").grid(row=len(FIELDS) + 2, column=0, columnspan=2, pady=4)

        def fill(_e=None):
            df = sheets[sheet_cb.get()]
            g = guess_columns(df.columns)
            opts = [NONE] + [str(c) for c in df.columns]
            for f, cb in cbs.items():
                cb.configure(values=opts)
                cb.set(g.get(f) or NONE)
            cnt.set(f"{len(df):,} satır".replace(",", "."))
        sheet_cb.set(best_sheet(sheets))
        sheet_cb.bind("<<ComboboxSelected>>", fill)
        fill()

        def ok():
            cols = {f: (None if cb.get() in ("", NONE) else cb.get()) for f, cb in cbs.items()}
            if not cols["pn"]:
                messagebox.showwarning("PN Arama", "PN kolonunu seçin.", parent=win)
                return
            df = sheets[sheet_cb.get()]
            win.destroy()
            self._import(df, cols, path)
        btn = ttk.Frame(win, padding=8)
        btn.grid(row=len(FIELDS) + 3, column=0, columnspan=2)
        ttk.Button(btn, text="Yükle", style="Accent.TButton", command=ok).pack(side="left", padx=4)
        ttk.Button(btn, text="Vazgeç", command=lambda: (win.destroy(), self._show_info())).pack(side="left")

    def _import(self, df, cols, path):
        if self.kat is None:
            return
        self.info.set("Yükleniyor... (büyük dosyada biraz sürebilir)")
        kat = self.kat

        def work():
            from .pn_arama import PnKatalog
            try:
                st = kat.import_frame(df, cols, source=str(path), reload=False)
                self.q.put(("imported", (st, PnKatalog(self.db_path))))   # yeni katalog hazir olunca degistirilir
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", f"Yüklenemedi: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _clear(self):
        if self.kat is None or not len(self.kat):
            return
        if not messagebox.askyesno("PN Arama", f"Kayıtlı {len(self.kat)} PN silinsin mi?\n"
                                                f"(Excel'den yeniden yükleyebilirsiniz.)"):
            return
        self.kat.clear()
        self._show_info()
        self.search()

    # ------------------------------------------------------------------ arama
    def _schedule(self):
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(150, self.search)          # her harfte degil, yazma durunca (150 ms)

    def search(self):
        self._after = None
        self.tree.delete(*self.tree.get_children())
        self.note.set("")
        self.shown = []
        text = self.qvar.get().strip()
        if self.kat is None or not text:
            self._show_detail()
            return
        res, note = self.kat.search(text, only_pool=self.pool_var.get())
        self.shown = res
        for i, p in enumerate(res):
            inter = self.kat.interchangeables(p)
            self.tree.insert("", "end", iid=str(i), tags=("pool",) if p.in_pool else (),
                             values=[(", ".join(inter[:6]) + (f" (+{len(inter) - 6})" if len(inter) > 6 else ""))
                                     if c == "inter" else getattr(p, c) for c, _t, _w in COLS])
        self.note.set(note)
        if res:
            self.tree.selection_set("0")
        else:
            self._show_detail()
        extra = " (ilk %d)" % LIMIT if len(res) >= LIMIT else ""
        self.status.set(f'PN Arama "{text}": {len(res)} sonuç{extra}' + (" · sadece pool" if self.pool_var.get() else ""))

    def _selected(self):
        sel = self.tree.selection()
        return self.shown[int(sel[0])] if sel and int(sel[0]) < len(self.shown) else None

    def _show_detail(self):
        p = self._selected()
        self.inter_list.delete(0, "end")
        mail = (p.muh_mail if p else "").strip()
        self.mail_btn.configure(state="normal" if "@" in mail else "disabled")
        self.copy_mail_btn.configure(state="normal" if mail else "disabled")
        if not p:
            self.detail.set("")
            self.detail2.set("")
            return
        line = lambda f: f"{LABELS[f]}: {getattr(p, f) or '-'}"
        self.detail.set("\n".join(line(f) for f in ("pn", "desc", "category", "subcat", "clp", "pool")))
        self.detail2.set("\n".join(line(f) for f in ("vendor", "muh", "muh_mail", "notes")))
        for x in self.kat.interchangeables(p):
            known = self.kat.get(x)
            self.inter_list.insert("end", x + ("" if known else "   (listede yok)"))

    def _mail(self):
        p = self._selected()
        if p and "@" in p.muh_mail:
            import urllib.parse
            import webbrowser
            to = ";".join(x.strip() for x in re.split(r"[;,\s]+", p.muh_mail) if "@" in x)
            subj = urllib.parse.quote(f"{p.pn} - {p.desc}".strip(" -"))
            webbrowser.open(f"mailto:{to}?subject={subj}")

    def _copy_mail(self):
        p = self._selected()
        if p and p.muh_mail:
            self.clipboard_clear()
            self.clipboard_append(p.muh_mail)
            self.status.set(f"Kopyalandı: {p.muh_mail}")

    def _search_inter(self):
        sel = self.inter_list.curselection()
        if sel:
            self.qvar.set(self.inter_list.get(sel[0]).split("   ")[0])
            self.search()
            self.entry.focus_set()

    def _focus_results(self):
        kids = self.tree.get_children()
        if kids:
            self.tree.focus_set()
            self.tree.focus(kids[0])
            self.tree.selection_set(kids[0])

    def _copy(self):
        p = self._selected()
        if p:
            self.clipboard_clear()
            self.clipboard_append(p.pn)
            self.status.set(f"Kopyalandı: {p.pn}")

    def _export(self):
        if not self.shown:
            messagebox.showinfo("PN Arama", "Aktarılacak sonuç yok; önce arama yapın.")
            return
        out_dir = Path(self.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"PN_Arama_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
        try:
            self.kat.to_frame(self.shown).to_excel(out, index=False)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("PN Arama", f"Excel yazılamadı: {e}")
            return
        self.status.set(f"PN Arama: {len(self.shown)} sonuç kaydedildi: {out.name}")
        self.open_path(out)

    def _poll(self):
        try:
            while True:
                kind, data = self.q.get_nowait()
                if kind == "loaded":
                    self.kat = data
                    self._show_info()
                    self.search()
                elif kind == "sheets":
                    self._ask_columns(*data)
                elif kind == "imported":
                    data, self.kat = data
                    self._show_info()
                    msg = (f"{data['okunan']} PN okundu: {data['yeni']} yeni, {data['guncellenen']} güncellendi"
                           + (f", PN'si boş {data['atlanan']} satır atlandı." if data["atlanan"] else "."))
                    self.status.set("PN Arama: " + msg)
                    messagebox.showinfo("PN Arama", msg + "\n\nVeriler saklandı; bir dahaki açılışta tekrar yüklemenize gerek yok.")
                    self.search()
                    self.entry.focus_set()
                elif kind == "err":
                    self._show_info()
                    messagebox.showerror("PN Arama", data)
        except queue.Empty:
            pass
        self.after(150, self._poll)
