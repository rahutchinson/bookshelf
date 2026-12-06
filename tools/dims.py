"""Real book sizes from Open Library: pages, height, width, thickness, binding.

Cached in .cache/dims.json; misses are retried after 30 days.
"""
import json
import re
import time
import urllib.parse
import urllib.error
import urllib.request
from datetime import date, timedelta

UA = {"User-Agent": "bookshelf-build/1.0"}
CM_PER_PAGE = 0.0072          # ~300 pages ≈ 2.2 cm of paper
BOARDS_CM = 0.45              # hardcover boards add this much
DEFAULT_H = {"hardcover": 24.0, "paperback": 21.0}


def _get(url, tries=4):
    for i in range(tries):
        time.sleep(0.4 + 2.5 * i)  # be gentle with Open Library; back off on errors
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise
            err = e
        except Exception as e:
            err = e
    raise err


def _parse_dims(s):
    """'24 x 16 x 3.5 centimeters' / '9.3 x 6.2 x 1.3 inches' -> sorted cm values, largest first."""
    if not s:
        return None
    nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", s)]
    if len(nums) < 2:
        return None
    unit = 2.54 if re.search(r"inch|in\b|\"", s, re.I) else (0.1 if re.search(r"\bmm|millimet", s, re.I) else 1.0)
    v = sorted((n * unit for n in nums[:3]), reverse=True)
    if not 10 < v[0] < 40:
        return None
    return v


def _binding(fmt):
    f = (fmt or "").lower()
    if "hard" in f or "library binding" in f:
        return "hardcover"
    if "paper" in f or "mass market" in f or "soft" in f:
        return "paperback"
    return None


def _from_edition(e):
    return {
        "pages": e.get("number_of_pages") or 0,
        "dims": _parse_dims(e.get("physical_dimensions")),
        "binding": _binding(e.get("physical_format")),
    }


def _score(info):
    return (info["dims"] is not None) * 4 + bool(info["pages"]) * 2 + (info["binding"] is not None)


def lookup(title, authors, isbn=""):
    if isbn:
        try:
            return _from_edition(_get(f"https://openlibrary.org/isbn/{urllib.parse.quote(isbn)}.json"))
        except Exception:
            pass
    q = urllib.parse.urlencode({
        "title": re.split(r"[:(]", title)[0].strip(),
        "author": authors[0] if authors else "",
        "limit": 1,
        "fields": "key,number_of_pages_median",
    })
    docs = _get(f"https://openlibrary.org/search.json?{q}").get("docs", [])
    if not docs:
        return None
    work = docs[0]
    eds = _get(f"https://openlibrary.org{work['key']}/editions.json?limit=40").get("entries", [])
    eng = [e for e in eds if not e.get("languages") or any(l.get("key") == "/languages/eng" for l in e["languages"])]
    best = max((_from_edition(e) for e in eng or eds), key=_score, default=None)
    if best is None:
        best = {"pages": 0, "dims": None, "binding": None}
    best["pages"] = best["pages"] or work.get("number_of_pages_median") or 0
    return best


def size_for(info, formats):
    """Turn lookup info into a physical size, filling the gaps with typical values."""
    info = info or {}
    binding = info.get("binding") or "paperback"
    pages = info.get("pages") or 0
    dims = info.get("dims")
    h = dims[0] if dims else DEFAULT_H[binding]
    w = dims[1] if dims and len(dims) > 1 else h * 0.66
    t = dims[2] if dims and len(dims) > 2 and dims[2] < 8 else None
    if not t:
        t = (pages or 320) * CM_PER_PAGE + (BOARDS_CM if binding == "hardcover" else 0.1)
    return {
        "pages": pages,
        "binding": binding,
        "h_cm": round(min(max(h, 15), 32), 1),
        "w_cm": round(min(max(w, 10), 24), 1),
        "t_cm": round(min(max(t, 0.9), 7), 2),
        "measured": bool(dims),
    }


def attach_sizes(books, cache_path):
    cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
    stale = (date.today() - timedelta(days=30)).isoformat()
    for b in books:
        key = b["id"] + "|" + b["title"]
        hit = cache.get(key)
        if hit is None or (hit.get("info") is None and hit.get("when", "") < stale):
            try:
                info = lookup(b["title"], b["authors"], b.get("isbn", ""))
            except Exception as e:  # network trouble: use defaults now, retry next build
                print(f"size lookup failed for {b['title']!r}: {e}")
                b["size"] = size_for(None, b["formats"])
                continue
            hit = cache[key] = {"info": info, "when": date.today().isoformat()}
        b["size"] = size_for(hit["info"], b["formats"])
    cache_path.write_text(json.dumps(cache))
