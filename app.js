"use strict";

const $ = (s) => document.querySelector(s);
const state = { books: [], byId: new Map(), q: "", fmt: "", status: "", sort: "author", view: "shelf" };
const CLOTH = ["#5b2a24", "#2f4a3c", "#33415c", "#6b4b2a", "#4a3b52", "#7a5a2f", "#2c3e46", "#5e5a4a", "#7b3b2b"];
const FMT_LABEL = { ebook: "Ebook", physical: "Paper", kindle: "Kindle", audible: "Audible" };
const STATUS_LABEL = { completed: "Read", reading: "Reading", unread: "Unread" };

function hash(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
  h ^= h >>> 15; h = Math.imul(h, 2246822519); h ^= h >>> 13;
  return (h >>> 0) / 4294967296;
}
function rgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
function hue(hex) {
  const [r, g, b] = rgb(hex).map((v) => v / 255);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  if (d < 0.08) return 400 + (1 - mx) * 100; // greys/blacks/whites go to the end
  const h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  return (h * 60 + 360) % 360;
}
function textOn(hex) {
  const [r, g, b] = rgb(hex);
  return 0.299 * r + 0.587 * g + 0.114 * b > 150 ? "#1b130b" : "#f6eddc";
}
const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));
const lastName = (b) => {
  const a = b.authors[0] || "";
  return a.includes(",") ? a.split(",")[0] : a.split(" ").pop();
};
const authorStr = (b) => b.authors.join(", ");

function prep(b) {
  b._color = b.spine_bg || b.color || CLOTH[Math.floor(hash(b.id) * CLOTH.length)];
  const s = b.size || {};
  b._t = s.t_cm || 2; b._h = s.h_cm || 20.3; b._hard = s.binding === "hardcover";
  b._ar = b.cover_ar || 0.66;
  b._hay = [b.title, authorStr(b), b.series, (b.tags || []).join(" ")].join(" ").toLowerCase();
  return b;
}

function filtered() {
  const q = state.q.trim().toLowerCase();
  const list = state.books.filter((b) =>
    (!state.fmt || b.formats.includes(state.fmt)) &&
    (!state.status || b.status === state.status) &&
    (!q || q.split(/\s+/).every((w) => b._hay.includes(w))));
  const noArt = (t) => t.replace(/^(the|a|an) /i, "");
  const byAuthor = (a, b) => lastName(a).localeCompare(lastName(b)) || (a.series || "").localeCompare(b.series || "") ||
    (a.series_index || 0) - (b.series_index || 0) || a.title.localeCompare(b.title);
  const by = {
    author: byAuthor,
    title: (a, b) => noArt(a.title).localeCompare(noArt(b.title)),
    added: (a, b) => (b.added || "").localeCompare(a.added || "") || byAuthor(a, b),
    color: (a, b) => hue(a.color || a._color) - hue(b.color || b._color),
  }[state.sort];
  return list.sort(by);
}

// ---- shelf layout -------------------------------------------------------
// All sizes are real centimetres. CSS turns cm into pixels from the case
// width and --K (cm per shelf), so this code only decides which books go on
// which shelf and how each shelf ends: a lean, a short pile, a bookend.
const GAP = 0.04;        // cm between neighbours
const MIN_PX = 12.4;     // no spine is drawn thinner than this
const MAX_SCALE = 18;    // px per cm, however few books there are
const STACK_N = 3;

// Split `items` into N contiguous shelves so the fullest one is as short as
// possible (linear partition). cost(r, i, j) is the length of shelf r holding
// items i..j-1, including whatever it ends with.
function partition(n, N, cost) {
  const f = Array.from({ length: N + 1 }, () => new Float64Array(n + 1).fill(Infinity));
  const arg = Array.from({ length: N + 1 }, () => new Int32Array(n + 1));
  f[0][0] = 0;
  for (let r = 1; r <= N; r++) {
    for (let j = r; j <= n - (N - r); j++) {
      for (let i = j - 1; i >= r - 1; i--) {
        const c = cost(r - 1, i, j);
        if (c >= f[r][j]) break; // rows only get longer as i moves left
        const v = Math.max(f[r - 1][i], c);
        if (v < f[r][j]) { f[r][j] = v; arg[r][j] = i; }
      }
    }
  }
  const cuts = [n];
  for (let r = N, j = n; r >= 1; r--) { j = arg[r][j]; cuts.unshift(j); }
  return cuts;
}

