#!/usr/bin/env bash
# Runs on the Optiplex (bookshelf-sync.timer): pull the Calibre library's
# metadata + covers from rypy, rebuild data/books.json, push if anything changed.
# Settings live in ~/.config/bookshelf.env:
#   RYPY=user@192.168.0.172
#   CALIBRE_LIB=/path/to/Calibre Library      (holds metadata.db)
#   CALIBRE_APPDB=/path/to/calibre-web/app.db  (optional, read status)
set -euo pipefail
source "${HOME}/.config/bookshelf.env"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
MIRROR="${HOME}/.cache/bookshelf/lib"
mkdir -p "$MIRROR"

cd "$REPO"
git pull -q --rebase

# metadata.db + every cover.jpg, nothing else (no book files leave rypy)
rsync -a --delete --prune-empty-dirs \
  --include='*/' --include='metadata.db' --include='cover.jpg' --exclude='*' \
  "${RYPY}:${CALIBRE_LIB}/" "$MIRROR/"

args=(--calibre "$MIRROR")
if [[ -n "${CALIBRE_APPDB:-}" ]]; then
  rsync -a "${RYPY}:${CALIBRE_APPDB}" "${HOME}/.cache/bookshelf/app.db"
  args+=(--appdb "${HOME}/.cache/bookshelf/app.db")
fi

python3 tools/build.py "${args[@]}"

git add -A data covers spines
if git diff --cached --quiet -- data/books.json covers spines; then
  git reset -q
  echo "no changes"
  exit 0
fi
git commit -q -m "sync: $(date +%F) from Calibre"
git push -q
echo "pushed"
