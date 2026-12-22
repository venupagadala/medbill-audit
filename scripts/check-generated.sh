#!/usr/bin/env bash
# Fails when generated files do not match contracts/, data/samples/*/source.json, or the pipeline and
# rules that computed data/samples/*/results.json.
set -euo pipefail
cd "$(dirname "$0")/.."

fingerprint() {
  {
    ls contracts/python/src/medbill_contracts/models.py \
      services/api/internal/contract/contract.gen.go \
      apps/web/src/lib/api/schema.d.ts
    find data/samples -type f
  } | LC_ALL=C sort | xargs shasum -a 256
}

before=$(fingerprint)
make --no-print-directory generate >/dev/null
after=$(fingerprint)
if [ "$before" != "$after" ]; then
  diff <(echo "$before") <(echo "$after") || true
  echo "Generated files were out of date. They have been updated; review and commit them." >&2
  exit 1
fi
