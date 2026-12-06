# Real spine photos

A photo here replaces the generated spine for that book.

1. Photograph the spine straight on, filling the frame, on a plain background.
   Shoot the spine upright, or lying with the top of the book to the left.
2. Save it here as `<name>.jpg` (or `.jpeg`, `.png`, `.webp`), where `<name>` is any of:
   - the book's id (`ke755c669d8`: the `#...` part of its address on the site),
   - its ISBN (`0441172717`),
   - its short title in lower case with hyphens (`dune`, `the-martian`,
     `project-hail-mary`).
3. Run `python3 tools/build.py`, look at the result, commit and push.

The build turns the photo upright, trims a plain border, and scales it to
1000 px tall as `spines/<id>.webp`. The book's thickness on the shelf then
comes from the photo's shape, so the photo is never stretched. A file that
matches no book is reported and ignored.

If you measure the book while you are at it, record it in
`data/overrides.json` (or on the book's entry in `data/curated.json`):

    "dune": { "h_cm": 17.5, "t_cm": 3.2 }

Measured values beat every lookup and estimate.
