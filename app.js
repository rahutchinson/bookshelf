"use strict";

const $ = (s) => document.querySelector(s);
const state = { books: [], q: "", fmt: "", status: "", sort: "author", view: "shelf" };
const CLOTH = ["#5b2a24", "#2f4a3c", "#33415c", "#6b4b2a", "#4a3b52", "#7a5a2f", "#2c3e46", "#5e5a4a", "#7b3b2b"];
const FMT_LABEL = { ebook: "Ebook", physical: "Paper", kindle: "Kindle", audible: "Audible" };
const STATUS_LABEL = { completed: "Read", reading: "Reading", unread: "Unread" };

function hash(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) h = Math.imul(h ^ s.charCodeAt(i), 16777619);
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

const lastName = (b) => {
  const a = b.authors[0] || "";
  return a.includes(",") ? a.split(",")[0] : a.split(" ").pop();
};
const authorStr = (b) => b.authors.join(", ");

function prep(b) {
  b._color = b.color || CLOTH[Math.floor(hash(b.id) * CLOTH.length)];
  const s = b.size || { t_cm: 2.4, h_cm: 21, w_cm: 13.9, binding: "paperback" };
  b._t = s.t_cm; b._hc = s.h_cm; b._wc = s.w_cm; b._hard = s.binding === "hardcover";
  b._hay = [b.title, authorStr(b), b.series, (b.tags || []).join(" ")].join(" ").toLowerCase();
  return b;
}

function filtered() {
  const q = state.q.trim().toLowerCase();
  let list = state.books.filter((b) =>
    (!state.fmt || b.formats.includes(state.fmt)) &&
    (!state.status || b.status === state.status) &&
    (!q || q.split(/\s+/).every((w) => b._hay.includes(w))));
  const by = {
    author: (a, b) => lastName(a).localeCompare(lastName(b)) || (a.series || "").localeCompare(b.series || "") ||
      (a.series_index || 0) - (b.series_index || 0) || a.title.localeCompare(b.title),
    title: (a, b) => a.title.replace(/^(the|a|an) /i, "").localeCompare(b.title.replace(/^(the|a|an) /i, "")),
    added: (a, b) => (b.added || "").localeCompare(a.added || ""),
    color: (a, b) => hue(a._color) - hue(b._color),
  }[state.sort];
  return list.sort(by);
}

// ---- 3D books ----------------------------------------------------------
// Sizes are real: SCALE px per cm. A book is a box: spine faces us, the
// page block is on top, the front cover is the right-hand side.
let SCALE = 9;
const SHELF_H = () => Math.round(33 * SCALE); // tallest book ~32 cm

function face(cls, css) {
  const f = document.createElement("div");
  f.className = "face " + cls;
  f.style.cssText = css;
  return f;
}

function bookBox(b) {
  const t = Math.round(b._t * SCALE), h = Math.round(b._hc * SCALE), d = Math.round(b._wc * SCALE);
  const el = document.createElement("button");
  el.className = "book" + (b._hard ? " hard" : "");
  el.style.cssText = `--t:${t}px;--h:${h}px;--d:${d}px;--c:${b._color}`;
  el.title = `${b.title} — ${authorStr(b)}`;
  el.setAttribute("aria-label", el.title);
  const spineCss = b.spine ? `background-image:url("${b.spine}")` : "";
  const coverCss = b.cover ? `background-image:url("${b.cover}")` : "";
  el.append(
    face("f-spine", spineCss),
    face("f-top", ""),
    face("f-cover", coverCss),
  );
  if (!b.spine) {
    const lab = document.createElement("span");
    lab.className = "f-label";
    lab.textContent = b.title;
    el.firstChild.append(lab);
  }
  el.onclick = () => open(b);
  return el;
}

// A short pile of books lying flat, spines out.
function stack(books) {
  const el = document.createElement("div");
  el.className = "stack";
  const widest = Math.max(...books.map((b) => b._hc));
  el.style.width = Math.round(widest * SCALE + 6) + "px";
  books.slice().reverse().forEach((b, i) => {
    const t = Math.round(b._t * SCALE), h = Math.round(b._hc * SCALE);
    const lie = document.createElement("button");
    lie.className = "lying";
    lie.title = `${b.title} — ${authorStr(b)}`;
    lie.style.cssText = `--t:${t}px;--h:${h}px;--c:${b._color};--nudge:${Math.round((hash(b.id) - 0.5) * 10)}px`;
    const img = document.createElement("div");
    img.className = "lying-spine";
    if (b.spine) img.style.backgroundImage = `url("${b.spine}")`;
    lie.append(img);
    lie.onclick = () => open(b);
    el.prepend(lie);
  });
  return el;
}

