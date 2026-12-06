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
// All sizes are real centimetres, drawn at a scale (px per cm) that depends
// only on the window, so books never change size when a filter is clicked:
// fewer books make a narrower case or fewer shelves instead. CSS turns cm
// into pixels from the case width, --fw (how much of it the frame takes) and
// --K (cm per shelf), so this code only decides which books go on which shelf
// and how each shelf ends: a lean, a pile, a face-out book, a bookend.
const GAP = 0.04;        // cm between neighbours
const MIN_PX = 12.4;     // no spine is drawn thinner than this
const STACK_N = 3;       // books in a pile
const TALL = 27;         // cm: taller books lie flat when there is room, so they do not set the shelf height
const END_W = 3.5;       // bookend: 1.2 cm upright + 2.2 cm foot
const FACE_GAP = 1.4;
const OBJ_W = 7.6;       // the vase
const HEAD = 3.2;        // cm of air above the tallest book

// Split items into N contiguous shelves. `cost(r, i, j)` is the length of
// shelf r holding items i..j-1 including whatever it ends with (Infinity if it
// cannot). First find the smallest possible longest shelf, then, among those
// layouts, the one whose shelves are most evenly full.
function partition(n, N, cost, pre, cap) {
  const run = (limit, score) => {
    const f = Array.from({ length: N + 1 }, () => new Float64Array(n + 1).fill(Infinity));
    const arg = Array.from({ length: N + 1 }, () => new Int32Array(n + 1));
    f[0][0] = 0;
    for (let r = 1; r <= N; r++) {
      for (let j = r; j <= n - (N - r); j++) {
        for (let i = j - 1; i >= r - 1; i--) {
          if (pre[j] - pre[i] > limit && i < j - 1) break;   // only gets longer as i moves left
          if (f[r - 1][i] === Infinity) continue;
          const c = cost(r - 1, i, j);
          if (c > limit && j - i > 1) continue;
          const v = score(f[r - 1][i], c);
          if (v < f[r][j]) { f[r][j] = v; arg[r][j] = i; }
        }
      }
    }
    return { best: f[N][n], arg };
  };
  const a = run(cap, (prev, c) => Math.max(prev, c));
  if (a.best === Infinity) return null;
  const lim = a.best + 1e-6;
  const b = run(lim, (prev, c) => prev + (lim - Math.min(c, lim)) ** 2);
  const arg = b.best === Infinity ? a.arg : b.arg;
  const cuts = [n];
  for (let r = N, j = n; r >= 1; r--) { j = arg[r][j]; cuts.unshift(j); }
  return { cuts, longest: a.best };
}

