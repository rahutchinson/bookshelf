# Real spine photos

A photo here replaces the generated spine for that book.

1. Photograph the spine straight on, on a plain mid-tone surface such as a
   wooden table: it contrasts with dark and light spines alike. Avoid a white
   spine on a white surface or a black one on a dark surface.
   Shoot the spine upright, or lying with the top of the book to the left.
   A little tilt is fine; the build straightens it.
2. Save it here as `<name>.jpg` (or `.jpeg`, `.png`, `.webp`; export iPhone
   HEIC photos as JPEG), where `<name>` is any of:
   - the book's id (`ke755c669d8`: the `#...` part of its address on the site),
   - its ISBN (`0441172717`),
   - its short title in lower case with hyphens (`dune`, `the-martian`,
     `project-hail-mary`).
3. Run `python3 tools/build.py`, look at the result, commit and push.

The build finds the spine against the background, cuts the background away
and scales the spine to 1000 px tall as `spines/<id>.webp`. The book's
thickness on the shelf then comes from the photo's shape, so the photo is
never stretched. (If you have also recorded a measured `t_cm`, that wins and
the photo is cropped a little at the sides to fit; the build says so when the
two disagree by more than 10%.)

- A photo you have already cropped to the spine is used as it is. To be
  certain nothing is trimmed, end the name with `-raw` (`dune-raw.jpg`).
- The build checks the result against the book's page count. If the photo
  would make the book more than about twice as thick or thin as its pages
  allow (the usual cause: the table was not cut away), or the spine cannot be
  told from the background, it stops with a message naming the file and
  publishes nothing. Crop the photo by hand, or, if the photo is right and the
  page count is wrong, record `pages` or `t_cm` (below).
- The nightly job never stops for a photo: it reports an unusable one, keeps
  the drawn spine for that book and carries on. So always run the build here
  and look at the result before pushing a photo.
- Originals larger than 2000 px are scaled down in place, because this folder
  is published with the site. Keep the full-size photo elsewhere if you want it.
- A file that matches no book, or is not an image the build reads, is
  reported and ignored.

If you measure the book while you are at it, record it in
`data/overrides.json` (or on the book's entry in `data/curated.json`):

    "dune": { "h_cm": 17.5, "t_cm": 3.2 }

Measured values beat every lookup and estimate.
