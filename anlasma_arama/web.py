"""Arama sekmesi — Flask blueprint.

Mevcut bir Flask uygulamasına sekme olarak eklemek için:

    from anlasma_arama import AnlasmaArama
    from anlasma_arama.web import create_blueprint

    motor = AnlasmaArama("anlasmalar.db")
    app.register_blueprint(create_blueprint(motor, pdf_folder=r"C:\\Anlasmalar"),
                           url_prefix="/anlasmalar")

Sayfa: /anlasmalar/      JSON API: /anlasmalar/api/...
"""
from __future__ import annotations

import os
import threading

from flask import Blueprint, abort, jsonify, render_template_string, request, send_file

from .engine import AnlasmaArama


def create_blueprint(motor: AnlasmaArama, pdf_folder: str | None = None, name: str = "anlasma_arama") -> Blueprint:
    bp = Blueprint(name, __name__)
    scan = {"running": False, "done": 0, "total": 0, "result": None, "error": None}

    @bp.get("/")
    def page():
        return render_template_string(PAGE, can_scan=bool(pdf_folder))

    @bp.get("/api/ara")
    def api_search():
        q = request.args.get("q", "").strip()
        cat = request.args.get("kategori") or None
        if not q:
            return jsonify({"sonuclar": [], "belgeler": motor.documents(cat)})
        return jsonify({"sonuclar": motor.search(q, category=cat, limit=50, hits_per_doc=4)})

    @bp.get("/api/kategoriler")
    def api_categories():
        return jsonify({"sayilar": motor.category_counts(), "tumu": motor.all_categories()})

    @bp.get("/api/madde/<int:section_id>")
    def api_section(section_id: int):
        s = motor.section(section_id, request.args.get("q"))
        if not s:
            abort(404)
        return jsonify({k: s[k] for k in ("id", "heading", "page_start", "page_end", "text_html", "title", "doc_id")})

    @bp.get("/api/belge/<int:doc_id>")
    def api_document(doc_id: int):
        d = motor.document(doc_id)
        if not d:
            abort(404)
        d.pop("path", None)
        return jsonify(d)

    @bp.post("/api/belge/<int:doc_id>/kategori")
    def api_set_category(doc_id: int):
        cat = (request.get_json(silent=True) or {}).get("kategori") or None
        motor.set_category(doc_id, cat)
        return jsonify({"ok": True})

    @bp.get("/pdf/<int:doc_id>")
    def pdf(doc_id: int):
        # Sadece indekslenmiş dosyalar sunulur (yol kullanıcıdan alınmaz)
        d = motor.document(doc_id)
        if not d or not os.path.exists(d["path"]):
            abort(404)
        return send_file(d["path"], mimetype="application/pdf")

    @bp.post("/api/tara")
    def api_scan():
        if not pdf_folder:
            abort(400)
        if scan["running"]:
            return jsonify(scan)

        def run():
            scan.update(running=True, done=0, total=0, result=None, error=None)
            try:
                def prog(i, n, _p):
                    scan.update(done=i, total=n)
                scan["result"] = motor.index_folder(pdf_folder, progress=prog)
            except Exception as e:  # noqa: BLE001
                scan["error"] = str(e)
            finally:
                scan["running"] = False

        threading.Thread(target=run, daemon=True).start()
        return jsonify({"running": True})

    @bp.get("/api/tara")
    def api_scan_status():
        return jsonify(scan)

    return bp


