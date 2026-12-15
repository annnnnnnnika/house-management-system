#!/usr/bin/env bash
# Build the release once, after warming the dependency layers in a scratch context.
set -euo pipefail
sha=${GITHUB_SHA:-$(git rev-parse HEAD)}
version=sha-$sha
repo=localhost:5000/hms
baseline=c35b226c1cdacd1e7482c4cead0dbdb85765a672
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
build() {
  local name=$1 source=$2
  shift 2
  docker buildx build --load --provenance=false --progress=plain -t "$repo:$name" \
    -f "$source/backend/Dockerfile" "$@" "$source"
}
measure() {
  local name=$1 ref=$2 context="$work/$1"
  shift 2
  mkdir "$context"
  git archive "$ref" .dockerignore backend/Dockerfile backend/pyproject.toml backend/uv.lock backend/src openapi.yaml | tar -C "$context" -x
  cp "$context/backend/src/hms/__init__.py" "$work/original"
  echo '# isolated cache measurement' >> "$context/backend/src/hms/__init__.py"
  build "warm-$name" "$context" "$@"
  mv "$work/original" "$context/backend/src/hms/__init__.py"
  local start=$SECONDS
  build "$name" "$context" "$@"
  local elapsed=$((SECONDS-start)) size
  size=$(docker image inspect -f '{{.Size}}' "$repo:$name")
  echo "HMS_METRIC $name bytes=$size rebuild_seconds=$elapsed"
}
measure previous "$baseline"
measure "$version" "$sha" --build-arg "APP_VERSION=$version"
docker run --rm "$repo:$version" python -c '
import importlib.util,os
from hms.infrastructure.database import expected_revisions
assert os.getuid()==os.getgid()==10001
assert expected_revisions()
assert all(importlib.util.find_spec(m) is None for m in ("pip","uv","ruff","mypy","pytest"))
'
test "$(docker image inspect -f '{{.Size}}' "$repo:$version")" -le $((160*1024*1024))