function plan(list, W, usableMax) {
  const S = clamp(10.5 + W / 250, 12.5, 16.5);   // px per cm
  const kMax = usableMax / S, minT = MIN_PX / S;
  const wide = kMax >= 50;                        // room for a pile of lying books
  const roomy = kMax >= 60;                       // and for one book standing face-out
  const all = list.map((b) => ({ b, t: Math.max(b._t, minT), h: b._h }));
  const big = roomy && all.length >= 8 ? all.filter((it) => it.h > TALL).sort((a, b) => b.h - a.h).slice(0, 2) : [];
  const items = big.length ? all.filter((it) => !big.includes(it)) : all;
  const n = items.length;
  const pre = [0];
  for (const it of items) pre.push(pre[pre.length - 1] + it.t + GAP);
  const total = pre[n];
  const bigLen = big.length ? big[0].h : 0;

  // what shelf r of N ends with, for books i..j-1
  let N = 1, airy = true;   // airy: leave room for a lean or a bookend where one is wanted
  const shape = (r, i, j) => {
    const last = r === N - 1;
    let end = j, face = -1, pop = 0, pileLen = 0, faceW = 0, spare = 0, lean = null;
    const similar = (k) => {                      // the k books before `end` are near enough in length to pile up
      let lo = Infinity, hi = 0;
      for (let x = end - k; x < end; x++) { lo = Math.min(lo, items[x].h); hi = Math.max(hi, items[x].h); }
      return hi - lo <= 5 ? hi : 0;
    };
    if (last) {
      if (roomy && j - i >= 12) { face = j - 1; end--; faceW = items[face].h * items[face].b._ar + FACE_GAP; }
      if (big.length) pop = Math.min(STACK_N - 1, Math.max(0, end - i - 4));
      else if (wide && end - i >= 8 + STACK_N && similar(STACK_N)) pop = STACK_N;
      if (pop || big.length) {
        let hi = bigLen;
        for (let x = end - pop; x < end; x++) hi = Math.max(hi, items[x].h);
        pileLen = hi + 0.6; end -= pop;
      } else if (face < 0) spare = END_W;        // room for a bookend
    } else if (roomy && N >= 5 && r % 3 === 1 && j - i >= 8 + STACK_N && similar(STACK_N)) {
      pop = STACK_N; pileLen = similar(STACK_N) + 0.6; end -= pop;
    } else if (r % 3 === 0 && r <= 6 && j - i > 3) {  // room for the end book to lean on the side wall
      lean = r % 2 ? "left" : "right";
      spare = 0.15 * items[lean === "left" ? i : j - 1].h;
    }
    const solid = pre[end] - pre[i] + (pileLen ? pileLen + 0.3 : 0) + faceW;
    return { end, face, pop, pileLen, lean, solid, used: solid + (airy ? spare : 0) };
  };

  const nMin = W >= 900 ? Math.min(3, Math.floor(total / 34)) : W >= 600 ? Math.min(2, Math.floor(total / 36)) : 1;
  let cuts = null, longest = 0;
  for (N = clamp(Math.max(nMin, Math.ceil(total / kMax)), 1, Math.max(n, 1)); ; N++) {
    let got = null;
    for (const a of [true, false]) {   // the spare room is given up before another shelf is added
      airy = a;
      got = partition(n, N, (r, i, j) => shape(r, i, j).used, pre, kMax - 0.25);
      if (got) break;
    }
    if (got) { cuts = got.cuts; longest = got.longest; break; }
    if (N >= n) { cuts = Array.from({ length: n + 1 }, (_, i) => i); longest = kMax - 0.25; N = n; break; }
  }
  // a case that is nearly full width is stretched to fill it (books up to 12% larger, 20% on a phone);
  // otherwise the books keep their size and the case is narrower
  const K = clamp(longest + 0.25, Math.min(kMax * 0.84, 36), kMax);
  const grow = kMax / K <= (W < 600 ? 1.2 : 1.12) ? kMax / K : 1;

  const upH = Math.max(0, ...items.filter((it) => it.h <= TALL).map((it) => it.h));
  const rows = [];
  for (let r = 0; r < N; r++) {
    const i = cuts[r], j = cuts[r + 1], sh = shape(r, i, j);
    const row = { up: items.slice(i, sh.end), stack: null, face: sh.face < 0 ? null : items[sh.face], want: sh.lean, lean: null, end: false };
    if (sh.pileLen) {
      row.stack = items.slice(sh.end, sh.end + sh.pop).concat(r === N - 1 ? big : []).sort((a, b) => b.h - a.h || b.t - a.t);
    }
    row.left = K - sh.solid;
    rows.push(row);
  }

  // spend each shelf's leftover on purpose
  let leans = 0;
  const finish = (row, ri) => {
    const n = row.up.length;
    if (row.gap === undefined) {
      const extra = Math.min(row.left / Math.max(n, 1), 0.06); // a hair more air between books
      row.gap = GAP + extra;
      row.left -= extra * n;
    }
    if (row.stack || row.face || !n || row.lean || row.end) return;
    const side = row.want || (leans % 2 ? "left" : "right");
    const it = side === "left" ? row.up[0] : row.up[n - 1];
    const isLast = ri === rows.length - 1;
    if (isLast && row.left >= END_W) row.end = true;          // bookend, flush against the last book
    else if (row.left > 0.5 && row.left < 0.32 * it.h && n > 3 && leans < 3 && it.h <= upH) {
      // the end book leans on the side wall; just short of touching, so rounding never pushes a corner into it
      row.lean = { side, id: it.b.id, deg: Math.asin(row.left * 0.96 / it.h) * 180 / Math.PI, left: row.left };
      leans++;
    } else if (row.left >= END_W && row.left >= 0.32 * it.h) row.end = true;
  };
  rows.forEach((row, ri) => { if (row.want) finish(row, ri); });
  rows.forEach(finish);
  // one object: on the free end of an oversize book at the bottom of a pile, or in the space left on the last shelf
  const lastRow = rows[rows.length - 1];
  const pileRow = rows.find((row) => row.stack && row.stack.length > 1 && row.stack[0].h - row.stack[1].h >= OBJ_W + 2.4);
  if (pileRow) pileRow.obj = { x: pileRow.stack[1].h + 0.5 + (pileRow.stack[0].h - pileRow.stack[1].h - OBJ_W) * 0.55, y: pileRow.stack[0].t };
  else if (wide && rows.length > 1 && lastRow.left - (lastRow.end ? END_W : 0) >= OBJ_W + 2.5) lastRow.obj = { x: 0, y: 0 };

  rows.forEach((row) => {
    const pileH = row.stack ? row.stack.reduce((a, it) => a + it.t, 0) : 0;
    const tallest = Math.max(pileH, row.face ? row.face.h : 0, ...row.up.map((it) => it.h));
    row.bayh = Math.max(upH + HEAD, tallest + 2);   // every shelf the same height unless a giant has to stand
    row.sig = [row.up, row.stack || [], row.face ? [row.face] : []].map((l) => l.map((it) => it.b.id).join(",")).join("|") +
      "|" + (row.end ? "e" : "") + (row.obj ? "o" + row.obj.x.toFixed(1) + "," + row.obj.y.toFixed(1) : "");
  });
  return { K, S: S * grow, rows, fw: Math.min(1, (K * S * grow + (W - usableMax)) / W) };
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
  el.style.setProperty("--ar", b._ar);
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
    caseEl.replaceChildren(frame);
    lastSig = "";
  }
  lastList = list;
  if (!list.length) { caseEl.hidden = true; return; }
  caseEl.hidden = false;

  // the frame's and bays' padding come from CSS: read them, do not repeat their numbers here
  const W = caseEl.clientWidth;
  const probe = frame.querySelector(".bay") || frame.appendChild(Object.assign(document.createElement("div"), { className: "bay probe" }));
  const chrome = 2 * parseFloat(getComputedStyle(frame).paddingLeft) + 2 * parseFloat(getComputedStyle(probe).paddingLeft);
  if (probe.classList.contains("probe")) probe.remove();
  const usable = W - chrome;
  if (!(usable > 40)) return;

  const p = plan(list, W, usable);
  const sig = p.rows.map((r) => r.sig).join("/");
  caseEl.style.setProperty("--fw", p.fw.toFixed(5));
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
      const vase = () => {
        const o = Object.assign(document.createElement("div"), { className: "obj" });
        o.style.setProperty("--ox", row.obj.x.toFixed(2));
        o.style.setProperty("--oy", row.obj.y.toFixed(2));
        return o;
      };
      if (row.obj && row.obj.y) r.lastChild.append(vase());
      if (row.face) r.append(bookEl(row.face.b));
      if (row.end) r.append(Object.assign(document.createElement("div"), { className: "end" }));
      if (row.obj && !row.obj.y) r.append(vase());
      bay.append(r);
      const plank = document.createElement("div"); plank.className = "plank";
      frag.append(bay, plank);
    }
    frag.append(Object.assign(document.createElement("div"), { className: "vig" }), Object.assign(document.createElement("div"), { className: "vig2" }));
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
    const set = (it, kind, i) => {
      const b = it.b, el = els.get(b.id), lying = kind === "lying";
      let cls = "bk" + (b._hard ? " hc" : "") + (b.spine_src === "photo" ? " photo" : "") + (kind ? " " + kind : "");
      let rot = "0deg", ml = "0";
      if (!kind && row.lean && row.lean.id === b.id) {
        cls += " lean" + (row.lean.side === "left" ? " left" : "");
        rot = (row.lean.side === "left" ? -row.lean.deg : row.lean.deg).toFixed(2) + "deg";
        if (row.lean.side === "left") ml = row.lean.left.toFixed(2);
      } else if (!kind && i > 0 && i < row.up.length - 1 && hash(b.id + "wob") < 0.1) {
        rot = (hash(b.id + "rot") * 0.8 - 0.4).toFixed(2) + "deg"; // a few books never stand quite straight
      }
      if (kind === "face" && b.cover && !el.querySelector(".fc")) { // the one book shown cover-out
        const img = Object.assign(document.createElement("img"), { className: "fc", alt: "", loading: "lazy", decoding: "async" });
        img.src = b.cover;
        el.firstChild.append(img);
      }
      if (el.classList.contains("on")) cls += " on" + (el.classList.contains("flat") ? " flat" : "");
      el.className = cls;
      el.style.setProperty("--t", it.t.toFixed(3));
      el.style.setProperty("--h", it.h);
      el.style.setProperty("--rot", rot);
      el.style.setProperty("--ml", ml);
      // books in a pile are squared up at the spine end, give or take a few millimetres
      el.style.setProperty("--off", lying && i ? (hash(b.id + "off") * Math.min(0.5, row.stack[0].h - it.h)).toFixed(2) : "0");
      if (el.tabIndex === 0) tabbable = el;
    };
    row.up.forEach((it, i) => set(it, "", i));
    if (row.stack) row.stack.forEach((it, i) => set(it, "lying", i));
    if (row.face) set(row.face, "face", 0);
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
    box.style.aspectRatio = b.cover ? String(b._ar) : "";
    if (b.cover) {
      const img = document.createElement("img");
      img.loading = "lazy";
      img.src = b.cover;
      img.alt = b.title;
      box.append(img);
    } else {
      box.textContent = b.title;
      box.classList.add("noimg");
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
  if (!b || state.view !== "shelf" || el.classList.contains("face")) return; // a face-out book already shows its cover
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
  // near the right edge the cover opens to the left instead, so the book stays in its own slot
  const flip = !flat && x + reach > innerWidth - 8 && x - cw * 0.98 >= 8;
  if (!flip) x = Math.max(8 - (flat ? 0 : sw), Math.min(x, innerWidth - 8 - reach));
  P.hidden = false;
  P.className = (flat ? "flat " : "") + (flip ? "flip " : "") + (pull.pointer === "mouse" ? "" : "touch");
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
  cap.style.setProperty("--capx", (clamp(flip ? x + sw - capW : x, 8, Math.max(8, innerWidth - 8 - capW)) - x) + "px");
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
    if (touch && el.matches(".bk:not(.face)") && pull.id !== b.id) { showPull(el); return; }
    hidePull();
    openCard(b);
  });
  pull.el.addEventListener("click", () => { // touch: tapping the pulled-out cover opens it too
    const b = state.byId.get(pull.id);
    if (b) { hidePull(); openCard(b); }
  });
  // the pull-out is fixed to the window: when the page moves under it, put it away, and bring it
  // back for the book under the mouse or the keyboard focus once the scrolling stops
  let scrollT = 0;
  addEventListener("scroll", () => {
    clearTimeout(scrollT);
    if (pull.id === null) return;
    const touch = pull.pointer !== "mouse";
    hidePull();
    if (touch) return;
    scrollT = setTimeout(() => {
      const el = caseEl.querySelector(".bk:hover") || caseEl.querySelector(".bk:focus-visible");
      if (el && !$("#card").open) showPull(el);
    }, 140);
  }, { passive: true });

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

// A filter is a row of buttons on wide screens and a <select> on phones; both drive state[key].
function seg(id, key, count) {
  const box = $(id), sel = $(id + "-s");
  const pick = (v) => {
    state[key] = v;
    box.querySelectorAll("button").forEach((x) => x.classList.toggle("on", x.dataset.v === v));
    if (sel) sel.value = v;
    render();
  };
  box.addEventListener("click", (e) => { const btn = e.target.closest("button"); if (btn && !btn.disabled) pick(btn.dataset.v); });
  if (sel) sel.addEventListener("change", () => pick(sel.value));
  if (count) { // a choice that matches no book at all is greyed out
    const off = (v) => v !== "" && !count(v);
    box.querySelectorAll("button").forEach((x) => { x.disabled = off(x.dataset.v); if (x.disabled) x.title = "No books"; });
    if (sel) [...sel.options].forEach((o) => { o.disabled = off(o.value); });
  }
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

  seg("#fmt", "fmt", (v) => n((b) => b.formats.includes(v)));
  seg("#status", "status", (v) => n((b) => b.status === v));
  seg("#view", "view");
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