function plant(seed) {
  const p = document.createElement("div");
  p.className = "plant p" + (Math.floor(seed * 3));
  p.innerHTML = '<i class="leaf a"></i><i class="leaf b"></i><i class="leaf c"></i><i class="pot"></i>';
  return p;
}

function renderShelves(list) {
  const caseEl = $("#case");
  const vw = caseEl.clientWidth;
  SCALE = vw < 520 ? 5.5 : vw < 900 ? 7 : 9;
  caseEl.style.setProperty("--shelf-h", SHELF_H() + "px");
  const cs = getComputedStyle(caseEl);
  const inner = vw - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight) - 4 * 18 - 4; // borders + shelf padding

  // turn the list into shelf items: books, an occasional flat stack
  const items = [];
  let lastStack = -99;
  for (let i = 0; i < list.length; i++) {
    const r = hash(list[i].id + "stack");
    const run = list.slice(i, i + 2 + Math.floor(r * 2));
    if (r < 0.12 && i - lastStack > 10 && run.length >= 2 && run.every((b) => b._hc < 26)) {
      lastStack = i;
      const pileH = run.reduce((s, b) => s + b._t, 0) * SCALE;
      if (pileH < SHELF_H() * 0.6) {
        items.push({ kind: "stack", books: run, w: Math.round(Math.max(...run.map((b) => b._hc)) * SCALE + 6) + 10 });
        i += run.length - 1;
        continue;
      }
    }
    items.push({ kind: "book", b: list[i], w: Math.round(list[i]._t * SCALE) + 1 });
  }

  const rows = [];
  let row = [], used = 0;
  for (const it of items) {
    if (used + it.w > inner && row.length) { rows.push({ row, left: inner - used }); row = []; used = 0; }
    row.push(it); used += it.w;
  }
  if (row.length) rows.push({ row, left: inner - used, last: true });

  const frag = document.createDocumentFragment();
  rows.forEach(({ row, left, last }, ri) => {
    const shelf = document.createElement("div");
    shelf.className = "shelf";
    for (const it of row) shelf.append(it.kind === "stack" ? stack(it.books) : bookBox(it.b));
    const books = shelf.querySelectorAll(":scope > .book");
    const seed = hash("shelf" + ri + row.length);
    // a lone gap at the end: lean the last book into it
    const lastBook = books[books.length - 1];
    const leanRoom = lastBook ? 0.21 * parseFloat(lastBook.style.getPropertyValue("--h")) + 4 : 0;
    if (lastBook && left > leanRoom && row.length > 3 && row[row.length - 1].kind === "book") {
      lastBook.classList.add("lean");
      left -= leanRoom;
    }
    if (left > 110 && (last || seed < 0.5)) shelf.append(plant(seed));
    if (last) { const end = document.createElement("div"); end.className = "bookend"; shelf.append(end); }
    frag.append(shelf);
  });
  caseEl.replaceChildren(frag);
}

function renderCovers(list) {
  const grid = document.createElement("div");
  grid.className = "grid";
  for (const b of list) {
    const t = document.createElement("button");
    t.className = "cover-tile";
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
    t.onclick = () => open(b);
    grid.append(t);
  }
  $("#case").replaceChildren(grid);
}

function render() {
  const list = filtered();
  $("#empty").hidden = list.length > 0;
  state.view === "shelf" ? renderShelves(list) : renderCovers(list);
}

function open(b) {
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
  history.replaceState(null, "", "#" + b.id);
  $("#card").showModal();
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
  const data = await (await fetch("data/books.json", { cache: "no-cache" })).json();
  state.books = data.books.map(prep);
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
  card.addEventListener("click", (e) => { if (e.target === card || e.target.hasAttribute("data-close")) card.close(); });
  card.addEventListener("close", () => history.replaceState(null, "", location.pathname));
  let rw, lastW = 0;
  new ResizeObserver(([e]) => {
    const w = Math.round(e.contentRect.width);
    if (w === lastW) return;
    lastW = w; clearTimeout(rw); rw = setTimeout(() => state.view === "shelf" && render(), 80);
  }).observe($("#case"));

  render();
  const pre = state.books.find((b) => "#" + b.id === location.hash);
  if (pre) open(pre);
}
main();
