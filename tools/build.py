"""Build data/books.json and covers/ from a Calibre library + data/curated.json.

usage: python3 tools/build.py [--calibre DIR] [--appdb FILE] [--repo DIR]

--calibre   a (partial) copy of the Calibre library: metadata.db plus each
            book's folder with cover.jpg. Omit to build from curated only.
--appdb     Calibre-Web's app.db, for read status (book_read_link).
"""
import argparse
import hashlib
import html
import json
import re
import sqlite3
import sys
import urllib.request
from datetime import date
from io import BytesIO
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dims import attach_sizes  # noqa: E402
from spine.generator import Book as SpineBook, generate_single_spine  # noqa: E402

COVER_MAX = (360, 540)
PX_PER_CM = 9          # CSS pixels per real centimetre on the shelf
SPINE_SCALE = 2        # spine images are rendered at 2x for sharp text
SPINE_VERSION = "3"    # bump to re-render every spine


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
    fmts = many("SELECT book, format FROM data")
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
            "files": sorted(f.lower() for f in fmts.get(bid, [])),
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
            "series": "",
            "series_index": None,
            "formats": b.get("formats") or ["physical"],
            "files": [],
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
            "_cover_url": b.get("cover_url") or None,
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
        b["formats"] = sorted(set(b["formats"]) | set(c["formats"]))
        for f in ("note", "link", "isbn"):
            b[f] = b[f] or c[f]
        if c["status"] != "unread":
            b["status"] = c["status"]
        b["rating"] = c["rating"] or b["rating"]
        b["tags"] = sorted(set(b["tags"]) | set(c["tags"]))
        b["_cover_url"] = c.get("_cover_url")
    return merged, matched


def attach_covers(books, covers_dir, cache_dir):
    covers_dir.mkdir(exist_ok=True)
    cache_dir.mkdir(parents=True, exist_ok=True)
    colors_file = cache_dir / "colors.json"
    colors = json.loads(colors_file.read_text()) if colors_file.exists() else {}
    keep = set()
    for b in books:
        src, url = b.pop("_cover_src", None), b.pop("_cover_url", None)
        dest = covers_dir / f"{b['id']}.jpg"
        b["cover"], b["color"] = None, None
        img = None
        try:
            if src and src.exists():
                stamp = f"{src.stat().st_mtime_ns}:{src.stat().st_size}"
                if colors.get(b["id"], {}).get("stamp") != stamp or not dest.exists():
                    img = Image.open(src)
                    save_cover(img, dest)
                    colors[b["id"]] = {"stamp": stamp, "color": spine_color(img)}
            elif dest.exists() and (b["id"].startswith("c") or b["id"] not in colors):
                # no newer source here (local build, or a cache from another machine): keep it
                if b["id"] not in colors:
                    colors[b["id"]] = {"stamp": "kept", "color": spine_color(Image.open(dest))}
            elif url:
                stamp = "url:" + url
                if colors.get(b["id"], {}).get("stamp") != stamp or not dest.exists():
                    req = urllib.request.Request(url, headers={"User-Agent": "bookshelf-build/1.0"})
                    img = Image.open(BytesIO(urllib.request.urlopen(req, timeout=20).read()))
                    save_cover(img, dest)
                    colors[b["id"]] = {"stamp": stamp, "color": spine_color(img)}
        except Exception as e:  # a bad cover shouldn't sink the build
            print(f"cover failed for {b['title']!r}: {e}", file=sys.stderr)
        if dest.exists() and b["id"] in colors:
            b["cover"] = f"covers/{b['id']}.jpg"
            b["color"] = colors[b["id"]]["color"]
            keep.add(dest.name)
    for f in covers_dir.glob("*.jpg"):
        if f.name not in keep:
            f.unlink()
    colors_file.write_text(json.dumps({k: v for k, v in colors.items() if f"{k}.jpg" in keep}))


def attach_spines(books, repo, cache_dir):
    """Render a spine image per book from its cover, sized to the real book."""
    out = repo / "spines"
    out.mkdir(exist_ok=True)
    cache_file = cache_dir / "spines.json"
    cache = json.loads(cache_file.read_text()) if cache_file.exists() else {}
    keep = set()
    for b in books:
        sz = b["size"]
        w = round(sz["t_cm"] * PX_PER_CM * SPINE_SCALE)
        h = round(sz["h_cm"] * PX_PER_CM * SPINE_SCALE)
        dest = out / f"{b['id']}.webp"
        cover_path = repo / b["cover"] if b["cover"] else None
        stamp = f"{SPINE_VERSION}:{w}x{h}:{b['title']}:{','.join(b['authors'])}:" + (
            str(cover_path.stat().st_size) if cover_path and cover_path.exists() else "-")
        if cache.get(b["id"]) != stamp or not dest.exists():
            try:
                cover = Image.open(cover_path).convert("RGB") if cover_path and cover_path.exists() else None
                img = generate_single_spine(SpineBook(b["id"], b["title"], b["authors"], b["tags"]), cover, w, h)
                img.save(dest, "WEBP", quality=86, method=6)
                cache[b["id"]] = stamp
            except Exception as e:
                print(f"spine failed for {b['title']!r}: {e}", file=sys.stderr)
        if dest.exists():
            b["spine"] = f"spines/{b['id']}.webp"
            keep.add(dest.name)
        else:
            b["spine"] = None
    for f in out.glob("*.webp"):
        if f.name not in keep:
            f.unlink()
    cache_file.write_text(json.dumps({k: v for k, v in cache.items() if f"{k}.webp" in keep}))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--calibre", type=Path)
    ap.add_argument("--appdb", type=Path)
    ap.add_argument("--repo", type=Path, default=Path(__file__).resolve().parent.parent)
    a = ap.parse_args()

    if a.calibre:
        cal = calibre_books(a.calibre, a.appdb)
    else:  # no library copy here: keep the Calibre books from the last sync
        prev = a.repo / "data" / "books.json"
        cal = [b for b in json.loads(prev.read_text())["books"] if b["id"].startswith("c")] if prev.exists() else []
        for b in cal:
            for k in ("cover", "color", "size", "spine"):
                b.pop(k, None)
    cur = curated_books(a.repo / "data" / "curated.json")
    books, matched = merge(cal, cur)
    for b in books:
        b.pop("_taken", None)
    attach_covers(books, a.repo / "covers", a.repo / ".cache")
    attach_sizes(books, a.repo / ".cache" / "dims.json")
    attach_spines(books, a.repo, a.repo / ".cache")
    books.sort(key=lambda b: (last_name(b["authors"]), b["series"], b["series_index"] or 0, b["title"].lower()))
    meta = {"calibre": len(cal), "curated": len(cur), "matched": matched, "total": len(books)}
    out = a.repo / "data" / "books.json"
    built = date.today().isoformat()
    if out.exists():  # keep the old date when nothing changed, so sync makes no empty commits
        old = json.loads(out.read_text())
        if old.get("books") == json.loads(json.dumps(books)) and old.get("stats") == meta:
            built = old.get("built", built)
    payload = {"built": built, "stats": meta, "books": books}
    out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    print(json.dumps(meta))


if __name__ == "__main__":
    main()
