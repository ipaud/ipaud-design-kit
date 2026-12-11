#!/usr/bin/env bash
# The Kit's checks, as CI runs them; run it locally the same way.
#
#   scripts/check.sh standalone   no AKOS, no Playwright: the tests that need them skip
#   scripts/check.sh full         needs AKOS_HOME (an AKOS checkout with external rule roots)
#                                 and IPAUD_TEST_PLAYWRIGHT_DIR (a folder with node_modules/playwright);
#                                 a skipped test fails the run, so a missing tool cannot pass silently
#
# PYTHON picks the interpreter (default python3). Installs nothing.
set -euo pipefail

mode=${1:-standalone}
cd "$(dirname "$0")/.."
py=${PYTHON:-python3}

"$py" -m py_compile scripts/*.py lab/*.py rules/design/*.py tests/*.py
for f in lab/*.mjs lab/web/*.js; do node --check "$f"; done
"$py" scripts/validate.py

case $mode in
  standalone)
    env -u AKOS_HOME -u AKOS_REAL_HOME -u IPAUD_TEST_PLAYWRIGHT_DIR "$py" -m unittest discover -s tests
    ;;
  full)
    : "${AKOS_HOME:?set AKOS_HOME to an AKOS checkout}"
    : "${IPAUD_TEST_PLAYWRIGHT_DIR:?set IPAUD_TEST_PLAYWRIGHT_DIR to a folder with node_modules/playwright}"
    AKOS_REAL_HOME=${AKOS_REAL_HOME:-$AKOS_HOME}
    AKOS_PYTHON_BIN=${AKOS_PYTHON_BIN:-$(command -v "$py")}
    export AKOS_REAL_HOME AKOS_PYTHON_BIN
    log=$(mktemp)
    trap 'rm -f "$log"' EXIT
    "$py" -m unittest discover -s tests 2>&1 | tee "$log"
    # The unittest summary line, even if a warning was printed after it.
    summary=$(grep -E '^(OK|FAILED)( \(.*\))?$' "$log" | tail -n 1)
    if [ "$summary" != "OK" ]; then
      echo "full mode: '$summary': skipped or expected-failure tests are not allowed; every tool must be present" \
        "(the WebSocket test also needs a non-loopback IP)" >&2
      exit 1
    fi
    "$AKOS_HOME/bin/akos" benchmark run --root ./benchmarks --rules-root .
    ;;
  *)
    echo "usage: $0 [standalone|full]" >&2
    exit 2
    ;;
esac
