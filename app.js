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
// Sort key for "Color": the spine colour that is drawn. Coloured spines run round the
// wheel from red; whites, greys and blacks have no hue, so they follow, light to dark.
function colorKey(hex) {
  const [r, g, b] = rgb(hex).map((v) => v / 255);
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn, l = (mx + mn) / 2;
  const sat = d ? d / (1 - Math.abs(2 * l - 1)) : 0;
  if (d < 0.1 || sat < 0.18 || l < 0.1 || l > 0.93) return 1000 + (1 - l) * 100;
  const h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  const deg = (h * 60 + 360 + 15) % 360;          // deep reds just below 360 stay with the reds
  return Math.floor(deg / 24) * 24 + (1 - l) * 23; // bands of one colour, each light to dark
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
    color: (a, b) => colorKey(a._color) - colorKey(b._color) || byAuthor(a, b),
  }[state.sort];
  return list.sort(by);
}

// ---- shelf layout -------------------------------------------------------
// All sizes are real centimetres. The case (its width, the centimetres one
// shelf holds, the px per cm) is chosen once per window width from the whole
// library, so it is a piece of furniture: a filter, a search or another sort
// order only changes which books stand on it and how many shelves are in use,
// never the size of the case or of a book. CSS turns cm into pixels from the
// case width, --fw (how much of it the frame takes) and --K (cm per shelf),
// so this code only decides which books go on which shelf and how each shelf
// ends: a lean, a pile, a face-out book, a bookend.
const GAP = 0.04;        // cm between neighbours
const MIN_PX = 12.4;     // no spine is drawn thinner than this
const STACK_N = 3;       // books in a pile
const TALL = 27;         // cm: taller books lie flat when there is room, so they do not set the shelf height
const END_W = 3.5;       // bookend: 1.2 cm upright + 2.2 cm foot
const FACE_GAP = 1.4;
// Ryan's LEGO on the shelves: General Motors cars and Star Wars models, at real size (cm)
const KNICK = {
  corvette:  { name: "LEGO Chevrolet Corvette", w: 16, h: 4.6 },
  camaro:    { name: "LEGO Chevrolet Camaro", w: 15, h: 4.8 },
  hummer:    { name: "LEGO GMC Hummer EV", w: 15, h: 7 },
  xwing:     { name: "LEGO X-wing", w: 11, h: 8.6 },
  tie:       { name: "LEGO TIE fighter", w: 9.6, h: 9 },
  astromech: { name: "LEGO astromech droid", w: 4.6, h: 7.4 },
  trooper:   { name: "LEGO stormtrooper minifigure", w: 2.2, h: 4.4 },
};
const KGAP = 0.9;                                    // cm between models
const SETS = [["corvette", "trooper"], ["xwing", "astromech"], ["camaro", "trooper"], ["tie"], ["hummer", "astromech"]];
const CARS = ["corvette", "camaro", "hummer"];
const setW = (ids) => ids.reduce((a, id) => a + KNICK[id].w + KGAP, 0) + 0.6;
// as much of a set as fits in `room` cm (models are dropped from the end of the set)
const fitSet = (ids, room) => { const out = ids.slice(); while (out.length && setW(out) > room) out.pop(); return out; };
const HEAD = 3.2;        // cm of air above the tallest book

// Split items into N contiguous shelves. `cost(r, i, j)` is the length of
// shelf r holding items i..j-1 including whatever it ends with (Infinity if it
// cannot). First find the smallest possible
// longest shelf, then, among those layouts, the one whose shelves are most
// evenly full.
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
          const v = score(f[r - 1][i], c, r);
          if (v < f[r][j]) { f[r][j] = v; arg[r][j] = i; }
        }
      }
    }
    return { best: f[N][n], arg };
  };
  const cutsOf = (arg) => {
    const cuts = [n];
    for (let r = N, j = n; r >= 1; r--) { j = arg[r][j]; cuts.unshift(j); }
    return cuts;
  };
  const a = run(cap, (prev, c) => Math.max(prev, c));
  if (a.best === Infinity) return null;
  const lim = a.best + 1e-6;
  const b = run(lim, (prev, c) => prev + (lim - Math.min(c, lim)) ** 2);
  return { cuts: cutsOf(b.best === Infinity ? a.arg : b.arg), longest: a.best };
}

