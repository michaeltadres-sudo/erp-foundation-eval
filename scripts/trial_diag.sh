#!/usr/bin/env bash
# Writes the requests the server answered with 404/5xx (what the cashier sees as "Not found") to NOT_FOUND_LOG.txt.
cd "$(dirname "$0")/.." || exit 1
OUT=NOT_FOUND_LOG.txt
{
  echo "== $(date '+%F %T') requests answered 404 or 5xx (newest last) =="
  for c in $(docker ps --format '{{.Names}}' | grep -E 'frontend|backend'); do
    echo "--- $c"
    docker logs --tail 3000 "$c" 2>&1 | grep -E '" (404|500|502|503) |NotFound|DoesNotExist|Failed to get method|404 ' | tail -40 | cut -c1-300
  done
} > "$OUT"
echo "Done. Open $OUT"
