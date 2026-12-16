#!/usr/bin/env bash
# Switch a running local HMS Compose project. Schema changes require a separate migration plan.
set -euo pipefail
umask 077
export HMS_IMAGE=${1:?repository@sha256 required}
version=${2:?expected version required}
mode=${3:?upgrade or rollback required}
[[ $mode == upgrade || $mode == rollback ]]
[[ $HMS_IMAGE =~ ^[^[:space:]@]+@sha256:[0-9a-f]{64}$ ]]
export COMPOSE_FILE=compose.yaml:compose.image.yaml
backup_dir=${HMS_BACKUP_DIR:-"$HOME/.local/state/hms"}
mkdir -p "$backup_dir"
exec 9>"$backup_dir/switch.lock"
flock -n 9 || exit 1
docker pull "$HMS_IMAGE"
dc() { docker compose "$@"; }
db() { dc exec -T database "$@"; }
snapshot() {
  db psql -U hms -At -v ON_ERROR_STOP=1 -c "
  SELECT id,status,total_minor,version FROM charge ORDER BY id;
  SELECT id,status,amount_minor,reason FROM payment ORDER BY id;
  SELECT id,status,revision FROM report ORDER BY id;" | sha256sum
}
dc run --rm -T --no-deps migrate python - "$version" <<'PY'
import os,sys
from hms.config import Settings
from hms.infrastructure.database import build_engine, expected_revisions, schema_ready
if Settings().app_version != sys.argv[1]:
    raise SystemExit("Image version mismatch")
if not schema_ready(build_engine(os.environ["DATABASE_URL"]),expected_revisions()):
    raise SystemExit("Incompatible schema: stop before replacing services")
PY
backup=$(mktemp "$backup_dir/hms-XXXXXXXX.dump")
echo "Backup: $backup"
db pg_dump -U hms -Fc hms > "$backup"
db pg_restore --list < "$backup" > /dev/null
before=$(snapshot)
if [[ $mode == upgrade ]]; then
  dc run --rm -T --no-deps migrate python -m hms.db upgrade
fi
dc up --no-build --no-deps --wait --wait-timeout 90 -d api expiry relay worker
base="http://127.0.0.1:${PORT:-8000}"
curl -fsS --retry 5 --retry-connrefused "$base/ready"
curl -fsS "$base/version" | jq -e --arg v "$version" '.version == $v'
test "$(snapshot)" = "$before"
echo "Verified $mode $version $HMS_IMAGE"
