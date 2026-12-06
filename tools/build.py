"""Build data/books.json, covers/ and spines/ from a Calibre library + data/curated.json.

usage: python3 tools/build.py [--calibre DIR] [--appdb FILE] [--repo DIR] [--offline] [--nightly]

--calibre   a (partial) copy of the Calibre library: metadata.db plus each
            book's folder with cover.jpg. Omit to keep the Calibre books from
            the last sync (the normal way to run it on the laptop).
--appdb     Calibre-Web's app.db, for read status (book_read_link).
--offline   skip cover downloads and size lookups.
--nightly   for the unattended job: a spine photo that cannot be used is
            reported and skipped (the generated spine stays) instead of
            stopping the build, and photo originals are never rewritten.

Everything derived is committed and depends only on committed inputs, so the
laptop and the nightly server produce the same files:
  covers/<id>.jpg      written once, then the source of colour and spine
  data/sizes.json      size lookups (never asked twice)
  data/manifest.json   per book: cover hash, colour, spine hash. A spine is
                       re-rendered only when its hash changes.
  data/overrides.json  measured sizes / spine tweaks, keyed by id, slug or ISBN
  data/spine-style.json  hand-set spine typeface and colours per book
  photo-spines/        photos of real spines; one of these replaces the
                       generated spine (see photo-spines/README.md)
"""
import argparse
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import urllib.request
from datetime import date
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bookmatch  # noqa: E402
import sizes  # noqa: E402
import spinegen  # noqa: E402

COVER_MAX = (360, 540)
PHOTO_VERSION = "4"    # bump to re-process every spine photo
PHOTO_KEEP = 2000      # px on the long side kept of an original in photo-spines/
PHOTO_EXT = (".jpg", ".jpeg", ".png", ".webp")
MANUAL_KEYS = ("h_cm", "w_cm", "t_cm", "pages", "binding", "trim")
DERIVED = ("cover", "cover_ar", "color", "size", "spine", "spine_src", "spine_w", "spine_bg", "spine_fg", "files")


def norm_title(t, subtitle=False):
    t = t.lower() if subtitle else t.lower().split(":")[0]
    t = re.sub(r"^(the|a|an)\s+", "", t.strip())
    return re.sub(r"[^a-z0-9]", "", t)


def last_name(authors):
    if not authors:
        return ""
    a = authors[0]
    if "," in a:  # "Stephenson, Neal"
        a = a.split(",")[0]
    else:
        a = a.split()[-1] if a.split() else a
    return re.sub(r"[^a-z]", "", a.lower())


def match_key(title, authors, subtitle=False):
    return norm_title(title, subtitle) + "|" + last_name(authors)


def strip_html(s, limit=900):
    if not s:
        return ""
    s = re.sub(r"<(br|/p|/div)\s*/?>", "\n", s, flags=re.I)
    s = html.unescape(re.sub(r"<[^>]+>", "", s))
    s = re.sub(r"\n\s*\n+", "\n\n", s).strip()
    if len(s) > limit:
        s = s[:limit].rsplit(" ", 1)[0] + "…"
    return s


def spine_color(img):
    """Most common reasonably-saturated color of the cover, as hex."""
    small = img.convert("RGB").resize((48, 72))
    q = small.quantize(colors=6, method=Image.Quantize.MEDIANCUT)
    pal = q.getpalette()
    best, best_score = None, -1
    for count, idx in sorted(q.getcolors(), reverse=True):
        r, g, b = pal[idx * 3: idx * 3 + 3]
        mx, mn = max(r, g, b), min(r, g, b)
        sat = (mx - mn) / mx if mx else 0
        light = (mx + mn) / 2
        # prefer frequent, not paper-white, a little saturated
        score = count * (0.35 + sat) * (0.25 if light > 235 else 1)
        if score > best_score:
            best, best_score = (r, g, b), score
    return "#%02x%02x%02x" % best


