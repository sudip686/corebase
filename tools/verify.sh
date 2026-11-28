#!/usr/bin/env bash
# Quiet pre-deploy gate: runs the same steps as `make predeploy` but prints one line per step.
# Full output goes to /tmp/cb-verify.log; on failure the last lines of the failing step are shown.
# Usage: tools/verify.sh [--e2e]
set -u
LOG=/tmp/cb-verify.log; : > "$LOG"
cd "$(dirname "$0")/.."
steps=("test:make test" "check:make check" "smoke:make smoke" "regression:make regression")
[ "${1:-}" = "--e2e" ] && steps+=("e2e:python tools/browser/e2e.py")
for s in "${steps[@]}"; do
  name=${s%%:*}; cmd=${s#*:}; start=$(date +%s)
  out=$(bash -c "$cmd" 2>&1); rc=$?
  printf '\n===== %s (%s) rc=%s\n%s\n' "$name" "$cmd" "$rc" "$out" >> "$LOG"
  summary=$(printf '%s\n' "$out" | grep -E "passed|failed|error|checks passed|all routes|steps passed|FAIL" | tail -1)
  if [ $rc -ne 0 ]; then
    echo "FAIL $name ($(( $(date +%s) - start ))s): ${summary:-exit $rc}"
    printf '%s\n' "$out" | tail -40
    echo "(full log: $LOG)"; exit $rc
  fi
  echo "ok   $name ($(( $(date +%s) - start ))s): $summary"
done
echo "verify: all checks passed — safe to deploy"
