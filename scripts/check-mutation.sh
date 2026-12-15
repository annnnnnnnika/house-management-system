#!/bin/sh
set -eu

cd "$(dirname "$0")/../backend"
uv run --locked --group mutation mutmut run --max-children 2
uv run --locked --group mutation mutmut export-cicd-stats
uv run --locked --group mutation mutmut results
python3 ../scripts/check-test-results.py mutation mutants/mutmut-cicd-stats.json