def cover_problem(im):
    """Why a cover file is probably not flat front-cover art, or ''.

    Retailer "packshots" (the book photographed at an angle on white) have a
    pure white margin all round and an odd shape; real white covers keep a
    book's shape."""
    ar = im.width / im.height
    if 0.58 <= ar <= 0.80:
        return ""
    px = im.convert("RGB").resize((90, 90)).load()
    edge = [px[x, y] for x in range(90) for y in (0, 1, 88, 89)] + [px[x, y] for y in range(90) for x in (0, 1, 88, 89)]
    white = sum(1 for c in edge if min(c) > 243) / len(edge)
    return f"white margin all round and shape {ar:.2f} (a product photo, not the flat cover?)" if white > 0.97 else ""


def save_cover(img, dest):
    img = img.convert("RGB")
    img.thumbnail(COVER_MAX)
    img.save(dest, "JPEG", quality=82, optimize=True, progressive=True)


def calibre_books(lib, appdb):
    db = sqlite3.connect(f"file:{lib / 'metadata.db'}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row

    def many(sql):
        out = {}
        for book, val in db.execute(sql):
            out.setdefault(book, []).append(val)
        return out

    authors = many("SELECT l.book, a.name FROM books_authors_link l JOIN authors a ON a.id=l.author ORDER BY l.id")
    tags = many("SELECT l.book, t.name FROM books_tags_link l JOIN tags t ON t.id=l.tag")
    series = dict(db.execute("SELECT l.book, s.name FROM books_series_link l JOIN series s ON s.id=l.series"))
    pubs = dict(db.execute("SELECT l.book, p.name FROM books_publishers_link l JOIN publishers p ON p.id=l.publisher"))
    rating = dict(db.execute("SELECT l.book, r.rating FROM books_ratings_link l JOIN ratings r ON r.id=l.rating"))
    comments = dict(db.execute("SELECT book, text FROM comments"))
    isbn = dict(db.execute("SELECT book, val FROM identifiers WHERE type='isbn'"))

    read = {}
    if appdb and appdb.exists():
        a = sqlite3.connect(f"file:{appdb}?mode=ro", uri=True)
        # read_status: 0 unread, 1 finished, 2 in progress. Several users: most-advanced wins.
        rank = {1: 2, 2: 1, 0: 0}
        for book, st in a.execute("SELECT book_id, read_status FROM book_read_link"):
            if rank.get(st, 0) > rank.get(read.get(book, 0), 0):
                read[book] = st

    out = []
    for r in db.execute("SELECT id, title, path, has_cover, pubdate, timestamp, series_index FROM books"):
        bid = r["id"]
        year = r["pubdate"][:4] if r["pubdate"] and not r["pubdate"].startswith("0101") else ""
        out.append({
            "id": f"c{bid}",
            "title": r["title"],
            "authors": authors.get(bid, ["Unknown"]),
            "series": series.get(bid, ""),
            "series_index": r["series_index"] if bid in series else None,
            "formats": ["ebook"],
            "status": {1: "completed", 2: "reading"}.get(read.get(bid), "unread"),
            "rating": round((rating.get(bid) or 0) / 2),
            "note": "",
            "description": strip_html(comments.get(bid)),
            "tags": sorted(tags.get(bid, [])),
            "publisher": pubs.get(bid, ""),
            "year": year,
            "added": (r["timestamp"] or "")[:10],
            "isbn": isbn.get(bid, ""),
            "link": "",
            "_cover_src": lib / r["path"] / "cover.jpg" if r["has_cover"] else None,
        })
    return out


def curated_books(path):
    out = []
    for b in json.load(open(path))["books"]:
        key = match_key(b["title"], b["authors"], subtitle=True)
        out.append({
            "id": "k" + hashlib.sha1(key.encode()).hexdigest()[:10],
            "title": b["title"],
            "authors": b["authors"],
            "series": b.get("series", ""),
            "series_index": b.get("series_index"),
            "formats": b.get("formats") or ["physical"],
            "status": b.get("status", "unread"),
            "rating": b.get("rating", 0),
            "note": b.get("note", ""),
            "description": "",
            "tags": [b["genre"]] if b.get("genre") else [],
            "publisher": "",
            "year": "",
            "added": "",
            "isbn": b.get("isbn", ""),
            "link": b.get("link", ""),
            "aliases": b.get("old_ids") or [],     # ids this book had before a rename: old links keep working
            "_cover_url": b.get("cover_url") or None,
            "_manual": {k: b[k] for k in MANUAL_KEYS if b.get(k)},
            "_spine": b.get("spine") or {},
        })
    return out


def b_taken(b):
    return b.get("_taken", False)


def title_variants(title):
    """Keys a Calibre title may be listed under: full, pre-colon, without
    "(...)" parts, and each parenthetical (e.g. "We Are Legion (We Are Bob)")."""
    out = {norm_title(title, True), norm_title(title)}
    bare = re.sub(r"\([^)]*\)", "", title)
    out |= {norm_title(bare, True), norm_title(bare)}
    out |= {norm_title(p) for p in re.findall(r"\(([^)]*)\)", title)}
    return {v for v in out if len(v) >= 4}


def merge(cal, cur):
    full = {match_key(b["title"], b["authors"], True): b for b in cal}
    loose = {}
    for b in cal:
        unknown = not b["authors"] or b["authors"][0].lower() == "unknown"
        for v in title_variants(b["title"]):
            loose.setdefault((v, "" if unknown else last_name(b["authors"])), []).append(b)
    merged, matched = list(cal), 0
    for c in cur:
        b = full.get(match_key(c["title"], c["authors"], True))
        if not b:  # looser keys, only when exactly one untaken book fits
            cands = []
            for v in title_variants(c["title"]):
                for ln in (last_name(c["authors"]), ""):
                    cands += [x for x in loose.get((v, ln), []) if x not in cands]
            cands = [x for x in cands if not b_taken(x)]
            b = cands[0] if len(cands) == 1 else None
        if b:
            b["_taken"] = True
            if not b["authors"] or b["authors"][0].lower() == "unknown":
                b["authors"] = c["authors"]
        if not b:
            merged.append(c)
            continue
        matched += 1
        b["series"] = b["series"] or c["series"]
        b["formats"] = sorted(set(b["formats"]) | set(c["formats"]))
        for f in ("note", "link"):
            b[f] = b[f] or c[f]
        # the shelf draws the paper copy: its ISBN decides the size, the ebook's is kept aside
        if c["isbn"] and b["isbn"] != c["isbn"] and set(c["formats"]) & {"physical"}:
            if b["isbn"]:
                b["ebook_isbn"] = b["isbn"]
            b["isbn"] = c["isbn"]
        else:
            b["isbn"] = b["isbn"] or c["isbn"]
        b["aliases"] = c["aliases"]
        if c["status"] != "unread":
            b["status"] = c["status"]
        b["rating"] = c["rating"] or b["rating"]
        b["tags"] = sorted(set(b["tags"]) | set(c["tags"]))
        b["_cover_url"] = c.get("_cover_url")
        b["_manual"], b["_spine"] = c.get("_manual", {}), c.get("_spine", {})
    return merged, matched


def sha1_file(path):
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()


def read_json(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def write_json(path, obj, pretty=True):
    """Atomic: a crash never leaves a half-written file."""
    tmp = path.with_name(path.name + ".tmp")
    if pretty:
        tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    else:
        tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    os.replace(tmp, path)


def book_keys(b):
    """The names a book goes by in the keyed tables, weakest first: ISBN, title slug, id."""
    return [k for k in (sizes.norm_isbn(b.get("isbn")), sizes.slug(sizes.spine_title(b["title"])), b["id"]) if k]


def keyed(table, b):
    """This book's entry in an id/slug/ISBN-keyed table. Every matching entry
    counts: field by field the id beats the slug, which beats the ISBN, so
    adding one measurement under another key never drops the rest."""
    out = {}
    for k in book_keys(b):
        e = table.get(k)
        if not isinstance(e, dict):
            continue
        for f, v in e.items():
            out[f] = {**out[f], **v} if isinstance(v, dict) and isinstance(out.get(f), dict) else v
    return out


def manual_size(overrides, b, own):
    """Size fields set by hand for this book, with where each one came from:
    an overrides entry's own "source" (default: Ryan's measurement) covers only
    the fields in that entry; fields in curated.json are always measurements."""
    out, src = {}, {}
    for e in [overrides.get(k) for k in book_keys(b)] + [own]:
        if isinstance(e, dict):
            for f in MANUAL_KEYS:
                if e.get(f):
                    out[f], src[f] = e[f], "manual" if e is own else e.get("source", "manual")
    return {**out, "sources": src}


def warn_unmatched(name, table, books):
    known = {k.lower() for b in books for k in book_keys(b)}
    for k, v in table.items():
        if isinstance(v, dict) and k.lower() not in known:
            print(f"data/{name}: \"{k}\" matches no book (use the id, ISBN or title slug); it is ignored", file=sys.stderr)


def attach_covers(books, covers_dir, manifest, offline, overrides):
    """Write covers/<id>.jpg when its source is new; colour and shape always come
    from the committed file, so every machine agrees. `"cover": "keep"` in
    data/overrides.json pins the committed file: nothing replaces it."""
    covers_dir.mkdir(exist_ok=True)
    for b in books:
        src, url = b.pop("_cover_src", None), b.pop("_cover_url", None)
        dest = covers_dir / f"{b['id']}.jpg"
        m = manifest.setdefault(b["id"], {})
        try:
            if dest.exists() and keyed(overrides, b).get("cover") == "keep":
                pass
            elif src and src.exists():
                stamp = "file:" + sha1_file(src)
                # a cover already here with no recorded Calibre source is adopted as it is
                known = m.get("cover_src", "")
                if not dest.exists() or (known.startswith("file:") and known != stamp):
                    save_cover(Image.open(src), dest)
                m["cover_src"] = stamp
            elif url and b["id"].startswith("c"):
                # a Calibre book built without the library: its cover belongs to the nightly sync
                if not dest.exists() and not offline:
                    req = urllib.request.Request(url, headers={"User-Agent": "bookshelf-build/2.0"})
                    save_cover(Image.open(BytesIO(urllib.request.urlopen(req, timeout=20).read())), dest)
            elif url:
                stamp = "url:" + url
                if not dest.exists() or m.get("cover_src", stamp) != stamp:
                    if offline:
                        raise RuntimeError("offline")
                    req = urllib.request.Request(url, headers={"User-Agent": "bookshelf-build/2.0"})
                    save_cover(Image.open(BytesIO(urllib.request.urlopen(req, timeout=20).read())), dest)
                m["cover_src"] = stamp
        except Exception as e:  # a bad cover shouldn't sink the build
            print(f"cover failed for {b['title']!r}: {e}", file=sys.stderr)
        b["cover"], b["color"], b["cover_ar"] = None, None, 0.66
        if dest.exists():
            sha = sha1_file(dest)
            if m.get("cover_sha1") != sha or "color" not in m or "cover_ar" not in m:
                with Image.open(dest) as im:
                    m["color"] = spine_color(im)
                    m["cover_ar"] = round(im.width / im.height, 4)
                    why = cover_problem(im)
                if why:
                    m["cover_suspect"] = why
                else:
                    m.pop("cover_suspect", None)
                m["cover_sha1"] = sha
            b["cover"] = f"covers/{b['id']}.jpg?v={sha[:8]}"
            b["color"], b["cover_ar"] = m["color"], m["cover_ar"]
            if m.get("cover_suspect"):
                print(f"cover check: {b['title']!r} covers/{b['id']}.jpg has a {m['cover_suspect']}; "
                      "give it a better cover_url", file=sys.stderr)
        else:
            for k in ("cover_sha1", "color", "cover_ar", "cover_suspect"):
                m.pop(k, None)


def photo_fits(b, base, photo_ar, name):
    """Raise PhotoError when the thickness a spine photo implies cannot be this
    book: the usual cause is a photo that still shows the table."""
    t = base["h_cm"] * photo_ar
    if base["t_source"] == "manual":
        if abs(t / base["t_cm"] - 1) > 0.1:
            print(f"photo-spines/{name}: the photo's shape makes {b['title']!r} {t:.1f} cm thick but t_cm says "
                  f"{base['t_cm']} cm; the photo is cropped at the sides to fit. Check both.", file=sys.stderr)
        return
    lo, hi = (0.5, 2.0) if base["t_source"] != "estimate" else (0.33, 3.0)   # unknown page count: looser
    if not (lo <= t / base["t_cm"] <= hi and sizes.T_MIN <= t <= sizes.T_MAX):
        raise spinegen.PhotoError(
            f"would make {b['title']!r} {t:.1f} cm thick, but {base['pages']} pages are about {base['t_cm']:.1f} cm "
            f"(the book is {base['h_cm']} cm tall). The photo probably still shows the table or a neighbouring book: "
            "crop it to the spine, or shoot it on a mid-tone surface such as wood. If the photo is right, set "
            "pages or t_cm for the book in data/overrides.json.")


def shrink_photo(path):
    """Originals in photo-spines/ are published with the site: keep them to
    PHOTO_KEEP px on the long side (the spine itself is only 1000 px tall)."""
    with Image.open(path) as im:
        if max(im.size) <= PHOTO_KEEP * 1.2:
            return
        fmt = im.format
        im = ImageOps.exif_transpose(im)
        im.thumbnail((PHOTO_KEEP, PHOTO_KEEP), Image.LANCZOS)
        if fmt == "JPEG":
            im = im.convert("RGB")
        tmp = path.with_name(path.name + ".tmp")
        im.save(tmp, fmt, **({"quality": 90} if fmt in ("JPEG", "WEBP") else {}))
    os.replace(tmp, path)
    print(f"photo-spines/{path.name}: original scaled down to {PHOTO_KEEP} px")


def find_photos(books, photo_dir):
    """photo-spines/<id | isbn | slug>[-raw].(jpg|jpeg|png|webp) -> {book id: (path, trim)}.
    "-raw" before the extension means: already cropped to the spine, do not trim."""
    files = {}
    if photo_dir.is_dir():
        for f in sorted(photo_dir.iterdir()):
            if f.suffix.lower() in PHOTO_EXT:
                stem = f.stem.lower()
                raw = stem.endswith("-raw")
                files.setdefault(stem[:-4] if raw else stem, (f, not raw))
            elif f.is_file() and f.name != "README.md" and not f.name.startswith(".") and f.suffix != ".tmp":
                print(f"photo-spines/{f.name} is ignored: only {', '.join(PHOTO_EXT)} are read "
                      "(export iPhone HEIC photos as JPEG)", file=sys.stderr)
    out, used = {}, set()
    for b in books:
        for k in (b["id"], sizes.norm_isbn(b.get("isbn")).lower(), sizes.slug(sizes.spine_title(b["title"]))):
            if k and k in files:
                if k in used:
                    print(f"photo-spines/{files[k][0].name} matches more than one book; name it by id", file=sys.stderr)
                    break
                out[b["id"]] = files[k]
                used.add(k)
                break
    for k, (f, _) in files.items():
        if k not in used:
            print(f"photo-spines/{f.name} matches no book (use the id, ISBN or title slug)", file=sys.stderr)
    return out


def attach_sizes(books, repo, manifest, photos, overrides, offline, nightly=False):
    cache_path = repo / "data" / "sizes.json"
    cache = read_json(cache_path, {})
    before = json.dumps(cache, sort_keys=True)
    if not offline:
        sizes.lookup_all(books, cache)
    if json.dumps(cache, sort_keys=True) != before:
        write_json(cache_path, cache)
    for b in books:
        m = manifest[b["id"]]
        manual = manual_size(overrides, b, b.pop("_manual", {}))
        args = (b, b["cover_ar"], manual, cache.get(sizes.lookup_key(b)))
        suspect = bool(m.get("cover_suspect"))
        base = sizes.resolve(*args, suspect_cover=suspect)      # the size without any photo
        photo_ar = None
        if b["id"] in photos:
            path, trim = photos[b["id"]][:2]
            expect = round(base["t_cm"] / base["h_cm"], 3)
            try:
                if not nightly:
                    shrink_photo(path)
                stamp = f"{PHOTO_VERSION}:{int(trim)}:{expect}:{sha1_file(path)}"
                if m.get("photo_sha1") != stamp or not m.get("photo_w"):
                    m["photo_w"] = spinegen.from_photo(path, trim, expect).width
                    m["photo_sha1"] = stamp
                photo_ar = m["photo_w"] / spinegen.H
                photo_fits(b, base, photo_ar, path.name)
                photos[b["id"]] = (path, trim, expect)
            except spinegen.PhotoError as e:
                if not nightly:
                    sys.exit(f"photo-spines/{path.name}: {e}")
                print(f"photo-spines/{path.name} skipped, the drawn spine is kept: {e}", file=sys.stderr)
                del photos[b["id"]]
                photo_ar = None
        if photo_ar is None:
            m.pop("photo_sha1", None)
            m.pop("photo_w", None)
        b["size"] = sizes.resolve(*args, photo_ar, suspect_cover=suspect) if photo_ar else base


def attach_spines(books, repo, manifest, photos, overrides, styles):
    """A spine per book: the real photo when there is one, else drawn from the cover.
    Files are touched only when the inputs' hash changes."""
    out = repo / "spines"
    out.mkdir(exist_ok=True)
    fonts = repo / "tools" / "fonts"
    rendered = 0
    for b in books:
        m = manifest[b["id"]]
        dest = out / f"{b['id']}.webp"
        style = {k: v for k, v in keyed(styles, b).items() if not k.startswith("#")}
        style.update(keyed(overrides, b).get("spine") or {})
        style.update(b.pop("_spine", None) or {})
        photo, trim, expect = photos.get(b["id"], (None, True, None))
        if photo:
            parts = ["photo", m["photo_sha1"]]
        else:
            sz = b["size"]
            parts = [spinegen.GEN_VERSION, m.get("cover_sha1", "-"), style.get("title") or sizes.spine_title(b["title"]),
                     spinegen.surname(b["authors"]), str(sz["h_cm"]), str(sz["t_cm"]), sz["binding"],
                     json.dumps(style, sort_keys=True), ""]
        digest = hashlib.sha1("|".join(parts).encode()).hexdigest()
        if m.get("spine_hash") != digest or not dest.exists() or not m.get("spine_w"):
            if photo:
                img = spinegen.from_photo(photo, trim, expect)
                info = {"bg": spinegen.photo_color(img), "fg": "#ffffff"}
                quality = 86
            else:
                cover = repo / "covers" / f"{b['id']}.jpg"
                img, info = spinegen.render(b, cover if cover.exists() else None, fonts, style)
                quality = 82
            tmp = dest.with_name(dest.name + ".tmp")
            img.save(tmp, "WEBP", quality=quality, method=6)
            os.replace(tmp, dest)
            m.update(spine_hash=digest, spine_w=img.width, spine_src="photo" if photo else "gen",
                     spine_bg=info["bg"], spine_fg=info["fg"])
            rendered += 1
        b["spine"] = f"spines/{b['id']}.webp?v={digest[:8]}"
        b["spine_src"], b["spine_w"] = m["spine_src"], m["spine_w"]
        b["spine_bg"], b["spine_fg"] = m["spine_bg"], m["spine_fg"]
    return rendered


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--calibre", type=Path)
    ap.add_argument("--appdb", type=Path)
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent.parent)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--nightly", action="store_true")
    a = ap.parse_args()
    repo, data = a.repo, a.repo / "data"

    missing = spinegen.check_fonts(repo / "tools" / "fonts")
    if missing:
        sys.exit("missing fonts in tools/fonts: " + ", ".join(missing))

    if a.calibre:
        cal = calibre_books(a.calibre, a.appdb)
    else:  # no library copy here: keep the Calibre books from the last sync
        prev = data / "books.json"
        cal = [b for b in json.loads(prev.read_text())["books"] if b["id"].startswith("c")] if prev.exists() else []
        for b in cal:
            for k in DERIVED:
                b.pop(k, None)
    cur = curated_books(data / "curated.json")
    books, matched = merge(cal, cur)
    for x, y in bookmatch.duplicates(books):    # the merge missed these: say so, loudly
        print(f"DUPLICATE on the shelf: {x['title']!r} ({x['id']}) and {y['title']!r} ({y['id']}) look like the same book; "
              "fix the title/author/ISBN in data/curated.json so they merge", file=sys.stderr)
    for b in books:
        b.pop("_taken", None)
        if not b.get("aliases"):
            b.pop("aliases", None)

    manifest = read_json(data / "manifest.json", {})
    seen = set(manifest)
    overrides = read_json(data / "overrides.json", {})
    styles = read_json(data / "spine-style.json", {})
    today = date.today().isoformat()

    warn_unmatched("overrides.json", overrides, books)
    warn_unmatched("spine-style.json", styles, books)
    attach_covers(books, repo / "covers", manifest, a.offline, overrides)
    photos = find_photos(books, repo / "photo-spines")
    attach_sizes(books, repo, manifest, photos, overrides, a.offline, a.nightly)
    rendered = attach_spines(books, repo, manifest, photos, overrides, styles)  # raises on any failure

    for b in books:
        m = manifest[b["id"]]
        if not b["added"]:  # curated books: the day the build first saw them ("" for those here from the start)
            b["added"] = m.setdefault("added", today if b["id"] not in seen and seen else "")
    books.sort(key=lambda b: (last_name(b["authors"]), b["series"], b["series_index"] or 0, b["title"].lower()))
    meta = {"calibre": len(cal), "curated": len(cur), "matched": matched, "total": len(books)}
    out = data / "books.json"
    built = today
    if out.exists():  # keep the old date when nothing changed, so sync makes no empty commits
        old = json.loads(out.read_text())
        if old.get("books") == json.loads(json.dumps(books)) and old.get("stats") == meta:
            built = old.get("built", built)

    # everything worked: now drop files of books that are gone, then publish
    ids = {b["id"] for b in books}
    for folder, ext in ((repo / "covers", ".jpg"), (repo / "spines", ".webp")):
        for f in folder.iterdir():
            if (f.suffix == ext and f.stem not in ids) or f.suffix == ".tmp":
                f.unlink()
    write_json(data / "manifest.json", {k: v for k, v in manifest.items() if k in ids})
    write_json(out, {"built": built, "stats": meta, "books": books}, pretty=False)
    print(json.dumps({**meta, "spines_rendered": rendered}))
    guess = sorted(sizes.spine_title(b["title"]) for b in books if b["size"]["source"] == "estimate")
    if guess:
        print(f"{len(guess)} of {len(books)} heights are not measured or looked up: the usual size of that edition "
              "or of its format (measure and add h_cm / t_cm to data/overrides.json): " + "; ".join(guess))


if __name__ == "__main__":
    main()
