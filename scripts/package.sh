#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
version="$(tr -d '\r\n' < VERSION)"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Stable version required; no release generated"; exit 1; }
[[ -z "$(git status --porcelain)" ]] || { echo "Clean committed tree required"; exit 1; }
[[ "$(git describe --exact-match --tags HEAD 2>/dev/null)" == "v$version" ]] || { echo "Matching version tag required"; exit 1; }
out="${1:-/tmp/masi-release}"
mkdir -p "$out"
name="masi-english-v$version.tar.gz"
git archive --format=tar.gz --prefix="masi-english-v$version/" HEAD > "$out/$name"
(cd "$out" && sha256sum "$name" > SHA256SUMS)
