#!/usr/bin/env bash
# Run a tools/*.js script with Node.js, or with macOS's built-in JavaScriptCore (jsc) when Node is absent.
#   tools/run_js.sh tools/extract_db.js <args...>
set -euo pipefail
script="$1"; shift
if command -v node >/dev/null 2>&1; then
  exec node "$script" "$@"
fi
JSC=/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc
if [ -x "$JSC" ]; then
  exec "$JSC" "$script" -- "$@"
fi
echo "error: neither node nor jsc found — install Node.js (https://nodejs.org)" >&2
exit 1
