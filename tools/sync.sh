#!/usr/bin/env bash
# Runs on the Optiplex (bookshelf-sync.timer): pull the Calibre library's
# metadata + covers from rypy, rebuild data/books.json, push if anything changed.
# Settings live in ~/.config/bookshelf.env:
#   RYPY=user@192.168.0.172
#   CALIBRE_LIB=/path/to/Calibre Library      (holds metadata.db)
#   CALIBRE_APPDB=/path/to/calibre-web/app.db  (optional, read status)
set -euo pipefail
ENV="${HOME}/.config/bookshelf.env"
if [[ ! -f "$ENV" ]]; then
  # this script throws away local changes: it must only ever run on the sync machine
  echo "no $ENV here: this is not the sync machine, nothing done" >&2
  exit 1
fi
source "$ENV"
# one git writer at a time: tools/curate.py (the shelf-scan app) takes the same lock
mkdir -p "${HOME}/.cache/bookshelf"
exec 9>"${HOME}/.cache/bookshelf/git.lock"
flock 9
REPO="$(cd "$(dirname "$0")/.." && pwd)"
MIRROR="${HOME}/.cache/bookshelf/lib"
mkdir -p "$MIRROR"

cd "$REPO"
# Start from exactly what is published. This checkout has nothing of its own
# worth keeping, so a build that died halfway, a push that failed or a rebase
# left stuck by an earlier night must not block tonight's run.
git rebase --abort 2>/dev/null || true
git merge --abort 2>/dev/null || true
git fetch -q origin
git reset -q --hard "origin/$(git rev-parse --abbrev-ref HEAD)"
git clean -fdq data covers spines

# metadata.db + every cover.jpg, nothing else (no book files leave rypy)
rsync -a --delete --prune-empty-dirs \
  --include='*/' --include='metadata.db' --include='cover.jpg' --exclude='*' \
  "${RYPY}:${CALIBRE_LIB}/" "$MIRROR/"

args=(--calibre "$MIRROR")
if [[ -n "${CALIBRE_APPDB:-}" ]]; then
  rsync -a "${RYPY}:${CALIBRE_APPDB}" "${HOME}/.cache/bookshelf/app.db"
  args+=(--appdb "${HOME}/.cache/bookshelf/app.db")
fi

# --nightly: a spine photo the build cannot use is reported and skipped, not fatal
if ! python3 tools/build.py --nightly "${args[@]}"; then
  echo "build failed; nothing committed" >&2
  git reset -q --hard
  git clean -fdq data covers spines
  exit 1
fi

# photo-spines/ is only ever committed from the laptop
git add -A data covers spines
if git diff --cached --quiet -- data covers spines; then
  git reset -q
  echo "no changes"
  exit 0
fi
git commit -q -m "sync: $(date +%F) from Calibre"
git push -q
echo "pushed"
