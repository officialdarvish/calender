#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
# Keep one current visual preview in main; test fixtures and Git history are retained.
if [ "$(git ls-files 'reference/*.html' | wc -l)" -gt 1 ]; then
  echo "Replace the old visual preview instead of accumulating previews under reference/" >&2
  exit 1
fi
python -m py_compile scripts/paypal-sandbox-lab.py scripts/vps-lab-rollback.py
python -m unittest discover -s tests -v
export MASI_DEV=1
export MASI_DATA_DIR="$(mktemp -d)"
trap 'rm -rf -- "$MASI_DATA_DIR"' EXIT
python manage.py check
python manage.py test masi.test_web masi.test_support masi.test_crypto_evidence -v 2