function plan(list, W, usable) {
  const T = clamp(10.5 + W / 250, 12.5, 15); // target px per cm
  const kMin = usable / MAX_SCALE;
  let scale = T, out = null;
  for (let pass = 0; pass < 3; pass++) {     // thin spines widen with the scale, so settle it
    const minT = MIN_PX / scale;
    const items = list.map((b) => ({ b, t: Math.max(b._t, minT), h: b._h }));
    const n = items.length;
    const pre = [0];
    for (const it of items) pre.push(pre[pre.length - 1] + it.t + GAP);
    const total = pre[n];
    let N = clamp(Math.round(total * T / (usable * 0.9)), 1, n);
    while (N > 1 && total / N < kMin * 0.93) N--;
    const k0 = Math.max(total / N, kMin);

    // a pile of three lying books ends the 2nd and 4th shelves of a wide case
    const stackRow = (r) => W >= 700 && N > 1 && (r === 1 || r === 3);
    const pile = (r, i, j) => {
      if (!stackRow(r) || j - i < 8 + STACK_N) return null;
      const hs = items.slice(j - STACK_N, j).map((it) => it.h);
      const len = Math.max(...hs) + 0.5;
      if (Math.max(...hs) > 27 || Math.max(...hs) - Math.min(...hs) > 7.5 || len > 0.4 * k0) return null;
      return len + 0.3;
    };
    const cost = (r, i, j) => {
      const p = pile(r, i, j);
      return p === null ? pre[j] - pre[i] : pre[j - STACK_N] - pre[i] + p;
    };
    const cuts = partition(n, N, cost);
    const rows = [];
    for (let r = 0; r < N; r++) {
      const i = cuts[r], j = cuts[r + 1];
      const p = pile(r, i, j);
      rows.push({
        up: items.slice(i, p === null ? j : j - STACK_N),
        stack: p === null ? null : items.slice(j - STACK_N, j).sort((a, b) => b.h - a.h || b.t - a.t),
        used: cost(r, i, j),
      });
    }
    const K = Math.max(Math.max(...rows.map((r) => r.used)) + 0.25, kMin);
    out = { K, rows, minT };
    scale = usable / K;
  }

  // spend each shelf's leftover on purpose
  let leans = 0;
  out.rows.forEach((row, ri) => {
    const n = row.up.length;
    let left = out.K - row.used;
    const extra = Math.min(left / Math.max(n, 1), 0.05); // a hair more air between books
    row.gap = GAP + extra;
    left -= extra * n;
    row.lean = null; row.end = false;
    if (!row.stack && n) {
      const last = ri === out.rows.length - 1;
      if (last && left > 10) row.end = true;                       // bookend, flush against the last book
      else if (left > 0.5 && n > 3 && leans < 2) {                 // lean the end book on the side wall
        const side = leans % 2 ? "left" : "right";
        const it = side === "left" ? row.up[0] : row.up[n - 1];
        if (left < 0.3 * it.h) {
          // just short of touching, so rounding never pushes a corner into the wall
          row.lean = { side, id: it.b.id, deg: Math.asin(left * 0.96 / it.h) * 180 / Math.PI, left };
          leans++;
        }
      }
    }
    const pileH = row.stack ? row.stack.reduce((a, it) => a + it.t, 0) : 0;
    row.bayh = Math.max(pileH, ...row.up.map((it) => it.h)) + 3.2;
    row.sig = row.up.map((it) => it.b.id).join(",") + "|" + (row.stack ? row.stack.map((it) => it.b.id).join(",") : "") +
      "|" + (row.end ? "e" : "");
  });
  return out;
}

const els = new Map(); // book id -> its <button>, reused across layouts so images and focus survive
let lastSig = "", lastList = [];

function bookEl(b) {
  let el = els.get(b.id);
  if (el) return el;
  el = document.createElement("button");
  el.type = "button";
  el.dataset.id = b.id;
  el.tabIndex = -1;
  el.setAttribute("aria-label", `${b.title} by ${authorStr(b)}`);
  el.style.setProperty("--bg", b._color);
  el.style.setProperty("--shade", (hash(b.id + "shade") * 0.07).toFixed(3));
  const sp = document.createElement("span");
  sp.className = "sp";
  if (b.spine) {
    const img = document.createElement("img");
    img.loading = "lazy"; img.decoding = "async"; img.alt = "";
    img.width = b.spine_w || 100; img.height = 1000;
    img.src = b.spine;
    sp.append(img);
  }
  el.append(sp);
  els.set(b.id, el);
  return el;
}

