#!/usr/bin/env bash
# Pilot (EXPERIMENT_PLAN.md 8.1) Claude configs on the 6 dev notices.
# Requires ANTHROPIC_API_KEY in the environment or ~/.config/scholarfit/anthropic_key (chmod 600). Spend is appended to logs/api_spend.jsonl and
# every request is refused once the ledger total reaches BUDGET (default $20).
#   stage1: preflight token counts, D low x2, D medium x2, E low/medium, F low/medium
#   stage2 <effort>: C (Opus chunk) once at the effort chosen from stage1
set -euo pipefail
cd "$(dirname "$0")/../.."   # repo root
KEY_FILE="$HOME/.config/scholarfit/anthropic_key"
if [ -z "${ANTHROPIC_API_KEY:-}" ] && [ ! -f "$KEY_FILE" ]; then
  echo "No API key: export ANTHROPIC_API_KEY or save it to $KEY_FILE (chmod 600)" >&2; exit 2
fi
BUDGET="${BUDGET:-20}"
PY=.venv/bin/python
stage="${1:-stage1}"
mkdir -p logs
if [ "$stage" = stage1 ]; then
  $PY code/extract/extract_v2.py preflight | tee logs/pilot_preflight.log
  for run in run1 run2; do
    for effort in low medium; do
      $PY code/extract/extract_v2.py run --config D --effort "$effort" --tag "$run" --budget "$BUDGET" | tee -a logs/pilot_D.log
    done
  done
  for effort in low medium; do
    $PY code/extract/extract_v2.py run --config E --effort "$effort" --budget "$BUDGET" | tee -a logs/pilot_E.log
    $PY code/extract/extract_v2.py run --config F --effort "$effort" --budget "$BUDGET" | tee -a logs/pilot_F.log
  done
elif [ "$stage" = stage2 ]; then
  effort="${2:?usage: $0 stage2 low|medium}"
  $PY code/extract/extract_v2.py run --config C --effort "$effort" --budget "$BUDGET" | tee -a logs/pilot_C.log
else
  echo "usage: $0 [stage1 | stage2 low|medium]" >&2; exit 2
fi
$PY code/extract/extract_v2.py summary --csv evaluation/pilot_summary.csv
