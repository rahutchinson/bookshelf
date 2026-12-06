"""Review sheet: every cover next to its spine, to judge how well they match.

usage: python3 tools/spine_sheet.py OUT_PREFIX [id ...]
Writes OUT_PREFIX0.png, OUT_PREFIX1.png, ... (15 books each).
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parent.parent
TILE_H, PER = 420, 15


def main():
    prefix, want = sys.argv[1], set(sys.argv[2:])
    books = [b for b in json.loads((REPO / "data/books.json").read_text())["books"] if not want or b["id"] in want]
    font = ImageFont.truetype(str(REPO / "tools/fonts/BarlowCondensed-SemiBold.ttf"), 17)
    for n in range(0, len(books), PER):
        tiles = []
        for b in books[n:n + PER]:
            sp = Image.open(REPO / b["spine"].split("?")[0]).convert("RGB")
            sp = sp.resize((max(6, round(sp.width * TILE_H / sp.height)), TILE_H), Image.LANCZOS)
            cv = None
            if b["cover"]:
                cv = Image.open(REPO / b["cover"].split("?")[0]).convert("RGB")
                cv = cv.resize((round(cv.width * 300 / cv.height), 300), Image.LANCZOS)
            w = (cv.width if cv else 0) + sp.width + 26
            t = Image.new("RGB", (max(w, 120), TILE_H + 26), (178, 160, 134))
            if cv:
                t.paste(cv, (4, TILE_H - 300))
            t.paste(sp, ((cv.width if cv else 0) + 12, 0))
            ImageDraw.Draw(t).text((4, TILE_H + 4), f"{b['id']} {b['size']['h_cm']}x{b['size']['t_cm']} {b['size']['source'][:3]}", font=font, fill=(20, 20, 20))
            tiles.append(t)
        sheet = Image.new("RGB", (sum(t.width for t in tiles), TILE_H + 26), (178, 160, 134))
        x = 0
        for t in tiles:
            sheet.paste(t, (x, 0))
            x += t.width
        out = f"{prefix}{n // PER}.png"
        sheet.save(out)
        print(out)


if __name__ == "__main__":
    main()
