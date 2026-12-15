#!/usr/bin/env bash
set -euo pipefail
version=0.77.0
sha=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
curl -fsSL --retry 3 "https://github.com/aquasecurity/trivy/releases/download/v$version/trivy_${version}_Linux-64bit.tar.gz" -o "$work/trivy.tgz"
echo "$sha  $work/trivy.tgz" | sha256sum -c -
tar -C "$work" -xzf "$work/trivy.tgz" trivy
scan() {
  "$work/trivy" image --image-src docker --scanners vuln --no-progress --severity HIGH,CRITICAL \
    --format json --output "$2" "$1"
  jq -r '[.Results[]?.Vulnerabilities[]?] | group_by(.Severity) | map({severity:.[0].Severity,count:length})' "$2"
}
if [[ -n ${2:-} ]]; then
  echo "Baseline $2"
  scan "$2" "$work/before.json"
fi
echo "Candidate $1"
scan "$1" "$work/after.json"
jq -r '.Results[]?.Vulnerabilities[]? | [.VulnerabilityID,.PkgName,.InstalledVersion,.FixedVersion,.Severity] | @tsv' "$work/after.json"
jq -e '[.Results[]?.Vulnerabilities[]?] | length == 0' "$work/after.json"