function renderShelves(list) {
  const caseEl = $("#case");
  caseEl.classList.add("shelfview");
  let frame = caseEl.querySelector(".frame");
  if (!frame) {
    frame = document.createElement("div"); frame.className = "frame";
    const v1 = document.createElement("div"); v1.className = "vig";
    const v2 = document.createElement("div"); v2.className = "vig2";
    caseEl.replaceChildren(frame, v1, v2);
    lastSig = "";
  }
  lastList = list;
  if (!list.length) { caseEl.hidden = true; return; }
  caseEl.hidden = false;

  // the bays' real content width: read it from CSS, do not repeat its numbers here
  const W = caseEl.clientWidth;
  const probe = frame.querySelector(".bay") || frame.appendChild(Object.assign(document.createElement("div"), { className: "bay probe" }));
  const cs = getComputedStyle(probe);
  const usable = probe.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  if (probe.classList.contains("probe")) probe.remove();
  if (!(usable > 40)) return;

  const p = plan(list, W, usable);
  const sig = p.rows.map((r) => r.sig).join("/");
  frame.style.setProperty("--K", p.K.toFixed(3));

  if (sig !== lastSig) { // books changed shelves: rebuild the bays, moving the existing buttons
    const keep = document.activeElement && document.activeElement.closest && document.activeElement.closest(".bk");
    hidePull();
    const frag = document.createDocumentFragment();
    for (const row of p.rows) {
      const bay = document.createElement("div"); bay.className = "bay";
      const r = document.createElement("div"); r.className = "row";
      for (const it of row.up) r.append(bookEl(it.b));
      if (row.stack) {
        const s = document.createElement("div"); s.className = "stack";
        for (const it of row.stack) s.append(bookEl(it.b));
        r.append(s);
      }
      if (row.end) r.append(Object.assign(document.createElement("div"), { className: "end" }));
      bay.append(r);
      const plank = document.createElement("div"); plank.className = "plank";
      frag.append(bay, plank);
    }
    frame.replaceChildren(frag);
    lastSig = sig;
    if (keep && keep.isConnected) keep.focus({ preventScroll: true });
  }

  // sizes, leans and wobble: cheap to set every time
  const bays = frame.querySelectorAll(".bay");
  let tabbable = null;
  p.rows.forEach((row, ri) => {
    const bay = bays[ri];
    bay.style.setProperty("--bayh", row.bayh.toFixed(2));
    bay.firstChild.style.setProperty("--gap", row.gap.toFixed(3));
    const set = (it, lying, i) => {
      const b = it.b, el = els.get(b.id);
      let cls = "bk" + (b._hard ? " hc" : "") + (b.spine_src === "photo" ? " photo" : "") + (lying ? " lying" : "");
      let rot = "0deg", ml = "0";
      if (!lying && row.lean && row.lean.id === b.id) {
        cls += " lean" + (row.lean.side === "left" ? " left" : "");
        rot = (row.lean.side === "left" ? -row.lean.deg : row.lean.deg).toFixed(2) + "deg";
        if (row.lean.side === "left") ml = row.lean.left.toFixed(2);
      } else if (!lying && i > 0 && i < row.up.length - 1 && hash(b.id + "wob") < 0.1) {
        rot = (hash(b.id + "rot") * 0.8 - 0.4).toFixed(2) + "deg"; // a few books never stand quite straight
      }
      if (el.classList.contains("on")) cls += " on" + (el.classList.contains("flat") ? " flat" : "");
      el.className = cls;
      el.style.setProperty("--t", it.t.toFixed(3));
      el.style.setProperty("--h", it.h);
      el.style.setProperty("--rot", rot);
      el.style.setProperty("--ml", ml);
      // books in a pile sit a little off-square, but never past the end of the one at the bottom
      el.style.setProperty("--off", lying && i ? (hash(b.id + "off") * Math.min(1.2, row.stack[0].h - it.h)).toFixed(2) : "0");
      if (el.tabIndex === 0) tabbable = el;
    };
    row.up.forEach((it, i) => set(it, false, i));
    if (row.stack) row.stack.forEach((it, i) => set(it, true, i));
  });
  if (!tabbable) { // one tab stop for the whole case
    const first = frame.querySelector(".bk");
    if (first) first.tabIndex = 0;
  }
}

