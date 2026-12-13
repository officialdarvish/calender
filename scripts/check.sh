#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python -m unittest discover -s tests -v
export MASI_DEV=1
export MASI_DATA_DIR="$(mktemp -d)"
trap 'rm -rf -- "$MASI_DATA_DIR"' EXIT
python manage.py check
python manage.py test masi.test_web -v 2
