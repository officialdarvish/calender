#!/usr/bin/env bash
# Masi English: accepts bash <(curl -fsSL URL) or a local verified release archive.
set -euo pipefail

for arg in "$@"; do
  case "$arg" in
    --archive|--archive=*)
      script="$(readlink -f -- "${BASH_SOURCE[0]}")"
      directory="$(dirname -- "$script")"
      if [[ ! -f "$directory/masi/ops.py" ]]; then
        printf '%s\n' 'Local --archive mode requires a checkout containing masi/ops.py.' >&2
        exit 2
      fi
      cd -- "$directory"
      exec python3 -m masi.ops install "$@"
      ;;
  esac
done

for command in curl python3 sha256sum mktemp; do
  if ! command -v "$command" >/dev/null 2>&1; then
    printf 'Masi English: missing prerequisite: %s\n' "$command" >&2
    exit 1
  fi
done

# Pin the bootstrap source, then verify every release asset inside the bootstrap.
bootstrap_url='https://raw.githubusercontent.com/officialdarvish/calender/b2649aaa1276809a5db1e16c4bc20e62698b6f32/scripts/install-one-line.py'
bootstrap_sha='c9f25c48d16e0857dbd00a5a07c89576dcd0de2061da3ddd9c3af8f3ecb5c787'
tmp="$(mktemp -t masi-bootstrap.XXXXXXXX)"
trap 'rm -f -- "$tmp"' EXIT
curl --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 60 -fsSL "$bootstrap_url" -o "$tmp"
printf '%s  %s\n' "$bootstrap_sha" "$tmp" | sha256sum --check --status

if (( $# == 0 )); then
  if ! { exec 3<>/dev/tty; } 2>/dev/null; then
    printf '%s\n' 'Masi English: pass --email EMAIL and --ip VPS_PUBLIC_IP in non-interactive mode.' >&2
    exit 2
  fi
  printf '%s' 'TLS contact email: ' >&3
  IFS= read -r email <&3
  printf '%s' 'VPS public IP: ' >&3
  IFS= read -r ip <&3
  exec 3>&-
  set -- --email "$email" --ip "$ip"
fi
python3 -I "$tmp" "$@"
