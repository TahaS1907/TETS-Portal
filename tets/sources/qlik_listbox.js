// Tablo kolon basligindaki arama (buyutec) ile acilan filtre listesini (liste kutusu) okur.
// Python tarafi basligin uzerine gelir, buyutece tiklar, sonra "read" + "scroll" ile listeyi kaydirarak toplar.
// action: find | button | popover | read | scroll | dump
// Satir durumu: S secili (yesil), O olasi (beyaz), X disarida kalan (gri), ? anlasilamadi
({ action, oid, tableSel, names }) => {
  const txt = (e) => (e.getAttribute && e.getAttribute("title")) || (e.innerText || e.textContent || "");
  const clean = (s) => String(s || "").replace(/\s+/g, " ").trim();
  const norm = (s) => String(s || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
  const vis = (e) => {
    const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  };
  const rect = (e) => {
    const r = e.getBoundingClientRect();
    return { x: r.left, y: r.top, w: r.width, h: r.height };
  };
  const root = () =>
    (oid && document.querySelector(`[tid="${oid}"], [data-qid="${oid}"]`)) || document.querySelector(tableSel);
  const wanted = new Set((names || []).map(norm).filter(Boolean));

  // ---- kolon basligi: istenen ada sahip, en ustteki (baslik satirindaki) yazi
  const header = () => {
    const r0 = root();
    if (!r0) return null;
    // basligin kendi yazisi (ic ice ikon/dugme olsa da) ya da yazisi tamamen bu ad olan en icteki eleman
    const own = (e) => [...e.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent).join(" ");
    const full = (e) => norm(clean(e.innerText));
    const drawn = (e) => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
    const hits = [...r0.querySelectorAll("*")].filter((e) => drawn(e) && (wanted.has(norm(clean(own(e))))
      || (wanted.has(full(e)) && ![...e.children].some((c) => full(c) === full(e)))));
    if (!hits.length) return null;
    hits.sort((a, b) => a.getBoundingClientRect().top - b.getBoundingClientRect().top);
    const e = hits[0];
    return e.closest("th, [role=columnheader], [class*='header-cell' i], [class*='headercell' i]") || e.parentElement || e;
  };

  const isSearch = (e) => {
    const s = [e.className && (e.className.baseVal ?? e.className), e.getAttribute("aria-label"), e.getAttribute("title"),
               e.getAttribute("data-testid"), e.getAttribute("tid"), e.getAttribute("data-icon")].join(" ");
    return /search|ara\b|arama|magnif/i.test(s);
  };

  // ---- acik filtre listesi: "Search in listbox" kutusunu iceren kutu
  const popover = () => {
    const r0 = root();
    const inputs = [...document.querySelectorAll("input")].filter(
      (i) => vis(i) && (!r0 || !r0.contains(i)) && /search|ara|listbox|liste/i.test(
        [i.placeholder, i.getAttribute("aria-label"), i.className].join(" ")));
    if (!inputs.length) return null;
    const input = inputs[inputs.length - 1];
    let pop = input.parentElement;
    for (let k = 0; k < 10 && pop && pop !== document.body; k++) {
      const r = pop.getBoundingClientRect();
      if (r.height > input.getBoundingClientRect().height * 3 && rows(pop, input).length) break;
      pop = pop.parentElement;
    }
    return pop && pop !== document.body ? { pop, input } : null;
  };

  const ROW = "[role=row], [role=option], [role=listitem], .qv-listbox-item, [class*='listbox-item' i], " +
              "[class*='listboxitem' i], [class*='ListBoxRow' i], [data-n], li";
  const rows = (pop, input) => {
    const ib = input.getBoundingClientRect().bottom - 2;
    let list = [...pop.querySelectorAll(ROW)].filter(
      (e) => vis(e) && !e.contains(input) && clean(txt(e)) && e.getBoundingClientRect().top >= ib);
    list = list.filter((e) => !list.some((o) => o !== e && e.contains(o)));   // en icteki satirlar
    if (list.length) return list;
    // isaret yoksa: arama kutusunun altindaki yazilar
    return [...pop.querySelectorAll("*")].filter((e) => {
      if (e.contains(input) || [...e.children].some((c) => clean(c.innerText || c.textContent))) return false;
      return vis(e) && clean(e.innerText || e.textContent) && e.getBoundingClientRect().top >= ib;
    });
  };

  const rgb = (c) => {
    const m = String(c).match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(",").map((x) => parseFloat(x));
    if (p.length > 3 && p[3] === 0) return null;
    return p;
  };
  // Qlik: beyaz = olasi (secimde gecen), yesil = secili, acik/koyu gri = disarida kalan (alternatif/haric)
  const state = (e, pop) => {
    const ups = [];
    for (let x = e.parentElement, k = 0; x && k < 3 && x !== pop; x = x.parentElement, k++) ups.push(x);
    const els = [e, ...[...e.querySelectorAll("*")].slice(0, 6), ...ups];
    const cls = els.map((x) => (x.className && (x.className.baseVal ?? x.className)) || "").join(" ")
      + " " + (e.getAttribute("aria-selected") === "true" ? "isselected" : "");
    if (/excluded|alternative|deselected|state-?[xa]\b/i.test(cls)) return "X";
    if (/serverselected|serverlocked|isselected|state-?s\b|(^|\s)selected/i.test(cls)) return "S";
    let best = null;                     // en belirgin (beyazdan en uzak) zemin rengi karar verir
    for (const x of els) {
      const c = rgb(getComputedStyle(x).backgroundColor);
      if (!c) continue;
      const [r, g, b] = c;
      const kind = g > r + 40 && g > b + 20 ? "S" : Math.abs(r - g) < 14 && Math.abs(g - b) < 14 ? (r < 232 ? "X" : "O") : null;
      if (!kind) continue;
      const dist = 765 - (r + g + b);
      if (!best || dist > best.dist) best = { kind, dist };
    }
    if (best) return best.kind;
    if (/serveroptional|optional|possible/i.test(cls)) return "O";
    return "?";
  };

  if (action === "find") {
    const h = header();
    if (!h) return { ok: false };
    const r = h.getBoundingClientRect();
    const rr = root().getBoundingClientRect();
    if (r.left < rr.left || r.right > rr.right + 2) {
      try { h.scrollIntoView({ block: "nearest", inline: "center" }); } catch (e) { /* */ }
    }
    return { ok: true, header: rect(h), text: clean(h.innerText) };
  }
  if (action === "button") {
    const h = header();
    if (!h) return null;
    for (let c = h, k = 0; c && k < 3; c = c.parentElement, k++) {
      const b = [...c.querySelectorAll("button, [role=button], i, span, svg, div")].filter((e) => vis(e) && isSearch(e));
      if (b.length) return rect(b[0].closest("button, [role=button]") || b[0]);
    }
    return null;
  }
  if (action === "popover") {
    const p = popover();
    if (!p) return { ok: false };
    window.__tlb = p;
    return { ok: true, rect: rect(p.pop) };
  }
  const p = window.__tlb && document.contains(window.__tlb.pop) ? window.__tlb : popover();
  if (!p) throw new Error("filtre listesi kapali");
  if (action === "read") {
    const ib = p.input.getBoundingClientRect().bottom;
    const r = p.pop.getBoundingClientRect();
    return {
      items: rows(p.pop, p.input).map((e) => ({ t: clean(txt(e)), s: state(e, p.pop) })),
      list: { x: r.left, y: ib, w: r.width, h: Math.max(10, r.bottom - ib) },
    };
  }
  if (action === "scroll") {
    const sc = [p.pop, ...p.pop.querySelectorAll("*")].filter((e) => {
      const s = getComputedStyle(e);
      return e.scrollHeight > e.clientHeight + 5 && /(auto|scroll|overlay)/.test(s.overflowY);
    }).sort((a, b) => b.scrollHeight - a.scrollHeight)[0];
    if (!sc) return { natural: false };
    const before = sc.scrollTop;
    sc.scrollTop = before + Math.max(20, sc.clientHeight * 0.8);
    return { natural: true, moved: sc.scrollTop !== before };
  }
  if (action === "dump") return p.pop.outerHTML.slice(0, 20000);
  throw new Error("bilinmeyen islem: " + action);
}
