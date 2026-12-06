"""One-off: convert the old book-list books.json into data/curated.json."""
import json, sys

src = json.load(open(sys.argv[1]))["books"]
out = []
for b in src:
    fmts = [t for t in (b.get("type") or []) if t]
    out.append({
        "title": b["name"].strip(),
        "authors": [a.strip() for a in (b.get("author") or "").split(",") if a.strip()] or ["Unknown"],
        "formats": fmts,
        "status": b.get("status") or "unread",
        "rating": b.get("rating") or 0,
        "note": (b.get("description") or "").strip(),
        "genre": (b.get("genre") or "").strip(),
        "isbn": (b.get("isbn") or "").strip(),
        "link": (b.get("link") or "").strip(),
        "cover_url": (b.get("cover") or "").strip(),
    })
json.dump({"books": out}, open(sys.argv[2], "w"), indent=1, ensure_ascii=False)
print(len(out), "curated books")