PAGE = r"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Anlaşma Arama</title>
<style>
  .aa { --ink:#1d2430; --muted:#667085; --line:#e4e7ec; --bg:#f7f8fa; --card:#fff;
        --accent:#1f5eff; --accent-soft:#e8eeff; --mark:#ffe58a;
        font:15px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif; color:var(--ink);
        background:var(--bg); min-height:100vh; margin:0; }
  body { margin:0; }
  .aa * { box-sizing:border-box; }
  .aa-wrap { max-width:1000px; margin:0 auto; padding:28px 20px 60px; }
  .aa-top { display:flex; align-items:baseline; justify-content:space-between; gap:12px; flex-wrap:wrap; }
  .aa h1 { font-size:22px; margin:0 0 4px; letter-spacing:-.01em; }
  .aa-sub { color:var(--muted); font-size:13px; }
  .aa-search { position:sticky; top:0; z-index:5; background:var(--bg); padding:16px 0 10px; }
  .aa-box { display:flex; align-items:center; gap:10px; background:var(--card); border:1px solid var(--line);
            border-radius:12px; padding:0 14px; box-shadow:0 1px 2px rgba(16,24,40,.04); }
  .aa-box:focus-within { border-color:var(--accent); box-shadow:0 0 0 3px var(--accent-soft); }
  .aa-box input { flex:1; border:0; outline:0; font:inherit; font-size:17px; padding:14px 0; background:transparent; color:inherit; }
  .aa-hint { color:var(--muted); font-size:12.5px; margin-top:8px; }
  .aa-hint code { background:#eef0f3; padding:1px 5px; border-radius:4px; }
  .aa-chips { display:flex; flex-wrap:wrap; gap:6px; margin-top:12px; }
  .aa-chip { border:1px solid var(--line); background:var(--card); border-radius:999px; padding:4px 11px;
             font:inherit; font-size:13px; cursor:pointer; color:var(--ink); }
  .aa-chip span { color:var(--muted); margin-left:4px; }
  .aa-chip.on { background:var(--ink); border-color:var(--ink); color:#fff; }
  .aa-chip.on span { color:#c9ced6; }
  .aa-status { color:var(--muted); font-size:13px; margin:14px 2px 10px; }
  .aa-doc { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px 18px; margin-bottom:12px; }
  .aa-doc-head { display:flex; justify-content:space-between; gap:12px; align-items:flex-start; }
  .aa-title { font-weight:650; font-size:16px; }
  .aa-meta { color:var(--muted); font-size:12.5px; margin-top:2px; }
  .aa-cat { font-size:12px; background:var(--accent-soft); color:var(--accent); border-radius:6px; padding:2px 8px; white-space:nowrap; border:0; font-family:inherit; cursor:pointer; }
  .aa-hit { border-top:1px solid var(--line); margin-top:12px; padding-top:10px; }
  .aa-hit-head { display:flex; gap:8px; align-items:baseline; justify-content:space-between; }
  .aa-hit-title { font-weight:600; font-size:14px; cursor:pointer; }
  .aa-hit-title:hover { color:var(--accent); }
  .aa-page { font-size:12px; color:var(--muted); white-space:nowrap; }
  .aa-page a { color:var(--accent); text-decoration:none; }
  .aa-snip { font-size:14px; color:#344054; margin-top:3px; }
  .aa-full { font-size:14px; background:#fafbfc; border:1px solid var(--line); border-radius:8px; padding:10px 12px; margin-top:8px; }
  .aa mark { background:var(--mark); color:inherit; padding:0 1px; border-radius:2px; }
  .aa-btn { border:1px solid var(--line); background:var(--card); border-radius:8px; padding:7px 12px; font:inherit; font-size:13px; cursor:pointer; }
  .aa-btn:disabled { opacity:.6; cursor:default; }
  .aa-empty { text-align:center; color:var(--muted); padding:40px 0; }
  .aa-list-row { display:flex; justify-content:space-between; gap:10px; padding:9px 0; border-top:1px solid var(--line); font-size:14px; }
  .aa-list-row:first-child { border-top:0; }
  .aa-list-row a { color:var(--ink); text-decoration:none; font-weight:550; }
  .aa-list-row a:hover { color:var(--accent); }
  .aa-more { font-size:12.5px; color:var(--muted); margin-top:8px; }
</style>
</head>
<body>
<div class="aa"><div class="aa-wrap">
  <div class="aa-top">
    <div>
      <h1>Anlaşma Arama</h1>
      <div class="aa-sub" id="aaCount"></div>
    </div>
    {% if can_scan %}<button class="aa-btn" id="aaScan">Klasörü yeniden tara</button>{% endif %}
  </div>

  <div class="aa-search">
    <div class="aa-box">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="#98a2b3" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
      <input id="aaQ" type="search" placeholder="Kelime yazın: fesih, cezai şart, depozito, firma adı…" autocomplete="off" autofocus>
    </div>
    <div class="aa-hint">Birebir ifade için <code>"cezai şart"</code>, hariç tutmak için <code>-kira</code>. Büyük/küçük harf ve Türkçe karakter fark etmez.</div>
    <div class="aa-chips" id="aaChips"></div>
  </div>

  <div class="aa-status" id="aaStatus"></div>
  <div id="aaResults"></div>
</div></div>

<script>
(() => {
  const base = location.pathname.replace(/\/$/, "");
  const $ = id => document.getElementById(id);
  const esc = s => (s ?? "").toString().replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  let cat = "", allCats = [], timer = null, seq = 0;

  async function loadCats() {
    const r = await fetch(base + "/api/kategoriler").then(r => r.json());
    allCats = r.tumu;
    const total = r.sayilar.reduce((a, [, n]) => a + n, 0);
    $("aaCount").textContent = total + " anlaşma indekslendi";
    const chips = [["", "Tümü", total], ...r.sayilar.map(([c, n]) => [c, c, n])];
    $("aaChips").innerHTML = chips.map(([v, l, n]) =>
      `<button class="aa-chip ${v === cat ? "on" : ""}" data-c="${esc(v)}">${esc(l)}<span>${n}</span></button>`).join("");
    $("aaChips").querySelectorAll(".aa-chip").forEach(b => b.onclick = () => { cat = b.dataset.c; loadCats(); run(); });
  }

  const pageLabel = h => h.page_start === h.page_end ? `s. ${h.page_start}` : `s. ${h.page_start}–${h.page_end}`;
  const pdfLink = (docId, p) => `<a href="${base}/pdf/${docId}#page=${p}" target="_blank" rel="noopener">PDF ↗</a>`;

  function catBadge(d) {
    const opts = allCats.map(c => `<option ${c === d.category ? "selected" : ""}>${esc(c)}</option>`).join("");
    return `<select class="aa-cat" title="Kategoriyi değiştir" data-doc="${d.doc_id ?? d.id}">${opts}</select>`;
  }

  function metaLine(d) {
    const m = d.meta || {}, bits = [];
    if (m.taraflar?.length) bits.push(esc(m.taraflar.join(" · ")));
    if (m.tarihler?.length) bits.push(esc(m.tarihler[0]));
    bits.push(esc(d.file_name) + (d.n_pages ? ` (${d.n_pages} s.)` : ""));
    return bits.join(" &nbsp;|&nbsp; ");
  }

  function renderResults(res, q) {
    if (!res.length) {
      $("aaResults").innerHTML = `<div class="aa-empty">“${esc(q)}” için sonuç bulunamadı.</div>`;
      return;
    }
    $("aaResults").innerHTML = res.map(d => `
      <div class="aa-doc">
        <div class="aa-doc-head">
          <div><div class="aa-title">${esc(d.title)}</div><div class="aa-meta">${metaLine(d)}</div></div>
          ${catBadge(d)}
        </div>
        ${d.hits.map(h => `
          <div class="aa-hit">
            <div class="aa-hit-head">
              <div class="aa-hit-title" data-sec="${h.section_id}">${esc(h.heading)}</div>
              <div class="aa-page">${pageLabel(h)} &nbsp; ${pdfLink(d.doc_id, h.page_start)}</div>
            </div>
            <div class="aa-snip">${h.snippet_html}</div>
          </div>`).join("")}
        ${d.section_count > d.hits.length ? `<div class="aa-more">+${d.section_count - d.hits.length} madde daha</div>` : ""}
      </div>`).join("");
    bind(q);
  }

  function renderList(docs) {
    if (!docs.length) {
      $("aaResults").innerHTML = `<div class="aa-empty">Henüz indekslenmiş anlaşma yok.</div>`;
      return;
    }
    $("aaResults").innerHTML = `<div class="aa-doc">${docs.map(d => `
      <div class="aa-list-row">
        <div><a href="${base}/pdf/${d.id}" target="_blank" rel="noopener">${esc(d.title)}</a>
             <div class="aa-meta">${metaLine(d)}</div></div>
        ${catBadge(d)}
      </div>`).join("")}</div>`;
    bind("");
  }

  function bind(q) {
    document.querySelectorAll(".aa-hit-title").forEach(el => el.onclick = async () => {
      const hit = el.closest(".aa-hit");
      const open = hit.querySelector(".aa-full");
      if (open) { open.remove(); hit.querySelector(".aa-snip").style.display = ""; return; }
      const s = await fetch(`${base}/api/madde/${el.dataset.sec}?q=${encodeURIComponent(q)}`).then(r => r.json());
      hit.querySelector(".aa-snip").style.display = "none";
      hit.insertAdjacentHTML("beforeend", `<div class="aa-full">${s.text_html}</div>`);
    });
    document.querySelectorAll("select.aa-cat").forEach(sel => sel.onchange = async () => {
      await fetch(`${base}/api/belge/${sel.dataset.doc}/kategori`, {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({kategori: sel.value})});
      loadCats();
    });
  }

  async function run() {
    const q = $("aaQ").value.trim(), my = ++seq;
    const url = `${base}/api/ara?q=${encodeURIComponent(q)}&kategori=${encodeURIComponent(cat)}`;
    const r = await fetch(url).then(r => r.json());
    if (my !== seq) return;
    if (!q) {
      $("aaStatus").textContent = (cat ? cat + " — " : "") + "Tüm anlaşmalar";
      renderList(r.belgeler);
    } else {
      const n = r.sonuclar.reduce((a, d) => a + d.section_count, 0);
      $("aaStatus").textContent = `${r.sonuclar.length} anlaşmada ${n} ilgili madde`;
      renderResults(r.sonuclar, q);
    }
  }

  $("aaQ").addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 200); });

  const scanBtn = $("aaScan");
  if (scanBtn) scanBtn.onclick = async () => {
    scanBtn.disabled = true;
    await fetch(base + "/api/tara", {method: "POST"});
    const poll = setInterval(async () => {
      const s = await fetch(base + "/api/tara").then(r => r.json());
      scanBtn.textContent = s.running ? `Taranıyor… ${s.done}/${s.total}` : "Klasörü yeniden tara";
      if (!s.running) {
        clearInterval(poll); scanBtn.disabled = false;
        if (s.result) $("aaStatus").textContent =
          `Tarama bitti: ${s.result.eklenen} yeni, ${s.result.guncellenen} güncellenen, ${s.result.silinen} silinen` +
          (s.result.hatali.length ? `, ${s.result.hatali.length} okunamayan` : "");
        if (s.error) $("aaStatus").textContent = "Tarama hatası: " + s.error;
        loadCats(); setTimeout(run, 2500);
      }
    }, 800);
  };

  loadCats().then(run);
})();
</script>
</body>
</html>
"""