// plan(list, W, usable)            -> the case for this window: { K, S, fw }
// plan(list, W, usable, box, pad)  -> `list` laid out on that case; pad is the
//                                     bay's side padding in cm (a leaning book reaches across it to the wall)
function plan(list, W, usableMax, box, pad = 0) {
  const S0 = clamp(10.5 + W / 250, 12.5, 16.5);  // px per cm before the case is fitted to the window
  const kWin = usableMax / S0;                    // cm a shelf as wide as the window would hold
  const kMax = box ? box.K : kWin, minT = MIN_PX / (box ? box.S : S0);
  const wide = kWin >= 50;                        // room for a pile of lying books
  const roomy = kWin >= 60;                       // and for one book standing face-out
  const all = list.map((b) => ({ b, t: Math.max(b._t, minT), h: b._h }));
  // a book too tall for the shelves lies flat under a small pile wherever a shelf is long enough for it
  // and a good row of upright books beside it
  const big = all.length >= 8 ? all.filter((it) => it.h > TALL && it.h + 22 <= kWin).sort((a, b) => b.h - a.h).slice(0, 2) : [];
  const items = big.length ? all.filter((it) => !big.includes(it)) : all;
  const n = items.length;
  const pre = [0];
  for (const it of items) pre.push(pre[pre.length - 1] + it.t + GAP);
  const total = pre[n];
  const bigLen = big.length ? big[0].h : 0;

  // what shelf r of N ends with, for books i..j-1
  // lvl 2: every device, plus room kept for a lean or a bookend where one is wanted;
  // 1: the devices without that room; 0: books only (a too-tall book still lies flat)
  let N = 1, lvl = 2;
  // the LEGO for shelf r, sized to the shelf: a full set on long shelves, one model on medium, a figure on short
  const setFor = (r) => {
    const set = SETS[r % SETS.length];
    return kMax >= 70 ? set : kMax >= 48 ? set.slice(0, 1) : [set.length > 1 ? set[1] : "trooper"];
  };
  const shape = (r, i, j) => {
    const last = r === N - 1;
    let end = j, face = -1, pop = 0, pileLen = 0, faceW = 0, spare = 0, lean = null;
    const similar = (k) => {                      // the k books before `end` are near enough in length to pile up
      let lo = Infinity, hi = 0;
      for (let x = end - k; x < end; x++) { lo = Math.min(lo, items[x].h); hi = Math.max(hi, items[x].h); }
      return hi - lo <= 5 ? hi : 0;
    };
    if (last) {
      if (lvl && roomy && j - i >= 6) { face = j - 1; end--; faceW = items[face].h * items[face].b._ar + FACE_GAP; }
      if (big.length) pop = Math.min(STACK_N - 1, Math.max(0, end - i - 4));
      else if (lvl && wide && end - i >= 8 + STACK_N && similar(STACK_N)) pop = STACK_N;
      if (pop || big.length) {
        let hi = bigLen;
        for (let x = end - pop; x < end; x++) hi = Math.max(hi, items[x].h);
        pileLen = hi + 0.6; end -= pop;
      } else if (face < 0) spare = END_W;        // room for a bookend
    } else if (lvl && roomy && N >= 5 && r % 3 === 1 && j - i >= 8 + STACK_N && similar(STACK_N)) {
      pop = STACK_N; pileLen = similar(STACK_N) + 0.6; end -= pop;
    } else if (r % 3 === 1 && r <= 6 && j - i > 3) {  // room for the end book to lean on the side wall
      lean = r % 2 ? "left" : "right";
      spare = 0.1 * items[lean === "left" ? i : j - 1].h;
    } else spare = setW(setFor(r));               // room for some LEGO
    const solid = pre[end] - pre[i] + (pileLen ? pileLen + 0.3 : 0) + faceW;
    return { end, face, pop, pileLen, lean, solid, used: solid + (lvl === 2 ? spare : 0) };
  };

  let cuts = null, K = kMax, S = box ? box.S : S0;
  const fit = () => {
    for (lvl = 2; lvl >= 0; lvl--) {   // the spare room, then the devices, are given up before another shelf is added
      const got = partition(n, N, (r, i, j) => shape(r, i, j).used, pre, kMax - 0.25);
      if (got) return got;
    }
    lvl = 0;
    return null;
  };
  if (box) {                           // the case is given: as few of its shelves as hold the books, evenly full
    const N0 = clamp(Math.ceil(total / kMax), 1, Math.max(n, 1));
    // one more shelf is worth it to keep the LEGO and the other touches
    for (N = N0; N <= Math.min(N0 + (W < 900 ? 2 : 1), n) && !cuts; N++) {
      lvl = 2;
      const got = partition(n, N, (r, i, j) => shape(r, i, j).used, pre, kMax - 0.25);
      if (got) cuts = got.cuts;
    }
    if (cuts) N--;
    else for (N = N0; ; N++) {
      const got = fit();
      if (got) { cuts = got.cuts; break; }
      if (N >= n) { cuts = Array.from({ length: n + 1 }, (_, i) => i); N = n; break; }
    }
  } else {                             // choose the case: as few shelves as fit the window, evenly full
    const nMin = W >= 900 ? Math.min(3, Math.floor(total / 34)) : W >= 600 ? Math.min(2, Math.floor(total / 36)) : 1;
    let longest = kMax - 0.25;
    for (N = clamp(Math.max(nMin, Math.ceil(total / kMax)), 1, Math.max(n, 1)); N < n; N++) {
      const got = fit();
      if (got) { longest = got.longest; break; }
    }
    // a little slack, so another sort order of the same books still fits the same number of shelves
    K = clamp((longest + 0.25) * 1.025, Math.min(kMax * 0.84, 36), kMax);
    // a case that is nearly full width is stretched to fill it (books up to 12% larger, 20% below 900 px);
    // otherwise the books keep their size and the case is narrower
    const grow = kMax / K <= (W < 900 ? 1.2 : 1.12) ? kMax / K : 1;
    const upH = Math.max(0, ...all.filter((it) => it.h <= TALL).map((it) => it.h));
    return { K, S: S0 * grow, upH, fw: Math.min(1, (K * S0 * grow + (W - usableMax)) / W) };
  }

  // shelf height comes from the whole library too; only a giant that has to stand makes its shelf taller
  const upH = Math.max(box.upH && Math.min(box.upH, TALL), ...items.filter((it) => it.h <= TALL).map((it) => it.h));
  const rows = [];
  for (let r = 0; r < N; r++) {
    const i = cuts[r], j = cuts[r + 1], sh = shape(r, i, j);
    const row = { up: items.slice(i, sh.end), stack: null, face: sh.face < 0 ? null : items[sh.face], want: sh.lean, lean: null, end: false,
      kset: r < N - 1 && !sh.lean && !sh.pileLen ? setFor(r) : null };
    if (sh.pileLen) {
      row.stack = items.slice(sh.end, sh.end + sh.pop).concat(r === N - 1 ? big : []).sort((a, b) => b.h - a.h || b.t - a.t);
    }
    row.left = K - sh.solid;
    rows.push(row);
  }
  // the devices were given up to fit this order on the shelves: if the last shelf still ends up
  // with room to spare, its last book is turned cover-out after all
  const lr = rows[N - 1];
  if (roomy && lr && !lr.face && lr.up.length >= 4) {
    const it = lr.up[lr.up.length - 1], more = it.h * it.b._ar + FACE_GAP - it.t - GAP;
    if (it.h <= TALL && lr.left - more >= 3) { lr.up.pop(); lr.face = it; lr.left -= more; }
  }

  // spend each shelf's leftover on purpose
  let leans = 0;
  // LEGO for a shelf with `room` cm free: no model twice in the case, and fill most of the gap
  const usedK = new Set();
  let usedCar = false;
  const pickSet = (room, ri) => {
    const all = [...SETS, ...Object.keys(KNICK).map((id) => [id])];
    const isCar = (ids) => ids.some((id) => CARS.includes(id));
    const wantCar = ri % 2 === 0 || !usedCar;          // GM car and Star Wars shelves take turns
    const order = all.map((_, i) => all[(i + ri * 3) % all.length])
      .sort((a, b) => (isCar(b) === wantCar) - (isCar(a) === wantCar));
    const fresh = order.filter((ids) => ids.every((id) => !usedK.has(id)) && setW(ids) <= room);
    const fits = fresh.length ? fresh : order.filter((ids) => setW(ids) <= room);
    if (!fits.length) return null;
    return fits.find((ids) => setW(ids) >= room * 0.55) || fits.reduce((a, b) => (setW(b) > setW(a) ? b : a));
  };
  const finish = (row, ri) => {
    const n = row.up.length;
    if (row.gap === undefined) {
      const extra = Math.min(row.left / Math.max(n, 1), 0.06); // a hair more air between books
      row.gap = GAP + extra;
      row.left -= extra * n;
    }
    if (row.kset && !row.knicks) {                 // LEGO first, where this shelf was meant to hold some
      const ks = pickSet(row.left, ri);
      if (ks) {
        row.knicks = ks; row.kside = ri % 2 ? "left" : "right"; row.left -= setW(ks);
        ks.forEach((id) => { usedK.add(id); if (CARS.includes(id)) usedCar = true; });
        return;
      }
    }
    if (row.stack || row.face || !n || row.lean || row.end) return;
    const side = row.want || (leans % 2 ? "left" : "right");
    const it = side === "left" ? row.up[0] : row.up[n - 1];
    const isLast = ri === rows.length - 1;
    if (isLast && row.left >= END_W) row.end = true;          // bookend, flush against the last book
    else if (row.left > 0.5 && row.left + pad < 0.22 * it.h && n > 3 && leans < 3 && it.h <= upH) {
        // its top corner comes to rest on the side wall of the case, across the bay's padding
      row.lean = { side, id: it.b.id, deg: Math.asin(Math.min(0.5, (row.left + pad) * 0.985 / it.h)) * 180 / Math.PI, left: row.left };
      leans++;
    } else if (row.left >= END_W) row.end = true;
  };
  rows.forEach((row, ri) => { if (row.want) finish(row, ri); });
  rows.forEach(finish);
  // one object: on the free end of an oversize book at the bottom of a pile, or in the space left on the last shelf
  const lastRow = rows[rows.length - 1];
  // a figure stands on the pile; a GM car parks in the room left on the last shelf
  const pileRow = rows.find((row) => row.stack && row.stack.length);
  if (pileRow) {
    const top = pileRow.stack.reduce((a, it) => a + it.t, 0), len = pileRow.stack[pileRow.stack.length - 1].h;
    const fig = ["astromech", "trooper"].sort((a, b) => usedK.has(a) - usedK.has(b)).find((id) => KNICK[id].w + 1 <= len);
    if (fig) pileRow.obj = { ids: [fig], x: Math.max(0.4, len * 0.62 - KNICK[fig].w / 2), y: top };
  }
  const room = lastRow.left - (lastRow.end ? END_W : 0);
  const car = [...CARS.filter((id) => !usedK.has(id)), ...CARS].map((id) => [id]).find((ids) => setW(ids) + 0.4 <= room);
  if (rows.length > 1 && car) { lastRow.car = car; lastRow.left -= setW(car); }

  rows.forEach((row) => {
    const pileH = row.stack ? row.stack.reduce((a, it) => a + it.t, 0) : 0;
    const tallest = Math.max(pileH, row.face ? row.face.h : 0, ...row.up.map((it) => it.h));
    row.bayh = Math.max(upH + HEAD, tallest + 2);   // every shelf the same height unless a giant has to stand
    row.sig = [row.up, row.stack || [], row.face ? [row.face] : []].map((l) => l.map((it) => it.b.id).join(",")).join("|") +
      "|" + (row.end ? "e" : "") + (row.obj ? "o" + row.obj.ids + row.obj.x.toFixed(1) + "," + row.obj.y.toFixed(1) : "") +
      "|" + (row.knicks || []).join(",") + (row.kside || "") + "|" + (row.car || []).join(",");
  });
  return { K, S, rows, fw: box.fw };
}

