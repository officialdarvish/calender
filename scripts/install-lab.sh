#!/usr/bin/env bash
# Run only on a disposable GitHub-hosted CI VM. This validates preflight and
# the stable-release guard, never installs a development bundle.
set -euo pipefail
[[ "${GITHUB_ACTIONS:-}" == "true" && "${RUNNER_ENVIRONMENT:-}" == "github-hosted" ]] || { echo "Disposable GitHub-hosted runner required"; exit 1; }
cd "$(dirname "$0")/.."
tmp="$(mktemp -d)"
cp /etc/hosts "$tmp/hosts"
trap 'sudo cp "$tmp/hosts" /etc/hosts; rm -rf "$tmp"' EXIT
printf '\n127.0.0.1 masi-install.example.test panel.masi-install.example.test\n' | sudo tee -a /etc/hosts >/dev/null
git archive --format=tar.gz --prefix=masi-candidate/ HEAD > "$tmp/candidate.tar.gz"
hash="$(sha256sum "$tmp/candidate.tar.gz" | cut -d' ' -f1)"
args=(--archive "$tmp/candidate.tar.gz" --sha256 "$hash" --public masi-install.example.test --panel panel.masi-install.example.test --email fixture@example.test --ip 127.0.0.1)
for p in /etc/masi-english /opt/masi-english /var/lib/masi-english; do test ! -e "$p"; done
sudo bash install.sh "${args[@]}" --check | tee "$tmp/preflight"
grep -q '"preflight": "ok"' "$tmp/preflight"
# Always exercise the unchanged dev-version refusal, even when HEAD is a
# numbered release. Modify only a disposable test archive, not the package.
python3 - "$tmp/candidate.tar.gz" "$tmp/dev-fixture.tar.gz" <<'PY'
import io, sys, tarfile
with tarfile.open(sys.argv[1],"r:gz") as src, tarfile.open(sys.argv[2],"w:gz") as dst:
    for m in src:
        if m.name=="masi-candidate/VERSION":
            data=b"0.0.0-dev\n"
            m.size=len(data)
            dst.addfile(m,io.BytesIO(data))
        else:
            dst.addfile(m,src.extractfile(m) if m.isfile() else None)
PY
dev_hash="$(sha256sum "$tmp/dev-fixture.tar.gz" | cut -d' ' -f1)"
dev_args=(--archive "$tmp/dev-fixture.tar.gz" --sha256 "$dev_hash" --public masi-install.example.test --panel panel.masi-install.example.test --email fixture@example.test --ip 127.0.0.1)
if sudo bash install.sh "${dev_args[@]}" >"$tmp/refusal" 2>&1; then
  echo "Development candidate unexpectedly installed"; exit 1
fi
if ! grep -q 'stable Release required' "$tmp/refusal"; then cat "$tmp/refusal" >&2; exit 1; fi
printf '%s\n' 'Development install safely refused: OK'
for p in /etc/masi-english /opt/masi-english /var/lib/masi-english; do test ! -e "$p"; done
# Direct process substitution exercises the actual pinned bootstrap. An unpublished
# version must fail without installation; no stable release is fabricated.
if bash <(curl --proto '=https' --retry 3 --retry-all-errors -fsSL "https://raw.githubusercontent.com/officialdarvish/calender/$GITHUB_SHA/install.sh") --tag v9999.9999.9999 --email fixture@example.test --ip 127.0.0.1 >"$tmp/direct" 2>&1; then
  echo "Unpublished version unexpectedly installed"; exit 1
fi
if ! grep -q 'No published stable Masi English release found' "$tmp/direct"; then cat "$tmp/direct" >&2; exit 1; fi
printf 'Preflight with verified development archive: OK\nDevelopment install safely refused: OK\nDirect process-substitution, unpublished release safely refused: OK\nCandidate archive tested: %s\n' "$hash" | tee install-lab-report.txt
