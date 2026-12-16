#!/usr/bin/env bash
# Only for the disposable Compose project used by CI.
set -euo pipefail
[[ ${HMS_DISPOSABLE_COMPOSE:-} == 1 ]]
version=sha-${GITHUB_SHA:?}
repo=localhost:5000/hms
push_local() {
  docker push "$repo:$1" >&2
  local ref
  ref=$(docker inspect -f '{{index .RepoDigests 0}}' "$repo:$1")
  [[ $ref =~ ^localhost:5000/hms@sha256:[0-9a-f]{64}$ ]]
  docker pull "$ref" >&2
  test "$(docker inspect -f '{{.Id}}' "$ref")" = "$(docker inspect -f '{{.Id}}' "$repo:$1")"
  echo "$ref"
}
previous=$(push_local previous)
candidate=$(push_local "$version")
test "$candidate" != "$previous"
echo "HMS_DIGEST previous=$previous candidate=$candidate"
export COMPOSE_FILE=compose.yaml:compose.image.yaml
export HMS_IMAGE=$candidate
docker compose config --format json | jq -e 'all(.services[]; has("build")|not)'
docker compose up --wait --wait-timeout 120 --no-build
check_version() {
  curl -fsS --retry 8 --retry-connrefused http://127.0.0.1:8000/ready
  curl -fsS http://127.0.0.1:8000/version | jq -e --arg v "$1" '.version == $v'
  for service in api worker relay expiry; do
    test "$(docker inspect -f '{{.Image}}' "$(docker compose ps -q "$service")")" = "$(docker image inspect -f '{{.Id}}' "$HMS_IMAGE")"
  done
}
check_version "$version"
python3 scripts/check-delivery.py
export HMS_BACKUP_DIR
HMS_BACKUP_DIR=$(mktemp -d)
# The previous release only accepts revision 0001. Park the additive data
# before the destructive downgrade on this disposable CI volume.
docker compose stop api expiry relay worker
portal_data="$HMS_BACKUP_DIR/portal.data"
docker compose exec -T database pg_dump -U hms -Fc --data-only \
  -t platform_operator -t subscription -t contact -t inquiry -t notification_seen hms > "$portal_data"
docker compose exec -T database pg_restore --list < "$portal_data" > /dev/null
docker compose run --rm --no-deps -T migrate python -m hms.db downgrade 0001
bash scripts/switch-image.sh "$previous" 0.12.0 rollback
export HMS_IMAGE=$previous
check_version 0.12.0
# A full restore is isolated from the live volume's application database.
docker compose exec -T database createdb -U hms hms_restore
docker compose exec -T database pg_restore -U hms --exit-on-error -d hms_restore < "$HMS_BACKUP_DIR"/*.dump
for db in hms hms_restore; do
  docker compose exec -T database psql -U hms -d "$db" -At -v ON_ERROR_STOP=1 \
    -c "SELECT id,charge_id,status,amount_minor FROM payment ORDER BY id" > "$HMS_BACKUP_DIR/$db.rows"
done
test -s "$HMS_BACKUP_DIR/hms.rows"
cmp "$HMS_BACKUP_DIR/hms.rows" "$HMS_BACKUP_DIR/hms_restore.rows"
docker compose exec -T database dropdb -U hms hms_restore
docker compose stop api expiry relay worker
export HMS_IMAGE=$candidate
docker compose run --rm --no-deps -T migrate python -m hms.db upgrade
docker compose run --rm --no-deps -T grants
docker compose exec -T database pg_restore -U hms --exit-on-error --data-only -d hms < "$portal_data"
docker compose exec -T database psql -U hms -d hms -Atc 'SELECT count(*) FROM platform_operator' | grep -qx 1
bash scripts/switch-image.sh "$candidate" "$version" upgrade
export HMS_IMAGE=$candidate
check_version "$version"
echo "HMS_ROLLBACK verified"
if [[ -n ${RUNNER_TEMP:-} ]]; then
  mkdir -p "$RUNNER_TEMP/release"
  skopeo copy --preserve-digests --src-tls-verify=false "docker://$candidate" "dir:$RUNNER_TEMP/release"
  test "sha256:$(sha256sum "$RUNNER_TEMP/release/manifest.json" | cut -d' ' -f1)" = "${candidate##*@}"
  echo "${candidate##*@}" > "$RUNNER_TEMP/release.digest"
fi
