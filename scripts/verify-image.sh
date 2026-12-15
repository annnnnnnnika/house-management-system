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
bash scripts/switch-image.sh "$previous" 0.12.0 rollback
export HMS_IMAGE=$previous
check_version 0.12.0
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
