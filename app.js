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
  const r = hash(b.id), r2 = hash(b.id + "h");
  b._color = b.color || CLOTH[Math.floor(r * CLOTH.length)];
  b._w = Math.round(26 + r * 18 + Math.min(b.title.length, 40) * 0.2);
  b._h = Math.round(162 + r2 * 46);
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

function spine(b) {
  const el = document.createElement("button");
  el.className = "spine " + b.formats.join(" ");
  el.style.cssText = `--c:${b._color};--t:${textOn(b._color)};--w:${b._w}px;--h:${b._h}px;--fs:${b._w < 32 ? 11 : 13}px`;
  el.title = `${b.title} — ${authorStr(b)}`;
  const st = document.createElement("span");
  st.className = "st";
  st.textContent = b.title;
  const sa = document.createElement("span");
  sa.className = "sa";
  sa.textContent = lastName(b).slice(0, 7);
  el.append(st, sa);
  el.onclick = () => open(b);
  return el;
}

function renderShelves(list) {
  const caseEl = $("#case");
  const inner = Math.min(caseEl.clientWidth, 1500) - 2 * 28 - 2 * 14; // case border + shelf padding
  let row = [], used = 0;
  const rows = [];
  for (const b of list) {
    if (used + b._w + 2 > inner && row.length) { rows.push(row); row = []; used = 0; }
    row.push(b); used += b._w + 2;
  }
  if (row.length) rows.push(row);
  const frag = document.createDocumentFragment();
  rows.forEach((r, i) => {
    const shelf = document.createElement("div");
    shelf.className = "shelf";
    const spines = r.map(spine);
    // last row: lean the final book on a bookend
    if (i === rows.length - 1) {
      if (spines.length > 1) spines[spines.length - 1].classList.add("lean");
      shelf.append(...spines);
      const end = document.createElement("div");
      end.className = "bookend";
      shelf.append(end);
    } else shelf.append(...spines);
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
