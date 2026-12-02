#!/usr/bin/env bash
# RC image build attempt (design section 4): the release candidate image built with frappe_docker's documented custom-image method
# (docs/02-setup/02-build-setup.md: images/custom/Containerfile, apps.json passed as the BuildKit secret apps_json) from the pinned frappe_docker commit:
#   frappe v16.60.2 + erpnext v16.60.0 + paris_erp from TARGET.
# paris_erp lives in the sub folder apps/paris_erp of this repository, and `bench get-app` needs an app at the root of a git repository. So a one-commit
# repository holding exactly that sub tree is made on the runner and served to the build by `git daemon` (nothing is pushed anywhere); the tree hash of
# that repository is the tree hash of apps/paris_erp at TARGET (checked below), so the image holds the reviewed bytes.
# Then: the image is checked (versions, every app file hash equal to git), pushed to a throw-away local registry (a repo digest), and to GHCR if the
# token may (ghcr.io/<owner>/paris-erp:<TARGET>). A refused push is recorded, not hidden.
#   env: TARGET, REPO_URL, GHCR_OWNER, GITHUB_TOKEN, GITHUB_ACTOR, PUSH (yes|no), FRAPPE_REF, ERPNEXT_REF
# Output: $REL/rc_image.json
set -uo pipefail
cd "$(dirname "$0")/../.."
. scripts/release/lib.sh
: "${TARGET:?TARGET}" "${REPO_URL:?REPO_URL}" "${GHCR_OWNER:?GHCR_OWNER}"
FRAPPE_REF=${FRAPPE_REF:-v16.60.2}; ERPNEXT_REF=${ERPNEXT_REF:-v16.60.0}; PUSH=${PUSH:-yes}
OWNER=$(echo "$GHCR_OWNER" | tr 'A-Z' 'a-z')
LOCAL=paris-erp:rc-${TARGET:0:12}
GHCR=ghcr.io/$OWNER/paris-erp:$TARGET
W=/tmp/rcbuild; rm -rf $W; mkdir -p $W/repos/paris_erp $W/src
J=$REL/rc_image.json
python3 - "$J" <<'PY'
import json, sys
json.dump({"built": False, "pushed_ghcr": False, "recipe": {}}, open(sys.argv[1], "w"))
PY
upd() { python3 - "$J" "$@" <<'PY'
import json, sys
p = sys.argv[1]; d = json.load(open(p))
for kv in sys.argv[2:]:
    k, v = kv.split("=", 1)
    if v.startswith("@"):
        v = open(v[1:]).read()
    else:
        try:
            v = json.loads(v)
        except Exception:
            pass
    cur = d
    parts = k.split(".")
    for x in parts[:-1]:
        cur = cur.setdefault(x, {})
    cur[parts[-1]] = v
json.dump(d, open(p, "w"), indent=1)
PY
}

FD_COMMIT=$(grep -oE '^ *FD_COMMIT=[0-9a-f]{40}' scripts/demo_up.sh | cut -d= -f2)
git init -q $W/fd && git -C $W/fd remote add origin https://github.com/frappe/frappe_docker
git -C $W/fd fetch -q --depth 1 origin "$FD_COMMIT" && git -C $W/fd checkout -q FETCH_HEAD || { check rc_image_frappe_docker_fetched "$FW" "frappe_docker $FD_COMMIT" "fetch failed"; exit 1; }
[ -f $W/fd/images/custom/Containerfile ] || { check rc_image_custom_containerfile_present "$FW" "images/custom/Containerfile" "missing"; exit 1; }

