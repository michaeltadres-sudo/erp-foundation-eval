#!/usr/bin/env bash
# Start the pinned stack exactly like the four suite workflows do (frappe_docker commit from scripts/demo_up.sh, image frappe/erpnext:v16.60.0).
# Run from the repository root. Prints the versions; exits 1 if the stack does not answer.
set -uo pipefail
cd "$(dirname "$0")/../.."
. scripts/release/lib.sh
IMAGE_TAG=${ERPNEXT_IMAGE_TAG:-v16.60.0}
FD_COMMIT=$(grep -oE '^ *FD_COMMIT=[0-9a-f]{40}' scripts/demo_up.sh | cut -d= -f2)
info "frappe_docker commit: $FD_COMMIT"
rm -rf frappe_docker; git init -q frappe_docker && git -C frappe_docker remote add origin https://github.com/frappe/frappe_docker
git -C frappe_docker fetch -q --depth 1 origin "$FD_COMMIT" && git -C frappe_docker checkout -q FETCH_HEAD || { echo "cannot fetch frappe_docker $FD_COMMIT"; exit 1; }
sed -i -E "s#frappe/erpnext:v[0-9.]+#frappe/erpnext:$IMAGE_TAG#g" frappe_docker/pwd.yml
info "compose image: $(grep -o 'frappe/erpnext:v[0-9.]*' frappe_docker/pwd.yml | sort -u | tr '\n' ' ')"
grep -E '^\s+image:' frappe_docker/pwd.yml | sed 's/^ *image: *//' | sort -u > "$REL/compose_images.txt"; echo "$FD_COMMIT" > "$REL/frappe_docker_commit.txt"
docker pull -q "frappe/erpnext:$IMAGE_TAG" > /dev/null
$COMPOSE up -d 2>&1 | tail -3
body=""
for i in $(seq 1 150); do body=$(curl -s -m 5 http://localhost:8080/api/method/ping || true); echo "$body" | grep -q pong && break; sleep 10; done
echo "$body" | grep -q pong || { echo "the stack does not answer"; exit 1; }
for i in $(seq 1 120); do st=$(docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' frappe_docker-create-site-1 2>/dev/null || true); [ "${st%% *}" = "exited" ] && break; sleep 10; done
info "create-site state: $st"
$COMPOSE exec -T backend bench version | tr -d '\r' | tee "$REL/bench_version.txt" | sed 's/^/INFO paris_release bench version: /'
$COMPOSE exec -T backend bench --site $SITE list-apps | grep -q "^erpnext" || { echo "erpnext is not installed on the site"; exit 1; }
