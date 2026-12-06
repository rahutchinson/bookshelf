# Shelf

My bookshelf, live at https://shelf.hutchcloud.com. Ebooks come from Calibre (Calibre-Web on rypy); paper, Kindle and Audible books are hand-kept in `data/curated.json`. A book in both is shown once, with the curated status, rating and note.

- `tools/build.py` builds `data/books.json` and `covers/` from a Calibre library copy and the curated list. Only metadata and covers are published, never book files.
- `tools/sync.sh` runs nightly on the Optiplex (`tools/systemd/`): rsyncs `metadata.db` and covers from rypy, rebuilds, pushes if changed. Settings in `~/.config/bookshelf.env`.
- The site is static (GitHub Pages from `main`). Preview: `python3 -m http.server`.

To add a paper book, append to `data/curated.json` and run `python3 tools/build.py` (add `--calibre` if you have a library copy, otherwise the nightly sync fills ebooks back in).
