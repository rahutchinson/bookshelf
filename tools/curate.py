"""Add or remove a hand-kept book in data/curated.json, then commit and push.

Used by the shelf-scan app on the sync machine:
    python3 tools/curate.py add '<json>'      -> {"ok": true, "action": "added"|"merged", "title": ...}
    python3 tools/curate.py remove '<json>'   (matches on isbn, else title + first author)

<json> holds: title, authors[], formats[] (physical|kindle|audible), status
(unread|reading|completed), rating (0-5), note, isbn, link, cover_url, genre.

It shares a lock with tools/sync.sh and starts from exactly what is published,
because sync.sh hard-resets this checkout. Pass --no-push to edit the working
tree only (for testing).
"""
import fcntl
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CURATED = REPO / "data" / "curated.json"
LOCK = Path.home() / ".cache" / "bookshelf" / "git.lock"
FIELDS = ("title", "authors", "formats", "status", "rating", "note", "genre", "isbn", "link", "cover_url")


def git(*args):
    subprocess.run(["git", "-C", str(REPO), *args], check=True, capture_output=True, text=True)


def norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower().split(":")[0])


def norm_isbn(s):
    return re.sub(r"[^0-9Xx]", "", s or "").upper()


def same(a, b):
    if norm_isbn(a.get("isbn")) and norm_isbn(a.get("isbn")) == norm_isbn(b.get("isbn")):
        return True
    fa, fb = (a.get("authors") or [""])[0], (b.get("authors") or [""])[0]
    return norm(a["title"]) == norm(b["title"]) and norm(fa.split()[-1] if fa else "") == norm(fb.split()[-1] if fb else "")


def clean(book):
    b = {k: book.get(k) for k in FIELDS}
    b["title"] = (b["title"] or "").strip()
    if not b["title"]:
        raise ValueError("a book needs a title")
    b["authors"] = [a.strip() for a in (b["authors"] or []) if a and a.strip()] or ["Unknown"]
    b["formats"] = [f for f in (b["formats"] or ["physical"]) if f in ("physical", "kindle", "audible")] or ["physical"]
    b["status"] = b["status"] if b["status"] in ("unread", "reading", "completed") else "unread"
    b["rating"] = max(0, min(5, int(b["rating"] or 0)))
    for k in ("note", "genre", "isbn", "link", "cover_url"):
        b[k] = (b[k] or "").strip()
    b["isbn"] = norm_isbn(b["isbn"])
    return b


def edit(action, book):
    data = json.loads(CURATED.read_text())
    books = data["books"]
    hit = next((b for b in books if same(b, book)), None)
    if action == "add":
        new = clean(book)
        if hit:
            hit["formats"] = sorted(set(hit["formats"]) | set(new["formats"]))
            for k in ("status", "rating", "note", "isbn", "link", "cover_url", "genre"):
                if new[k] and (k != "status" or new[k] != "unread"):
                    hit[k] = new[k]
            result = "merged"
        else:
            books.append(new)
            result = "added"
        title = new["title"]
    else:
        if not hit:
            return {"ok": False, "error": "not in curated.json"}
        books.remove(hit)
        result, title = "removed", hit["title"]
    CURATED.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    return {"ok": True, "action": result, "title": title}


def main():
    push = "--no-push" not in sys.argv
    args = [a for a in sys.argv[1:] if a != "--no-push"]
    if len(args) != 2 or args[0] not in ("add", "remove"):
        print(__doc__, file=sys.stderr)
        sys.exit(2)
    action, book = args[0], json.loads(args[1])
    if push and not (Path.home() / ".config" / "bookshelf.env").exists():
        print(json.dumps({"ok": False, "error": "not the sync machine (no ~/.config/bookshelf.env)"}))
        sys.exit(1)
    LOCK.parent.mkdir(parents=True, exist_ok=True)
    with open(LOCK, "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if push:
                branch = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--abbrev-ref", "HEAD"],
                                        check=True, capture_output=True, text=True).stdout.strip()
                git("fetch", "-q", "origin")
                git("reset", "-q", "--hard", f"origin/{branch}")
            res = edit(action, book)
            if res["ok"] and push:
                git("add", "data/curated.json")
                verb = {"added": "add", "merged": "add format to", "removed": "remove"}[res["action"]]
                git("commit", "-q", "-m", f"scan: {verb} {res['title']}")
                git("push", "-q")
        except subprocess.CalledProcessError as e:
            res = {"ok": False, "error": f"git {' '.join(e.cmd[3:])}: {e.stderr.strip()}"}
        except (ValueError, KeyError) as e:
            res = {"ok": False, "error": str(e)}
    print(json.dumps(res))
    sys.exit(0 if res["ok"] else 1)


if __name__ == "__main__":
    os.umask(0o022)
    main()