function renderCovers(list) {
  const caseEl = $("#case");
  caseEl.classList.remove("shelfview");
  caseEl.hidden = !list.length;
  hidePull();
  lastSig = "";
  const grid = document.createElement("div");
  grid.className = "grid";
  for (const b of list) {
    const t = document.createElement("button");
    t.className = "cover-tile";
    t.dataset.id = b.id;
    const box = document.createElement("div");
    box.className = "img";
    box.style.setProperty("--c", b._color);
    if (b.cover) {
      const img = document.createElement("img");
      img.loading = "lazy";
      img.src = b.cover;
      img.alt = b.title;
      box.append(img);
    } else {
      box.textContent = b.title;
      box.style.color = textOn(b._color);
    }
    const cap = document.createElement("div");
    cap.className = "cap";
    cap.textContent = lastName(b);
    t.append(box, cap);
    grid.append(t);
  }
  caseEl.replaceChildren(grid);
}

function render() {
  const list = filtered();
  $("#empty").hidden = list.length > 0;
  state.view === "shelf" ? renderShelves(list) : renderCovers(list);
}

// ---- pull-out: the active book swings out to show its real cover ----------
const pull = { el: null, id: null, timer: 0, pointer: "mouse" };
const reduced = matchMedia("(prefers-reduced-motion: reduce)");

function showPull(el) {
  const b = state.byId.get(el.dataset.id);
  if (!b || state.view !== "shelf") return;
  if (pull.id === b.id && pull.el.classList.contains("show")) return;
  hidePull();
  const P = pull.el, lying = el.classList.contains("lying"), flat = lying || reduced.matches;
  const r = el.getBoundingClientRect();
  const sw = el.offsetWidth, sh = el.offsetHeight;         // untransformed size
  let x, y, w, h, cw;
  if (lying) {                                             // float the cover above the pile
    h = clamp(sw, 150, 300); cw = h * b._ar; w = cw;
    x = r.left + (r.width - cw) / 2; y = r.top - h - 10;
    if (y < 8) y = Math.min(r.bottom + 10, innerHeight - h - 8);
  } else {
    w = sw; h = sh; cw = h * b._ar;
    x = r.left + (r.width - sw) / 2; y = r.bottom - sh;
    if (flat) { x = r.right + 6; w = cw; }
  }
  const reach = flat ? cw : sw + cw * 0.98;                // how far right the cover gets
  x = Math.max(8 - (flat ? 0 : sw), Math.min(x, innerWidth - 8 - reach));
  P.hidden = false;
  P.className = (flat ? "flat " : "") + (pull.pointer === "mouse" ? "" : "touch");
  P.style.cssText = `left:${x}px;top:${y}px;width:${w}px;height:${h}px;--cw:${cw}px;--bg:${b._color}`;
  P.querySelector(".f-spine").src = flat ? "" : (b.spine || "");
  const cover = P.querySelector(".f-cover");
  cover.removeAttribute("src");
  if (b.cover) cover.src = b.cover;                        // only now is the cover fetched
  const cap = $("#pull-cap");
  cap.replaceChildren(
    Object.assign(document.createElement("b"), { textContent: b.title }),
    document.createTextNode(authorStr(b)));
  if (pull.pointer !== "mouse") cap.append(Object.assign(document.createElement("i"), { textContent: "tap again for details" }));
  const capW = Math.min(300, innerWidth * 0.86);
  cap.style.setProperty("--capx", Math.min(0, innerWidth - 8 - capW - x) + "px");
  if (lying || (y + h + 70 > innerHeight && y > 80)) P.classList.add("capup");
  void P.offsetWidth;                                      // start the swing from the closed position
  P.classList.add("show");
  el.classList.add("on");
  el.classList.toggle("flat", flat);
  pull.id = b.id;
}

function hidePull() {
  clearTimeout(pull.timer);
  if (!pull.el || pull.id === null) return;
  const el = els.get(pull.id);
  if (el) el.classList.remove("on", "flat");
  pull.el.classList.remove("show");
  pull.el.hidden = true;
  pull.id = null;
  $("#pull-cap").replaceChildren();
}