function knickEl(id) {
  const k = KNICK[id];
  const el = document.createElement("div");
  el.className = "knick k-" + id;
  el.title = k.name;
  el.setAttribute("role", "img");
  el.setAttribute("aria-label", k.name);
  el.style.setProperty("--kw", k.w);
  el.style.setProperty("--kh", k.h);
  return el;
}
function knickGroup(ids) {
  const g = document.createElement("div");
  g.className = "knicks";
  for (const id of ids) g.append(knickEl(id));
  return g;
}

// The case for a window width: planned once from the whole library, whatever is filtered or sorted.
let caseKey = "", caseBox = null;
function caseFor(W, usable) {
  const key = W + "|" + usable.toFixed(1) + "|" + state.books.length;
  if (key !== caseKey) { caseKey = key; caseBox = plan(state.books, W, usable); }
  return caseBox;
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
  const usable = W - chrome;
  if (!(usable > 40)) { if (probe.classList.contains("probe")) probe.remove(); return; }

  const box = caseFor(W, usable);
  const p = plan(list, W, usable, box, parseFloat(getComputedStyle(probe).paddingLeft) / box.S);
  document.documentElement.style.setProperty("--topw", Math.round(p.fw * W) + "px");
  if (probe.classList.contains("probe")) probe.remove();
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
      if (row.obj) {                                   // figure on top of the pile
        const o = knickEl(row.obj.ids[0]);
        o.classList.add("on-pile");
        o.style.setProperty("--ox", row.obj.x.toFixed(2));
        o.style.setProperty("--oy", row.obj.y.toFixed(2));
        r.lastChild.append(o);
      }
      if (row.face) r.append(bookEl(row.face.b));
      if (row.knicks) {
        const g = knickGroup(row.knicks);
        if (row.kside === "left") r.prepend(g); else r.append(g);
      }
      if (row.end) r.append(Object.assign(document.createElement("div"), { className: "end" }));
      if (row.car) r.append(knickGroup(row.car));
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
  if (lying) {                                             // float the cover above the whole pile, hiding none of it
    const pile = (el.closest(".stack") || el).getBoundingClientRect();
    h = clamp(sw, 150, 300); cw = h * b._ar; w = cw;
    x = r.left + (r.width - cw) / 2; y = pile.top - h - 10;
    if (y < 8) y = Math.min(pile.bottom + 10, innerHeight - h - 8);
  } else {
    w = sw; h = sh; cw = h * b._ar;
    x = r.left + (r.width - sw) / 2; y = r.bottom - sh;
    if (flat) { x = r.right + 6; w = cw; }
  }
  const reach = flat ? cw : sw + cw * 0.98;                // how far right the cover gets
  // the cover opens to the left instead when it would swing through the side of the case (or off the
  // window), so the book stays in its own slot and inside the furniture
  const bay = (el.closest(".bay") || $("#case")).getBoundingClientRect();
  const roomR = Math.min(innerWidth - 8, bay.right) - (x + reach), roomL = x - cw * 0.98 - Math.max(8, bay.left);
  const flip = !flat && roomR < 0 && roomL > roomR && x - cw * 0.98 >= 8;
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
  // (a tap on the pulled-out cover also takes focus off the book: touch is dismissed by the pointerdown above instead)
  caseEl.addEventListener("focusout", (e) => { if (pull.pointer === "mouse" && bk(e) && pull.id === e.target.dataset.id) hidePull(); });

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
    raf = requestAnimationFrame(() => {
      hidePull();
      if (state.view === "shelf") renderShelves(lastList);
      else document.documentElement.style.removeProperty("--topw");   // the case it was measured from is not on screen
    });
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
  for (const b of state.books) for (const old of b.aliases || []) if (!state.byId.has(old)) state.byId.set(old, b); // links to a renamed book
  const n = (f) => state.books.filter(f).length;
  const span = (txt, cls) => Object.assign(document.createElement("span"), { textContent: txt, className: cls || "" });
  $("#stats").replaceChildren(   // the middle part is dropped on narrow phones, so the line never cuts off mid-word
    span(`${state.books.length} books`),
    span(` · ${n((b) => b.formats.includes("ebook"))} ebooks · ${n((b) => b.formats.includes("physical"))} on paper`, "more"),
    span(` · ${n((b) => b.status === "completed")} read`));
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
