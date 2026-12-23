"""EO Arama sekmesi: EO yazdikca sonuc; her EO'nun altinda takilan / sokulen PN'ler alt alta.

Veriler kullanicinin Excel'inden bir kez yuklenir ve bilgisayarda saklanir (bkz. eo_arama.py)."""
from __future__ import annotations

import queue
import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
import tkinter as tk

from .eo_arama import FIELDS, LABELS, LIMIT, default_db_path

NONE = "(yok)"


class EoAramaTab(ttk.Frame):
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
        self.entry.bind("<Escape>", lambda _e: self.qvar.set(""))
        ttk.Button(top, text="Hepsini aç", command=lambda: self._expand(True)).pack(side="left", padx=(10, 2))
        ttk.Button(top, text="Hepsini kapat", command=lambda: self._expand(False)).pack(side="left", padx=2)
        ttk.Button(top, text="Temizle", command=lambda: (self.qvar.set(""), self.entry.focus_set())).pack(side="left")

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(6, 2))
        ttk.Button(bar, text="Veri yükle / güncelle (Excel)...", command=self._pick).pack(side="left")
        ttk.Button(bar, text="Sonuçları Excel'e aktar", command=self._export).pack(side="left", padx=4)
        ttk.Button(bar, text="Tüm veriyi sil", command=self._clear).pack(side="left", padx=4)
        self.info = tk.StringVar(value="Veri okunuyor...")
        ttk.Label(bar, textvariable=self.info, foreground="#555").pack(side="right")

        frame = ttk.Frame(self)
        frame.pack(fill="both", expand=True, pady=(4, 0))
        self.tree = ttk.Treeview(frame, columns=("takilan", "sokulen", "notes"), selectmode="browse")
        self.tree.heading("#0", text="EO / sıra")
        self.tree.column("#0", width=380, stretch=True)
        for c, t, w in (("takilan", "Takılan PN", 220), ("sokulen", "Sökülen PN", 220), ("notes", "Notes", 300)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, stretch=c == "notes")
        self.tree.tag_configure("eo", font=("Segoe UI", 10, "bold"))
        self.tree.tag_configure("hit", background="#fff2cc")
        sb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Control-c>", lambda _e: self._copy())
        self.tree.bind("<Double-Button-1>", lambda _e: self._search_selected_pn())

        ttk.Label(self, foreground="#555", justify="left", text=(
            "Yazdıkça arar: EO (tire/boşluk farkı önemsiz; baştan ya da içinden), takılan / sökülen PN ya da EO "
            "açıklaması.\nPN ile aranınca o PN'in geçtiği satır sarı gösterilir. Bir satıra çift tıklayınca o satırın "
            "takılan PN'i aranır. Ctrl+C seçili satırı kopyalar."
        )).pack(anchor="w", pady=(4, 0))

    # ------------------------------------------------------------------ veri
    def _open_db(self):
        def work():
            from .eo_arama import EoKatalog
            try:
                self.q.put(("loaded", EoKatalog(self.db_path)))
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", f"EO verisi okunamadı ({self.db_path}): {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _show_info(self):
        k = self.kat
        if k is None or not len(k):
            self.info.set("Henüz veri yok → 'Veri yükle / güncelle (Excel)...' ile EO listenizi yükleyin")
            return
        n = lambda x: f"{x:,}".replace(",", ".")
        self.info.set(f"{n(len(k))} EO, {n(k.n_rows)} takılan/sökülen satırı · son yükleme "
                      f"{k.meta.get('son_yukleme', '?')}")

    def _pick(self):
        p = filedialog.askopenfilename(title="EO verisi (Excel/CSV)",
                                       filetypes=[("Excel/CSV", "*.xlsx *.xlsm *.xls *.csv"), ("Tüm", "*.*")])
        if not p:
            return
        self.info.set("Dosya okunuyor...")

        def work():
            from .eo_arama import read_sheets
            try:
                self.q.put(("sheets", (p, read_sheets(p))))
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", f"Dosya okunamadı: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _ask_columns(self, path: str, sheets: dict):
        from .eo_arama import best_sheet, guess_columns
        if not sheets:
            messagebox.showwarning("EO Arama", "Dosyada veri bulunamadı.")
            self._show_info()
            return
        win = tk.Toplevel(self)
        win.title("EO verisi - kolonlar")
        win.transient(self.winfo_toplevel())
        win.grab_set()
        ttk.Label(win, padding=8, justify="left", text=(
            f"{Path(path).name}\nKolonlar otomatik bulundu; yanlış olan varsa düzeltin. EO sadece ilk satırda "
            "yazıyorsa alttaki satırlar aynı EO'ya sayılır.\nDosyadaki EO'ların satırları yenileriyle değiştirilir, "
            "diğer EO'lar korunur.")).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(win, text="Sayfa").grid(row=1, column=0, sticky="e", padx=8, pady=2)
        sheet_cb = ttk.Combobox(win, state="readonly", values=list(sheets), width=34)
        sheet_cb.grid(row=1, column=1, sticky="w", padx=8)
        cbs = {}
        for r, f in enumerate(FIELDS, start=2):
            ttk.Label(win, text=LABELS[f] + (" *" if f == "eo" else "")).grid(row=r, column=0, sticky="e", padx=8, pady=2)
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
            if not cols["eo"] or not (cols["takilan"] or cols["sokulen"]):
                messagebox.showwarning("EO Arama", "EO kolonunu ve Takılan / Sökülen PN kolonlarından en az birini "
                                                   "seçin.", parent=win)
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
        self.info.set("Yükleniyor...")
        kat = self.kat

        def work():
            from .eo_arama import EoKatalog
            try:
                st = kat.import_frame(df, cols, source=str(path), reload=False)
                self.q.put(("imported", (st, EoKatalog(self.db_path))))
            except Exception as e:  # noqa: BLE001
                self.q.put(("err", f"Yüklenemedi: {e}"))
        threading.Thread(target=work, daemon=True).start()

    def _clear(self):
        if self.kat is None or not len(self.kat):
            return
        if not messagebox.askyesno("EO Arama", f"Kayıtlı {len(self.kat)} EO silinsin mi?\n"
                                               "(Excel'den yeniden yükleyebilirsiniz.)"):
            return
        self.kat.clear()
        self._show_info()
        self.search()

    # ------------------------------------------------------------------ arama
    def _schedule(self):
        if self._after:
            self.after_cancel(self._after)
        self._after = self.after(150, self.search)

    def search(self):
        self._after = None
        self.tree.delete(*self.tree.get_children())
        self.shown = []
        self.rowmap = {}
        text = self.qvar.get().strip()
        if self.kat is None or not text:
            return
        res = self.kat.search(text)
        self.shown = res
        open_all = len(res) <= 30
        for n, (e, hits) in enumerate(res):
            title = e.eo + (f"   —   {e.desc}" if e.desc else "") + f"   ({len(e.rows)} satır)"
            pid = self.tree.insert("", "end", text=title, open=open_all or bool(hits), tags=("eo",))
            self.rowmap[pid] = (e, None)
            for i, r in enumerate(e.rows):
                cid = self.tree.insert(pid, "end", text=f"   {i + 1}.", values=(r.takilan, r.sokulen, r.notes),
                                       tags=("hit",) if i in hits else ())
                self.rowmap[cid] = (e, r)
        extra = f" (ilk {LIMIT})" if len(res) >= LIMIT else ""
        self.status.set(f'EO Arama "{text}": {len(res)} EO{extra}')

    def _expand(self, state: bool):
        for iid in self.tree.get_children():
            self.tree.item(iid, open=state)

    def _selected(self):
        sel = self.tree.selection()
        return self.rowmap.get(sel[0]) if sel else None

    def _search_selected_pn(self):
        s = self._selected()
        if s and s[1] is not None and (s[1].takilan or s[1].sokulen):
            self.qvar.set(s[1].takilan or s[1].sokulen)
            self.search()

    def _copy(self):
        s = self._selected()
        if not s:
            return
        e, r = s
        text = e.eo if r is None else "\t".join([e.eo, r.takilan, r.sokulen])
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status.set(f"Kopyalandı: {text}")

    def _export(self):
        if not self.shown:
            messagebox.showinfo("EO Arama", "Aktarılacak sonuç yok; önce arama yapın.")
            return
        out_dir = Path(self.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"EO_Arama_{datetime.now():%Y%m%d_%H%M%S}.xlsx"
        try:
            self.kat.to_frame(self.shown).to_excel(out, index=False)
        except Exception as e:  # noqa: BLE001
            messagebox.showerror("EO Arama", f"Excel yazılamadı: {e}")
            return
        self.status.set(f"EO Arama: kaydedildi {out.name}")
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
                    st, self.kat = data
                    self._show_info()
                    msg = (f"{st['eo']} EO, {st['satir']} takılan/sökülen satırı okundu: {st['yeni']} yeni EO, "
                           f"{st['guncellenen']} EO güncellendi.")
                    self.status.set("EO Arama: " + msg)
                    messagebox.showinfo("EO Arama", msg + "\n\nVeriler saklandı; bir dahaki açılışta tekrar "
                                                          "yüklemenize gerek yok.")
                    self.search()
                    self.entry.focus_set()
                elif kind == "err":
                    self._show_info()
                    messagebox.showerror("EO Arama", data)
        except queue.Empty:
            pass
        self.after(150, self._poll)
