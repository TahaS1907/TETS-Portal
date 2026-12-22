"""Arama motoru: PDF klasörünü indeksler, arar, kategorileri yönetir.

Kullanım:
    from anlasma_arama import AnlasmaArama
    motor = AnlasmaArama("anlasmalar.db")
    motor.index_folder(r"C:\\Anlasmalar")
    for sonuc in motor.search("fesih bildirimi"):
        print(sonuc["title"], [h["heading"] for h in sonuc["hits"]])

Veritabanı tek bir SQLite dosyasıdır (ayrı sunucu gerekmez). PDF'ler
yerinde kalır; veritabanında metin ve indeks tutulur. Bu yüzden
veritabanı dosyası da PDF'ler kadar gizli kabul edilmelidir.
"""
from __future__ import annotations

import hashlib
import html
import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from . import normalize as nz
from .categorize import OTHER, categorize, extract_meta, load_categories
from .extract import SUPPORTED, extract_pages, ocr_ready
from .sections import guess_title, split_sections

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    path TEXT UNIQUE NOT NULL,
    file_name TEXT NOT NULL,
    title TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    n_pages INTEGER,
    ocr_pages INTEGER DEFAULT 0,
    category_auto TEXT,
    category_manual TEXT,
    category_scores TEXT,
    meta TEXT,
    indexed_at TEXT
);
CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY,
    doc_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    ord INTEGER,
    heading TEXT,
    page_start INTEGER,
    page_end INTEGER,
    text TEXT
);
CREATE INDEX IF NOT EXISTS ix_sections_doc ON sections(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS sections_fts USING fts5(
    doc_title, heading, body,
    tokenize = 'unicode61 remove_diacritics 2',
    prefix = '2 3'
);
"""

SNIPPET_LEN = 260


class AnlasmaArama:
    def __init__(self, db_path: str | os.PathLike, categories_file: str | None = None,
                 synonyms: bool = False, synonyms_file: str | None = None):
        self.db_path = str(db_path)
        self.categories = load_categories(categories_file)
        self.use_synonyms = synonyms
        self.synonyms = nz.load_synonyms(synonyms_file)
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(documents)")}
            for col, typ in (("mtime", "REAL"), ("size", "INTEGER")):  # eski veritabanlarina ekle
                if col not in cols:
                    c.execute(f"ALTER TABLE documents ADD COLUMN {col} {typ}")

    # ------------------------------------------------------------ altyapı
    @contextmanager
    def _conn(self):
        c = sqlite3.connect(self.db_path, timeout=30)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        # Ag klasorunde (\\\\sunucu\\...) WAL calismaz; orada klasik kilit modu kullanilir
        network = self.db_path.startswith(("\\\\", "//"))
        try:
            c.execute("PRAGMA journal_mode = " + ("DELETE" if network else "WAL"))
        except sqlite3.OperationalError:
            pass
        try:
            yield c
            c.commit()
        finally:
            c.close()

    @staticmethod
    def _sha256(path: str) -> str:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()

    # ------------------------------------------------------------ indeksleme
    def index_folder(
        self,
        folder: str | os.PathLike,
        recursive: bool = True,
        ocr: str = "auto",
        remove_missing: bool = True,
        progress: Callable[[int, int, str], None] | None = None,
    ) -> dict:
        """Klasördeki tüm PDF'leri indeksler. Değişmeyen dosyaları atlar,
        değişenleri günceller, silinenleri (remove_missing) indeksten çıkarır."""
        folder = Path(folder)
        pattern = "**/*" if recursive else "*"
        # PDF + Word (.docx, .doc). Word'un acikken olusturdugu gecici "~$..." dosyalari atlanir.
        files = sorted(str(p.resolve()) for p in folder.glob(pattern)
                       if p.is_file() and p.suffix.lower() in SUPPORTED and not p.name.startswith("~$"))
        stats = {"eklenen": 0, "guncellenen": 0, "degismeyen": 0, "silinen": 0, "hatali": []}

        for i, path in enumerate(files, 1):
            if progress:
                progress(i, len(files), path)
            try:
                status = self.index_file(path, ocr=ocr)
                stats[status] += 1
            except Exception as e:  # noqa: BLE001
                log.exception("İndekslenemedi: %s", path)
                stats["hatali"].append({"dosya": path, "hata": str(e)})

        if remove_missing:
            root = str(folder.resolve())
            existing = set(files)
            with self._conn() as c:
                rows = c.execute("SELECT id, path FROM documents").fetchall()
                for r in rows:
                    if r["path"].startswith(root) and r["path"] not in existing:
                        self._delete_doc(c, r["id"])
                        stats["silinen"] += 1
        return stats

    def index_file(self, path: str, ocr: str = "auto") -> str:
        """Tek bir PDF'i indeksler. Dönüş: 'eklenen' | 'guncellenen' | 'degismeyen'."""
        path = str(Path(path).resolve())
        st = os.stat(path)
        with self._conn() as c:
            row = c.execute("SELECT id, sha256, category_manual, mtime, size FROM documents WHERE path = ?",
                            (path,)).fetchone()
            # Hizli kontrol: boyut ve degisiklik zamani ayniysa dosyayi hic okuma (ag klasorunde onemli).
            # Istisna: daha once metni okunamamis (taranmis) belge, OCR artik varsa yeniden okunur.
            unchanged = bool(row and row["size"] == st.st_size and row["mtime"] == st.st_mtime)
            if unchanged and not (ocr != "never" and self._textless(c, row["id"]) and ocr_ready()):
                return "degismeyen"
            if unchanged:
                c.execute("UPDATE documents SET sha256 = '' WHERE id = ?", (row["id"],))  # yeniden okut
        sha = self._sha256(path)
        with self._conn() as c:
            row = c.execute("SELECT id, sha256, category_manual, mtime, size FROM documents WHERE path = ?",
                            (path,)).fetchone()
            if row and row["sha256"] == sha:
                c.execute("UPDATE documents SET mtime = ?, size = ? WHERE id = ?", (st.st_mtime, st.st_size, row["id"]))
                return "degismeyen"
            # Aynı dosya taşınmış/yeniden adlandırılmışsa sadece yolu güncelle
            if not row:
                moved = c.execute("SELECT id, path FROM documents WHERE sha256 = ?", (sha,)).fetchone()
                if moved and not os.path.exists(moved["path"]):
                    c.execute(
                        "UPDATE documents SET path = ?, file_name = ?, mtime = ?, size = ? WHERE id = ?",
                        (path, Path(path).name, st.st_mtime, st.st_size, moved["id"]),
                    )
                    return "guncellenen"

        pages, ocr_pages = extract_pages(path, ocr=ocr)
        title = guess_title(pages, Path(path).stem)
        cat, scores = categorize(title, pages, self.categories)
        meta = extract_meta(pages)
        secs = split_sections(pages)

        with self._conn() as c:
            manual = None
            if row:
                manual = row["category_manual"]
                self._delete_doc(c, row["id"])
            cur = c.execute(
                """INSERT INTO documents (path, file_name, title, sha256, n_pages, ocr_pages,
                       category_auto, category_manual, category_scores, meta, indexed_at, mtime, size)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    path, Path(path).name, title, sha, len(pages), ocr_pages, cat, manual,
                    json.dumps(scores, ensure_ascii=False), json.dumps(meta, ensure_ascii=False),
                    datetime.now().isoformat(timespec="seconds"), st.st_mtime, st.st_size,
                ),
            )
            doc_id = cur.lastrowid
            ftitle = nz.fold(title + " " + Path(path).stem)
            for i, s in enumerate(secs):
                sc = c.execute(
                    "INSERT INTO sections (doc_id, ord, heading, page_start, page_end, text) VALUES (?,?,?,?,?,?)",
                    (doc_id, i, s.heading, s.page_start, s.page_end, s.text),
                )
                c.execute(
                    "INSERT INTO sections_fts (rowid, doc_title, heading, body) VALUES (?,?,?,?)",
                    (sc.lastrowid, ftitle, nz.fold(s.heading), nz.fold(s.text)),
                )
        return "guncellenen" if row else "eklenen"

    @staticmethod
    def _textless(c: sqlite3.Connection, doc_id: int) -> bool:
        r = c.execute("""SELECT d.n_pages, COALESCE(SUM(LENGTH(s.text)), 0) AS n FROM documents d
                         LEFT JOIN sections s ON s.doc_id = d.id WHERE d.id = ?""", (doc_id,)).fetchone()
        return bool(r) and r["n"] / max(1, r["n_pages"] or 1) < 50

    @staticmethod
    def _delete_doc(c: sqlite3.Connection, doc_id: int) -> None:
        c.execute("DELETE FROM sections_fts WHERE rowid IN (SELECT id FROM sections WHERE doc_id = ?)", (doc_id,))
        c.execute("DELETE FROM sections WHERE doc_id = ?", (doc_id,))
        c.execute("DELETE FROM documents WHERE id = ?", (doc_id,))

    def remove(self, doc_id: int) -> None:
        with self._conn() as c:
            self._delete_doc(c, doc_id)

    def clear(self) -> int:
        """Dizindeki tum anlasmalari siler (dosyalara dokunmaz). Doner: silinen anlasma sayisi."""
        with self._conn() as c:
            n = c.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
            c.execute("DELETE FROM sections_fts")
            c.execute("DELETE FROM sections")
            c.execute("DELETE FROM documents")
        return n

    def outside(self, folder: str | os.PathLike) -> list[dict]:
        """Verilen klasorun disinda kalan (baska klasorden eklenmis) anlasmalar."""
        root = str(Path(folder).resolve())
        with self._conn() as c:
            rows = c.execute("SELECT id, path, file_name FROM documents").fetchall()
        return [dict(r) for r in rows if not r["path"].startswith(root)]

    def remove_outside(self, folder: str | os.PathLike) -> int:
        """Verilen klasorun disindaki anlasmalari dizinden cikarir. Doner: cikarilan sayi."""
        docs = self.outside(folder)
        with self._conn() as c:
            for d in docs:
                self._delete_doc(c, d["id"])
        return len(docs)

    def recategorize(self) -> int:
        """kategoriler.json değiştiyse tüm belgeleri yeniden kategoriler (PDF'leri tekrar okumadan)."""
        n = 0
        with self._conn() as c:
            docs = c.execute("SELECT id, title FROM documents").fetchall()
            for d in docs:
                texts = [r["text"] for r in c.execute(
                    "SELECT text FROM sections WHERE doc_id = ? ORDER BY ord", (d["id"],))]
                # İlk sayfa yerine ilk ~3000 karakteri "ilk sayfa" kabul et
                full = "\n".join(texts)
                pages = [full[:3000], full[3000:]]
                cat, scores = categorize(d["title"], pages, self.categories)
                c.execute(
                    "UPDATE documents SET category_auto = ?, category_scores = ? WHERE id = ?",
                    (cat, json.dumps(scores, ensure_ascii=False), d["id"]),
                )
                n += 1
        return n

    def set_category(self, doc_id: int, category: str | None) -> None:
        """Elle kategori ata (None = otomatiğe dön). Elle atanan kategori yeniden indekslemede korunur."""
        with self._conn() as c:
            c.execute("UPDATE documents SET category_manual = ? WHERE id = ?", (category, doc_id))

    # ------------------------------------------------------------ sorgulama
    def search(
        self,
        query: str,
        category: str | None = None,
        limit: int = 20,
        hits_per_doc: int = 3,
        synonyms: bool | None = None,
    ) -> list[dict]:
        """Sonuçları anlaşma bazında gruplanmış döndürür.

        Her sonuç: {doc_id, title, file_name, path, category, n_pages, meta,
                    score, match_count, hits: [{section_id, heading, page_start,
                    page_end, snippet, snippet_html, match_count}]}
        """
        parsed = self._parse(query, synonyms)
        fts = nz.to_fts_query(parsed)
        if not fts:
            return []
        rx = nz.match_regex(parsed)

        sql = """
            SELECT s.id AS section_id, s.doc_id, s.heading, s.page_start, s.page_end, s.text,
                   bm25(sections_fts, 4.0, 3.0, 1.0) AS rank,
                   d.title, d.file_name, d.path, d.n_pages, d.meta,
                   COALESCE(d.category_manual, d.category_auto) AS category
            FROM sections_fts
            JOIN sections s ON s.id = sections_fts.rowid
            JOIN documents d ON d.id = s.doc_id
            WHERE sections_fts MATCH ?
        """
        args: list = [fts]
        if category:
            sql += " AND COALESCE(d.category_manual, d.category_auto) = ?"
            args.append(category)
        sql += " ORDER BY rank LIMIT 2000"

        with self._conn() as c:
            try:
                rows = c.execute(sql, args).fetchall()
            except sqlite3.OperationalError as e:
                log.warning("Sorgu hatası %r: %s", fts, e)
                return []

        docs: dict[int, dict] = {}
        for r in rows:
            d = docs.get(r["doc_id"])
            if d is None:
                d = docs[r["doc_id"]] = {
                    "doc_id": r["doc_id"], "title": r["title"], "file_name": r["file_name"],
                    "path": r["path"], "category": r["category"] or OTHER, "n_pages": r["n_pages"],
                    "meta": json.loads(r["meta"] or "{}"),
                    "score": 0.0, "match_count": 0, "hits": [], "_sections": 0,
                }
            snippet, spans, n = make_snippet(r["text"], rx)
            snippet = snippet.replace("\n", " ")  # uzunluk aynı, vurgu konumları geçerli
            # Sadece belge adıyla eşleşen (metinde geçmeyen) bölümleri gösterme
            if n == 0 and not rx.search(nz.fold(r["heading"] or "")):
                d["_title_only"] = True
                continue
            d["_sections"] += 1
            d["match_count"] += n
            d["score"] += -r["rank"] / (1 + 0.5 * len(d["hits"]))  # azalan katkı
            if len(d["hits"]) < hits_per_doc:
                d["hits"].append({
                    "section_id": r["section_id"], "heading": r["heading"],
                    "page_start": r["page_start"], "page_end": r["page_end"],
                    "snippet": snippet, "snippet_html": to_html(snippet, spans), "match_count": n,
                })

        result = []
        for d in docs.values():
            if not d["hits"]:
                if not d.pop("_title_only", False):
                    continue
                # Sadece başlık eşleşti: ilk bölümü göster
                d["hits"] = self._first_sections(d["doc_id"], 1)
                d["score"] = 0.01
            d["section_count"] = d.pop("_sections")
            d.pop("_title_only", None)
            result.append(d)
        result.sort(key=lambda x: -x["score"])
        return result[:limit]

    def _first_sections(self, doc_id: int, n: int) -> list[dict]:
        with self._conn() as c:
            rows = c.execute(
                "SELECT id, heading, page_start, page_end, text FROM sections WHERE doc_id = ? ORDER BY ord LIMIT ?",
                (doc_id, n),
            ).fetchall()
        out = []
        for r in rows:
            snip = r["text"][:SNIPPET_LEN] + ("…" if len(r["text"]) > SNIPPET_LEN else "")
            out.append({"section_id": r["id"], "heading": r["heading"], "page_start": r["page_start"],
                        "page_end": r["page_end"], "snippet": snip, "snippet_html": html.escape(snip),
                        "match_count": 0})
        return out

    def _parse(self, query: str, synonyms: bool | None = None) -> dict:
        use = self.use_synonyms if synonyms is None else synonyms
        return nz.parse_query(query, self.synonyms if use else None)

    def highlight_spans(self, text: str, query: str, synonyms: bool | None = None) -> list[tuple[int, int]]:
        """Metinde aramanin eslestigi (baslangic, bitis) konumlari (orijinal metinle birebir)."""
        rx = nz.match_regex(self._parse(query, synonyms)) if query else None
        return [m.span() for m in rx.finditer(nz.fold(text))] if rx else []

    def section(self, section_id: int, query: str | None = None, synonyms: bool | None = None) -> dict | None:
        """Bir maddenin tam metni (isteğe bağlı vurgulu)."""
        with self._conn() as c:
            r = c.execute(
                """SELECT s.*, d.title, d.file_name, d.path FROM sections s
                   JOIN documents d ON d.id = s.doc_id WHERE s.id = ?""",
                (section_id,),
            ).fetchone()
        if not r:
            return None
        d = dict(r)
        spans = self.highlight_spans(d["text"], query, synonyms) if query else []
        d["spans"] = spans
        d["text_html"] = to_html(d["text"], spans)
        return d

    def document(self, doc_id: int) -> dict | None:
        with self._conn() as c:
            r = c.execute("SELECT * FROM documents WHERE id = ?", (doc_id,)).fetchone()
            if not r:
                return None
            d = dict(r)
            d["sections"] = [dict(x) for x in c.execute(
                "SELECT id, heading, page_start, page_end FROM sections WHERE doc_id = ? ORDER BY ord", (doc_id,))]
        d["meta"] = json.loads(d["meta"] or "{}")
        d["category_scores"] = json.loads(d["category_scores"] or "{}")
        d["category"] = d["category_manual"] or d["category_auto"] or OTHER
        return d

    def text_stats(self, doc_id: int) -> dict:
        """Belgeden okunan metin: karakter, madde sayisi, sayfa basina karakter, ornek metin."""
        with self._conn() as c:
            d = c.execute("SELECT n_pages, ocr_pages FROM documents WHERE id = ?", (doc_id,)).fetchone()
            rows = c.execute("SELECT text FROM sections WHERE doc_id = ? ORDER BY ord", (doc_id,)).fetchall()
        text = "\n".join(r["text"] for r in rows)
        n_pages = (d["n_pages"] if d else 0) or 1
        return {"karakter": len(text), "madde": len(rows), "sayfa": n_pages,
                "sayfa_basina": len(text) / n_pages, "ocr_sayfa": d["ocr_pages"] if d else 0,
                "ornek": text[:600], "metinsiz": len(text) / n_pages < 50}

    def textless_documents(self) -> list[dict]:
        """Metni (neredeyse) hic okunamayan belgeler: buyuk ihtimalle taranmis PDF, OCR gerekir."""
        return [d for d in self.documents() if self.text_stats(d["id"])["metinsiz"]]

    def documents(self, category: str | None = None) -> list[dict]:
        sql = """SELECT id, title, file_name, path, n_pages, ocr_pages, indexed_at, meta,
                        COALESCE(category_manual, category_auto) AS category,
                        category_manual IS NOT NULL AS manual
                 FROM documents"""
        args: tuple = ()
        if category:
            sql += " WHERE COALESCE(category_manual, category_auto) = ?"
            args = (category,)
        sql += " ORDER BY title COLLATE NOCASE"
        with self._conn() as c:
            rows = [dict(r) for r in c.execute(sql, args)]
            chars = {r["doc_id"]: r["n"] for r in c.execute(
                "SELECT doc_id, COALESCE(SUM(LENGTH(text)), 0) AS n FROM sections GROUP BY doc_id")}
        for r in rows:
            r["meta"] = json.loads(r["meta"] or "{}")
            r["tur"] = file_type(r["file_name"], r["n_pages"], r["ocr_pages"], chars.get(r["id"], 0))
        return rows

    def doc_type(self, doc_id: int) -> str:
        """Dosya turu: PDF | Taranmis PDF (OCR ile okundu) | Taranmis PDF (okunamadi) | Word."""
        with self._conn() as c:
            d = c.execute("SELECT file_name, n_pages, ocr_pages FROM documents WHERE id = ?", (doc_id,)).fetchone()
            n = c.execute("SELECT COALESCE(SUM(LENGTH(text)), 0) FROM sections WHERE doc_id = ?", (doc_id,)).fetchone()[0]
        return file_type(d["file_name"], d["n_pages"], d["ocr_pages"], n) if d else ""

    def category_counts(self) -> list[tuple[str, int]]:
        with self._conn() as c:
            rows = c.execute(
                """SELECT COALESCE(category_manual, category_auto, ?) AS cat, COUNT(*) AS n
                   FROM documents GROUP BY cat ORDER BY n DESC, cat""",
                (OTHER,),
            ).fetchall()
        return [(r["cat"], r["n"]) for r in rows]

    def all_categories(self) -> list[str]:
        return list(self.categories) + [OTHER]


# ---------------------------------------------------------------- dosya turu
TUR_PDF = "PDF"
TUR_TARANMIS_OCR = "Taranmış PDF (OCR)"
TUR_TARANMIS_YOK = "Taranmış PDF (okunamadı)"
TUR_WORD = "Word"
TURLER = [TUR_PDF, TUR_TARANMIS_OCR, TUR_TARANMIS_YOK, TUR_WORD]


def file_type(file_name: str, n_pages, ocr_pages, n_chars: int) -> str:
    ext = Path(file_name).suffix.lower()
    if ext in (".docx", ".doc"):
        return TUR_WORD
    if n_chars / max(1, n_pages or 1) < 50:
        return TUR_TARANMIS_YOK
    if ocr_pages:
        return TUR_TARANMIS_OCR
    return TUR_PDF


# ---------------------------------------------------------------- snippet

def make_snippet(text: str, rx, length: int = SNIPPET_LEN) -> tuple[str, list[tuple[int, int]], int]:
    """En çok eşleşme içeren pencereyi seçer. (snippet, vurgu_aralıkları, eşleşme_sayısı)"""
    folded = nz.fold(text)
    matches = [m.span() for m in rx.finditer(folded)] if rx else []
    if not matches:
        s = text[:length]
        return s + ("…" if len(text) > length else ""), [], 0

    if len(text) <= length:
        return text, matches, len(matches)

    # Pencere başına en çok eşleşmeyi bul (iki işaretçi)
    best_i, best_n, j = 0, 0, 0
    for i in range(len(matches)):
        while j < len(matches) and matches[j][1] - matches[i][0] <= length:
            j += 1
        if j - i > best_n:
            best_i, best_n = i, j - i
    first = matches[best_i][0]
    start = max(0, first - length // 4)
    # Kelime ortasından başlama
    if start > 0:
        sp = text.find(" ", start, first)
        start = sp + 1 if sp != -1 else start
    end = min(len(text), start + length)
    if end < len(text):
        sp = text.rfind(" ", max(start, matches[best_i][1]), end)
        end = sp if sp != -1 else end
    snippet = text[start:end]
    spans = [(a - start, b - start) for a, b in matches if a >= start and b <= end]
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    spans = [(a + len(prefix), b + len(prefix)) for a, b in spans]
    return prefix + snippet + suffix, spans, len(matches)


def to_html(text: str, spans: Iterable[tuple[int, int]]) -> str:
    out, pos = [], 0
    for a, b in sorted(spans):
        if a < pos:
            continue
        out.append(html.escape(text[pos:a]))
        out.append("<mark>" + html.escape(text[a:b]) + "</mark>")
        pos = b
    out.append(html.escape(text[pos:]))
    return "".join(out).replace("\n", "<br>")