function preload(b) {
  if (b && b.cover && !b._pre) { b._pre = new Image(); b._pre.src = b.cover; }
}

function wireShelf() {
  const caseEl = $("#case");
  pull.el = $("#pull");
  const bk = (e) => e.target.closest && e.target.closest(".bk");

  addEventListener("pointerdown", (e) => {
    pull.pointer = e.pointerType || "mouse";
    if (pull.id !== null && pull.pointer !== "mouse" && !bk(e) && !e.target.closest("#pull")) hidePull();
  }, true);

  // mouse: hover, after a moment of intent
  caseEl.addEventListener("pointerover", (e) => {
    const el = bk(e);
    if (!el || e.pointerType !== "mouse") return;
    preload(state.byId.get(el.dataset.id));
    clearTimeout(pull.timer);
    pull.timer = setTimeout(() => { pull.pointer = "mouse"; showPull(el); }, 80);
  });
  caseEl.addEventListener("pointerout", (e) => {
    const el = bk(e);
    if (!el || e.pointerType !== "mouse" || (e.relatedTarget && el.contains(e.relatedTarget))) return;
    clearTimeout(pull.timer);
    const f = document.activeElement;
    if (f && f.matches && f.matches(".bk:focus-visible") && f !== el) showPull(f); else if (!f || f !== el || !f.matches(":focus-visible")) hidePull();
  });

  // keyboard: focus shows it
  caseEl.addEventListener("focusin", (e) => {
    const el = bk(e);
    if (!el) return;
    caseEl.querySelectorAll('.bk[tabindex="0"]').forEach((x) => { x.tabIndex = -1; });
    el.tabIndex = 0;
    if (el.matches(":focus-visible")) { pull.pointer = "mouse"; showPull(el); }
  });
  caseEl.addEventListener("focusout", (e) => { if (bk(e) && pull.id === e.target.dataset.id) hidePull(); });

  // click / Enter / Space open the card; on touch the first tap only pulls the book out
  caseEl.addEventListener("click", (e) => {
    const el = e.target.closest(".bk, .cover-tile");
    if (!el) return;
    const b = state.byId.get(el.dataset.id);
    if (!b) return;
    const touch = e.detail !== 0 && pull.pointer !== "mouse";
    if (touch && el.classList.contains("bk") && pull.id !== b.id) { showPull(el); return; }
    hidePull();
    openCard(b);
  });
  pull.el.addEventListener("click", () => { // touch: tapping the pulled-out cover opens it too
    const b = state.byId.get(pull.id);
    if (b) { hidePull(); openCard(b); }
  });
  addEventListener("scroll", () => { if (pull.id !== null && pull.pointer !== "mouse") hidePull(); }, { passive: true });

  // arrow keys: along a shelf, between shelves, Home / End
  caseEl.addEventListener("keydown", (e) => {
    const el = bk(e);
    if (!el) return;
    const rows = [...caseEl.querySelectorAll(".row")].map((r) => [...r.querySelectorAll(".bk")]).filter((r) => r.length);
    const ri = rows.findIndex((r) => r.includes(el));
    if (ri < 0) return;
    const row = rows[ri], i = row.indexOf(el);
    let to = null;
    if (e.key === "ArrowRight") to = row[i + 1] || (rows[ri + 1] && rows[ri + 1][0]);
    else if (e.key === "ArrowLeft") to = row[i - 1] || (rows[ri - 1] && rows[ri - 1][rows[ri - 1].length - 1]);
    else if (e.key === "Home") to = row[0];
    else if (e.key === "End") to = row[row.length - 1];
    else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const next = rows[ri + (e.key === "ArrowDown" ? 1 : -1)];
      if (next) {
        const cx = (x) => { const r = x.getBoundingClientRect(); return r.left + r.width / 2; };
        const x0 = cx(el);
        to = next.reduce((a, c) => (Math.abs(cx(c) - x0) < Math.abs(cx(a) - x0) ? c : a));
      }
    } else if (e.key === "Escape") { hidePull(); return; }
    else return;
    e.preventDefault();
    if (to) to.focus();
  });

  // a resize rescales in CSS at once; re-plan on the next frame in case books should change shelves
  let raf = 0, lastW = 0;
  new ResizeObserver(([entry]) => {
    const w = Math.round(entry.contentRect.width);
    if (w === lastW) return;
    lastW = w;
    cancelAnimationFrame(raf);
    raf = requestAnimationFrame(() => { hidePull(); if (state.view === "shelf") renderShelves(lastList); });
  }).observe(caseEl);
}

