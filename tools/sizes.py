"""Physical size of each book: height, width, thickness, pages, binding.

Per field, the first source that has a value wins:
  manual    h_cm / w_cm / t_cm / pages / binding / trim in data/curated.json
            entries or data/overrides.json (keyed by id, slug or ISBN). An
            overrides entry may carry "source": "lookup" (a published spec) or
            "estimate" (the edition's usual trim size, unverified); it is used
            the same way but reported as what it is.
  photo     thickness from a real spine photo's aspect ratio
  lookup    Open Library / Google Books by ISBN, cached in data/sizes.json
  estimate  the usual size of the book's format, from binding, publisher,
            tags and the cover's shape, give or take 2.5 mm per book

data/sizes.json is tracked in git so every machine uses the same answers. A
key that has an answer is never queried again; failures are retried after 30
days. Lookups get one try, a 5 s timeout and 60 s in total per run.
"""
import hashlib
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

UA = {"User-Agent": "bookshelf-build/2.0"}
TIMEOUT = 5
BUDGET = 60
RETRY_DAYS = 30

# class -> (height, width) in cm
TRIM = {
    "mm": (17.5, 10.6),      # mass-market paperback
    "b": (19.8, 12.9),       # B-format
    "trade": (20.3, 13.3),
    "large": (22.9, 15.2),   # large trade
    "hc": (23.5, 15.5),      # hardcover
    "tech": (23.3, 17.8),    # technical / O'Reilly
    "oversize": (30.0, 23.0),
}
MM_PUBLISHERS = ("ace", "bantam", "baen", "daw", "del rey", "spectra", "tor books", "pocket", "signet", "harpertorch")
TECH_PUBLISHERS = ("o'reilly", "oreilly", "no starch", "manning", "apress", "packt", "pragmatic", "addison", "mit press")
TECH_TAGS = ("reference", "programming", "computers", "textbook")
SF_TAGS = ("sci-fi", "scifi", "science fiction", "fantasy")
SMALL_WORDS = ("a", "an", "the", "of", "with", "and", "to", "in", "for", "on", "at", "by", "from")
FIELDS = ("h_cm", "w_cm", "t_cm", "pages", "binding")
T_MIN, T_MAX = 0.4, 7.5   # cm: the thinnest and thickest spine the shelf draws