# the app-only repository
git archive "$TARGET" apps/paris_erp | tar -x -C $W/src
cp -a $W/src/apps/paris_erp/. $W/repos/paris_erp/
git -C $W/repos/paris_erp init -q -b rc
git -C $W/repos/paris_erp add -A
GIT_AUTHOR_NAME=ci GIT_AUTHOR_EMAIL=ci@example.invalid GIT_COMMITTER_NAME=ci GIT_COMMITTER_EMAIL=ci@example.invalid \
GIT_AUTHOR_DATE="2000-01-01T00:00:00Z" GIT_COMMITTER_DATE="2000-01-01T00:00:00Z" git -C $W/repos/paris_erp commit -q -m "paris_erp tree of $TARGET"
derived_tree=$(git -C $W/repos/paris_erp rev-parse 'HEAD^{tree}'); want_tree=$(git rev-parse "$TARGET:apps/paris_erp")
check rc_image_app_source_tree_equals_target_commit_tree "$([ "$derived_tree" = "$want_tree" ] && echo PASS || echo "$FW")" "tree of apps/paris_erp at $TARGET = $want_tree" "built from tree $derived_tree"
(cd $W/repos/paris_erp && find . -type f -not -path './.git/*' -print0 | sort -z | xargs -0 sha256sum) > $W/app_files.sha256
GW=$(docker network inspect bridge -f '{{(index .IPAM.Config 0).Gateway}}')
git daemon --reuseaddr --base-path=$W/repos --export-all --listen=0.0.0.0 --port=9418 --detach --pid-file=$W/gd.pid $W/repos
sleep 2
docker run --rm alpine/git ls-remote "git://$GW/paris_erp" 2>&1 | head -2 | sed 's/^/INFO paris_release git daemon ls-remote from a container: /'
cat > $W/fd/apps.json <<JSON
[
  {"url": "https://github.com/frappe/erpnext", "branch": "$ERPNEXT_REF"},
  {"url": "git://$GW/paris_erp", "branch": "rc"}
]
JSON
upd "recipe.frappe_docker_commit=\"$FD_COMMIT\"" "recipe.containerfile=\"images/custom/Containerfile\"" "recipe.frappe=\"$FRAPPE_REF\"" "recipe.erpnext=\"$ERPNEXT_REF\"" \
    "recipe.paris_erp_source=\"apps/paris_erp at $TARGET, tree $want_tree (one-commit repository served by git daemon during the build)\"" "recipe.apps_json=@$W/fd/apps.json"

info "building $LOCAL (about 20-40 minutes)"
start=$(date +%s)
( cd $W/fd && DOCKER_BUILDKIT=1 docker build \
    --build-arg=FRAPPE_PATH=https://github.com/frappe/frappe --build-arg=FRAPPE_BRANCH=$FRAPPE_REF \
    --secret=id=apps_json,src=apps.json \
    --label org.opencontainers.image.source="$REPO_URL" --label org.opencontainers.image.revision="$TARGET" --label org.opencontainers.image.title="paris-erp RC" \
    --tag "$LOCAL" --file images/custom/Containerfile . ) > $REL/logs/rc_image_build.log 2>&1
rc=$?
kill "$(cat $W/gd.pid 2>/dev/null)" 2>/dev/null || true
tail -25 $REL/logs/rc_image_build.log | cut -c1-220
check rc_image_built "$(ok_or_fail $rc)" "docker build of the custom image succeeds" "exit $rc after $(( $(date +%s) - start )) s"
[ "$rc" = 0 ] || { upd "build_error=\"docker build failed (see rc_image_build.log tail in the job log)\""; exit 1; }

id=$(docker image inspect "$LOCAL" --format '{{.Id}}'); size=$(docker image inspect "$LOCAL" --format '{{.Size}}'); created=$(docker image inspect "$LOCAL" --format '{{.Created}}')
base=$(docker image inspect python:3.14-slim-trixie --format '{{index .RepoDigests 0}}' 2>/dev/null)
upd built=true "image_id=\"$id\"" "size_bytes=$size" "created=\"$created\"" "local_tag=\"$LOCAL\"" "recipe.base_image_unpinned=\"python:3.14-slim-trixie (not pinned; local digest if known: ${base:-unknown})\""
info "image id $id, $size bytes"

# what is inside
docker run --rm --entrypoint bash -v $W/app_files.sha256:/tmp/app_files.sha256:ro "$LOCAL" -c '
  cd /home/frappe/frappe-bench && echo "apps: $(ls apps | tr "\n" " ")" && ./env/bin/bench version 2>/dev/null || bench version;
  ./env/bin/python -c "import frappe, erpnext, paris_erp; print(\"frappe\", frappe.__version__, \"erpnext\", erpnext.__version__, \"paris_erp\", paris_erp.__version__, paris_erp.__file__)";
  cd apps/paris_erp && n=$(wc -l < /tmp/app_files.sha256) && bad=$(sha256sum -c /tmp/app_files.sha256 2>&1 | grep -vc ": OK$"); echo "app files: $n listed, $bad not identical to git"' 2>&1 | tr -d '\r' | tee $REL/logs/rc_image_inspect.log
