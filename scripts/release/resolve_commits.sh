#!/usr/bin/env bash
# Decide which commits the run is about and write them to $GITHUB_OUTPUT.
#   env: IN_TARGET, IN_PREVIOUS (workflow_dispatch inputs, may be empty), EVENT, SHA (github.sha), REPO_URL
# push on paris-integration: target = the pushed commit; previous = the newest paris-build-<n> tip that is not the target.
set -uo pipefail
cd "$(dirname "$0")/../.."
. scripts/release/lib.sh
OUT=${GITHUB_OUTPUT:-/dev/stdout}
target=${IN_TARGET:-}; previous=${IN_PREVIOUS:-}
[ -n "$target" ] || target=${SHA:?SHA is required when target_commit is empty}
git fetch -q --no-tags origin '+refs/heads/*:refs/remotes/origin/*' 2>/dev/null || true
if [ -z "$previous" ]; then
  for n in $(git for-each-ref --format='%(refname:strip=3)' 'refs/remotes/origin/paris-build-*' | sed 's/^paris-build-//' | grep -E '^[0-9]+$' | sort -rn); do
    c=$(git rev-parse "origin/paris-build-$n"); if [ "$c" != "$target" ]; then previous=$c; info "previous_commit defaults to the tip of paris-build-$n ($c)"; break; fi
  done
fi
resolve() { git rev-parse --verify -q "$1^{commit}" 2>/dev/null || { git fetch -q --no-tags origin "$1" 2>/dev/null && git rev-parse --verify -q FETCH_HEAD^{commit}; }; }
t=$(resolve "$target") || { echo "target_commit $target cannot be found"; exit 1; }
git cat-file -e "$t:apps/paris_erp/pyproject.toml" 2>/dev/null || { echo "target_commit $t has no apps/paris_erp"; exit 1; }
p=""; have_prev=no
if [ -n "$previous" ]; then
  p=$(resolve "$previous") || { echo "previous_commit $previous cannot be found"; exit 1; }
  git cat-file -e "$p:apps/paris_erp/pyproject.toml" 2>/dev/null || { echo "previous_commit $p has no apps/paris_erp"; exit 1; }
  have_prev=yes
  if git merge-base --is-ancestor "$p" "$t"; then info "previous_commit is an ancestor of target_commit ($(git rev-list --count "$p..$t") commits between)"
  else info "previous_commit is NOT an ancestor of target_commit"; fi
else
  info "no previous_commit (first build): the upgrade and rollback tests are skipped and recorded as NOT TESTED"
fi
{ echo "target=$t"; echo "previous=$p"; echo "have_previous=$have_prev"; echo "target_short=${t:0:7}"; } >> "$OUT"
info "target $t ($(git log -1 --format=%s "$t" | cut -c1-120))"
[ -z "$p" ] || info "previous $p ($(git log -1 --format=%s "$p" | cut -c1-120))"