def h01(s, salt=""):
    """Deterministic 0..1 from a string: sha1(salt + s)."""
    return int(hashlib.sha1((salt + s).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def spine_title(title):
    """The short title printed on a spine: no subtitle, series or 'A Novel'."""
    t = re.split(r"[:(]", title)[0].strip() or title.strip()
    t = re.sub(r"\s+[-–—]\s+a novel\s*$", "", t, flags=re.I)
    t = re.sub(r",?\s+book\s+(\d+|one|two|three|four|five|six|seven|eight|nine|ten)\s*$", "", t, flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" ,;-")
    if len(t) > 34:
        t = t[:35].rsplit(" ", 1)[0].rstrip(" ,;-")
        while len(t.split()) > 1 and t.split()[-1].lower() in SMALL_WORDS:
            t = t.rsplit(" ", 1)[0].rstrip(" ,;-")
    return t


def norm_isbn(s):
    return re.sub(r"[^0-9Xx]", "", s or "").upper()


def lookup_key(b):
    isbn = norm_isbn(b.get("isbn"))
    if isbn:
        return "isbn:" + isbn
    last = (b["authors"][0].split() or [""])[-1] if b.get("authors") else ""
    return "title:" + slug(spine_title(b["title"])) + "|" + slug(last)


# ---- lookups ---------------------------------------------------------------

class _Budget:
    def __init__(self, seconds):
        self.end = time.monotonic() + seconds

    def left(self):
        return self.end - time.monotonic()


def _get(url, budget):
    if budget.left() <= 0.5:
        raise TimeoutError("lookup budget spent")
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=min(TIMEOUT, budget.left())) as r:
        return json.load(r)


def _binding(fmt):
    f = (fmt or "").lower()
    if "hard" in f or "library binding" in f or "cloth" in f:
        return "hardcover"
    if "mass market" in f:
        return "mass"
    if "paper" in f or "soft" in f:
        return "paperback"
    return None


def parse_dims(s):
    """'24 x 16 x 3.5 centimeters' / '9.3 x 6.2 x 1.3 inches' -> (h, w, t) in cm, or {}."""
    if not s:
        return {}
    nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", s)]
    if len(nums) < 2:
        return {}
    unit = 2.54 if re.search(r"inch|\bin\b|\"", s, re.I) else (0.1 if re.search(r"\bmm\b|millimet", s, re.I) else 1.0)
    v = sorted((n * unit for n in nums[:3]), reverse=True)
    return _sane({"h_cm": v[0], "w_cm": v[1], "t_cm": v[2] if len(v) > 2 else None})


def _sane(d):
    """Keep only believable values."""
    out = {}
    h, w, t, p = d.get("h_cm"), d.get("w_cm"), d.get("t_cm"), d.get("pages")
    if h and w and 15 <= h <= 36 and 9 <= w <= 28:
        out["h_cm"], out["w_cm"] = round(h, 1), round(w, 1)
        if t and 0.4 <= t <= 8:
            out["t_cm"] = round(t, 2)
    if p and p >= 40:
        out["pages"] = int(p)
    if d.get("binding"):
        out["binding"] = d["binding"]
    if d.get("publisher"):
        out["publisher"] = d["publisher"]
    return out


def _from_ol(e):
    d = parse_dims(e.get("physical_dimensions"))
    d["pages"] = e.get("number_of_pages") or 0
    d["binding"] = _binding(e.get("physical_format"))
    pubs = e.get("publishers") or []
    d["publisher"] = pubs[0] if pubs else ""
    return _sane(d)


def _fetch_isbn(isbn, budget):
    got, src, tried = {}, [], 0
    work = None
    try:
        e = _get(f"https://openlibrary.org/isbn/{urllib.parse.quote(isbn)}.json", budget)
        tried += 1
        got = _from_ol(e)
        src.append("openlibrary")
        work = (e.get("works") or [{}])[0].get("key")
    except urllib.error.HTTPError as err:
        if err.code == 404:
            tried += 1
        elif err.code in (429, 503):
            raise
    # another edition of the same work with the same length and binding, for missing dimensions
    if work and got.get("pages") and "h_cm" not in got:
        try:
            eds = _get(f"https://openlibrary.org{work}/editions.json?limit=60", budget).get("entries", [])
            best = None
            for ed in eds:
                c = _from_ol(ed)
                if "h_cm" not in c or "pages" not in c:
                    continue
                if abs(c["pages"] - got["pages"]) > 0.15 * got["pages"]:
                    continue
                if got.get("binding") and c.get("binding") and c["binding"] != got["binding"]:
                    continue
                score = ("t_cm" in c) * 2 + (c.get("binding") is not None) - abs(c["pages"] - got["pages"]) / got["pages"]
                if best is None or score > best[0]:
                    best = (score, c)
            if best:
                for k in ("h_cm", "w_cm", "t_cm", "binding"):
                    if k in best[1]:
                        got.setdefault(k, best[1][k])
                src.append("openlibrary-editions")
        except urllib.error.HTTPError:
            pass
    if "h_cm" not in got or "pages" not in got:
        try:
            items = _get(f"https://www.googleapis.com/books/v1/volumes?q=isbn:{urllib.parse.quote(isbn)}", budget).get("items", [])
            tried += 1
            if items:
                vi = items[0].get("volumeInfo", {})
                dm = vi.get("dimensions") or {}
                num = lambda s: float(re.findall(r"\d+(?:\.\d+)?", s or "0")[0])
                c = _sane({"h_cm": num(dm.get("height")), "w_cm": num(dm.get("width")), "t_cm": num(dm.get("thickness")),
                           "pages": vi.get("pageCount") or 0, "publisher": vi.get("publisher") or ""})
                if c:
                    for k, v in c.items():
                        got.setdefault(k, v)
                    src.append("googlebooks")
        except urllib.error.HTTPError:
            pass  # quota or outage: Open Library's answer stands
    return got, src, tried


def _fetch_title(b, budget):
    """No ISBN: a title search, used for the page count only."""
    q = urllib.parse.urlencode({
        "title": spine_title(b["title"]),
        "author": b["authors"][0] if b.get("authors") else "",
        "limit": 1, "fields": "key,number_of_pages_median",
    })
    docs = _get(f"https://openlibrary.org/search.json?{q}", budget).get("docs", [])
    p = docs[0].get("number_of_pages_median") if docs else 0
    return ({"pages": int(p)} if p and p >= 40 else {}), ["openlibrary-search"], 1


def lookup_all(books, cache, today=None):
    """Fill `cache` (the data/sizes.json dict) for books that have no answer yet."""
    today = today or date.today()
    budget = _Budget(BUDGET)
    for b in books:
        key = lookup_key(b)
        hit = cache.get(key)
        if hit and not hit.get("fail"):
            continue
        if hit and hit.get("retry_after", "") > today.isoformat():
            continue
        if budget.left() <= 1:
            print("size lookups: time budget spent, the rest wait for the next run")
            break
        try:
            if key.startswith("isbn:"):
                got, src, tried = _fetch_isbn(key[5:], budget)
            else:
                got, src, tried = _fetch_title(b, budget)
        except Exception as e:  # network trouble: no cache entry, try again next run
            print(f"size lookup skipped for {b['title']!r}: {e}")
            continue
        if not tried:
            continue
        if got:
            cache[key] = {**got, "src": "+".join(src), "fetched": today.isoformat()}
        else:
            cache[key] = {"fail": True, "retry_after": (today + timedelta(days=RETRY_DAYS)).isoformat()}


# ---- resolve ---------------------------------------------------------------

def trim_class(b, binding, cover_ar, publisher):
    """The format of a book whose height nobody has measured or catalogued.

    Only real signals decide: binding, publisher, genre tags and the cover's
    shape. With none of them a paperback is a plain trade paperback; nothing
    here is random."""
    pub = (publisher or b.get("publisher") or "").lower()
    tags = " ".join(b.get("tags") or []).lower()
    if binding == "hardcover":
        return "hc"
    if binding == "mass":
        return "mm"
    if any(p in pub for p in TECH_PUBLISHERS) or (cover_ar > 0.72 and any(t in tags for t in TECH_TAGS)):
        return "tech"
    sf, mm_pub = any(t in tags for t in SF_TAGS), any(p in pub for p in MM_PUBLISHERS)
    if (cover_ar < 0.615 and (sf or mm_pub)) or (cover_ar < 0.66 and sf and mm_pub):
        return "mm"
    if cover_ar > 0.72:
        return "tech"
    return "trade"


def class_of(h, w, binding):
    """Name the trim class of a known size (for books.json)."""
    if h > 27:
        return "oversize"
    if binding == "hardcover":
        return "hc"
    if h < 18.6:
        return "mm"
    if w / h > 0.72:
        return "tech"
    return "b" if h < 20.05 else ("trade" if h < 21.8 else "large")


def resolve(b, cover_ar, manual, looked, photo_ar=None, suspect_cover=False):
    """-> the `size` dict for books.json."""
    manual = manual or {}
    looked = {} if not looked or looked.get("fail") else looked
    if suspect_cover:
        cover_ar = 0.66      # not flat cover art: its shape says nothing about the book
    src = {}

    def pick(field):
        if manual.get(field):
            src[field] = (manual.get("sources") or {}).get(field) or manual.get("source", "manual")
            return manual[field]
        if looked.get(field):
            src[field] = "lookup"
            return looked[field]
        src[field] = "estimate"
        return None

    binding = pick("binding") or "paperback"
    pages = pick("pages")
    h, w, t = pick("h_cm"), pick("w_cm"), pick("t_cm")
    mass = binding == "mass"
    if mass:
        binding = "paperback"

    if h is None:
        cls = manual.get("trim") or trim_class(b, "mass" if mass else binding, cover_ar, looked.get("publisher"))
        h = TRIM[cls][0] + (h01(b["id"], "jh") - 0.5) * 0.5   # copies of one format differ by a few mm
    else:
        cls = manual.get("trim") or class_of(h, w or h * cover_ar, binding)
    if src["w_cm"] == "lookup" and (suspect_cover or abs(w / h - cover_ar) > 0.1 * cover_ar):
        pass                 # the catalogue's width stands when the cover file is a different shape
    elif src["w_cm"] != "manual":  # the cover is drawn at its own shape, never stretched
        w = h * cover_ar
    if pages is None:
        pages = round(240 + h01(b["id"], "pg") * 180)
    paper = pages * (0.0058 if cls == "mm" else 0.0052) + (0.5 if binding == "hardcover" else 0.12)
    if t is not None and not manual.get("t_cm") and src["t_cm"] == "lookup" and not 0.55 * paper <= t <= 1.8 * paper:
        t = None  # catalogue thickness that cannot be this many pages (often a shipping box)
    if photo_ar and src["t_cm"] != "manual":
        t, src["t_cm"] = h * photo_ar, "photo"
    elif t is None or (src["t_cm"] == "lookup" and src["pages"] == "manual"):
        t = paper
        src["t_cm"] = "estimate" if src["pages"] == "estimate" else src["pages"]
    t = min(max(t, T_MIN), T_MAX)

    source = src["h_cm"]
    if source == "estimate" and src["t_cm"] == "photo":
        source = "photo"
    return {
        "pages": int(pages),
        "binding": binding,
        "h_cm": round(h, 1),
        "w_cm": round(w, 1),
        "t_cm": round(t, 2),
        "measured": source != "estimate",
        "source": source,
        "t_source": src["t_cm"],
        "cls": cls,
    }