bad=$(grep -oE 'app files: [0-9]+ listed, [0-9]+' $REL/logs/rc_image_inspect.log | grep -oE '[0-9]+$' | tail -1)
fv=$(grep -oE '^frappe [^ ]+ erpnext [^ ]+' $REL/logs/rc_image_inspect.log | tail -1)
check rc_image_app_files_identical_to_git "$([ "${bad:-x}" = 0 ] && echo PASS || echo "$FW")" "every file of apps/paris_erp in the image has the sha256 of the file in git" "not identical: ${bad:-unknown}"
check rc_image_versions "$([ "$fv" = "frappe ${FRAPPE_REF#v} erpnext ${ERPNEXT_REF#v}" ] && echo PASS || echo "$FW")" "frappe ${FRAPPE_REF#v} erpnext ${ERPNEXT_REF#v}" "$fv"
upd "inspect.versions=\"$fv\"" "inspect.app_files_not_identical=${bad:-null}"

# a repo digest from a throw-away local registry (what a registry would assign to these layers)
docker run -d --rm --name rcreg -p 127.0.0.1:5000:5000 registry:2 > /dev/null 2>&1 && sleep 3
if docker tag "$LOCAL" localhost:5000/paris-erp:rc && docker push -q localhost:5000/paris-erp:rc > $REL/logs/rc_local_push.log 2>&1; then
  ld=$(docker image inspect localhost:5000/paris-erp:rc --format '{{index .RepoDigests 0}}' | sed 's/.*@//')
  info "local registry digest $ld"; upd "local_registry_digest=\"$ld\""
else info "local registry push failed: $(tail -2 $REL/logs/rc_local_push.log | tr '\n' ' ')"; fi
docker rm -f rcreg > /dev/null 2>&1 || true

# GHCR: the requested name first, then repository-scoped names (a package named like the repository is the one GITHUB_TOKEN may create and link)
if [ "$PUSH" = yes ] && [ -n "${GITHUB_TOKEN:-}" ]; then
  upd ghcr.attempted=true "ghcr.reference=\"$GHCR\""
  if echo "$GITHUB_TOKEN" | docker login ghcr.io -u "${GITHUB_ACTOR:-ci}" --password-stdin > $REL/logs/ghcr_login.log 2>&1; then
    n=0; pushed=no; attempts=""
    for name in "ghcr.io/$OWNER/paris-erp:$TARGET" "ghcr.io/$OWNER/${REPO_URL##*/}/paris-erp:$TARGET" "ghcr.io/$OWNER/${REPO_URL##*/}:paris-erp-$TARGET"; do
      n=$((n+1)); docker tag "$LOCAL" "$name"
      if docker push "$name" > $REL/logs/ghcr_push_$n.log 2>&1; then
        gd=$(docker image inspect "$name" --format '{{index .RepoDigests 0}}' 2>/dev/null | sed 's/.*@//'); [ -n "$gd" ] || gd=$(grep -oE 'digest: sha256:[0-9a-f]{64}' $REL/logs/ghcr_push_$n.log | tail -1 | cut -d' ' -f2)
        base=${name%%:*}
        upd pushed_ghcr=true "ghcr.reference=\"$name\"" "ghcr.digest=\"$gd\"" "ghcr.pull_by_digest=\"$base@$gd\""
        check rc_image_pushed_to_ghcr PASS "push of $name is accepted" "digest $gd"; pushed=yes; break
      else
        err=$(tail -3 $REL/logs/ghcr_push_$n.log | tr '\n' ' ' | cut -c1-300); attempts="$attempts [$name: $err]"
        info "GHCR push $n refused for $name: $err"; tail -12 $REL/logs/ghcr_push_$n.log | cut -c1-200 | sed 's/^/    /'
      fi
    done
    if [ "$pushed" != yes ]; then upd "ghcr.error=\"$attempts\""; check rc_image_pushed_to_ghcr "$FW" "a push to ghcr.io/$OWNER is accepted" "refused:$attempts"; fi
  else
    err=$(tail -2 $REL/logs/ghcr_login.log | tr '\n' ' ' | cut -c1-300); upd "ghcr.error=\"login: $err\""; check rc_image_pushed_to_ghcr "$FW" "login to ghcr.io" "$err"
  fi
else
  upd ghcr.attempted=false; info "GHCR push not attempted (PUSH=$PUSH)"
fi
exit 0
