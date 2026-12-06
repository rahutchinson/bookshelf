"""When are two book records the same book? One rule for the scanner (curate.py)
and the build's duplicate check.

same_book(a, b) -> "same" | "maybe" | None
  same:  equal ISBN (any of isbn / ebook_isbn), or equal full title with the same
         author. Noise is ignored: case, punctuation, a leading "The/A/An",
         "(... Series)"-style parentheticals and filler subtitles (": A Novel").
  maybe: only the main title (before ":") matches, same author, and one of the two
         has no real subtitle: "Blackcollar" vs "Blackcollar: The Judas Solution"
         are different books in one series, "Dune" vs "Dune: Deluxe Edition" are
         not. Never merged automatically; shown to Ryan instead.
"""
import re

NOISE_SUB = re.compile(
    r"^(a|an)?\s*(novel|memoir|thriller|novella|story|true story|biography)$"
    r"|^(book|volume|vol|part|no)\s*\d+$|^\d+$"
    r"|edition$|^(deluxe|anniversary|special|collector'?s|illustrated)\b",
    re.I)


def norm_isbn(s):
    s = re.sub(r"[^0-9X]", "", (s or "").upper())
    if len(s) == 10:  # ISBN-10 -> ISBN-13
        core = "978" + s[:9]
        total = sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(core))
        s = core + str((10 - total % 10) % 10)
    return s


def isbns(b):
    return {i for i in (norm_isbn(b.get("isbn")), norm_isbn(b.get("ebook_isbn"))) if len(i) == 13}


def _squash(t):
    t = re.sub(r"^(the|a|an)\s+", "", t.strip().lower())
    return re.sub(r"[^a-z0-9]", "", t)


def split_title(title):
    """-> (main title key, real-subtitle key or '')"""
    t = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", title or "")   # "(… Series)", "[50th Anniversary Edition]"
    t = re.sub(r",\s*(revised|updated|expanded|new edition|anniversary)\b.*$", "", t, flags=re.I)
    t = re.sub(r"\s+a\s+novel\s*$", "", t, flags=re.I)   # "… Universe A Novel"
    t = re.sub(r"\s+[-–—]+\s+", ": ", t, count=1)          # "Blackcollar - The Judas Solution"
    main, _, sub = t.partition(":")
    sub = sub.strip()
    if NOISE_SUB.search(sub):
        sub = ""
    return _squash(main), _squash(sub)


def name_words(authors):
    """The first author's name as a set of words (3+ letters), so "Cixin Liu" and
    "Liu Cixin", or "J.R.R. Tolkien" and "J. R. R. Tolkien", agree. Empty when unknown."""
    a = ((authors or [""])[0] or "").lower()
    if a in ("", "unknown"):
        return set()
    return {w for w in re.findall(r"[a-z]+", a) if len(w) >= 3} or {re.sub(r"[^a-z]", "", a)}


def same_book(a, b):
    ia, ib = isbns(a), isbns(b)
    if ia & ib:
        return "same"
    la, lb = name_words(a.get("authors")), name_words(b.get("authors"))
    if la and lb and not la & lb:
        return None
    ma, sa = split_title(a.get("title"))
    mb, sb = split_title(b.get("title"))
    if not ma or ma != mb:
        return None
    if sa == sb:
        return "same"
    if not sa or not sb:
        return "maybe"
    return None


def find(book, books):
    """-> (the same book or None, [books that may be the same])"""
    same, maybe = None, []
    for b in books:
        r = same_book(book, b)
        if r == "same" and same is None:
            same = b
        elif r == "maybe":
            maybe.append(b)
    return same, maybe


def duplicates(books):
    """Pairs of books on one shelf that are the same book."""
    out = []
    for i, a in enumerate(books):
        for b in books[i + 1:]:
            if same_book(a, b) == "same":
                out.append((a, b))
    return out