// ---- card -----------------------------------------------------------------
function fillCard(b) {
  const img = $("#c-img");
  img.hidden = !b.cover;
  if (b.cover) { img.src = b.cover; img.alt = b.title; }
  $("#c-series").textContent = b.series ? `${b.series}${b.series_index ? " · #" + +b.series_index : ""}` : "";
  $("#c-title").textContent = b.title;
  $("#c-author").textContent = authorStr(b);
  const badges = $("#c-badges");
  badges.replaceChildren();
  const badge = (txt, cls = "") => { const s = document.createElement("span"); s.className = "badge " + cls; s.textContent = txt; badges.append(s); };
  b.formats.forEach((f) => badge(FMT_LABEL[f] || f));
  if (b.status !== "unread") badge(STATUS_LABEL[b.status], "solid");
  if (b.rating) { const s = document.createElement("span"); s.className = "stars"; s.textContent = "★".repeat(b.rating) + "☆".repeat(5 - b.rating); badges.append(s); }
  $("#c-note").textContent = b.note || "";
  $("#c-desc").textContent = b.description || "";
  $("#c-meta").textContent = [b.publisher, b.year, (b.tags || []).join(", ")].filter(Boolean).join(" · ");
  const link = $("#c-link");
  const href = b.link || (b.isbn ? `https://openlibrary.org/isbn/${encodeURIComponent(b.isbn)}` : "");
  link.hidden = !href;
  if (href) link.href = href;
}

function openCard(b, push = true) {
  fillCard(b);
  if (push && location.hash !== "#" + b.id) history.pushState({ card: b.id }, "", "#" + b.id);
  const card = $("#card");
  if (!card.open) card.showModal();
}

function syncCard() { // the address decides: #id shows that book's card, anything else closes it
  const b = state.byId.get(decodeURIComponent(location.hash.slice(1)));
  const card = $("#card");
  if (b) openCard(b, false);
  else if (card.open) card.close();
}

function seg(id, key) {
  $(id).addEventListener("click", (e) => {
    const btn = e.target.closest("button");
    if (!btn) return;
    $(id).querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === btn));
    state[key] = btn.dataset.v;
    render();
  });
}

async function main() {
  let data;
  try {
    const res = await fetch("data/books.json", { cache: "no-cache" });
    if (!res.ok) throw new Error(res.status);
    data = await res.json();
  } catch (err) {
    $("#stats").textContent = "Could not load the books. Try reloading.";
    return;
  }
  state.books = data.books.map(prep);
  state.byId = new Map(state.books.map((b) => [b.id, b]));
  const n = (f) => state.books.filter(f).length;
  $("#stats").textContent =
    `${state.books.length} books · ${n((b) => b.formats.includes("ebook"))} ebooks · ` +
    `${n((b) => b.formats.includes("physical"))} on paper · ${n((b) => b.status === "completed")} read`;
  $("#built").textContent = `updated ${data.built}`;

  seg("#fmt", "fmt"); seg("#status", "status"); seg("#view", "view");
  $("#sort").onchange = (e) => { state.sort = e.target.value; render(); };
  let t;
  $("#q").oninput = (e) => { clearTimeout(t); t = setTimeout(() => { state.q = e.target.value; render(); }, 120); };

  const card = $("#card");
  let leaving = false;
  const left = () => { // the card was closed here (button, backdrop, Esc): take its #id out of the address
    if (leaving || !state.byId.has(decodeURIComponent(location.hash.slice(1)))) return;
    if (history.state && history.state.card) { leaving = true; history.back(); } // we pushed it: Close is Back
    else history.replaceState(null, "", location.pathname + location.search);
  };
  card.addEventListener("click", (e) => { if (e.target === card || e.target.hasAttribute("data-close")) { card.close(); left(); } });
  card.addEventListener("cancel", left);
  card.addEventListener("close", left);
  addEventListener("popstate", () => { leaving = false; });
  addEventListener("popstate", syncCard);
  addEventListener("hashchange", syncCard);

  wireShelf();
  render();
  syncCard();
}
main();
