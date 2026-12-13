#!/usr/bin/env bash
# Development installer; require a verified stable bundle before applying.
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"
exec python3 -m masi.ops install "$@"
