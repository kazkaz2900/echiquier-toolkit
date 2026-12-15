#!/usr/bin/env bash
# Regenerate tests/fixtures/parity.json by running the game's own simulation code.
#   tools/gen_parity.sh ["/Applications/Echiquier Theaters of Operations.app"]
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
app="${1:-/Applications/Echiquier Theaters of Operations.app}"
web="$app/Contents/Resources/web"
[ -d "$web" ] || { echo "error: $web not found — pass the path of the game's .app" >&2; exit 1; }
mkdir -p "$here/../tests/fixtures"
"$here/run_js.sh" "$here/gen_parity.js" "$web" > "$here/../tests/fixtures/parity.json"
echo "wrote tests/fixtures/parity.json"
