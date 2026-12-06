# Shelf

My bookshelf, live at https://shelf.hutchcloud.com. Ebooks come from Calibre (Calibre-Web on rypy); paper, Kindle and Audible books are hand-kept in `data/curated.json`. A book in both is shown once, with the curated status, rating and note.

The page draws a bookcase seen straight on. Every book is drawn at its real size, with a spine made from its own cover (or a photo of the real spine); hover, focus or tap pulls a book out to show the cover.

- `tools/build.py` builds `data/books.json`, `covers/` and `spines/` from a Calibre library copy and the curated list. Only metadata and covers are published, never book files.
- `tools/sync.sh` runs nightly on the Optiplex (`tools/systemd/`): rsyncs `metadata.db` and covers from rypy, rebuilds, pushes if changed. Settings in `~/.config/bookshelf.env`. It resets its checkout to `origin` first, so it discards local changes: it refuses to run where that settings file is missing. Never run it in a working checkout.
- The site is static (GitHub Pages from `main`), no build step. Preview: `python3 -m http.server`.

To add a paper book, append to `data/curated.json` and run `python3 tools/build.py` (without `--calibre` it keeps the Calibre books from the last sync).

## Making a book look like the real one

| What | Where |
| --- | --- |
| A photo of the real spine | `photo-spines/<id, ISBN or title-slug>.jpg`, see `photo-spines/README.md` |
| A better cover | `cover_url` on the book's entry in `data/curated.json` (flat front-cover art, not a product photo) |
| Measured size | `h_cm`, `w_cm`, `t_cm`, `pages`, `binding`, `trim` on the book's entry in `data/curated.json`, or in `data/overrides.json` keyed by id, title slug or ISBN (for Calibre books). Entries under several keys for one book are merged field by field; a key that matches no book is reported |
| Renamed a curated book | add `"old_ids": ["<old id>"]` to its entry so old `#id` links still open it |
| Spine typeface and colours | `data/spine-style.json` (font class, case, fg, bg or colour blocks, title). Review with `python3 tools/spine_sheet.py /tmp/sheet`, which puts every cover next to its spine |

Sizes come from, in order: your own measurements, a spine photo (thickness), an ISBN lookup (Open Library, then Google Books), and last an estimate. `size.source` in `books.json` says which. An estimate is the usual trim size of that ISBN's edition where `data/overrides.json` has one (entries marked `"source": "estimate"`: best knowledge, not checked against the book), otherwise the usual size of the format (hardcover, mass-market, technical, or plain trade paperback) from binding, publisher, tags and cover shape. Nothing is random beyond 2.5 mm of per-book variation. The build lists every book whose height is still an estimate; a ruler and `h_cm` / `t_cm` in `data/overrides.json` settle it.

For a book that is both a Calibre ebook and a paper copy, the paper copy's ISBN (from `data/curated.json`) decides the size; Calibre's is kept as `ebook_isbn`.

`"cover": "keep"` in `data/overrides.json` pins a hand-picked `covers/<id>.jpg` so Calibre's cover never replaces it.

The bookcase is sized once per window width from the whole library. Filters, search and sort only change which books stand on it and how many shelves are used, not the case or the size of a book.

## Why the nightly job does not undo the laptop's work

Everything derived is committed and depends only on committed inputs: `covers/<id>.jpg` is the source of colours and spines, `data/sizes.json` holds the size lookups (a book is never asked about twice), the fonts are in `tools/fonts/`, and `data/manifest.json` records a hash of each spine's inputs. A spine is re-rendered only when that hash changes, so the nightly job draws spines for new books and leaves the rest alone. To redraw every generated spine, bump `GEN_VERSION` in `tools/spinegen.py`.

The spine files themselves are not byte-identical across Pillow versions (text lands a pixel or two differently between the laptop's Pillow 12 and the server's 10.2), so deleting `data/manifest.json` makes whichever machine builds next redraw them all. They look the same; the manifest is what keeps them from churning.

The build also prints what it is unsure of: covers that look like product photos rather than flat cover art, spine photos it cannot use, and the books whose height is still an estimate (measure those and add them to `data/overrides.json`).

Fonts in `tools/fonts/` are under the SIL Open Font License (`tools/fonts/licenses/`).
