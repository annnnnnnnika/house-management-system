#!/bin/sh
set -eu

cd "$(dirname "$0")/../backend"
export_file=$(mktemp)
trap 'rm -f "$export_file"' EXIT
uv export --locked --format requirements-txt --all-groups --no-emit-project > "$export_file"
uv run --locked --group audit pip-audit --strict --disable-pip --require-hashes -r "$export_file"
