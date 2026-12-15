#!/usr/bin/env bash
# Re-extract the equipment database from an installed copy of the game.
#   tools/extract_db.sh                                  # uses /Applications/Echiquier Theaters of Operations.app
#   tools/extract_db.sh "/path/to/Echiquier Theaters of Operations.app"
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
app="${1:-/Applications/Echiquier Theaters of Operations.app}"
web="$app/Contents/Resources/web"
[ -f "$web/en/js/db.js" ] || { echo "error: game files not found in $web" >&2; exit 1; }
dest="$here/../src/echiquier/data/database.json"
tmp="$(mktemp)"
"$here/run_js.sh" "$here/extract_db.js" "$web" > "$tmp"
mv "$tmp" "$dest"
echo "database written to $dest"
